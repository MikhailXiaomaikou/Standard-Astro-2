"""analyze_galaxy_absmag_sfr: task-layer tool for the undergraduate M_r vs SFR workflow.

The catalogs below are SYNTHETIC test fixtures that only exercise code paths;
nothing here is observational evidence. Locks:

1. SDSS/MPA-JHU profile: column aliases resolve, -9999 sentinels are dropped,
   absolute magnitudes follow M_r = r - A_r - DM(z) with the Planck 2018 preset,
   the known synthetic slope is recovered, and the envelope is exploratory,
   user-uploaded and never publication-ready with explicit gate reasons.
2. Generic profile: catalog absolute magnitudes are used verbatim and no
   redshift cut is applied when no redshift column exists.
3. Fail-closed inputs: bad paths, reversed redshift cuts, missing columns,
   missing files and tiny samples return error classes, never numbers.
4. Determinism and bounds: the seed fixes the bootstrap; large catalogs are
   subsampled and Theil-Sen is capped.
5. Registry: the schema is in TOOLS and owner-scoped, but the chat model never
   sees it (not in build_allowed_tools("cosmology")), and execute_tool refuses
   another account's file.
"""
from __future__ import annotations

import json
import uuid

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import storage
from app.config import settings
from app.models.database import Base
from app.models.schemas import DataFile, User
from app.services.ai_tools.galaxy_relations import (
    TOOL_NAME,
    THEIL_SEN_MAX_POINTS,
    analyze_galaxy_absmag_sfr,
)

TRUE_SLOPE = -0.4
TRUE_INTERCEPT = 0.1  # log SFR at the M_r = -20 pivot


def synthetic_sdss_rows(n: int, *, seed: int = 11, with_mass: bool = True) -> str:
    """SYNTHETIC catalog in SDSS SkyServer/MPA-JHU column names (test fixture only)."""
    from app.services.cosmology import build_cosmology_from_preset

    rng = np.random.default_rng(seed)
    z = rng.uniform(0.02, 0.05, n)
    absmag = rng.uniform(-23.5, -18.5, n)
    log_sfr = TRUE_INTERCEPT + TRUE_SLOPE * (absmag + 20.0) + rng.normal(0.0, 0.15, n)
    log_mstar = 10.0 - 0.45 * (absmag + 20.0) + rng.normal(0.0, 0.1, n)
    dm = build_cosmology_from_preset("planck18").distmod(z).value
    header = "specObjID,z,modelMag_r,extinction_r,sfr_tot_p50,sfr_tot_p16,sfr_tot_p84" + (",lgm_tot_p50" if with_mass else "")
    lines = [header]
    for i in range(n):
        mag = absmag[i] + dm[i] + 0.12
        row = f"{i},{z[i]:.6f},{mag:.4f},0.12,{log_sfr[i]:.4f},{log_sfr[i]-0.2:.4f},{log_sfr[i]+0.2:.4f}"
        lines.append(row + (f",{log_mstar[i]:.4f}" if with_mass else ""))
    # MPA-JHU sentinel row and an out-of-range redshift row must be dropped.
    lines.append("900001,0.030,17.1,0.1,-9999,-9999,-9999" + (",-9999" if with_mass else ""))
    lines.append("900002,0.120,17.1,0.1,0.3,0.1,0.5" + (",10.2" if with_mass else ""))
    return "\n".join(lines) + "\n"


def put_csv(tmp_path, monkeypatch, rel_path: str, content: str) -> str:
    monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path / "storage"))
    storage.upload_fits(rel_path, content.encode("utf-8"))
    return rel_path


