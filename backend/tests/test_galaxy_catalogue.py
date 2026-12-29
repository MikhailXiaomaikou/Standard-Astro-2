"""Catalogue provenance, selection and photometric conventions."""

import csv
import hashlib
import math

import pytest

from app.services import galaxy_catalogue as catalogue
from app.services.newton_sfr.provenance import BUNDLE_MANIFEST_SHA256


def test_frozen_training_sample_uses_only_original_objects_and_labels():
    rows, meta = catalogue.load_sample()
    assert meta["source"] == "sample"
    assert meta["sha256"] == BUNDLE_MANIFEST_SHA256
    assert meta["magnitude_method"] == "provided"
    assert meta["quality_filters"] == ["split=train"]
    with (catalogue.BUNDLE_DIR / "coupling/data/training_labels_and_split.csv").open() as handle:
        expected = {row["objID"]: float(row["sfr_tot_p50"]) for row in csv.DictReader(handle)
                    if row["split"] == "train"}
    assert len(rows) == len(expected) == meta["valid_count"] == meta["input_count"] == 1416
    assert {row["objID"]: row["sfr_tot_p50"] for row in rows} == expected
    assert all(0.02 <= row["z"] < 0.06 and math.isfinite(row["Mr"]) for row in rows)


def test_tampered_bundle_rejected(monkeypatch):
    def fail():
        raise ValueError("hash mismatch")

    monkeypatch.setattr(catalogue, "verify_bundle", fail)
    with pytest.raises(ValueError, match="校验失败"):
        catalogue.load_sample()


def test_mr_and_log_sfr_are_not_corrected_twice_and_ids_survive():
    csv_bytes = (
        "\ufeff#Table1\r\n"
        "objID, z ,Mr,SFR_TOT_P50,petroMag_r,extinction_r,kcorr_r,comment\r\n"
        '1237648675068445173,0.023,-21,-2.13,16.3,0.2,0.1,"x,y"\r\n'
        '1237648675068445174,0.05,-22,0,17,0.3,0.2,"z"\r\n'
    ).encode()
    rows, meta = catalogue.load_csv(csv_bytes)
    assert rows == [
        {"objID": "1237648675068445173", "z": 0.023, "Mr": -21, "sfr_tot_p50": -2.13},
        {"objID": "1237648675068445174", "z": 0.05, "Mr": -22, "sfr_tot_p50": 0},
    ]
    assert meta["sha256"] == hashlib.sha256(csv_bytes).hexdigest()
    assert meta["source"] == "csv" and meta["magnitude_method"] == "provided"
    assert meta["quality_filters"] == []


def test_compute_mr_from_observed_photometry_and_explicit_k_correction():
    from scipy.integrate import quad

    content = (
        b"objID,z,petroMag_r,extinction_r,kcorr_r,sfr_tot_p50\n"
        b"1,0.04,16,0.04,0.08,-1\n"
        b"2,0.04,16,0.04,-0.08,0.4\n"
        b"3,0.04,16,-9999,-0.08,0.4\n"
        b"4,0.04,16,0.04,,0.4\n"
    )
    rows, meta = catalogue.load_csv(content)
    # Independent flat matter + Lambda luminosity distance in Mpc.
    integral, _ = quad(lambda z: 1 / math.sqrt(0.3 * (1 + z)**3 + 0.7), 0, 0.04)
    distance = 299792.458 / 70 * 1.04 * integral
    expected = 16 - 0.04 - 0.08 - (5 * math.log10(distance) + 25)
    assert rows[0]["Mr"] == pytest.approx(expected, abs=1e-10)
    assert rows[1]["Mr"] == pytest.approx(expected + 0.16, abs=1e-10)
    assert meta["magnitude_method"] == "computed" and meta["excluded"]["invalid"] == 2


def test_quality_applied_before_rejecting_ambiguous_duplicate_groups():
    content = (
        b"objID,z,Mr,sfr_tot_p50,clean,mode,sciencePrimary,zWarning,reliable\n"
        b"1,0.01,-20,-0.8,1,1,1,0,1\n"
        b"1,0.02,-20,-0.8,1,1,1,0,1\n"
        b"1,0.03,-20,-0.8,1,1,1,0,1\n"
        b"2,0.04,-21,-0.4,1,1,1,0,1\n"
        b"2,0.04,-21,-0.4,0,1,1,0,1\n"
        b"3,0.04,-21,-0.4,1,2,1,0,1\n"
        b"4,0.04,-21,-0.4,1,1,0,0,1\n"
        b"5,0.04,-21,-0.4,1,1,1,16,1\n"
        b"6,0.04,-21,-0.4,1,1,1,0,0\n"
        b"7,0.04,-21,-0.4,1,1,1,0,NULL\n"
        b"8,0.04,-21,-9999,1,1,1,0,1\n"
    )
    rows, meta = catalogue.load_csv(content)
    assert [row["objID"] for row in rows] == ["2"]
    assert meta["input_count"] == 11
    assert meta["valid_count"] == 1
    assert meta["excluded"] == {"invalid": 1, "quality": 6, "duplicate": 3}
    assert set(meta["quality_filters"]) == {"clean=1", "mode=1", "sciencePrimary=1", "zWarning=0", "reliable=1"}


@pytest.mark.parametrize("bad_row", [
    "1e10,0.02,-20,0", "0,0.02,-20,0", "1,0.02,-20,-99", "1,0.02,-20,NaN",
    "1,0.02,-20,Inf", "1,0.02,-20,NULL", "1,0,-20,1", "1,-0.1,-20,1", "1,0.01,-9999,1",
])
def test_invalid_measurements_are_excluded(bad_row):
    with pytest.raises(ValueError, match="没有有效星系"):
        catalogue.load_csv(f"objID,z,Mr,sfr_tot_p50\n{bad_row}\n".encode())


@pytest.mark.parametrize("content,reason", [
    (b"", "表头"),
    (b"objID,z,Mr,sfr_tot_p50, mr\n", "重复"),
    (b"objID,z,Mr,SFR\n", "sfr_tot_p50"),
    (b"objID,z,petroMag_r,extinction_r,sfr_tot_p50\n", "kcorr_r"),
    (b"objID,z,Mr,sfr_tot_p50\n1,0.1,-20\n", "列数"),
    (b'objID,z,Mr,sfr_tot_p50\n1,0.1,"-20,0\n', "引号"),
    (b"objID,z,Mr,sfr_tot_p50\n1,0.1,-20,0\x00\n", "空字符"),
    (b"\xff", "UTF-8"),
])
def test_malformed_csv_rejected(content, reason):
    with pytest.raises(ValueError, match=reason):
        catalogue.load_csv(content)


def test_file_and_row_limits_apply_before_filtering(monkeypatch):
    monkeypatch.setattr(catalogue, "MAX_ROWS", 1)
    with pytest.raises(ValueError, match="行"):
        catalogue.load_csv(b"objID,z,Mr,sfr_tot_p50\n1,0.01,-20,NULL\n2,0.03,-20,-1\n")
    with pytest.raises(ValueError, match="MiB"):
        catalogue.load_csv(b"x" * (catalogue.MAX_BYTES + 1))
    with pytest.raises(ValueError, match="长行"):
        catalogue.load_csv(b"," * 65537)
