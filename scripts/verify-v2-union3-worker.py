#!/usr/bin/env python3
"""Run a real task→Redis/control→outbound Worker→verification refusal locally.

Uses a fresh private QA database/account and real pinned arXiv source bytes.
Only the artifact upload transport uses the existing localhost capability
helper; neither scientific outputs nor Worker/Redis responses are fixtures.
No reviewer is fabricated and no OCI image identity is supplied for this host.
All owned processes stop at exit; state and evidence of limits are retained.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import time
import uuid

import httpx
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DEMO = ROOT / "docs" / "demo" / "union3-local-worker"
PYTHON = BACKEND / "venv" / "bin" / "python"


def helpers():
    spec = importlib.util.spec_from_file_location("union3_transport_helpers", DEMO / "run_local_demo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_snapshot() -> dict[str, str]:
    paths = sorted((BACKEND / "app").rglob("*.py"))
    paths += [BACKEND / "requirements.lock", BACKEND / "celery_worker.py"]
    return {str(path.relative_to(ROOT)): sha256(path) for path in paths}


def environments(state, *, commit, redis_port, artifact_port):
    helper = helpers()
    task_private, task_public = helper._raw_keys()
    evidence_private, evidence_public = helper._raw_keys()
    common = {key: value for key, value in os.environ.items()
              if key in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR"}}
    for key, relative in (("XDG_CACHE_HOME", "cache"), ("XDG_CONFIG_HOME", "config"), ("TMPDIR", "tmp")):
        path = state / relative
        path.mkdir()
        common[key] = str(path)
    for base in (state / "cache", state / "config"):
        for package in ("astropy", "astroquery", "lightkurve", "matplotlib"):
            (base / package).mkdir()
    (state / "empty.env").write_text("")
    common.update({"ENV": "dev", "PYTHONPATH": os.pathsep.join([str(DEMO), str(BACKEND)]),
                   "ASTRO_SETTINGS_FILE": str(state / "empty.env"), "PYTHONUNBUFFERED": "1",
                   "GIT_COMMIT": commit, "TOOL_VERSION": commit, "NETRC": os.devnull,
                   "MPLCONFIGDIR": str(state / "config" / "matplotlib"),
                   "DUSTMAPS_CONFIG_FNAME": str(state / "config" / "dustmaps.json"),
                   "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
    worker = common | {"APP_ROLE": "science_worker", "SCIENCE_EXECUTION_BACKEND": "https_worker",
                       "ASTRO_WORKER_HOME": str(state / "worker-home"),
                       "ASTRO_WORKER_CACHE_DIR": str(state / "worker-cache"),
                       "SCIENCE_WORKER_CACHE_DIR": str(state / "worker-cache"),
                       # These inert local destinations prevent accidentally
                       # falling through to any other installation's defaults.
                       "DATABASE_URL": f"sqlite+aiosqlite:///{state / 'worker-unused.db'}",
                       "REDIS_URL": "redis://127.0.0.1:1/0"}
    api = common | {
        "APP_ROLE": "api", "DATABASE_URL": f"sqlite+aiosqlite:///{state / 'task-worker.db'}",
        "REDIS_URL": f"redis://127.0.0.1:{redis_port}/0",
        "JWT_SECRET": secrets.token_urlsafe(48), "ADMIN_SECRET": secrets.token_urlsafe(48),
        "FERNET_KEY": Fernet.generate_key().decode(), "DELETION_TOMBSTONE_KEY": secrets.token_urlsafe(48),
        "DELETION_TOMBSTONE_KEY_ID": "v2-worker-qa-deletion", "EVIDENCE_SIGNING_KEY": secrets.token_urlsafe(48),
        "EVIDENCE_SIGNING_KEY_ID": "v2-worker-qa-hmac", "SIGNUP_MODE": "public",
        "SCIENCE_EXECUTION_BACKEND": "https_worker", "CLAIM_AUDIT_EXECUTION_MODE": "https_worker",
        "SHARED_DEEPSEEK_API_KEY_ENABLED": "false", "SCIENTIFIC_REVIEWER_USERNAMES": "",
        "WORKER_TASK_SIGNING_PRIVATE_KEY": task_private, "WORKER_TASK_SIGNING_PUBLIC_KEY": task_public,
        "WORKER_TASK_SIGNING_KEY_ID": "v2-worker-qa-task",
        "WORKER_TASK_VERIFICATION_KEYS": json.dumps({"v2-worker-qa-task": task_public}),
        "EVIDENCE_V2_SIGNING_PRIVATE_KEY": evidence_private, "EVIDENCE_V2_SIGNING_PUBLIC_KEY": evidence_public,
        "EVIDENCE_V2_SIGNING_KEY_ID": "v2-worker-qa-evidence",
        "EVIDENCE_V2_VERIFICATION_KEYS": json.dumps({"v2-worker-qa-evidence": {"public_key": evidence_public, "status": "active"}}),
        "DEMO_ARTIFACT_UPLOAD_BASE_URL": f"http://127.0.0.1:{artifact_port}",
        "DEMO_ARTIFACT_UPLOAD_SECRET": secrets.token_urlsafe(48), "STORAGE_BACKEND": "local",
        "LOCAL_STORAGE_DIR": str(state / "objects"), "PERSISTENT_STORAGE_MOUNT": str(state),
        "GATE_EVENTS_JSONL_PATH": str(state / "gate-events.jsonl"), "RATE_LIMIT_ENABLED": "false",
        "CONNECTOR_CACHE_BACKEND": "null", "ASTRO_RESEARCH_FOCUS": "cosmology",
    }
    for flag in ("CLAIM_AUDIT_ENABLED", "RESEARCH_WORKSPACE_ENABLED", "ARXIV_READER_ENABLED", "UNION3_REPRODUCTION_ENABLED",
                 "EVIDENCE_PACK_V2_ENABLED", "LOCAL_SCIENCE_WORKER_ENABLED", "RESEARCH_TASKS_ENABLED",
                 "RESEARCH_TASKS_RECORD_ENABLED", "RESEARCH_TASKS_EXECUTION_ENABLED", "RESEARCH_TASKS_INTAKE_ENABLED",
                 "RESEARCH_TASKS_UNION3_ENABLED"):
        api[flag] = "true"
    control = api | {"APP_ROLE": "control_worker", "WORKER_TASK_SIGNING_PRIVATE_KEY": ""}
    return api, control, worker


def poll(operation, ready, *, label, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = operation()
        if ready(value):
            return value
        time.sleep(0.3)
    raise TimeoutError(label + " did not reach the expected durable state")


def verify(output: Path, source_cache: Path, *, api_port=8126, redis_port=6425, artifact_port=6426):
    helper = helpers()
    output = output.absolute()
    qa_root = ROOT / ".local" / "qa"
    if output.exists() or not output.resolve().is_relative_to(qa_root.resolve()) or not qa_root.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Choose a fresh directory inside this project's .local/qa")
    if len({api_port, redis_port, artifact_port}) != 3 or any(port in {5220, 8020, 6392} for port in (api_port, redis_port, artifact_port)):
        raise ValueError("QA ports must be distinct from each other and from the live installation")
    if not all(helper._port_is_available(port) for port in (api_port, redis_port, artifact_port)):
        raise RuntimeError("A requested QA port is already occupied")
    redis_binary = ROOT / ".local" / "bin" / "redis-server"
    if not redis_binary.is_file():
        raise RuntimeError("Install this project's verified Redis with scripts/setup-redis-v2.py first")
    output.mkdir(parents=True, mode=0o700)
    os.chmod(output, 0o700)
    original_umask = os.umask(0o077)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    snapshot = code_snapshot()
    report = {"status": "in_progress", "git_head": commit,
              "working_tree_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
              "source_files_sha256": snapshot,
              "redis_binary_sha256": sha256(redis_binary), "source_cache": str(source_cache.resolve()),
              "transport": "real localhost HTTP + real Redis; development artifact capability helper",
              "worker_runtime": "actual app.worker_agent host process, no trusted OCI identity supplied",
              "human_review_performed": False, "publication_ready": False, "checks": []}
    processes = helper.Processes()
    try:
        api_env, control_env, worker_env = environments(output, commit=commit, redis_port=redis_port, artifact_port=artifact_port)
        helper._seed_registered_source_cache(output, source_cache.resolve())
        report["checks"].append("real_pdf_and_source_tar_hashes_match_registered_versions")
        print("Pinned real source bytes verified", flush=True)
        (output / "redis").mkdir()
        processes.start("redis", [str(redis_binary), "--bind", "127.0.0.1", "--port", str(redis_port),
                                  "--dir", str(output / "redis"), "--appendonly", "yes", "--save", "", "--maxmemory-policy", "noeviction"],
                        cwd=ROOT, env={key: value for key, value in worker_env.items() if key in {"PATH", "HOME", "LANG"}}, log_path=output / "redis.log")
        import redis
        broker = redis.Redis(host="127.0.0.1", port=redis_port)
        def ping():
            try:
                return broker.ping()
            except redis.ConnectionError:
                return False
        poll(ping, bool, label="real Redis startup", timeout=15)
        report["redis_version"] = broker.info("server")["redis_version"]
        broker.close()
        processes.start("artifact-store", [str(PYTHON), str(DEMO / "artifact_store.py"), "--port", str(artifact_port), "--root", str(output / "objects")],
                        cwd=BACKEND, env={"PATH": os.environ.get("PATH", ""), "DEMO_ARTIFACT_UPLOAD_SECRET": api_env["DEMO_ARTIFACT_UPLOAD_SECRET"]},
                        log_path=output / "artifact-store.log")
        helper._wait_for_url(f"http://127.0.0.1:{artifact_port}/health", timeout=15)
        with (output / "migration.log").open("w") as log:
            subprocess.run([str(PYTHON), "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=api_env | {"APP_ROLE": "migration"},
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=90)
        processes.start("api", [str(PYTHON), "-m", "uvicorn", "demo_backend:app", "--host", "127.0.0.1", "--port", str(api_port)],
                        cwd=BACKEND, env=api_env, log_path=output / "api.log")
        base = f"http://127.0.0.1:{api_port}"
        helper._wait_for_url(base + "/health/ready", timeout=90)
        print("Isolated API, real Redis and artifact transport are ready", flush=True)
        processes.start("control", [str(PYTHON), "-m", "celery", "-A", "celery_worker", "worker", "--pool=solo", "--concurrency=1",
                                    "-Q", "control,verification,maintenance", "--loglevel=INFO", "--hostname=v2-union3-qa@%h"],
                        cwd=BACKEND, env=control_env, log_path=output / "control.log")
        with httpx.Client(base_url=base, timeout=45, trust_env=False) as client:
            def request(method, path, *, expected=200, **kwargs):
                response = client.request(method, path, **kwargs)
                if response.status_code != expected:
                    raise RuntimeError(f"{method} {path}: {response.status_code}; {response.text[:250]}")
                return response.json()
            identity = request("GET", "/openapi.json")
            assert identity["info"]["title"] == "Standard Astro 2.0"
            login = request("POST", "/api/auth/register", expected=201,
                            json={"username": "union3_qa_" + uuid.uuid4().hex[:10], "password": secrets.token_urlsafe(24)})
            client.headers["Authorization"] = "Bearer " + login["access_token"]
            workspace = request("POST", "/api/research/workspaces", expected=201,
                                json={"title": "Real Union3 task Worker QA", "description": "Untrusted host environment must remain WITHHELD; no reviewer created."})
            workspace_id = workspace.get("workspace_id") or workspace["id"]
            source = request("POST", f"/api/research/workspaces/{workspace_id}/sources", expected=202,
                             json={"source_profile_key": "union3_arxiv_v1", "identifier": "2311.12098v4"})
            source_id = source["source_document_id"]
            source = poll(lambda: request("GET", f"/api/research/workspaces/{workspace_id}/sources/{source_id}"),
                          lambda value: value["lifecycle_status"] in {"COMPLETED", "FAILED_FINAL"}, label="registered Reader")
            (output / "source.json").write_text(json.dumps(source, indent=2) + "\n")
            assert source["lifecycle_status"] == "COMPLETED", "Registered source acquisition did not complete"
            assert source["coverage_status"] == "UNION3_TABLE9_INTERVAL_READY"
            candidate = source["extraction"]["extraction_payload"]["candidates"][0]
            report["checks"].append("real_reader_extracted_versioned_source_candidate")
            print("Registered Reader completed real source extraction", flush=True)
            task = request("POST", "/api/research/tasks", json={
                "title": "Union3 registered reproduction", "goal": "Reproduce the registered published interval",
                "workflow": "union3_registered", "workspace_id": workspace_id,
                "inputs": {"source_document_id": source_id, "candidate_id": candidate["candidate_id"], "workflow_key": "union3_flat_lcdm_sn_only_v1"},
                "idempotency_key": "real-union3-" + uuid.uuid4().hex,
            })
            task_id = task["id"]
            task_path = "/api/research/tasks/" + task_id
            request("POST", task_path + "/start", json={"expected_version": task["version"]})
            task = poll(lambda: request("GET", task_path), lambda value: any(item["kind"] == "audit" for item in value.get("linked_records", [])),
                        label="task canonical Audit association", timeout=60)
            audit_id = next(item["id"] for item in task["linked_records"] if item["kind"] == "audit")
            report.update({"task_id": task_id, "workspace_id": workspace_id, "source_document_id": source_id, "audit_id": audit_id,
                           "execution_protocol": task["execution_protocol"]})
            report["checks"].append("new_task_API_created_and_linked_original_audit_and_primary_job")
            print("New research task linked its original Audit and awaits the Worker", flush=True)
            enrollment = request("POST", "/api/compute/v1/enrollments", expected=201)
            with (output / "worker-enroll.log").open("w") as log:
                subprocess.run([str(PYTHON), "-m", "app.worker_agent", "worker", "enroll", enrollment["enrollment_code"],
                                "--control-plane", base, "--name", "Real v2 QA outbound Worker", "--home", str(output / "worker-home")],
                               cwd=BACKEND, env=worker_env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=45)
            with (output / "worker-run.log").open("w") as log:
                subprocess.run([str(PYTHON), "-m", "app.worker_agent", "worker", "start", "--once", "--home", str(output / "worker-home")],
                               cwd=BACKEND, env=worker_env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180)
            print("Original outbound Worker process finished its real run", flush=True)
            task = poll(lambda: request("GET", task_path), lambda value: value["status"] in {"completed", "failed", "waiting_for_input"},
                        label="original independent-verification disposition", timeout=180)
            (output / "task.json").write_text(json.dumps(task, indent=2) + "\n")
            step_states = {step["key"]: step["status"] for step in task["steps"]
                           if step["plan_version"] == task["current_plan_version"]}
            assert step_states == {"submit_registered": "completed", "primary_compute": "completed",
                                   "independent_verification": "withheld", "review_and_pack": "withheld"}
            assert any(link["kind"] == "attempt" for link in task["linked_records"])
            assert any(ref["science_attempt_id"] and ref["disposition"] == "succeeded" for ref in task["executions"])
            audits = request("GET", f"/api/research/workspaces/{workspace_id}/claim-audits")
            audit = next(item for item in audits["items"] if item["audit_id"] == audit_id)
            (output / "audit.json").write_text(json.dumps(audit, indent=2) + "\n")
            released = request("GET", task_path + "/result", params={"plan_version": task["current_plan_version"]})
            (output / "task-result.json").write_text(json.dumps(released, indent=2) + "\n")
            assert released["task_id"] == task_id and released["plan_version"] == task["current_plan_version"]
            assert released["text_release"] == "released" and released["read_only"] is True
            assert released["new_turn_claim_trust"] is False and released["publication_ready"] is False
            assert released["result"]["audit_id"] == audit_id
            assert released["result"]["scientific_verdict"] == audit["scientific_verdict"] == "WITHHELD"
            assert released["result"]["fact_check_report"] is None and released["step_results"] == []
            assert "worker_result" not in released["result"] and "primary_result" not in released["result"]
            report["checks"].append("task_result_releases_only_canonical_withheld_audit_without_new_turn_trust")
            primary_id = audit["child_job_ids"][0]
            primary = request("GET", "/api/jobs/" + primary_id)
            if primary.get("result_url"):
                primary["result"] = request("GET", primary["result_url"])
            (output / "primary-job.json").write_text(json.dumps(primary, indent=2) + "\n")
            raw = primary["result"].get("worker_result", primary["result"])
            assert primary["status"].upper() == "COMPLETED" and raw["primary_ready"] is True
            assert primary["background_backend"] == "https_worker"
            assert raw["publication_ready"] is False and task["publication_ready"] is False
            assert audit["scientific_verdict"] == "WITHHELD" and audit["review_status"] == "NOT_SUBMITTED"
            assert audit["error_class"] == "worker_task_binding_mismatch", "A different refusal must be investigated separately"
            assert audit["reproduction_ready"] is False and not audit.get("evidence_pack")
            # Diagnose the actual signed envelope rather than infer the missing
            # host-image proof solely from a shared validation error code.
            with sqlite3.connect((output / "task-worker.db").as_uri() + "?mode=ro", uri=True) as ledger:
                ledger.row_factory = sqlite3.Row
                attempt = ledger.execute("SELECT task_envelope FROM science_execution_attempts WHERE job_id = ?", (primary_id,)).fetchone()
                envelope = json.loads(attempt["task_envelope"])
                original_job = ledger.execute("SELECT args, inputs_hash FROM research_jobs WHERE job_id = ?", (primary_id,)).fetchone()
                original_args = json.loads(original_job["args"])
            binding_keys = ("workflow_key", "normalized_inputs", "dataset_pins", "resource_limits", "workflow_version",
                            "registry_epoch", "registry_entry_hash", "entrypoint_id", "execution_adapter_id", "tool_spec_hash")
            mismatches = [key for key in binding_keys if envelope.get(key) != original_args.get(key)]
            assert not mismatches and envelope["input_sha256"] == original_job["inputs_hash"]
            assert envelope["worker_image_digest"] == "unknown"
            report["environment_binding"] = {"worker_protocol": envelope["protocol_version"],
                "worker_image_digest": envelope["worker_image_digest"], "registered_input_mismatches": mismatches,
                "input_hash_matches": True, "trusted_OCI_supplied": False}
            report["checks"].append("real_Worker_completed_primary_and_signed_HTTP_artifact_upload")
            report["canonical_verification"] = {"task_status": task["status"], "scientific_verdict": audit["scientific_verdict"],
                                                 "error_class": audit["error_class"], "machine_support_eligible": audit["machine_support_eligible"],
                                                 "verification_job_id": audit.get("independent_verification_job_id"),
                                                 "evidence_pack_created": bool(audit.get("evidence_pack"))}
            # Separate numerical cross-check: this cannot create a receipt or
            # bypass the original environment gate, and is labeled accordingly.
            (output / "primary-result.json").write_text(json.dumps(raw) + "\n")
            numeric_code = "import json,sys; from app.services.union3_verification_service import verify_union3_primary_result; print(json.dumps(verify_union3_primary_result(json.load(open(sys.argv[1]))),indent=2))"
            with (output / "standalone-numerical-crosscheck.json").open("w") as log, (output / "numerical-crosscheck.log").open("w") as errors:
                subprocess.run([str(PYTHON), "-c", numeric_code, str(output / "primary-result.json")], cwd=BACKEND,
                               env=worker_env, stdout=log, stderr=errors, check=True, timeout=90)
            numeric = json.loads((output / "standalone-numerical-crosscheck.json").read_text())
            report["standalone_numerical_crosscheck"] = {
                "scope": "Diagnostic recomputation only; not a canonical evidence receipt or formal gate override",
                "verification_ready": numeric.get("verification_ready"), "verification_gates": numeric.get("verification_gates"),
                "publication_ready": numeric.get("publication_ready"), "reproduction_ready": numeric.get("reproduction_ready")}
            assert numeric["publication_ready"] is False and numeric["reproduction_ready"] is False
            assert numeric["verification_ready"] is True, "Numerical cross-check did not pass its unchanged original gates"
            events = request("GET", task_path + "/events")
            (output / "events.json").write_text(json.dumps(events, indent=2) + "\n")
            report["checks"].append("original_environment_gate_withheld_without_fabricated_review_or_pack")
        processes.assert_alive()
        assert code_snapshot() == snapshot, "Application source changed during this acceptance run"
        report["status"] = "passed_with_expected_scientific_withholding"
    except Exception as exc:
        report["status"] = "blocked_or_failed"
        report["error_type"] = type(exc).__name__
        report["error"] = ("A subprocess failed; inspect its private QA log"
                           if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)) else str(exc)[:500])
        raise
    finally:
        processes.stop()
        report["owned_processes_stopped"] = True
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        os.umask(original_umask)
    print(json.dumps({"status": report["status"], "task_id": report.get("task_id"),
                      "verification": report.get("canonical_verification"), "report": str(output / "report.json")}, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-cache", type=Path, default=ROOT / ".local/qa/completion-20260910/source-cache")
    parser.add_argument("--api-port", type=int, default=8126)
    parser.add_argument("--redis-port", type=int, default=6425)
    parser.add_argument("--artifact-port", type=int, default=6426)
    args = parser.parse_args()
    verify(args.output, args.source_cache, api_port=args.api_port, redis_port=args.redis_port, artifact_port=args.artifact_port)