def test_sdss_profile_derives_absolute_magnitudes_and_reports_limits(tmp_path, monkeypatch):
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/sdss_cat.csv", synthetic_sdss_rows(800))
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": "sdss_mpajhu_csv", "n_bootstrap": 500,
                                     "random_seed": 3, "source_note": "synthetic fixture"})
    assert out["success"] is True and out["tool"] == TOOL_NAME
    assert out["publication_ready"] is False and out["__tool_status__"] == "EXPLORATORY"
    assert out["analysis_status"] == "EXPLORATORY" and out["scientific_status"] == "exploratory"
    assert out["data_origin"] == "user_uploaded" and out["input_data_origin"] == "user_uploaded"
    assert "__do_not_claim__" not in out
    catalog = out["catalog"]
    assert catalog["resolved_columns"] == {"redshift": "z", "mag_r": "modelMag_r", "extinction_r": "extinction_r",
                                           "log_sfr": "sfr_tot_p50", "log_sfr_p16": "sfr_tot_p16", "log_sfr_p84": "sfr_tot_p84",
                                           "log_mstar": "lgm_tot_p50"}
    assert catalog["n_rows_in_file"] == 802 and catalog["n_analysed"] == 800
    assert catalog["rejected_rows"]["missing_sfr"] == 1 and catalog["rejected_rows"]["redshift_cut"] == 1
    assert catalog["sha256"] and catalog["source_note"] == "synthetic fixture"
    relation = out["relations"]["absmag_vs_log_sfr"]
    assert relation["correlation"]["n"] == 800 and relation["correlation"]["spearman_rho"] < -0.8
    fit = relation["linear_fit"]
    assert abs(fit["ols_slope"] - TRUE_SLOPE) < 0.03 and abs(fit["ols_intercept"] - TRUE_INTERCEPT) < 0.05
    assert fit["ols_slope_ci_16_84"][0] < fit["ols_slope"] < fit["ols_slope_ci_16_84"][1]
    assert fit["theil_sen_points"] == 800 and abs(fit["theil_sen_slope"] - TRUE_SLOPE) < 0.03
    assert len(relation["binned"]["bins"]) >= 4 and all(item["n"] >= 10 for item in relation["binned"]["bins"])
    assert out["selection"]["stellar_mass_available"] is True and out["selection"]["ssfr_split_log10"] == -11.0
    assert "absmag_vs_log_ssfr" in out["relations"]
    assert set(out["subsets"]) == {"star_forming", "quiescent"}
    assert out["sample"]["log_sfr_err_median"] == pytest.approx(0.2, abs=1e-6)
    reasons = out["publication_gate"]["reasons"]
    assert reasons == out["publication_gate_reasons"]
    assert {"user_declared_catalog_provenance_unverified", "no_k_correction_applied",
            "magnitude_limited_sample_not_volume_limited", "absolute_magnitude_depends_on_adopted_h0"} <= set(reasons)
    assert out["method"]["cosmology_preset"] == "planck18" and "no K-correction" in out["method"]["absolute_magnitude"]
    assert out["datasets_used"][0]["version"] == catalog["sha256"] and out["datasets_used"][0]["citations"] == []
    assert out["row_count"] == 800 and any("Malmquist" in line for line in out["limitations"])


def test_absolute_magnitude_matches_the_preset_distance_modulus(tmp_path, monkeypatch):
    from app.services.cosmology import build_cosmology_from_preset

    rows = ["z,modelMag_r,extinction_r,sfr_tot_p50"]
    rng = np.random.default_rng(5)
    zs = rng.uniform(0.021, 0.049, 60)
    for index, z in enumerate(zs):
        rows.append(f"{z:.6f},16.500,0.100,{0.01 * index:.3f}")
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/dm.csv", "\n".join(rows) + "\n")
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    expected = 16.5 - 0.1 - build_cosmology_from_preset("planck18").distmod(zs).value
    assert out["success"] is True
    assert out["sample"]["absmag_r"]["min"] == pytest.approx(float(expected.min()), abs=1e-3)
    assert out["sample"]["absmag_r"]["max"] == pytest.approx(float(expected.max()), abs=1e-3)
    assert out["method"]["distance_modulus_range"]["min"] == pytest.approx(float((16.4 - expected).min()), abs=1e-3)


def test_generic_profile_uses_catalog_absolute_magnitudes_without_redshift_cut(tmp_path, monkeypatch):
    rng = np.random.default_rng(2)
    absmag = rng.uniform(-23.0, -18.0, 300)
    log_sfr = -0.3 * (absmag + 20.0) + rng.normal(0.0, 0.1, 300)
    content = "ABSMAG_R,LOG_SFR\n" + "\n".join(f"{a:.3f},{s:.3f}" for a, s in zip(absmag, log_sfr)) + "\n"
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/generic.csv", content)
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200})
    assert out["success"] is True and out["selection"]["redshift_applied"] is False
    assert out["sample"]["redshift"] is None and out["method"]["cosmology_preset"] is None
    assert out["selection"]["stellar_mass_available"] is False and out["subsets"] == {}
    assert "absmag_vs_log_ssfr" not in out["relations"]
    assert "no_k_correction_applied" not in out["publication_gate"]["reasons"]
    assert out["catalog"]["resolved_columns"] == {"absmag_r": "ABSMAG_R", "log_sfr": "LOG_SFR"}


