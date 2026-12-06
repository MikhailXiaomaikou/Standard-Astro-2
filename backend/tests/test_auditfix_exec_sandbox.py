"""Audit-fix regressions for the code-execution boundary.

X5  with SANDBOX_BACKEND=subprocess (or disabled, or anything unknown) code
    never runs inside the API process, with or without injected `context`;
X6  the parent reads the child's result as size- and time-bounded JSON and
    never unpickles child-controlled bytes; the child is started with a
    scrubbed environment, so /proc/self/environ holds no platform secret;
X9  the PDF parser child gets a minimal environment as well.
"""

from __future__ import annotations

import multiprocessing
import os
import struct
import sys
import time
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win"),
    reason="subprocess sandbox uses POSIX rlimit / setsid",
)

from app.config import settings  # noqa: E402
from app.services import code_executor  # noqa: E402
from app.services import source_packet_resolver as resolver  # noqa: E402
from app.services.sandbox import subprocess_backend as sb  # noqa: E402
from app.services.sandbox.subprocess_backend import SubprocessBackend  # noqa: E402

TIMEOUT = 30
MEMORY = 1024 * 1024 * 1024
FAKE_SECRET_NAME = "AUDITFIX_FAKE_PLATFORM_SECRET"
FAKE_SECRET_VALUE = "auditfix-not-a-real-secret-7f3a"

needs_procfs = pytest.mark.skipif(
    not os.path.exists("/proc/self/environ"), reason="needs Linux procfs"
)


def _run(code: str, **kwargs):
    return SubprocessBackend().execute(code, timeout=TIMEOUT, memory_bytes=MEMORY, **kwargs)


def _execute_with_child_frame(frame: bytes):
    """Run SubprocessBackend.execute against a pipe already holding `frame`."""
    parent, child = multiprocessing.Pipe(duplex=False)
    os.write(child.fileno(), frame)

    class _FinishedProc:
        exitcode = 0
        pid = 4242

        def start(self):
            return None

        def join(self, timeout=None):
            return None

        def is_alive(self):
            return False

        def kill(self):
            return None

    original = sb._ctx
    sb._ctx = SimpleNamespace(
        Pipe=lambda duplex=False: (parent, child),
        Process=lambda *args, **kwargs: _FinishedProc(),
    )
    try:
        return SubprocessBackend().execute("x = 1", timeout=5, memory_bytes=MEMORY)
    finally:
        sb._ctx = original


# ---------------------------------------------------------------- X6


@needs_procfs
def test_child_proc_environ_holds_no_parent_secret(monkeypatch):
    monkeypatch.setenv(FAKE_SECRET_NAME, FAKE_SECRET_VALUE)
    monkeypatch.setenv("JWT_SECRET", FAKE_SECRET_VALUE)

    result = _run(
        "import io, os\n"
        "block = io.open('/proc/self/environ', 'rb').read().decode('utf-8', 'replace')\n"
        "print('PROC:' + '|'.join(sorted(item.split('=', 1)[0] for item in block.split('\\0') if item)))\n"
        "print('VALUE_IN_PROC:' + str('" + FAKE_SECRET_VALUE + "' in block))\n"
        "print('ENV:' + '|'.join(sorted(os.environ)))\n"
    )

    assert result.success, result.error
    lines = dict(line.split(":", 1) for line in result.stdout.splitlines() if ":" in line)
    proc_names = set(lines["PROC"].split("|"))
    assert FAKE_SECRET_NAME not in proc_names
    assert "JWT_SECRET" not in proc_names
    assert lines["VALUE_IN_PROC"] == "False"
    assert proc_names <= sb._SANDBOX_ENV_KEEP | sb._EXEC_ONLY_ENV
    assert set(lines["ENV"].split("|")) <= sb._SANDBOX_ENV_KEEP
    assert "PATH" in proc_names


def test_scrubbed_child_env_is_the_keep_list_only(monkeypatch):
    monkeypatch.setenv(FAKE_SECRET_NAME, FAKE_SECRET_VALUE)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@db/app")
    monkeypatch.setenv("MPLBACKEND", "Agg")

    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/blas/lib")

    env = sb._scrubbed_child_env()

    assert set(env) <= sb._SANDBOX_ENV_KEEP | sb._EXEC_ONLY_ENV
    assert env["LD_LIBRARY_PATH"] == "/opt/blas/lib"
    assert env["MPLBACKEND"] == "Agg"
    assert env["OPENBLAS_NUM_THREADS"] == "1"
    assert FAKE_SECRET_VALUE not in env.values()


