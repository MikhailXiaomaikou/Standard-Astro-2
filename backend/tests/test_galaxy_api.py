"""HTTP contracts for private, exploratory r-band galaxy experiments."""

import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import subprocess
import sys
import uuid
from zipfile import ZipFile

import pytest

from app.auth import create_access_token
from app.config import settings
from app.middleware.request_body_limit import DEFAULT_MAX_REQUEST_BODY, request_body_limit_for_path
from app.models.galaxy_records import GalaxyExperiment
from app.models.schemas import User


PROJECTS = "/api/galaxy/projects"
EXPERIMENTS = "/api/galaxy/experiments"
SDSS = "/api/galaxy/sdss"
BOUNDS = {"z_min": "0.02", "z_max": "0.06"}
CATALOGUE = (
    b"objID,z,Mr,sfr_tot_p50,clean\n"
    b"1237648675068445173,0.02,-21,0.25,1\n"
    b"1237648675068445174,0.03,-20,-0.25,1\n"
    b"1237648675068445175,0.04,-19,-0.75,1\n"
    b"1237648675068445176,0.06,-20,2.5,1\n"
    b"1237648675068445177,0.03,-20,2.5,0\n"
)


@pytest.fixture(autouse=True)
def enable_galaxy(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)
    monkeypatch.setattr(settings, "research_tasks_enabled", True)


@pytest.fixture
def owner(test_user):
    return {"Authorization": f"Bearer {test_user[1]}"}


@pytest.fixture
async def project(app_client, owner):
    title = "r 波段与恒星形成率"
    response = await app_client.post(PROJECTS, headers=owner, json={"title": title})
    assert response.status_code == 201, response.text
    assert response.json()["title"] == title
    return f"{PROJECTS}/{response.json()['id']}"


def test_csv_body_limit_applies_only_to_experiment_creation():
    path = f"{PROJECTS}/{uuid.uuid4()}/experiments"
    assert request_body_limit_for_path(path) == 16 * 1024**2 + 65536
    for other in (PROJECTS, path + "/extra", SDSS, EXPERIMENTS):
        assert request_body_limit_for_path(other) == DEFAULT_MAX_REQUEST_BODY


async def test_private_projects_require_auth_and_task_feature(app_client, owner, monkeypatch):
    assert (await app_client.get(PROJECTS)).status_code == 401
    assert (await app_client.post(PROJECTS, json={"title": "test"})).status_code == 401
    assert (await app_client.get(PROJECTS, headers=owner)).json() == []
    for title in ("", "   ", "A" * 121):
        invalid = await app_client.post(PROJECTS, headers=owner, json={"title": title})
        assert invalid.status_code == 422
    assert (await app_client.get(PROJECTS, headers=owner)).json() == []
    monkeypatch.setattr(settings, "research_tasks_enabled", False)
    assert (await app_client.get(PROJECTS, headers=owner)).status_code == 404
    assert (await app_client.post(PROJECTS, headers=owner, json={"title": "test"})).status_code == 404


async def test_csv_run_history_and_portable_replay(app_client, owner, project, tmp_path):
    runs = f"{project}/experiments"
    upload = {"file": ("my.csv", CATALOGUE, "text/csv")}
    response = await app_client.post(runs, headers=owner, data={"source": "csv", **BOUNDS}, files=upload)
    assert response.status_code == 201, response.text
    first = response.json()
    assert first["scientific_status"] == "EXPLORATORY"
    assert first["publication_ready"] is False
    assert first["metadata"]["sha256"] == sha256(CATALOGUE).hexdigest()
    assert first["metadata"]["input_count"] == 5
    assert first["metadata"]["valid_count"] == 4
    assert first["metadata"]["excluded"]["quality"] == 1
    assert first["metadata"]["source"] == first["source"] == "csv"
    assert first["analysis"]["n"] == first["n"] == 3
    assert first["analysis"]["slope"] == pytest.approx(-0.5)
    assert first["analysis"]["intercept"] == pytest.approx(-0.25)

    # Widen the interval, then reopen the earlier fit and replay it offline.
    latest = await app_client.post(
        runs, headers=owner, data={"source": "csv", **BOUNDS, "z_max": "0.1"}, files=upload
    )
    assert latest.status_code == 201
    second = latest.json()
    assert second["n"] == 4 and second["id"] != first["id"]
    history = (await app_client.get(runs, headers=owner)).json()
    assert {r["id"]: r["n"] for r in history} == {first["id"]: 3, second["id"]: 4}
    assert all("analysis" not in row for row in history)

    saved = f"{EXPERIMENTS}/{first['id']}"
    assert (await app_client.get(saved, headers=owner)).json() == first
    sparse = await app_client.get(f"{saved}/redshift-split", headers=owner)
    assert sparse.status_code == 200
    assert [g["n"] for g in sparse.json()["groups"]] == [2, 1]
    assert all(g["analysis"] is None and g["reason"] for g in sparse.json()["groups"])
    export = await app_client.get(f"{saved}/export", headers=owner)
    assert export.status_code == 200 and export.headers["content-type"] == "application/zip"
    assert "no-store" in export.headers["cache-control"]
    with ZipFile(BytesIO(export.content)) as archive:
        assert {"normalized.csv", "result.json", "report.md", "reproduce.py"} <= set(archive.namelist())
        assert "query.sql" not in archive.namelist()
        table = archive.read("normalized.csv")
        assert first["metadata"]["normalized_sha256"] == sha256(table).hexdigest()
        rows = list(csv.DictReader(StringIO(table.decode("utf-8"))))
        assert len(rows) == 4
        assert rows[0]["objID"] == "1237648675068445173"
        assert "clean" not in rows[0]
        report = archive.read("report.md").decode("utf-8")
        assert "探索性" in report and first["metadata"]["sha256"] in report
        assert json.loads(archive.read("result.json")) == first
        (tmp_path / "normalized.csv").write_bytes(table)
        (tmp_path / "reproduce.py").write_bytes(archive.read("reproduce.py"))
    completed = subprocess.run(
        [sys.executable, "-I", "reproduce.py", "normalized.csv"],
        cwd=tmp_path, timeout=30, capture_output=True, text=True, check=True,
    )
    assert json.loads(completed.stdout) == first["analysis"]


