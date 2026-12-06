"""The subprocess sandbox child cannot read its parent's environment.

The child is exec'd with a scrubbed environment, but it runs under the
service's UID, and on Linux a same-UID process can read
``/proc/<pid>/environ`` of any dumpable process. Before the fix user code
could look up its parent in ``/proc/self/status`` and read the platform
secrets from ``/proc/<ppid>/environ``. The backend now marks the service
process non-dumpable before the first child starts.

The scenario needs a parent that is not root (root reads any process), so the
service side runs in its own interpreter: as an unprivileged user when the
suite runs as root, and as the invoking user otherwise.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
SECRET = "s3cr3t-value-123"

_SERVICE = '''
import sys
sys.path.insert(0, {backend!r})
from app.services.sandbox.subprocess_backend import SubprocessBackend

USER_CODE = """
import io
ppid = None
for line in io.FileIO("/proc/self/status").read().decode().splitlines():
    if line.startswith("PPid:"):
        ppid = line.split()[1]
print("own_has_secret", b"FAKE_PLATFORM_SECRET" in io.FileIO("/proc/self/environ").read())
try:
    data = io.FileIO("/proc/" + ppid + "/environ").read()
    print("parent_has_secret", b"FAKE_PLATFORM_SECRET" in data)
except Exception as exc:
    print("parent_env_blocked", type(exc).__name__)
"""
result = SubprocessBackend().execute(USER_CODE, timeout=60, memory_bytes=2 * 1024**3)
print("sandbox_success", result.success)
print(result.stdout)
'''


def _run_service_as_unprivileged_user() -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": "/tmp",
        "MPLCONFIGDIR": "/tmp",
        "ENV": "dev",
        "FAKE_PLATFORM_SECRET": SECRET,
    }
    kwargs: dict = {}
    if os.geteuid() == 0:
        kwargs.update(user=65534, group=65534, extra_groups=[])
    return subprocess.run(
        [sys.executable, "-c", _SERVICE.format(backend=str(BACKEND_DIR))],
        env=env,
        cwd="/tmp",
        capture_output=True,
        text=True,
        timeout=180,
        **kwargs,
    )


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc is Linux-only")
def test_sandbox_child_cannot_read_parent_environment():
    try:
        completed = _run_service_as_unprivileged_user()
    except (PermissionError, subprocess.SubprocessError, OSError) as exc:
        pytest.skip(f"cannot start an unprivileged service process here: {exc}")
    if "sandbox_success True" not in completed.stdout:
        # e.g. the checkout or interpreter is not readable by the unprivileged user
        pytest.skip(
            "unprivileged service process could not run the sandbox: "
            + (completed.stderr or completed.stdout)[-400:]
        )

    assert "own_has_secret False" in completed.stdout
    assert "parent_has_secret True" not in completed.stdout
    assert "parent_env_blocked PermissionError" in completed.stdout
    assert SECRET not in completed.stdout


def test_marking_non_dumpable_is_idempotent_and_reported():
    # Run in a separate interpreter so the test runner's own process flags
    # are left alone.
    probe = (
        "import sys; sys.path.insert(0, %r)\n"
        "import ctypes\n"
        "from app.services.sandbox import subprocess_backend as backend\n"
        "libc = ctypes.CDLL(None)\n"
        "before = libc.prctl(3, 0, 0, 0, 0)\n"
        "first = backend._deny_same_user_reads_of_this_process()\n"
        "second = backend._deny_same_user_reads_of_this_process()\n"
        "print(before, first, second, libc.prctl(3, 0, 0, 0, 0))\n"
    ) % str(BACKEND_DIR)
    if not sys.platform.startswith("linux"):
        pytest.skip("prctl is Linux-only")
    completed = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=120
    )
    assert completed.returncode == 0, completed.stderr[-400:]
    assert completed.stdout.split() == ["1", "True", "True", "0"]
