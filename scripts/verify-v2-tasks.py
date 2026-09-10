#!/usr/bin/env python3
"""Exercise the isolated, running 2.0 task API with real scientific tools.

Run with backend/venv/bin/python scripts/verify-v2-tasks.py. Optional --restart
also restarts this checkout's local services while a six-step task is pending.
It never calls a model, accepts a production URL, or touches an old app port.
Synthetic QA accounts/tasks are retained for inspection. Credentials remain in
memory; the written report contains only task IDs and verification outcomes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8020"
REPORT = ROOT / ".local" / "task-api-qa" / "report.json"


async def checked(client, method, path, *, expected=200, **kwargs):
    response = await client.request(method, path, **kwargs)
    if response.status_code != expected:
        raise AssertionError(f"{method} {path}: expected {expected}, received {response.status_code}: {response.text[:300]}")
    return response.json()


async def register(client, suffix):
    response = await checked(client, "POST", "/api/auth/register", expected=201,
                             json={"username": "v2coreqa_" + suffix, "password": secrets.token_urlsafe(24)})
    return {"Authorization": "Bearer " + response["access_token"]}


async def completed(client, task_id, headers, timeout=120):
    deadline, last = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        row = await checked(client, "GET", "/api/research/tasks/" + task_id, headers=headers)
        progress = (row["status"], sum(step["status"] == "completed" and step["plan_version"] == row["current_plan_version"] for step in row["steps"]))
        if progress != last:
            print(f"task {task_id}: {progress[0]}, {progress[1]} steps completed", flush=True)
            last = progress
        if row["status"] == "completed":
            return row
        if row["status"] in {"failed", "cancelled"}:
            raise AssertionError(f"Task terminated as {row['status']}: {row.get('error')}")
        await asyncio.sleep(0.25)
    raise TimeoutError("Task did not complete within the API verification deadline")


async def verify(*, restart=False):
    report = {"application": "Standard Astro 2.0", "base_url": BASE, "checks": [], "tasks": []}
    async with httpx.AsyncClient(base_url=BASE, timeout=40, trust_env=False) as client:
        identity = await checked(client, "GET", "/openapi.json")
        assert identity["info"]["title"] == "Standard Astro 2.0", "Refusing to test an unidentified application"
        report["version"] = identity["info"]["version"]
        suffix = uuid.uuid4().hex[:12]
        owner, other = await register(client, suffix), await register(client, suffix + "b")
        payload = {
            "title": "QA · DESI DR2 BAO-only research",
            "goal": "Verify persistent task execution, scientific limits, and auditable report delivery.",
            "workflow": "desi_dr2_bao_lcdm",
            "inputs": {"dataset": "desi_dr2_bao", "model": "lcdm", "random_seed": 20260910, "n_samples": 4000},
            "idempotency_key": "api-qa-" + suffix,
        }
        task = await checked(client, "POST", "/api/research/tasks", json=payload, headers=owner)
        task_id, path = task["id"], "/api/research/tasks/" + task["id"]
        report["tasks"].append(task_id)
        assert len(task["steps"]) == 6 and task["status"] == "draft"
        duplicate = await checked(client, "POST", "/api/research/tasks", json=payload, headers=owner)
        assert duplicate["id"] == task_id
        await checked(client, "POST", "/api/research/tasks", expected=409, json={**payload, "goal": "Changed goal"}, headers=owner)
        report["checks"].append("owner-scoped creation idempotency and changed-input conflict")
        task = await checked(client, "POST", path + "/start", json={"expected_version": task["version"]}, headers=owner)
        await checked(client, "POST", path + "/start", expected=409, json={"expected_version": 1}, headers=owner)
        await checked(client, "POST", path + "/plans", expected=409,
                      json={"expected_version": task["version"], "inputs": payload["inputs"]}, headers=owner)
        report["checks"].append("stale command and active-plan edit rejection")
        task = await completed(client, task_id, owner)
        result = await checked(client, "GET", path + "/result", headers=owner)
        matrix = next(item["result"] for item in result["step_results"] if item["key"] == "run_matrix")
        assert matrix["matrix_size"] == 1 and matrix["publication_ready"] is False and matrix["__do_not_claim__"] is True
        cell = matrix["matrix"][0]
        assert cell["dataset_keys"] == ["desi_dr2_bao"] and cell["model"] == "lcdm"
        chain = cell["result"]
        assert len(result["step_results"]) == 6 and result["result"]["markdown"]
        assert chain["datasets_not_run"] == [] and chain["publication_ready"] is False
        assert result["publication_ready"] is False and result["new_turn_claim_trust"] is False
        assert task["publication_ready"] is False
        report["chain_status"] = chain["__tool_status__"]
        report["report_characters"] = len(result["result"]["markdown"])
        report["checks"].append("real DESI DR2 computation, evidence, fact check and report without publication upgrade")
        events = (await checked(client, "GET", path + "/events", headers=owner))["items"]
        assert [item["seq"] for item in events] == list(range(1, len(events) + 1))
        assert [item["state_version"] for item in events] == [item["seq"] for item in events]
        report["checks"].append("sequenced durable state events")
        original_job = result["job_id"]
        new_inputs = {**payload["inputs"], "random_seed": 20260911}
        task = await checked(client, "POST", path + "/plans", headers=owner,
                             json={"expected_version": task["version"], "inputs": new_inputs})
        assert task["current_plan_version"] == 2 and task["status"] == "draft"
        assert (await checked(client, "GET", path + "/result?plan_version=1", headers=owner))["job_id"] == original_job
        await checked(client, "GET", path + "/result", headers=owner, expected=404)
        task = await checked(client, "POST", path + "/cancel", headers=owner, json={"expected_version": task["version"]})
        assert task["status"] == "cancelled" and task["stop_confirmed"] is True
        task = await checked(client, "POST", path + "/retry", headers=owner, json={"expected_version": task["version"]})
        task = await completed(client, task_id, owner)
        result2 = await checked(client, "GET", path + "/result", headers=owner)
        assert result2["plan_version"] == 2 and result2["job_id"] != original_job
        assert len(task["executions"]) == 12
        assert (await checked(client, "GET", path + "/result?plan_version=1", headers=owner))["job_id"] == original_job
        report["checks"].append("immutable plan history, queued cancellation, retry and separate new results")
        for suffix_path in ("", "/events", "/result"):
            await checked(client, "GET", path + suffix_path, expected=404, headers=other)
        for action in ("start", "cancel", "retry"):
            await checked(client, "POST", path + "/" + action, expected=404, headers=other,
                          json={"expected_version": task["version"]})
        assert (await checked(client, "GET", "/api/research/tasks", headers=other))["total"] == 0
        report["checks"].append("foreign-account task, event, result and mutation isolation")
        if restart:
            payload["idempotency_key"] += "-restart"
            pending = await checked(client, "POST", "/api/research/tasks", json=payload, headers=owner)
            pending_id = pending["id"]
            await checked(client, "POST", "/api/research/tasks/" + pending_id + "/start", headers=owner,
                          json={"expected_version": pending["version"]})
            for action in ("stop", "start"):
                print(f"Restart verification: {action} isolated checkout services", flush=True)
                operation = await asyncio.to_thread(subprocess.run, [sys.executable, str(ROOT / "scripts" / "dev-v2.py"), action],
                                                    cwd=ROOT, text=True, capture_output=True, timeout=90)
                if operation.returncode:
                    raise RuntimeError(operation.stdout[-1000:] + operation.stderr[-1000:])
            restored = await completed(client, pending_id, owner)
            assert len(restored["executions"]) == 6
            assert (await checked(client, "GET", "/api/research/tasks/" + pending_id + "/result", headers=owner))["result"]["markdown"]
            report["tasks"].append(pending_id)
            report["checks"].append("real service stop/start recovered pending database work without duplicate execution")
        report["status"] = "passed"
        report["timestamp_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2), flush=True)
        print(f"Verification report saved: {REPORT}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restart", action="store_true", help="Restart only this checkout's local services during verification")
    args = parser.parse_args()
    asyncio.run(verify(restart=args.restart))
