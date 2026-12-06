"""The Claude Code hooks must work from any working directory.

The hook commands in ``.claude/settings.json`` used to be relative
(``python3 .claude/hooks/<name>.py``). Claude Code runs a hook in the
directory the tool ran in, and most work here happens in ``backend/`` or
``frontend/``. From there every hook failed with "can't open file" and exit
code 2, which for the PreToolUse hook blocks the edit and for the others
drowns real findings in noise. A relative ``file_path`` also slipped past
the protected-path check.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
HOOKS = REPO_ROOT / ".claude" / "hooks"


def _hook_commands() -> list[tuple[str, str]]:
    settings = json.loads(
        (REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8")
    )
    commands = []
    for event, groups in settings["hooks"].items():
        for group in groups:
            for hook in group["hooks"]:
                assert hook["type"] == "command"
                commands.append((event, hook["command"]))
    return commands


def _run(command: str, payload: dict, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", str(REPO_ROOT)),
        "CLAUDE_PROJECT_DIR": str(REPO_ROOT),
    }
    return subprocess.run(
        ["bash", "-c", command],
        input=json.dumps(payload),
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )


def test_hook_commands_are_anchored_at_the_project_directory() -> None:
    commands = _hook_commands()
    assert len(commands) == 5
    for _, command in commands:
        assert '"$CLAUDE_PROJECT_DIR"/.claude/hooks/' in command, command
        script = command.split("/.claude/hooks/")[1].strip()
        assert (HOOKS / script).is_file(), script


@pytest.mark.parametrize("cwd", [BACKEND, REPO_ROOT / "frontend", REPO_ROOT])
def test_every_hook_starts_from_any_working_directory(cwd: Path) -> None:
    # A file no hook acts on: the point is that each script is found and runs.
    payload = {
        "session_id": "auditfix-ci-hooks",
        "hook_event_name": "PostToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": "notes/not-watched.txt"},
        "cwd": str(cwd),
    }
    for event, command in _hook_commands():
        ran = _run(command, {**payload, "hook_event_name": event}, cwd)
        assert "can't open file" not in ran.stderr, (command, ran.stderr)
        assert ran.returncode == 0, (command, ran.returncode, ran.stderr)


@pytest.mark.parametrize(
    ("file_path", "cwd"),
    [
        (str(BACKEND / "venv" / "lib" / "x.py"), BACKEND),
        ("venv/lib/x.py", BACKEND),
        ("backend/app/../venv/lib/x.py", REPO_ROOT),
        ("node_modules/pkg/index.js", REPO_ROOT / "frontend"),
        ("data/pantheon_plus_2022/table.dat", BACKEND),
    ],
)
def test_protected_paths_are_denied_however_the_path_is_spelled(
    file_path: str, cwd: Path
) -> None:
    (command,) = [cmd for event, cmd in _hook_commands() if event == "PreToolUse"]
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": file_path},
        "cwd": str(cwd),
    }
    ran = _run(command, payload, cwd)
    assert ran.returncode == 0, ran.stderr
    decision = json.loads(ran.stdout)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"


def test_ordinary_paths_are_not_denied() -> None:
    (command,) = [cmd for event, cmd in _hook_commands() if event == "PreToolUse"]
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": "app/services/cosmology.py"},
        "cwd": str(BACKEND),
    }
    ran = _run(command, payload, BACKEND)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == ""


def test_red_line_reminder_fires_for_a_relative_path_from_backend() -> None:
    (command,) = [
        cmd for _, cmd in _hook_commands() if "flag-defense-redline.py" in cmd
    ]
    payload = {
        "hook_event_name": "PostToolUse",
        "tool_name": "Edit",
        "tool_input": {"file_path": "app/services/claim_validator.py"},
        "cwd": str(BACKEND),
    }
    ran = _run(command, payload, BACKEND)
    assert ran.returncode == 0, ran.stderr
    output = json.loads(ran.stdout)["hookSpecificOutput"]
    assert "anti-fabrication" in output["additionalContext"]
