"""Guard tests for the CI and scheduled-workflow audit fixes.

Scheduled workflows are measurement instruments (CLAUDE.md, "Verification"):
a quiet change to what they check out, which model they call, which secret
they read, or which tests they select changes what a green run means. These
tests pin the configuration that no earlier guard pins.

Already pinned elsewhere and deliberately not repeated here:

- ``test_daily_workflow_guard.py``: the ``deepseek_profile`` input default,
  the ``BLIND_DEEPSEEK_PROFILE`` mapping, and the evidence-log FETCH_HEAD
  handling of the Daily workflow.
- ``test_scientific_validation_guard.py``: the two ``-o addopts=''`` suites
  and the two full-history checkouts of the Weekly workflow.
- ``test_production_topology.py``: ``actions/*`` commit pins, locked installs
  and cache keys, the blind database steps, the four Dependabot entries.
- ``test_foundry_release_workflow_contracts.py``: secret and OIDC separation
  inside the Foundry workflows.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

REF_CHECK = 'test "$GITHUB_REF" = "refs/heads/main"'
BLIND_NOT_RUN_MESSAGE = (
    "Blind groups B/C/hard-F were NOT run (DAILY_BLIND_ENABLED is not 'true')"
)
SLOW_STEP_NAME = "Run slow-marked tests"
CORE_STEP_NAME = "Run core scientific regression suites"
ANCESTRY_STEP_NAME = "Require the approved source commit to be on main"


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _load(name: str) -> dict[Any, Any]:
    return yaml.safe_load(_text(name))


def _triggers(workflow: dict[Any, Any]) -> dict[str, Any]:
    # PyYAML reads the bare key ``on`` as the boolean True (YAML 1.1).
    return workflow[True] if True in workflow else workflow["on"]


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [step for step in job["steps"] if step.get("name") == name]
    assert len(matches) == 1, f"expected exactly one step named {name!r}"
    return matches[0]


def _uses(job: dict[str, Any], action: str) -> list[dict[str, Any]]:
    return [
        step
        for step in job["steps"]
        if str(step.get("uses", "")).startswith(f"{action}@")
    ]


def _bash_syntax_ok(script: str) -> None:
    checked = subprocess.run(
        ["bash", "-n"], input=script, text=True, capture_output=True, check=False
    )
    assert checked.returncode == 0, checked.stderr


# --- Daily: blind-test activation and the "not run" notice -----------------


def test_daily_blind_job_runs_only_on_the_explicit_opt_in_variable() -> None:
    jobs = _load("daily.yml")["jobs"]
    blind = jobs["blind-tests"]
    assert blind["if"] == "${{ vars.DAILY_BLIND_ENABLED == 'true' }}"
    # Needed only to append to the evidence-log branch; nothing wider.
    assert blind["permissions"] == {"contents": "write"}
    # The other suites must not be gated on the blind opt-in.
    assert "if" not in jobs["integration"]
    assert "if" not in jobs["cobaya-parity"]
    assert not any("needs" in job for job in jobs.values())


def test_daily_states_when_the_blind_groups_were_not_run(tmp_path: Path) -> None:
    """A skipped blind job must not be readable as a pass.

    Without the sibling job a Daily run with the variable unset is green
    with zero blind cases executed and nothing in the run says so.
    """
    jobs = _load("daily.yml")["jobs"]
    assert "blind-tests-not-run" in jobs, "the not-run notice job is missing"
    notice = jobs["blind-tests-not-run"]

    # Exact complement of the blind-tests condition on the same variable.
    assert notice["if"] == "${{ vars.DAILY_BLIND_ENABLED != 'true' }}"
    assert "NOT RUN" in notice["name"]
    assert "needs" not in notice
    assert notice["permissions"] == {}
    assert not any("uses" in step for step in notice["steps"])
    assert "secrets." not in json.dumps(notice)

    (step,) = notice["steps"]
    _bash_syntax_ok(step["run"])
    summary = tmp_path / "summary.md"
    env = {"PATH": os.environ["PATH"], "GITHUB_STEP_SUMMARY": str(summary)}
    ran = subprocess.run(
        ["bash", "-c", step["run"]],
        env=env,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    # Green on purpose (the owner has not opted in), but explicit.
    assert ran.returncode == 0, ran.stderr
    assert "::warning" in ran.stdout
    assert BLIND_NOT_RUN_MESSAGE in ran.stdout
    assert f"### {BLIND_NOT_RUN_MESSAGE}" in summary.read_text(encoding="utf-8")


def test_daily_schedule_and_dispatch_inputs_are_pinned() -> None:
    triggers = _triggers(_load("daily.yml"))
    assert [entry["cron"] for entry in triggers["schedule"]] == ["17 16 * * *"]

    inputs = triggers["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"module", "cases", "provider", "deepseek_profile", "model"}
    assert inputs["module"]["default"] == "cosmology"
    assert inputs["module"]["options"] == ["cosmology"]
    assert inputs["cases"]["default"] == ""
    assert inputs["provider"]["default"] == "auto"
    assert inputs["provider"]["options"] == ["auto", "anthropic", "deepseek"]
    assert inputs["deepseek_profile"]["options"] == [
        "deepseek:v4-pro",
        "deepseek:v4-flash",
    ]
    assert inputs["model"]["default"] == "claude-sonnet-4-6"
    assert inputs["model"]["options"] == ["claude-sonnet-4-6", "claude-opus-4-7"]


def test_daily_provider_model_and_secret_wiring_is_pinned() -> None:
    text = _text("daily.yml")
    jobs = _load("daily.yml")["jobs"]
    env = _step(jobs["blind-tests"], "Run blind tests (cosmology)")["env"]

    assert set(env) == {
        "ANTHROPIC_API_KEY",
        "DEEPSEEK_API_KEY",
        "BLIND_MODULE",
        "BLIND_CASES",
        "BLIND_PROVIDER",
        "BLIND_DEEPSEEK_PROFILE",
        "CLAUDE_MODEL",
    }
    assert env["ANTHROPIC_API_KEY"] == "${{ secrets.ANTHROPIC_API_KEY }}"
    assert env["DEEPSEEK_API_KEY"] == (
        "${{ secrets.DEEPSEEK_API_KEY || secrets.PLATFORM_DEEPSEEK_API_KEY }}"
    )
    assert env["BLIND_MODULE"] == "${{ inputs.module || 'cosmology' }}"
    assert env["BLIND_CASES"] == "${{ inputs.cases || '' }}"
    assert env["BLIND_PROVIDER"] == "${{ inputs.provider || 'auto' }}"
    assert env["CLAUDE_MODEL"] == "${{ inputs.model || 'claude-sonnet-4-6' }}"

    # The complete set of secrets and variables the Daily workflow may read.
    assert set(re.findall(r"secrets\.([A-Z0-9_]+)", text)) == {
        "ANTHROPIC_API_KEY",
        "DEEPSEEK_API_KEY",
        "PLATFORM_DEEPSEEK_API_KEY",
    }
    assert set(re.findall(r"vars\.([A-Z0-9_]+)", text)) == {"DAILY_BLIND_ENABLED"}
    # Provider keys reach the blind job only.
    for job_id, job in jobs.items():
        if job_id != "blind-tests":
            assert "secrets." not in json.dumps(job), job_id


def test_scheduled_suites_test_the_triggering_commit_on_python_311() -> None:
    """Daily and Weekly must measure the commit that triggered them."""
    for name in ("daily.yml", "scientific-validation.yml"):
        for job_id, job in _load(name)["jobs"].items():
            if job_id == "blind-tests-not-run":
                continue
            checkouts = _uses(job, "actions/checkout")
            assert len(checkouts) == 1, (name, job_id)
            assert job["steps"][0] is checkouts[0], (name, job_id)
            overrides = set(checkouts[0].get("with") or {}) & {
                "ref",
                "repository",
                "token",
                "ssh-key",
            }
            assert not overrides, (name, job_id, overrides)
            pythons = _uses(job, "actions/setup-python")
            assert len(pythons) == 1, (name, job_id)
            assert pythons[0]["with"]["python-version"] == "3.11", (name, job_id)
            assert "continue-on-error" not in json.dumps(job), (name, job_id)


# --- Weekly: triggers, pinned inputs, and the slow-marked tests ------------


def test_weekly_trigger_permissions_and_environment_are_pinned() -> None:
    text = _text("scientific-validation.yml")
    workflow = _load("scientific-validation.yml")
    triggers = _triggers(workflow)

    assert workflow["name"] == "Weekly Scientific Validation"
    assert [entry["cron"] for entry in triggers["schedule"]] == ["23 17 * * 0"]
    assert "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["env"] == {
        "PYTHONHASHSEED": "0",
        "TOOL_VERSION": "${{ github.sha }}",
    }
    # Deterministic and key-free: no secret, no variable, no conditional job.
    assert "secrets." not in text
    assert "vars." not in text
    assert set(workflow["jobs"]) == {
        "core-scientific-regression",
        "released-likelihood-parity",
    }
    assert not any("if" in job for job in workflow["jobs"].values())


def test_weekly_pins_its_external_scientific_inputs() -> None:
    text = _text("scientific-validation.yml")
    jobs = _load("scientific-validation.yml")["jobs"]

    # Pantheon+ adequacy inputs: upstream commits and file digests.
    for pin in (
        "61d96434cafc2770928322c38e5a750e686368ae",
        "c447f0fea703fcd0fff57de5000947b5ca81286b",
        "1cb0fc379ef066afdc2ffd1857681cc478024570d8a3eba284fb645775198cf8",
        "9f177129a332735d3637affd20054080d5260815f3ca0809120c05b2c902297f",
    ):
        assert pin in text, pin

    parity = jobs["released-likelihood-parity"]
    fetch = _step(parity, "Fetch released Cobaya BAO data")["run"].split()
    assert fetch[fetch.index("cobaya-install") + 1 :] == [
        "bao.sdss_dr12_consensus_bao",
        "bao.sdss_dr16_bao_elg",
        "bao.sdss_dr16_baoplus_lyauto",
        "bao.sdss_dr16_baoplus_lyxqso",
        "-p",
        "packages",
    ]
    verify = _step(parity, "Verify scientific runtime and pinned BAO bytes")["run"]
    assert "--bao-manifest scripts/cobaya/bao_data.sha256" in verify
    assert "sha256sum -c scripts/cobaya/bao_data.sha256" in verify
    parity_run = _step(parity, "Run released-likelihood parity with zero allowed skips")
    assert parity_run["env"] == {"PANTHEON18_FULL_CHI2_ENABLED": "1"}
    assert re.search(r"assert-junit\s+\\?\s*\S+\s+--minimum-tests 25\b", parity_run["run"])

    core = _step(jobs["core-scientific-regression"], CORE_STEP_NAME)["run"]
    assert re.search(r"assert-junit\s+\\?\s*\S+\s+--minimum-tests 150\b", core)
    preflight = _step(
        jobs["core-scientific-regression"],
        "Verify scientific runtime (anti-silent-skip preflight)",
    )["run"]
    assert "scientific_validation_guard.py preflight" in preflight


def _slow_step() -> tuple[dict[str, Any], dict[str, Any]]:
    job = _load("scientific-validation.yml")["jobs"]["core-scientific-regression"]
    return job, _step(job, SLOW_STEP_NAME)


def test_weekly_runs_the_slow_marked_tests_as_a_fail_closed_step() -> None:
    """pytest.ini deselects ``slow``; before this step no workflow ran them."""
    job, step = _slow_step()
    names = [item.get("name") for item in job["steps"]]
    run = step["run"]
    _bash_syntax_ok(run)

    # After the core suite, before the artifact upload, and not skipped when
    # the core suite fails (one red suite must not hide the other).
    assert names.index(CORE_STEP_NAME) < names.index(SLOW_STEP_NAME)
    assert names.index(SLOW_STEP_NAME) < names.index(
        "Upload scientific validation artifacts"
    )
    assert "!cancelled()" in step["if"]
    assert "success()" not in step["if"]
    assert "continue-on-error" not in step
    assert isinstance(step["timeout-minutes"], int)

    # Selection by marker over the whole suite; the command-line marker
    # expression replaces the default "not slow" filter from pytest.ini.
    assert re.search(r"python -m pytest tests/ -m slow\b", run)
    assert "addopts" not in run
    assert "--no-cov" in run
    assert "--junitxml=/tmp/slow-marked.xml" in run

    # Fail closed: a skip, an empty selection, or a failure is red.
    assert "|| status=$?" in run
    minimum = re.search(
        r"assert-junit\s+\\?\s*/tmp/slow-marked\.xml\s+--minimum-tests (\d+)", run
    )
    assert minimum is not None
    assert int(minimum.group(1)) >= 14
    assert run.rstrip().endswith('exit "$status"')

    upload = _step(job, "Upload scientific validation artifacts")
    assert "/tmp/slow-marked.xml" in upload["with"]["path"]


def _collect(*args: str) -> set[str]:
    collected = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *args,
            "--collect-only",
            "-q",
            "--no-cov",
            "-p",
            "no:cacheprovider",
        ],
        cwd=BACKEND,
        text=True,
        capture_output=True,
        check=False,
    )
    assert collected.returncode == 0, collected.stdout[-2000:] + collected.stderr[-2000:]
    return {
        line.strip()
        for line in collected.stdout.splitlines()
        if line.startswith("tests/") and "::" in line
    }


def test_every_slow_marked_test_is_executed_by_the_weekly_workflow() -> None:
    """Each slow test runs in the slow step or, if deselected there, in the core step."""
    job, step = _slow_step()
    run = step["run"]
    deselected = re.findall(r'--deselect\s+"([^"]+)"', run)
    minimum = int(re.search(r"--minimum-tests (\d+)", run).group(1))

    all_slow = _collect("tests/", "-m", "slow")
    assert all_slow, "no slow-marked tests were collected"
    assert set(deselected) <= all_slow, "a deselected node is not a slow test"

    deselect_args = [arg for node in deselected for arg in ("--deselect", node)]
    selected = _collect("tests/", "-m", "slow", *deselect_args)
    assert selected == all_slow - set(deselected)
    assert len(selected) >= minimum

    # The core step clears the default marker filter, so it runs the slow
    # tests of every file it lists. A node deselected from the slow step is
    # acceptable only when the core step lists its file.
    core = _step(job, CORE_STEP_NAME)["run"]
    assert "-o addopts=''" in core
    core_files = set(re.findall(r"^\s*(tests/\S+?\.py)(?=\s|\\|$)", core, re.MULTILINE))
    for node in deselected:
        assert node.split("::")[0] in core_files, node


# --- CI: replay regression tests that need the scientific interpreter ------

REPLAY_TESTS_STEP_NAME = (
    "Run replay regression tests on the scientific interpreter (no skips)"
)


def test_ci_replay_job_keeps_its_isolated_install_and_cli_replay() -> None:
    job = _load("ci.yml")["jobs"]["newton-sfr-replay"]
    steps = job["steps"]
    names = [step.get("name") for step in steps]

    # Existing structure and pins: Python 3.12 for the Setup-installed
    # scientific runtime, the pinned uv, and the real CLI replay.
    assert str(steps[0]["uses"]).startswith("actions/checkout@")
    assert steps[1]["with"]["python-version"] == "3.12"
    install = _step(job, "Install the dedicated CPU runtime using the Setup installer")
    assert "python -m pip install uv==0.11.7" in install["run"]
    assert "Science install touched the core environment" in install["run"]
    replay = _step(job, "Recompute frozen physics, predictions and bootstrap (no skips)")
    assert (
        "backend/newton-venv/bin/python -B backend/app/services/newton_sfr/runner.py"
        in replay["run"]
    )
    # The regression tests come after the isolated install and the CLI replay,
    # so adding the core environment cannot mask a broken scientific install.
    assert names.index(install["name"]) < names.index(replay["name"])
    assert names.index(replay["name"]) < names.index(REPLAY_TESTS_STEP_NAME)
    assert "continue-on-error" not in json.dumps(job)


def test_ci_runs_the_interpreter_dependent_replay_tests_without_skips() -> None:
    """backend-test has no torch, so these cases skip there; they must run here."""
    job = _load("ci.yml")["jobs"]["newton-sfr-replay"]
    names = [step.get("name") for step in job["steps"]]
    step = _step(job, REPLAY_TESTS_STEP_NAME)
    run = step["run"]
    _bash_syntax_ok(run)

    # Core backend environment: the same interpreter line and locked install
    # as every other backend job, set up before the tests run.
    core_python = job["steps"][names.index(REPLAY_TESTS_STEP_NAME) - 2]
    assert str(core_python["uses"]).startswith("actions/setup-python@")
    assert core_python["with"]["python-version"] == "3.11"
    core_install = job["steps"][names.index(REPLAY_TESTS_STEP_NAME) - 1]
    assert "pip install --require-hashes -r requirements.lock" in core_install["run"]

    # The scientific interpreter is the one the Setup installer just built,
    # and its absence is a failure before pytest can turn it into skips.
    assert step["env"] == {
        "NEWTON_SFR_PYTHON": "${{ github.workspace }}/backend/newton-venv/bin/python"
    }
    assert 'test -x "$NEWTON_SFR_PYTHON"' in run
    assert run.index('test -x "$NEWTON_SFR_PYTHON"') < run.index("python -m pytest")
    assert "if" not in step

    listed = re.findall(r"^\s*(tests/\S+?\.py)(?=\s|\\|$)", run, re.MULTILINE)
    assert "tests/test_auditfix_newton_report.py" in listed
    assert len(listed) == len(set(listed))

    # Every backend test file that starts the scientific interpreter through
    # the shared helpers must be listed, or its cases skip in every job.
    needs_interpreter = sorted(
        f"tests/{path.name}"
        for path in (BACKEND / "tests").glob("test_*.py")
        if path.name != Path(__file__).name
        and re.search(r"\b_science_python\b|\b_run_science\b", path.read_text(encoding="utf-8"))
    )
    assert needs_interpreter, "no test file uses the scientific interpreter helpers"
    assert set(needs_interpreter) <= set(listed), (needs_interpreter, listed)

    # Fail closed: a skip, a short selection, or a failure is red.
    assert "|| status=$?" in run
    minimum = re.search(r"--minimum-tests (\d+)", run)
    assert minimum is not None and "assert-junit" in run
    assert run.rstrip().endswith('exit "$status"')
    collected = _collect(*listed)
    assert len(collected) >= int(minimum.group(1)) >= 24


# --- CI: toolchain versions the handbook quotes ----------------------------


def test_frontend_ci_uses_the_node_line_the_readme_requires() -> None:
    """README and Setup tell developers to use Node 22; CI used to test Node 20."""
    versions = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job in workflow["jobs"].values():
            for step in _uses(job, "actions/setup-node"):
                versions.append((path.name, step["with"]["node-version"]))
    assert versions, "no workflow sets up Node"
    assert all(version == "22" for _, version in versions), versions
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "Node.js 22" in readme


def test_handbook_ruff_pin_matches_the_ci_lint_gate() -> None:
    lint = _load("ci.yml")["jobs"]["lint"]
    install = _step(lint, "Install ruff")["run"]
    pin = re.fullmatch(r"pip install (ruff==\d+\.\d+\.\d+)", install.strip())
    assert pin is not None, install
    handbook = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert pin.group(1) in handbook
    # The handbook says a locked install has no ruff. If ruff is ever added
    # to the lock, that paragraph and this test must change together.
    lock = (BACKEND / "requirements.lock").read_text(encoding="utf-8")
    assert not re.search(r"^ruff==", lock, re.MULTILINE)
    assert "not in `backend/requirements.lock`" in handbook


def test_every_action_is_pinned_to_a_commit_with_a_version_comment() -> None:
    pinned = re.compile(r"uses:\s+[\w.-]+/[\w./-]+@[0-9a-f]{40}\s+#\s*v\d[\w.]*\s*$")
    seen = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.match(r"^\s*(-\s+)?uses:", line):
                seen += 1
                assert pinned.search(line), f"{path.name}: {line.strip()}"
    assert seen > 0


# --- Foundry: in-workflow gates and honest headers -------------------------


def test_formal_worker_gate_requires_the_source_commit_on_main() -> None:
    jobs = _load("foundry-formal-worker.yml")["jobs"]
    gate = jobs["definition-gate"]
    assert "environment" not in gate
    assert gate["permissions"] == {"contents": "read"}

    names = [step.get("name") for step in gate["steps"]]
    ancestry_index = names.index(ANCESTRY_STEP_NAME)
    checkout = gate["steps"][ancestry_index - 1]
    assert str(checkout["uses"]).startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["path"] == "ancestry-gate"

    ancestry = gate["steps"][ancestry_index]
    assert ancestry["env"] == {"SOURCE_COMMIT": "${{ inputs.source_commit }}"}
    assert "merge-base --is-ancestor" in ancestry["run"]
    assert "refs/remotes/origin/main" in ancestry["run"]
    assert "continue-on-error" not in json.dumps(gate)
    _bash_syntax_ok(ancestry["run"])

    # No job may check out (and so build or hash) the candidate commit unless
    # the gate passed. The failure-report job only echoes the input into its
    # receipt and never checks anything out, so it is not a consumer here.
    users = [
        job_id
        for job_id, job in jobs.items()
        if any(
            "inputs.source_commit" in str((step.get("with") or {}).get("ref", ""))
            for step in _uses(job, "actions/checkout")
        )
    ]
    assert len(users) >= 3, users
    assert "definition-gate" not in users
    for job_id in users:
        needs = jobs[job_id].get("needs")
        needs = [needs] if isinstance(needs, str) else list(needs or [])
        assert "definition-gate" in needs, job_id
        assert "always()" not in str(jobs[job_id].get("if", "")), job_id


def _git(cwd: Path, *args: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "guard",
        "GIT_AUTHOR_EMAIL": "guard@example.invalid",
        "GIT_COMMITTER_NAME": "guard",
        "GIT_COMMITTER_EMAIL": "guard@example.invalid",
    }
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, text=True, capture_output=True, check=True
    )
    return done.stdout.strip()


def test_formal_worker_source_ancestry_gate_behaviour(tmp_path: Path) -> None:
    """Run the gate script itself: only a commit on origin/main may pass."""
    gate = _load("foundry-formal-worker.yml")["jobs"]["definition-gate"]
    script = _step(gate, ANCESTRY_STEP_NAME)["run"]

    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "--quiet", "--initial-branch=main")
    _git(upstream, "commit", "--quiet", "--allow-empty", "-m", "first on main")
    on_main_old = _git(upstream, "rev-parse", "HEAD")
    _git(upstream, "commit", "--quiet", "--allow-empty", "-m", "second on main")
    on_main_tip = _git(upstream, "rev-parse", "HEAD")
    _git(upstream, "switch", "--quiet", "--create", "side")
    _git(upstream, "commit", "--quiet", "--allow-empty", "-m", "only on a side branch")
    on_side = _git(upstream, "rev-parse", "HEAD")
    _git(upstream, "switch", "--quiet", "main")
    _git(tmp_path, "clone", "--quiet", str(upstream), "ancestry-gate")

    def gate_exit(source_commit: str) -> int:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "SOURCE_COMMIT": source_commit,
        }
        return subprocess.run(
            ["bash", "-c", script],
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        ).returncode

    assert gate_exit(on_main_old) == 0
    assert gate_exit(on_main_tip) == 0
    assert gate_exit(on_side) != 0, "a side-branch commit passed the gate"
    assert gate_exit("0" * 39 + "1") != 0, "an unknown commit passed the gate"
    assert gate_exit("main") != 0, "a ref name passed the gate"
    assert gate_exit(on_main_tip[:12]) != 0, "an abbreviated commit passed the gate"
    assert gate_exit("") != 0


def test_every_environment_job_checks_the_workflow_ref_first() -> None:
    """A job that can reach Environment secrets starts by checking its ref."""
    seen = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        for job_id, job in workflow["jobs"].items():
            if "environment" not in job:
                continue
            seen += 1
            first = job["steps"][0]
            assert REF_CHECK in str(first.get("run", "")), (path.name, job_id)
    assert seen > 0


def test_protected_workflows_state_what_they_cannot_enforce() -> None:
    """A header may not imply protection that only repository settings give."""
    paths = [*sorted(WORKFLOWS.glob("foundry-*.yml")), WORKFLOWS / "worker-image.yml"]
    assert len(paths) >= 9
    for path in paths:
        text = path.read_text(encoding="utf-8")
        header = text[: text.index("\njobs:")]
        assert "Instrument status" in header, path.name
        assert re.search(r"cannot verify|not enforce|NOT enforced", header), path.name
        workflow = yaml.safe_load(text)
        opens_pull_requests = any(
            (job.get("permissions") or {}).get("pull-requests") == "write"
            for job in workflow["jobs"].values()
        )
        if opens_pull_requests:
            assert "GITHUB_TOKEN" in header, path.name
            assert "CI does NOT run" in header, path.name


# --- Dependabot -------------------------------------------------------------


def test_dependabot_config_is_valid_and_targets_existing_manifests() -> None:
    path = REPO_ROOT / ".github" / "dependabot.yml"
    text = path.read_text(encoding="utf-8")
    config = yaml.safe_load(text)
    assert config["version"] == 2

    manifests = {
        "github-actions": ".github/workflows",
        "npm": "package-lock.json",
        "docker": "Dockerfile",
    }
    for update in config["updates"]:
        ecosystem = update["package-ecosystem"]
        assert ecosystem in manifests, ecosystem
        directory = update["directory"]
        assert directory.startswith("/"), directory
        target = REPO_ROOT / directory.lstrip("/") / manifests[ecosystem]
        assert target.exists(), target
        assert update["schedule"]["interval"] in {"daily", "weekly", "monthly"}
        assert isinstance(update["open-pull-requests-limit"], int)

    # The file declares policy only; whether Dependabot runs is a setting.
    header = text[: text.index("version: 2")]
    assert "repository setting" in header
    assert "Instrument status" in header
