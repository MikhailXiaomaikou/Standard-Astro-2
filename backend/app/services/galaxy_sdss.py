"""A single read-only DR18 Galaxy preset, independent of the chat SQL tool.

Both SkyServer and manual exports go through the same photometry checks.  A
manually supplied CSV never becomes an authenticated SkyServer observation.
"""

from __future__ import annotations

import asyncio
import csv
from functools import lru_cache
import hashlib
import io
import math
import re
from threading import Lock

import httpx
import numpy as np

from app.services.galaxy_catalogue import _records

_MAX_ROWS = 1000
_MAX_BYTES = 1_048_576
_BANDS = "ugriz"
_FLUX = [f"petroFlux_{b}" for b in _BANDS]
_IVAR = [f"petroFluxIvar_{b}" for b in _BANDS]
_EXT = [f"extinction_{b}" for b in _BANDS]
_VERSION = "sa_mr_dr18_v1"
_FLAGS = {_VERSION: 1, "zWarning": 0, "sciencePrimary": 1, "clean": 1,
          "mode": 1, "reliable": 1, "bptclass": 1}
_FIELDS = ["objID", "specObjID", "plate", "z", "sfr_tot_p50", *_FLAGS,
           *_FLUX, *_IVAR, *_EXT]
_ENDPOINT = "https://skyserver.sdss.org/dr18/SkyServerWS/SearchTools/SqlSearch"
_MANUAL = "请在 SDSS DR18 SkyServer 运行页面上的固定 SQL，导出带表头的 CSV 原文件，再通过 CSV 导入。"
_SED_LOCK = Lock()

# The sort is stable across repeated runs, not a random or volume-limited sample.
# Express the native extinction-corrected r limit in nanomaggies. Avoid LOG10
# on nonpositive rows: SQL Server need not evaluate WHERE clauses in order.
SDSS_SQL = f"""SELECT TOP {_MAX_ROWS}
    CAST(p.objID AS varchar(20)) AS objID, CAST(s.specObjID AS varchar(20)) AS specObjID,
    s.plate, s.z, e.sfr_tot_p50,
    1 AS {_VERSION}, s.zWarning, s.sciencePrimary, p.clean, p.mode, i.reliable, e.bptclass,
    {', '.join('p.' + c for c in _FLUX)},
    {', '.join('p.' + c for c in _IVAR)},
    {', '.join('p.' + c for c in _EXT)}
FROM SpecObjAll AS s
JOIN PhotoObjAll AS p ON p.objID = s.bestObjID
JOIN GalSpecInfo AS i ON i.specObjID = s.specObjID
JOIN GalSpecExtra AS e ON e.specObjID = s.specObjID
WHERE s.class = 'GALAXY' AND s.survey = 'sdss'
    AND s.sciencePrimary = 1 AND s.zWarning = 0 AND s.z >= 0.02 AND s.z < 0.06
    AND p.type = 3 AND p.clean = 1 AND p.mode = 1
    AND i.reliable = 1 AND e.bptclass = 1 AND ABS(e.sfr_tot_p50) < 90
    AND {' AND '.join('p.' + c + ' > 0' for c in _IVAR)}
    AND p.petroFlux_r * p.petroFlux_r * p.petroFluxIvar_r >= 25
    AND p.extinction_r >= 0 AND p.extinction_r < 20
    AND p.petroFlux_r >= POWER(1E1, 0.4 * (22.5 - 17.77 -
        CASE WHEN p.extinction_r >= 0 THEN p.extinction_r ELSE 0 END))
ORDER BY p.objID % 100003, p.objID, s.specObjID"""


class SdssSampleError(ValueError):
    """Safe, user-facing error without proxy details, SQL echoes or server HTML."""


def sdss_source() -> dict:
    return {
        "release": "SDSS DR18 SkyServer × MPA-JHU GalSpecExtra",
        "dataset_id": _VERSION,
        "url": "https://skyserver.sdss.org/dr18/en/tools/search/sql.aspx",
        "endpoint": _ENDPOINT,
        "sql": SDSS_SQL,
        "sql_sha256": hashlib.sha256(SDSS_SQL.encode()).hexdigest(),
        "description": (
            "0.02 ≤ z < 0.06，SDSS 主光谱、可靠测量、洁净星系，BPT=1。"
            "原生 Petrosian r 前景消光修正后 ≤ 17.77，r 信噪比 ≥ 5。"
            "按编号余数排序取前 1,000 条，非体积完备样本。"
            "以光谱红移和消光、AB 校正后的 ugriz Petrosian 通量拟合 kcorrect 5.1.9，"
            "计算静止系 z=0 的 r 波段 K 修正。sfr_tot_p50 已为总 SFR 的常用对数。"
        ),
        "k_method": "kcorrect 5.1.9 default-v4, sdss_[ugriz]0, band_shift=0, z_grid=0:0.0005:0.07",
        "photometry": "SDSS Petrosian nanomaggies, Galactic extinction, sdss_ab_correct (r +0.010 mag)",
    }


