"""Offline tests for the fixed DR18 export and real rest-frame r photometry."""

import csv
import hashlib
import io

import httpx
import numpy as np
import pytest

from app.services import galaxy_sdss as sdss
from app.services.galaxy_catalogue import load_csv


def _export(count=1, **updates):
    data = {
        "objID": "1237654321000123456", "specObjID": "8765432109876543210",
        "plate": 789, "z": 0.035, "sfr_tot_p50": -0.18, "sa_mr_dr18_v1": 1,
        "sciencePrimary": 1, "zWarning": 0, "clean": 1, "mode": 1, "reliable": 1, "bptclass": 1,
    }
    for b, flux, ivar in zip("ugriz", [15, 98, 186, 213, 236], [.05, .5, .3, .4, .1]):
        data[f"petroFlux_{b}"] = flux
        data[f"petroFluxIvar_{b}"] = ivar
        data[f"extinction_{b}"] = 0.1
    data.update(updates)
    out = io.StringIO()
    out.write("\ufeff#Table1\r\n")
    writer = csv.DictWriter(out, fieldnames=list(data))
    writer.writeheader()
    for _ in range(count):
        writer.writerow(data)
    return out.getvalue().encode()


def _network(monkeypatch, response):
    original = httpx.AsyncClient

    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "skyserver.sdss.org"
        assert request.url.path == "/dr18/SkyServerWS/SearchTools/SqlSearch"
        assert request.url.params["cmd"] == sdss.sdss_source()["sql"] == sdss.SDSS_SQL
        assert request.url.params["format"] == "csv"
        return response

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handle), **kw))


@pytest.mark.asyncio
async def test_bounded_preset_fetch_and_manual_export_match(monkeypatch):
    from astropy.cosmology import FlatLambdaCDM

    raw = _export()
    _network(monkeypatch, httpx.Response(200, content=raw))
    text, metadata = await sdss.fetch_sdss_sample()
    assert text.encode() == raw
    assert metadata["raw_sha256"] == hashlib.sha256(raw).hexdigest()
    assert metadata["sql_sha256"] == hashlib.sha256(sdss.SDSS_SQL.encode()).hexdigest()
    assert "TOP 1000" in sdss.SDSS_SQL and "GalSpecExtra" in sdss.SDSS_SQL
    assert "Photoz" not in sdss.SDSS_SQL
    prepared = sdss.prepare_sdss_csv(text.encode())
    assert prepared == sdss.prepare_sdss_csv(raw)
    row, = csv.DictReader(io.StringIO(prepared.decode()))
    assert row["objID"] == "1237654321000123456"
    assert float(row["petroMag_r"]) == pytest.approx(22.5 - 2.5 * np.log10(186) + 0.010, abs=2e-6)
    # Smoke-test the real SDSS fit against its native z=0 shifted bandpass.
    assert 0.03 < float(row["kcorr_r"]) < 0.08
    rows, info = load_csv(prepared)
    modulus = FlatLambdaCDM(H0=70, Om0=.3, Tcmb0=0).distmod(.035).value
    assert rows[0]["Mr"] == pytest.approx(float(row["petroMag_r"]) - 0.1 - float(row["kcorr_r"]) - modulus)
    assert rows[0]["sfr_tot_p50"] == -.18
    assert info["magnitude_method"] == "computed"
    assert info["source"] == "csv"  # manual input cannot assert network provenance


def test_ordinary_csv_is_unchanged():
    content = b"objID,z,sfr_tot_p50,Mr\n123,0.021,0.1,-18.5\n"
    assert sdss.prepare_sdss_csv(content) == content


@pytest.mark.parametrize("invalid", [
    {"objID": "1.234E+18"}, {"clean": 0}, {"bptclass": 3}, {"sfr_tot_p50": -9999},
    {"z": .06}, {"petroFlux_r": 2}, {"petroFluxIvar_u": 0}, {"extinction_r": "nan"},
    {"count": 0}, {"count": 1001}, {"duplicate": "field"},
])
def test_invalid_exports_fail_before_fitting(monkeypatch, invalid):
    monkeypatch.setattr(sdss, "_photometry", lambda rows: pytest.fail("invalid export reached SED fit"))
    with pytest.raises(sdss.SdssSampleError, match="CSV"):
        sdss.prepare_sdss_csv(_export(**invalid))


def test_empty_sed_never_uses_a_default_correction(monkeypatch):
    class EmptyModel:
        def fit_coeffs(self, **kwargs):
            return np.zeros((1, 5))

    monkeypatch.setattr(sdss, "_sed_model", EmptyModel)
    with pytest.raises(sdss.SdssSampleError, match="K 修正"):
        sdss.prepare_sdss_csv(_export())


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "body"), [
    (403, b"private upstream error"), (200, b"private upstream error"),
    (200, b"objID,z,sfr_tot_p50,Mr\n123,0.021,0.1,-18.5\n"), (200, b"x" * 1048577),
    (200, _export(reliable=0)), (200, _export(count=0)),
])
async def test_network_failures_never_fall_back_to_sample_or_echo_upstream(monkeypatch, status, body):
    _network(monkeypatch, httpx.Response(status, content=body))
    with pytest.raises(sdss.SdssSampleError, match="CSV") as error:
        await sdss.fetch_sdss_sample()
    assert "private upstream" not in str(error.value)