def test_constant_absolute_magnitude_fails_without_nonfinite_results(tmp_path, monkeypatch):
    content = "absmag_r,log_sfr\n" + "\n".join(f"-20,{i / 100}" for i in range(60)) + "\n"
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/constant.csv", content)
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200})
    json.dumps(out, allow_nan=False)
    assert out["success"] is False and out["error_class"] == "constant_absolute_magnitude"
    assert out["publication_ready"] is False and "relations" not in out


def test_constant_magnitude_subset_is_explicitly_skipped(tmp_path, monkeypatch):
    lines = ["absmag_r,log_sfr,log_mstar"]
    lines += [f"-20,{i / 100},10" for i in range(40)]
    lines += [f"{-22 + i / 100},{-2 + i / 100},12" for i in range(40)]
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/constant_subset.csv", "\n".join(lines) + "\n")
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200})
    json.dumps(out, allow_nan=False)
    assert out["success"] is True
    subset = out["subsets"]["star_forming"]
    assert subset["n"] == 40 and "constant" in subset["skipped"]
    assert "linear_fit" not in subset
    assert out["subsets"]["quiescent"]["linear_fit"]["ols_slope"] is not None


def test_negative_sfr_uncertainties_are_missing_without_rejecting_rows(tmp_path, monkeypatch):
    content = "absmag_r,log_sfr,log_sfr_err\n" + "\n".join(
        f"{-22 + i / 10},{i / 100},{-0.5 if i < 40 else 0.2}" for i in range(60)
    ) + "\n"
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/errors.csv", content)
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200})
    assert out["success"] is True and out["catalog"]["n_analysed"] == 60
    assert out["sample"]["log_sfr_err_median"] == pytest.approx(0.2)
    assert out["catalog"]["invalid_sfr_uncertainty_rows"] == 40
    assert any("uncertaint" in text and "40" in text for text in out["limitations"])
    json.dumps(out, allow_nan=False)


def test_derived_magnitudes_require_extinction_column(tmp_path, monkeypatch):
    rows = [line.split(",") for line in synthetic_sdss_rows(60).splitlines()]
    content = "\n".join(",".join(row[:3] + row[4:]) for row in rows) + "\n"
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/no_extinction.csv", content)
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    assert out["success"] is False and out["error_class"] == "missing_columns"
    assert "extinction_r" in out["error"]
    assert out["publication_ready"] is False and out["__do_not_claim__"] is True
    assert "relations" not in out and "sample" not in out


@pytest.mark.parametrize("missing_extinction", ["", "-9999", "nan", "inf", "-inf", "not-a-number", "99"])
def test_missing_extinction_rows_are_excluded_and_counted(tmp_path, monkeypatch, missing_extinction):
    content = synthetic_sdss_rows(60)
    valid_path = put_csv(tmp_path, monkeypatch, "uploads/u1/valid_extinction.csv", content)
    expected = analyze_galaxy_absmag_sfr({"user_file": valid_path, "n_bootstrap": 200})
    row = content.splitlines()[1].split(",")
    row[0], row[3] = "900003", missing_extinction
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/missing_extinction.csv", content + ",".join(row) + "\n")
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    assert out["success"] is True
    assert out["catalog"]["n_rows_in_file"] == 63
    assert out["catalog"]["n_after_cuts"] == out["catalog"]["n_analysed"] == 60
    assert out["catalog"]["rejected_rows"]["missing_extinction"] == 1
    assert out["relations"] == expected["relations"]
    assert "missing extinction" in out["method"]["extinction_policy"]
    assert any("missing extinction" in item for item in out["limitations"])


def test_missing_extinction_can_make_sample_too_small(tmp_path, monkeypatch):
    rows = synthetic_sdss_rows(30).splitlines()
    row = rows[1].split(",")
    row[3] = "-9999"
    rows[1] = ",".join(row)
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/too_few_corrected.csv", "\n".join(rows) + "\n")
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    assert out["success"] is False and out["error_class"] == "sample_too_small"
    assert "missing_extinction" in out["error"]
    assert "relations" not in out and "sample" not in out