def _parse_export(content: bytes, *, required: bool) -> list[dict] | None:
    records = _records(content)
    header = next(records, [])
    if header == ["#Table1"]:
        header = next(records, [])
    keys = [key.strip().lower() for key in header]
    if not required and _VERSION not in keys:
        return None
    if len(content) > _MAX_BYTES or len(keys) != len(_FIELDS) or set(keys) != {c.lower() for c in _FIELDS}:
        raise SdssSampleError("SDSS 导出文件超过 1 MiB 或列名不匹配。" + _MANUAL)
    rows = []
    for n, fields in enumerate(records, 1):
        if n > _MAX_ROWS or len(fields) != len(keys):
            raise SdssSampleError("SDSS 导出超过 1,000 行或列数不一致。" + _MANUAL)
        raw = dict(zip(keys, fields))
        try:
            row = {}
            for col in _FIELDS:
                value = raw[col.lower()].strip()
                if col in ("objID", "specObjID"):
                    if not re.fullmatch("[1-9][0-9]{0,19}", value):
                        raise ValueError
                    row[col] = value
                else:
                    row[col] = float(value)
                    if not math.isfinite(row[col]):
                        raise ValueError
            if (not 0.02 <= row["z"] < 0.06 or abs(row["sfr_tot_p50"]) >= 90
                    or any(row[key] != flag for key, flag in _FLAGS.items())
                    or any(not 0 <= row[c] < 20 for c in _EXT)
                    or any(not 0 < row[c] < 1e15 for c in _IVAR)
                    or any(abs(row[c]) > 1e10 or row[c] == -9999 for c in _FLUX)
                    or row["petroFlux_r"] * math.sqrt(row["petroFluxIvar_r"]) < 5
                    or 22.5 - 2.5 * math.log10(row["petroFlux_r"]) - row["extinction_r"] > 17.77):
                raise ValueError
        except ValueError as exc:
            raise SdssSampleError(f"SDSS 第 {n} 行编号、质量标记、红移或测光值无效。" + _MANUAL) from exc
        rows.append(row)
    if not rows:
        raise SdssSampleError("SDSS 未返回星系数据。" + _MANUAL)
    return rows


@lru_cache(maxsize=1)
def _sed_model():
    from kcorrect import __version__
    from kcorrect.kcorrect import Kcorrect

    if __version__ != "5.1.9":
        raise ValueError("unexpected kcorrect version")
    return Kcorrect(responses=[f"sdss_{b}0" for b in _BANDS],
                    redshift_range=[0., 0.07], nredshift=141)


def _photometry(rows: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    from kcorrect.utils import sdss_ab_correct

    def matrix(cols):
        return np.asarray([[r[c] for c in cols] for r in rows], dtype=float)

    z = np.array([r["z"] for r in rows])
    extinction = matrix(_EXT)
    scale = 1e-9 * 10.**(0.4 * extinction)
    # Multiplying flux by scale divides inverse variance by scale squared.
    maggies, ivar = sdss_ab_correct(matrix(_FLUX) * scale, matrix(_IVAR) / scale**2)
    # Loader subtracts foreground extinction once. Pass the apparent AB magnitude.
    apparent = -2.5 * np.log10(maggies[:, 2].astype(float)) + extinction[:, 2]
    model = _sed_model()
    coeffs = model.fit_coeffs(redshift=z, maggies=maggies, ivar=ivar)
    # kcorrect returns a zero correction for empty fits. Never use it as a default.
    if not np.isfinite(coeffs).all() or np.any(coeffs.sum(axis=1) <= 0):
        raise ValueError("empty SED")
    k_r = model.kcorrect(redshift=z, coeffs=coeffs, band_shift=0.)[:, 2]
    if not np.isfinite(k_r).all() or not np.isfinite(apparent).all():
        raise ValueError("non-finite photometry")
    return apparent, k_r


def prepare_sdss_csv(content: bytes) -> bytes:
    """Convert only this preset's raw rows. Run in a worker thread."""
    rows = _parse_export(content, required=False)
    if rows is None:
        return content
    try:
        with _SED_LOCK, np.errstate(over="raise", invalid="raise", divide="raise"):
            apparent, k_r = _photometry(rows)
    except (ImportError, OSError, RuntimeError, ValueError, ArithmeticError) as exc:
        raise SdssSampleError("无法完成 SDSS 的 K 修正。请检查 kcorrect 5.1.9 及输入测光值，或上传含已修正 Mr 的 CSV。") from exc
    output = io.StringIO()
    columns = ["objID", "specObjID", "plate", "z", "sfr_tot_p50", "extinction_r",
               "zWarning", "sciencePrimary", "clean", "mode", "reliable", "bptclass"]
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([*columns, "petroMag_r", "kcorr_r"])
    for row, mag, correction in zip(rows, apparent, k_r, strict=True):
        writer.writerow([*(row[c] for c in columns), mag, correction])
    return output.getvalue().encode()


async def fetch_sdss_sample() -> tuple[str, dict]:
    """Fetch only the fixed public SQL. Keep the CSV bytes available for hashing."""
    try:
        async with asyncio.timeout(25), httpx.AsyncClient(timeout=20) as client:
            async with client.stream("GET", _ENDPOINT, params={"cmd": SDSS_SQL, "format": "csv"}) as response:
                response.raise_for_status()
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > _MAX_BYTES:
                        raise SdssSampleError("SDSS 返回内容超过 1 MiB。" + _MANUAL)
                    content.extend(chunk)
    except (httpx.HTTPError, TimeoutError) as exc:
        raise SdssSampleError("暂时无法连接 SDSS SkyServer。请检查网络是否允许 skyserver.sdss.org。" + _MANUAL) from exc
    raw = bytes(content)
    try:
        _parse_export(raw, required=True)
    except ValueError as exc:
        raise SdssSampleError("SkyServer 返回的数据未通过固定样本校验。" + _MANUAL) from exc
    return raw.decode("utf-8"), {**sdss_source(), "raw_sha256": hashlib.sha256(raw).hexdigest()}