def test_pickle_sent_by_child_is_never_unpickled_in_parent(tmp_path):
    """The audit's parent-RCE payload: a pickle whose __reduce__ runs a command."""
    marker = tmp_path / "parent_rce_marker"
    payload_code = (
        "import os, pickle, struct, sys\n"
        "conn = sys._getframe(1).f_locals['conn']\n"
        "class Payload:\n"
        "    def __reduce__(self):\n"
        "        import subprocess\n"
        f"        return (subprocess.check_output, (['/bin/sh', '-c', 'echo pwned > {marker}'],))\n"
        "body = pickle.dumps(Payload())\n"
        "{send}\n"
        "os._exit(0)\n"
    )
    sends = {
        # multiprocessing's own framing, as the pre-fix parent expected it
        "connection_framing": "conn.send_bytes(body)",
        # a well-formed frame of the current protocol carrying a pickle body
        "json_frame_slot": "os.write(conn.fileno(), struct.pack('!Q', len(body)) + body)",
    }

    for label, send in sends.items():
        result = _run(payload_code.format(send=send))
        assert not marker.exists(), f"{label}: the parent executed a child-supplied pickle"
        assert result.success is False, label
        assert result.error, label


def test_result_frame_announcing_an_oversized_body_is_refused_unread():
    announced = sb._SANDBOX_MAX_PAYLOAD_BYTES + 1
    started = time.monotonic()

    result = _execute_with_child_frame(struct.pack("!Q", announced) + b"{")

    assert result.success is False
    assert "exceeds" in result.error and str(sb._SANDBOX_MAX_PAYLOAD_BYTES) in result.error
    assert time.monotonic() - started < 3.0


def test_result_frame_that_is_not_json_is_refused():
    body = b"\x80\x04\x95not-json-at-all"

    result = _execute_with_child_frame(struct.pack("!Q", len(body)) + body)

    assert result.success is False
    assert "not valid JSON" in result.error


def test_stalled_result_frame_cannot_pin_the_parent_thread():
    parent, child = multiprocessing.Pipe(duplex=False)
    try:
        # Announce 100 bytes, deliver 10, keep the write end open.
        os.write(child.fileno(), struct.pack("!Q", 100) + b"x" * 10)
        started = time.monotonic()
        with pytest.raises(sb._ResultTransferError, match="stalled"):
            sb._recv_result_frame(parent, time.monotonic() + 0.4)
        assert time.monotonic() - started < 3.0
    finally:
        parent.close()
        child.close()


def test_result_fields_from_the_child_are_type_checked():
    hostile = {
        "success": "yes",
        "stdout": {"not": "text"},
        "stderr": 7,
        "error": {"nested": True},
        "figures": ["cGljdHVyZQ==", 7, {"x": 1}],
        "variables": {"a": "1", "b": 2},
        "variable_types": ["int"],
        "values": "not-a-mapping",
    }

    result = _execute_with_child_frame(
        (lambda body: struct.pack("!Q", len(body)) + body)(sb._encode_result(hostile))
    )

    assert result.success is False  # only JSON `true` counts as success
    assert isinstance(result.error, str)
    assert result.stdout == "" and result.stderr == ""
    assert result.figures == ["cGljdHVyZQ=="]
    assert result.variables == {"a": "1"}
    assert result.variable_types == {}
    assert result.values == {}


def test_real_child_round_trip_still_reports_results():
    result = _run("x = 41 + 1\nprint('hello from the child')\n")

    assert result.success is True, result.error
    assert result.backend == "subprocess"
    assert result.exit_code == 0
    assert result.stdout == "hello from the child\n"
    assert result.variables["x"] == "42"
    assert result.variable_types["x"] == "int"


def test_requested_values_cross_the_boundary_as_plain_data():
    result = _run(
        "import numpy as np\n"
        "table = {'flux': np.arange(3) * scale, 'n': np.int64(3), 'pair': (1, 2)}\n",
        context={"scale": 2.5},
        return_variables=("table", "missing", "scale"),
    )

    assert result.success is True, result.error
    # `scale` was injected, not produced, and `missing` was never assigned.
    assert result.values == {
        "table": {"flux": [0.0, 2.5, 5.0], "n": 3, "pair": [1, 2]},
    }


# ---------------------------------------------------------------- X5


@pytest.fixture
def _subprocess_backend(monkeypatch):
    monkeypatch.setattr(settings, "sandbox_backend", "subprocess")