async def test_corrupt_archive_is_withheld_even_from_owner(app_client, db_session, owner, project):
    response = await app_client.post(
        f"{project}/experiments", headers=owner, data={"source": "csv", **BOUNDS},
        files={"file": ("test.csv", CATALOGUE, "text/csv")},
    )
    assert response.status_code == 201
    experiment_id = uuid.UUID(response.json()["id"])
    run = await db_session.get(GalaxyExperiment, experiment_id)
    run.archive = b"corrupt"
    await db_session.commit()
    for suffix in ("", "/export", "/redshift-split"):
        blocked = await app_client.get(f"{EXPERIMENTS}/{experiment_id}{suffix}", headers=owner)
        assert blocked.status_code == 409


async def test_bad_runs_do_not_create_history_or_replace_missing_upload_with_sample(app_client, owner, project):
    runs = f"{project}/experiments"
    for bounds, content in [
        (BOUNDS, None),
        (BOUNDS, b"objID,z,Mr\n1,0.05,-20\n"),
        (BOUNDS, b"objID,z,sfr_tot_p50,sa_mr_dr18_v1\n1,0.05,1,1\n"),
        ({"z_min": "0.04", "z_max": "0.04"}, CATALOGUE),
        ({"z_min": "0.06", "z_max": "0.02"}, CATALOGUE),
        ({"z_min": "0.01", "z_max": "0.03"}, CATALOGUE),  # one usable galaxy
    ]:
        response = await app_client.post(
            runs, headers=owner, data={"source": "csv", **bounds},
            files={"file": ("bad.csv", content, "text/csv")} if content is not None else None,
        )
        assert response.status_code == 422, response.text
        assert response.json()["detail"]
    assert (await app_client.get(runs, headers=owner)).json() == []


async def test_only_server_fetch_earns_sdss_source_even_for_identical_csv(app_client, owner, project, monkeypatch):
    from app.services import galaxy_sdss
    from tests.test_galaxy_sdss import _export

    # Run the real five-band correction on three redshifts. Only the HTTP
    # transfer is mocked, and the user-uploaded bytes are identical.
    lines = []
    for i, redshift in enumerate((0.025, 0.035, 0.045)):
        row = _export(objID=str(1237654321000123456 + i), specObjID=str(8765432109876543210 + i),
                      z=redshift, sfr_tot_p50=i / 5)
        lines.append(row if i == 0 else row.splitlines(keepends=True)[-1])
    raw = b"".join(lines)
    digest = sha256(raw).hexdigest()

    async def fetch():
        return raw.decode(), {**galaxy_sdss.sdss_source(), "raw_sha256": digest}

    monkeypatch.setattr(galaxy_sdss, "fetch_sdss_sample", fetch)
    runs = f"{project}/experiments"
    manual = await app_client.post(
        runs, headers=owner, data={"source": "csv", **BOUNDS}, files={"file": ("dr18.csv", raw, "text/csv")},
    )
    fetched = await app_client.post(runs, headers=owner, data={"source": "sdss", **BOUNDS})
    assert manual.status_code == fetched.status_code == 201
    uploaded, official = manual.json(), fetched.json()
    assert uploaded["analysis"] == official["analysis"]
    assert uploaded["metadata"]["sha256"] == official["metadata"]["sha256"] == digest
    assert uploaded["metadata"]["source"] == "csv"
    assert official["metadata"]["source"] == "sdss"
    assert official["metadata"]["sdss"]["sql"] == galaxy_sdss.SDSS_SQL
    archive = await app_client.get(f"{EXPERIMENTS}/{official['id']}/export", headers=owner)
    with ZipFile(BytesIO(archive.content)) as bundle:
        assert bundle.read("query.sql").decode() == galaxy_sdss.SDSS_SQL


