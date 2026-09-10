"""Safety boundaries for the real local Worker acceptance harness."""

import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def harness():
    spec = importlib.util.spec_from_file_location("v2_real_worker_harness", ROOT / "scripts" / "verify-v2-union3-worker.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_worker_environment_never_inherits_control_or_provider_secrets(tmp_path, monkeypatch):
    for key in ("JWT_SECRET", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "WORKER_TASK_SIGNING_PRIVATE_KEY", "DATABASE_URL", "REDIS_URL"):
        monkeypatch.setenv(key, "foreign-installation-secret-or-endpoint")
    api, control, worker = harness().environments(tmp_path, commit="a" * 40, redis_port=6425, artifact_port=6426)
    assert api["JWT_SECRET"] != "foreign-installation-secret-or-endpoint"
    assert control["WORKER_TASK_SIGNING_PRIVATE_KEY"] == ""
    assert api["WORKER_TASK_SIGNING_PRIVATE_KEY"]
    assert not {"JWT_SECRET", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "WORKER_TASK_SIGNING_PRIVATE_KEY", "EVIDENCE_V2_SIGNING_PRIVATE_KEY"} & worker.keys()
    assert worker["DATABASE_URL"] != api["DATABASE_URL"]
    assert worker["REDIS_URL"] != api["REDIS_URL"]
    assert "WORKER_IMAGE_DIGEST" not in worker
    assert api["SCIENTIFIC_REVIEWER_USERNAMES"] == ""
    assert (tmp_path / "config" / "astropy").is_dir()
    assert worker["ASTRO_SETTINGS_FILE"] == str(tmp_path / "empty.env")


def test_source_cache_rejects_unregistered_bytes_before_any_scientific_run(tmp_path):
    cache = tmp_path / "cache-source"
    cache.mkdir()
    (cache / "2311.12098v4.tar.gz").write_bytes(b"not the registered source artifact")
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        harness().helpers()._seed_registered_source_cache(tmp_path / "state", cache)


def test_harness_refuses_existing_output_before_starting_any_process(tmp_path):
    with pytest.raises(ValueError, match="fresh directory"):
        harness().verify(tmp_path, tmp_path)