def test_context_execution_leaves_the_api_process(_subprocess_backend):
    seen_in_this_process: list[int] = []

    result = code_executor.execute_python(
        "import os\nmarker.append(os.getpid())\nprint(os.getpid())\n",
        context={"marker": seen_in_this_process},
        session_id="auditfix-ctx-subprocess",
    )

    assert result.backend == "subprocess"
    assert seen_in_this_process == [], "context code mutated an object in the API process"
    assert result.success, result.error
    assert int(result.stdout.strip()) != os.getpid()


def test_custom_script_node_runs_out_of_process(_subprocess_backend):
    from app.pipeline.nodes.custom_script import custom_script

    out = custom_script(
        {"x": 21},
        {
            "code": (
                "import os\n"
                "import numpy as np\n"
                "result = {'pid': os.getpid(), 'double': input_data['x'] * 2,"
                " 'series': np.arange(3)}\n"
            )
        },
    )

    assert out["custom_script_status"] == "success"
    assert out["x"] == 21
    assert out["custom_output"]["pid"] != os.getpid()
    assert out["custom_output"]["double"] == 42
    assert out["custom_output"]["series"] == [0, 1, 2]


def test_custom_script_node_reports_failure_from_the_child(_subprocess_backend):
    from app.pipeline.nodes.custom_script import custom_script

    with pytest.raises(ValueError, match="CustomScript error: ZeroDivisionError"):
        custom_script({"x": 1}, {"code": "result = input_data['x'] / 0"})


@pytest.mark.parametrize("backend", ["disabled", "docker", ""])
def test_context_code_never_runs_when_backend_is_not_an_executor(monkeypatch, backend):
    monkeypatch.setattr(settings, "sandbox_backend", backend)
    seen_in_this_process: list[int] = []

    result = code_executor.execute_python(
        "marker.append(1)",
        context={"marker": seen_in_this_process},
        session_id="auditfix-ctx-refused",
    )

    assert seen_in_this_process == []
    assert result.success is False
    assert result.backend == "disabled"
    assert result.error


@pytest.mark.parametrize("context", [None, {"marker": []}])
def test_unavailable_subprocess_backend_refuses_instead_of_running_in_process(
    monkeypatch, _subprocess_backend, context
):
    monkeypatch.setattr(code_executor, "_dispatch_subprocess", lambda *a, **kw: None)
    marker = context["marker"] if context else None

    result = code_executor.execute_python(
        "marker.append(1)" if context else "x = 1",
        context=context,
        session_id="auditfix-ctx-unavailable",
    )

    assert result.success is False
    assert result.backend == "disabled"
    assert "refused" in result.error
    if marker is not None:
        assert marker == []


def test_context_cell_is_not_recorded_for_session_replay(_subprocess_backend):
    session_id = "auditfix-ctx-history"
    code_executor.clear_session_vars(session_id)

    result = code_executor.execute_python(
        "y = injected + 1", context={"injected": 1}, session_id=session_id
    )

    assert result.success, result.error
    # Replaying this cell without its context would fail every later call.
    assert code_executor.get_session_code_prefix(session_id) == ""


def test_explicit_inprocess_backend_still_supports_context(monkeypatch):
    monkeypatch.setattr(settings, "sandbox_backend", "inprocess")
    session_id = "auditfix-ctx-inprocess"

    result = code_executor.execute_python(
        "y = injected + 1", context={"injected": 1}, session_id=session_id
    )

    assert result.backend == "inprocess"
    assert result.success, result.error
    assert result.variables["y"] == "2"
    code_executor.clear_session_vars(session_id)


# ---------------------------------------------------------------- X9


def test_pdf_parser_child_environment_is_minimal(monkeypatch):
    monkeypatch.setenv(FAKE_SECRET_NAME, FAKE_SECRET_VALUE)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_SECRET_VALUE)
    # Swap the parser for a child that reports the names it can see.
    monkeypatch.setattr(
        resolver,
        "_PDF_EXTRACTION_WORKER",
        "import os, sys\nsys.stdout.write('|'.join(sorted(os.environ)))\n",
    )

    visible = set(resolver._extract_pdf_text(b"%PDF-1.4 placeholder").split("|"))

    assert FAKE_SECRET_NAME not in visible
    assert "ANTHROPIC_API_KEY" not in visible
    assert visible - {"LC_CTYPE"} <= set(resolver._WORKER_ENV_KEEP)