async def test_sdss_error_keeps_manual_query_available_without_fallback(app_client, owner, project, monkeypatch):
    from app.services import galaxy_sdss

    async def unavailable():
        raise galaxy_sdss.SdssSampleError("SkyServer offline")

    monkeypatch.setattr(galaxy_sdss, "fetch_sdss_sample", unavailable)
    runs = f"{project}/experiments"
    response = await app_client.post(runs, headers=owner, data={"source": "sdss", **BOUNDS})
    assert response.status_code == 503
    assert response.json()["detail"]
    assert (await app_client.get(runs, headers=owner)).json() == []
    source = (await app_client.get(SDSS, headers=owner)).json()
    assert source["sql"] == galaxy_sdss.SDSS_SQL
    assert source["url"].startswith("https://skyserver.sdss.org/")
    assert source["description"] and source["release"]


async def test_only_owner_can_read_run_export_and_delete_sample(app_client, db_session, owner, project):
    outsider = User(
        id=uuid.uuid4(), username="other-observer", email="observer@example.org",
        password_hash="unused", subscription_tier="solo",
    )
    db_session.add(outsider)
    await db_session.commit()
    other = {"Authorization": f"Bearer {create_access_token(outsider.id)}"}
    runs = f"{project}/experiments"
    form = {"source": "sample", **BOUNDS}
    response = await app_client.post(runs, headers=owner, data=form)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["source"] == result["metadata"]["source"] == "sample"
    assert result["n"] == result["analysis"]["n"] == 1416
    assert result["analysis"]["slope"] == pytest.approx(-0.42103604887)
    assert result["analysis"]["r2"] == pytest.approx(0.50920171897)
    assert result["publication_ready"] is False
    saved = f"{EXPERIMENTS}/{result['id']}"
    assert (await app_client.get(PROJECTS, headers=other)).json() == []
    for path in [runs, saved, f"{saved}/export", f"{saved}/redshift-split"]:
        assert (await app_client.get(path, headers=other)).status_code == 404
    assert (await app_client.post(runs, headers=other, data=form)).status_code == 404
    assert (await app_client.delete(project, headers=other)).status_code == 404
    assert (await app_client.get(runs, headers=owner)).json()[0]["id"] == result["id"]
    assert (await app_client.delete(project, headers=owner)).status_code == 204
    assert (await app_client.get(PROJECTS, headers=owner)).json() == []
    assert await db_session.get(GalaxyExperiment, uuid.UUID(result["id"])) is None
    for path in [runs, saved, f"{saved}/export", f"{saved}/redshift-split"]:
        assert (await app_client.get(path, headers=owner)).status_code == 404


async def test_redshift_split_replays_archived_table_without_saving_or_refetching(
    app_client, owner, project, monkeypatch,
):
    runs = f"{project}/experiments"
    result = (await app_client.post(runs, headers=owner, data={"source": "sample", **BOUNDS})).json()
    saved = f"{EXPERIMENTS}/{result['id']}"
    split = f"{saved}/redshift-split"
    monkeypatch.setattr("app.services.galaxy_catalogue.load_sample", lambda: pytest.fail("do not reload catalogue"))
    assert (await app_client.get(split)).status_code == 401
    response = await app_client.get(split, headers=owner)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    data = response.json()
    assert data["split"] == 0.04
    low, high = data["groups"]
    assert (low["n"], high["n"]) == (571, 845)
    assert low["analysis"]["slope"] == pytest.approx(-0.38521394014)
    assert high["analysis"]["slope"] == pytest.approx(-0.42669366203)
    archive_response = await app_client.get(f"{saved}/export", headers=owner)
    with ZipFile(BytesIO(archive_response.content)) as archive:
        report = archive.read("report.md").decode()
        assert f"冻结数据包清单 SHA-256 `{result['metadata']['sha256']}`" in report
        assert "python reproduce.py normalized.csv --split" in report
    assert len((await app_client.get(runs, headers=owner)).json()) == 1
    assert (await app_client.get(saved, headers=owner)).json() == result
    monkeypatch.setattr(settings, "research_tasks_enabled", False)
    assert (await app_client.get(split, headers=owner)).status_code == 404