def test_explicit_zero_extinction_is_valid(tmp_path, monkeypatch):
    from app.services.cosmology import build_cosmology_from_preset

    zs = np.linspace(0.021, 0.049, 60)
    content = "z,modelMag_r,sfr_tot_p50,extinction_r\n" + "\n".join(
        f"{z:.6f},16.5,{index / 100:.2f},0" for index, z in enumerate(zs)
    ) + "\n"
    # A truncated row has no extinction value and must not be interpreted as zero.
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/zero_extinction.csv", content + "0.03,16.5,0.2\n")
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    expected = 16.5 - build_cosmology_from_preset("planck18").distmod(zs).value
    assert out["success"] is True and out["sample"]["n"] == 60
    assert out["catalog"]["rejected_rows"]["missing_extinction"] == 1
    assert out["sample"]["absmag_r"]["min"] == pytest.approx(float(expected.min()), abs=1e-3)
    assert out["sample"]["absmag_r"]["max"] == pytest.approx(float(expected.max()), abs=1e-3)


@pytest.mark.parametrize("profile", ["sdss_mpajhu_csv", "generic_absmag_csv"])
def test_catalog_absolute_magnitudes_do_not_require_extinction(tmp_path, monkeypatch, profile):
    content = "z,absmag_r,log_sfr\n" + "\n".join(
        f"0.03,{-23 + index / 20:.3f},{index / 100:.2f}" for index in range(60)
    ) + "\n"
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/catalog_absmag.csv", content)
    out = analyze_galaxy_absmag_sfr({"user_file": path, "catalog_profile": profile, "n_bootstrap": 200})
    assert out["success"] is True and out["sample"]["n"] == 60
    assert out["method"]["cosmology_preset"] is None
    assert "taken verbatim" in out["method"]["absolute_magnitude"]
    assert out["catalog"]["rejected_rows"]["missing_extinction"] == 0


@pytest.mark.parametrize("inputs, error_class", [
    ({"user_file": "data/astro.db"}, "invalid_user_file"),
    ({"user_file": "uploads/u1/x.txt"}, "invalid_user_file"),
    ({"user_file": "uploads/u1/sdss_cat.csv", "redshift_min": 0.05, "redshift_max": 0.02}, "invalid_redshift_range"),
    ({"user_file": "uploads/u1/sdss_cat.csv", "ssfr_split_log10": -5}, "invalid_ssfr_split"),
    ({"user_file": "uploads/u1/sdss_cat.csv", "n_bootstrap": 10}, "input_out_of_range"),
    ({"user_file": "uploads/u1/sdss_cat.csv", "catalog_profile": "nsa"}, "invalid_catalog_profile"),
    ({"user_file": "uploads/u1/missing.csv"}, "storage_file_not_found"),
    ({"user_file": "uploads/../secrets.csv"}, "invalid_user_file"),
    ({"user_file": "uploads/u1/empty.csv"}, "invalid_csv"),
    ({"user_file": "uploads/u1/sdss_cat.csv", "redshift_min": 0.2, "redshift_max": 0.3}, "sample_too_small"),
    ({"user_file": "uploads/u1/generic_only.csv"}, "missing_columns"),
])
def test_bad_inputs_fail_closed_without_numbers(tmp_path, monkeypatch, inputs, error_class):
    put_csv(tmp_path, monkeypatch, "uploads/u1/sdss_cat.csv", synthetic_sdss_rows(120))
    storage.upload_fits("uploads/u1/generic_only.csv", b"absmag_r,log_sfr\n-20,0.1\n-21,0.3\n")
    storage.upload_fits("uploads/u1/empty.csv", b"z,modelMag_r,sfr_tot_p50\n")
    out = analyze_galaxy_absmag_sfr(inputs)
    assert out["success"] is False and out["error_class"] == error_class
    assert out["__do_not_claim__"] is True and out["publication_ready"] is False
    assert "relations" not in out and "sample" not in out


