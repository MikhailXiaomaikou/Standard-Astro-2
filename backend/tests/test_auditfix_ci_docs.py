"""The agent handbook and operator docs must match what the repository does.

Each test pins one statement an audit found to be false: a blind case
credited with a check it does not make, a smoke skill that expected the
publication tier on a path that must never reach it, instructions that named
files or hosts that do not exist, and deployment docs that contradicted
``render.yaml``.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
HANDBOOK = REPO_ROOT / "CLAUDE.md"
SMOKE_SKILL = REPO_ROOT / ".claude" / "skills" / "cosmology-smoke" / "SKILL.md"
CASES = BACKEND / "scripts" / "blind_test_cosmology_m0" / "cases.yaml"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _agent_instruction_files() -> list[Path]:
    return [
        HANDBOOK,
        REPO_ROOT / "AGENTS.md",
        *sorted((REPO_ROOT / ".claude").rglob("*.md")),
    ]


# --- Named regressions ------------------------------------------------------


def test_handbook_describes_blind_case_d1_as_the_case_file_defines_it() -> None:
    """D1 is the plan-ΛCDM-first routing case; it never checked author-year."""
    cases = {case["id"]: case for case in yaml.safe_load(_read(CASES))}
    d1 = cases["D1_lcdm_before_wcdm"]
    assert d1["group"] == "D"
    assert "suspicious_author_year" not in yaml.safe_dump(d1)

    handbook = _flat(_read(HANDBOOK))
    assert "D1 checks `suspicious_author_year`" not in handbook
    assert "D1_lcdm_before_wcdm" in handbook

    # The defense itself is real and keeps the regressions the handbook names.
    assert "suspicious_author_year" in handbook
    assert "suspicious_author_year" in _read(
        BACKEND / "app" / "services" / "claim_validator.py"
    )
    for test_file in ("tests/test_citation_validation.py", "tests/test_b7_regression.py"):
        assert test_file in handbook
        assert "suspicious_author_year" in _read(BACKEND / test_file)


def test_every_blind_case_the_handbook_names_exists_as_a_hard_or_soft_case() -> None:
    cases = yaml.safe_load(_read(CASES))
    ids = [case["id"] for case in cases]
    handbook = _flat(_read(HANDBOOK))
    section = handbook[
        handbook.index("### Named regressions") : handbook.index("## Verification")
    ]
    named = set(re.findall(r"\b([A-F]\d)\b", section))
    assert {"B1", "B2", "B3", "B4", "B5", "C1", "C2", "C3", "D1", "F2"} <= named
    for short in sorted(named):
        assert any(case_id.startswith(f"{short}_") for case_id in ids), short
    # Groups B and C are the gates the handbook says must stay.
    groups = {case["group"] for case in cases}
    assert {"B", "C", "F"} <= groups


# --- Skills, agents, and paths ---------------------------------------------


def test_smoke_skill_never_expects_the_publication_tier() -> None:
    """F2: a compressed in-process chain stays withheld, also in the smoke check."""
    skill = _read(SMOKE_SKILL)
    assert "No check may expect `chain_tier=publication`" in skill
    assert not re.search(r"""==\s*["']publication["']""", skill)
    assert not re.search(r"chain_tier\s*==?\s*`?publication`?\s*\(", skill)
    assert '("exploratory", "blocked")' in skill
    assert "publication_ready" in skill

    # The embedded script is real Python and reports a blocked chain as
    # "not measured" instead of passing or hiding it.
    block = re.search(r"<<'PY'\n(.*?)\nPY\n", skill, re.DOTALL)
    assert block is not None
    compile(block.group(1), "cosmology-smoke", "exec")
    assert "not_measured" in block.group(1)
    assert 'cd "$(git rev-parse --show-toplevel)/backend"' in skill


def test_agent_instructions_contain_no_machine_specific_paths() -> None:
    for path in _agent_instruction_files():
        text = _read(path)
        assert "/Users/" not in text, path
        assert "/home/" not in text, path


def test_agent_instructions_name_only_files_that_exist() -> None:
    """Repository paths quoted in backticks must resolve from the repo root."""
    quoted = re.compile(
        r"`((?:backend|frontend|docs|plan|scripts|desktop|\.github|\.claude)/[^`\s]+)`"
    )
    missing = []
    checked = 0
    for path in _agent_instruction_files():
        for match in quoted.finditer(_read(path)):
            token = match.group(1).rstrip(".,;:").split("::")[0]
            if any(char in token for char in "*<>{}$"):
                continue  # glob or placeholder, not a literal path
            checked += 1
            if not (REPO_ROOT / token).exists():
                missing.append(f"{path.relative_to(REPO_ROOT)}: {token}")
    assert checked > 20
    assert not missing, missing


def test_handbook_names_the_workflow_objects_that_exist() -> None:
    handbook = _read(HANDBOOK)
    daily = yaml.safe_load(_read(REPO_ROOT / ".github" / "workflows" / "daily.yml"))
    weekly = yaml.safe_load(
        _read(REPO_ROOT / ".github" / "workflows" / "scientific-validation.yml")
    )
    assert "blind-tests-not-run" in handbook
    assert "blind-tests-not-run" in daily["jobs"]
    assert "DAILY_BLIND_ENABLED" in handbook
    assert "Run slow-marked tests" in handbook
    assert any(
        step.get("name") == "Run slow-marked tests"
        for job in weekly["jobs"].values()
        for step in job["steps"]
    )
    for guard in ("tests/test_auditfix_ci_guard.py", "tests/test_daily_workflow_guard.py"):
        assert guard in handbook
        assert (BACKEND / guard).is_file()


def test_user_docs_use_the_interface_title_of_the_newton_workflow() -> None:
    """A guide that tells the user to select a title must use the one shown."""
    strings = _read(REPO_ROOT / "frontend" / "src" / "i18n" / "newtonSfr.ts")
    title = re.search(r'"tasks\.newton\.title":\s*\{[^}]*\bzh:\s*"([^"]+)"', strings)
    assert title is not None
    for relative in ("README.md", "docs/V2_1_RELEASE.md", "docs/NEWTON_SFR.md"):
        assert title.group(1) in _read(REPO_ROOT / relative), relative


# --- Instrument status ------------------------------------------------------


def test_instrument_status_is_documented_without_relaxing_the_rule() -> None:
    handbook = _read(HANDBOOK)
    assert "Instrument-first" in handbook
    assert "### Instrument status" in handbook
    status = handbook[handbook.index("### Instrument status") :]
    status = _flat(status[: status.index("Use the existing backend environment")])
    assert "local gates are the only evidence" in status
    assert "cannot claim instrument-first compliance" in status
    assert "The rule itself is unchanged" in status
    assert "Only the repository owner" in status

    sync_note = _read(REPO_ROOT / "docs" / "V2_GITHUB_SYNC.md")
    assert "仪器状态" in sync_note
    assert "DAILY_BLIND_ENABLED" in sync_note
    assert "Instrument-first" in sync_note


# --- Deployment docs versus render.yaml ------------------------------------

DEPLOYMENT_DOCS = (
    "ARCHITECTURE.md",
    "DEPLOYMENT.md",
    "docs/OPERATIONS_RUNBOOK.md",
    "desktop/README.md",
    "frontend/.env.production.example",
)


def test_docs_do_not_point_at_hosts_this_repository_does_not_run() -> None:
    """No public deployment exists for this repository; old hosts are history."""
    live_host = re.compile(r"https?://[a-z0-9-]+\.onrender\.com")
    for relative in DEPLOYMENT_DOCS:
        text = _read(REPO_ROOT / relative)
        assert not live_host.search(text), relative
        assert "astro-backend-h4x1.onrender.com" not in text, relative
        assert "astro-frontend-tyfr.onrender.com" not in text, relative

    example = _read(REPO_ROOT / "frontend" / ".env.production.example")
    (value,) = re.findall(r"^VITE_API_URL=(.*)$", example, re.MULTILINE)
    assert "<" in value and ">" in value, "the example must be a placeholder"


def test_auto_deploy_statements_match_render_yaml() -> None:
    blueprint = yaml.safe_load(_read(REPO_ROOT / "render.yaml"))
    triggers = {
        service["name"]: service.get("autoDeployTrigger")
        for service in blueprint["services"]
        if "autoDeployTrigger" in service
    }
    # PyYAML reads the bare scalar ``off`` as the boolean False (YAML 1.1).
    manual = sorted(name for name, trigger in triggers.items() if trigger in ("off", False))
    gated = sorted(name for name, trigger in triggers.items() if trigger == "checksPass")
    assert len(manual) + len(gated) == len(triggers), triggers
    # The facts the docs below describe. If the blueprint changes, this
    # fails first and the three documents must be rewritten with it.
    assert manual == [
        "standard-astro-backend",
        "standard-astro-celery-beat",
        "standard-astro-celery-worker",
    ]
    assert gated == ["standard-astro-frontend"]

    for relative in ("ARCHITECTURE.md", "DEPLOYMENT.md", "docs/OPERATIONS_RUNBOOK.md"):
        text = _flat(_read(REPO_ROOT / relative))
        assert "every deployable service uses" not in text, relative
        assert "deploy only after linked CI checks pass" not in text, relative
        assert "Render deploy after linked CI checks pass" not in text, relative
        assert "`autoDeployTrigger: off`" in text, relative
        assert "`autoDeployTrigger: checksPass`" in text, relative
        assert "foundry-registry-activation.yml" in text, relative


def test_architecture_counts_are_dated_measurements_not_a_currency_claim() -> None:
    text = _read(REPO_ROOT / "ARCHITECTURE.md")
    assert "Current as of 2026-08-07" not in text
    assert "scripts/stats.sh" in text
    # The stale figures the audit found, in the phrasings that carried them.
    for stale in ("81-tool catalog", "44 domain-router modules", "~26 k tokens", "~100 KB"):
        assert stale not in text, stale
