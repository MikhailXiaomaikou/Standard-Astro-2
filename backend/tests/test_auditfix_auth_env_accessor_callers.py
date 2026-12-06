"""No production guard may compare the raw ``ENV`` string with one spelling.

``ENV=prod`` is accepted as production by ``app.config``; a guard written as
``os.getenv("ENV") == "production"`` silently skips it. The health probes and
the Beat release lease used that form.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

# A raw read immediately compared with a single literal spelling.
_RAW_SINGLE_SPELLING = re.compile(
    r"""os\.(?:getenv|environ\.get)\(\s*["']ENV["'][^)]*\)(?:\.\w+\(\))*\s*[!=]=\s*["']"""
)


def _python_sources() -> list[Path]:
    return sorted((BACKEND / "app").rglob("*.py")) + [BACKEND / "celery_worker.py"]


def test_no_guard_compares_raw_env_with_one_spelling():
    offenders = []
    for path in _python_sources():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _RAW_SINGLE_SPELLING.search(line):
                offenders.append(f"{path.relative_to(BACKEND)}:{number}: {line.strip()}")
    assert offenders == []


@pytest.mark.parametrize("raw", ["prod", " Production ", "PRODUCTION"])
def test_beat_release_lease_requires_a_commit_for_every_production_spelling(monkeypatch, raw):
    import celery_worker

    monkeypatch.setenv("ENV", raw)
    monkeypatch.setattr(celery_worker, "_runtime_commit", lambda: "unknown")

    with pytest.raises(RuntimeError, match="full Git SHA"):
        celery_worker._write_beat_release_lease("a" * 32)


@pytest.mark.parametrize("raw", ["prod", " Production "])
def test_health_probe_uses_the_normalised_environment(monkeypatch, raw):
    from app.api import health

    monkeypatch.setenv("ENV", raw)

    assert health.is_production() is True