def test_seed_fixes_bootstrap_and_large_catalogs_are_bounded(tmp_path, monkeypatch):
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/big.csv", synthetic_sdss_rows(2600, seed=9))
    first = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200, "random_seed": 42, "max_rows": 2000})
    second = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200, "random_seed": 42, "max_rows": 2000})
    assert first["relations"] == second["relations"] and first["subsets"] == second["subsets"]
    assert first["catalog"]["subsampled_to_max_rows"] is True and first["catalog"]["n_analysed"] == 2000
    assert first["relations"]["absmag_vs_log_sfr"]["linear_fit"]["theil_sen_points"] <= THEIL_SEN_MAX_POINTS
    other = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200, "random_seed": 43, "max_rows": 2000})
    assert other["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope_ci_16_84"] != first["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope_ci_16_84"]


def test_without_stellar_mass_no_subsets_are_invented(tmp_path, monkeypatch):
    path = put_csv(tmp_path, monkeypatch, "uploads/u1/nomass.csv", synthetic_sdss_rows(200, with_mass=False))
    out = analyze_galaxy_absmag_sfr({"user_file": path, "n_bootstrap": 200})
    assert out["success"] is True and out["subsets"] == {} and out["selection"]["ssfr_split_log10"] is None
    assert list(out["relations"]) == ["absmag_vs_log_sfr"]


def test_tool_is_registered_owner_scoped_and_hidden_from_the_chat_model():
    from app.services import ai_tools
    from app.services.prompt_loader import build_allowed_tools
    from app.services.result_provenance import _COMPUTE_TOOLS, _STOCHASTIC_TOOL_SEED_FIELDS

    names = [schema["name"] for schema in ai_tools.TOOLS]
    assert names.count(TOOL_NAME) == 1
    assert ai_tools._OWNED_STORAGE_TOOL_FIELDS[TOOL_NAME] == ("user_file",)
    assert TOOL_NAME not in build_allowed_tools("cosmology")
    assert TOOL_NAME not in build_allowed_tools("all")
    assert TOOL_NAME in _COMPUTE_TOOLS and _STOCHASTIC_TOOL_SEED_FIELDS[TOOL_NAME] == "random_seed"


@pytest_asyncio.fixture
async def owned_catalog(tmp_path, monkeypatch):
    """A user-owned uploaded CSV, visible through the production session factory."""
    from app.models import database
    from app.services import code_executor, durable_research_records

    monkeypatch.setattr(settings, "local_storage_dir", str(tmp_path / "storage"))
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'tool.db'}")
    sync_engine = create_engine(f"sqlite:///{tmp_path / 'tool.db'}")
    monkeypatch.setattr(durable_research_records, "_engine", lambda: sync_engine)
    monkeypatch.setattr(code_executor, "register_user_session", lambda *_a: None)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "async_session", factory)
    owner = User(id=uuid.uuid4(), email="galaxy@example.com", username="galaxy_owner", password_hash="unused")
    other = User(id=uuid.uuid4(), email="other-galaxy@example.com", username="galaxy_other", password_hash="unused")
    path = f"uploads/{str(owner.id)[:8]}/catalog.csv"
    storage.upload_fits(path, synthetic_sdss_rows(150, seed=4).encode("utf-8"))
    async with factory() as db:
        db.add_all([owner, other, DataFile(user_id=owner.id, source="upload", object_id="catalog.csv", fits_path=path,
                                           metadata_={"original_filename": "catalog.csv"})])
        await db.commit()
    yield path, owner, other
    await engine.dispose()
    sync_engine.dispose()


@pytest.mark.asyncio
async def test_execute_tool_enforces_file_ownership_and_stamps_the_seed(owned_catalog):
    from app.services.ai_tools import execute_tool

    path, owner, other = owned_catalog
    refused = await execute_tool(TOOL_NAME, {"user_file": path, "n_bootstrap": 200}, user_id=str(other.id))
    assert refused["success"] is False and refused["error_class"] == "storage_file_not_found"
    anonymous = await execute_tool(TOOL_NAME, {"user_file": path, "n_bootstrap": 200}, user_id=None)
    assert anonymous["success"] is False and anonymous["error_class"] == "storage_owner_context_required"
    allowed = await execute_tool(TOOL_NAME, {"user_file": path, "n_bootstrap": 200, "random_seed": 77}, user_id=str(owner.id))
    assert allowed["success"] is True and allowed["catalog"]["n_analysed"] == 150
    assert allowed["reproducibility"]["random_seed"] == 77 and allowed["reproducibility"]["random_seed_source"] == "user_provided"
    assert allowed["data_origin"] == "user_uploaded" and allowed["analysis_status"] == "EXPLORATORY"
