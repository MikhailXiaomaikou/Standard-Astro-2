"""Prepare one SDSS galaxy per row for the exploratory Mr / log SFR study.

The frozen sample and an uploaded CSV have different provenance. An uploaded
catalogue cannot acquire the sample's verified identity by copying its columns.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re

from app.services.newton_sfr import BUNDLE_DIR, verify_bundle

MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 100_000
_FLAGS = {"zWarning": 0, "clean": 1, "sciencePrimary": 1, "reliable": 1, "mode": 1}
_ID = re.compile(r"[1-9][0-9]{0,18}")
_PHOTOMETRY = ("petromag_r", "extinction_r", "kcorr_r")


def load_sample() -> tuple[list[dict], dict]:
    """Select the original training split by string identity, never row order."""
    import pandas as pd

    try:
        verification = verify_bundle()
        root = BUNDLE_DIR / "coupling/data"
        keys = ["objID", "component_id", "split"]
        features = pd.read_parquet(
            root / "coupling_features.parquet", columns=keys + ["z", "Mr"],
            filters=[("split", "=", "train")],
        )
        labels = pd.read_csv(
            root / "training_labels_and_split.csv", dtype={"objID": str, "component_id": str},
        )
        train = labels.loc[labels.split == "train"]
        joined = features.merge(train, on=keys, validate="one_to_one")
        verify_bundle()
    except (OSError, ValueError) as exc:
        raise ValueError("内置 SDSS 样本读取或哈希校验失败，请检查冻结数据包。") from exc
    if not (len(features) == len(train) == len(joined) == joined.objID.nunique() == 1416):
        raise ValueError("内置 SDSS 训练组编号或样本数不匹配。")
    rows = joined[["objID", "z", "Mr", "sfr_tot_p50"]].to_dict(orient="records")
    return rows, {
        "source": "sample",
        "sha256": verification["bundle_manifest_sha256"],
        "input_count": len(rows),
        "valid_count": len(rows),
        "excluded": {"invalid": 0, "quality": 0, "duplicate": 0},
        "magnitude_method": "provided",
        "quality_filters": ["split=train"],
        "notes": [
            "SDSS DR12 与 MPA-JHU，限 Newton–SFR 原训练组。SHA-256 对应已核验的冻结数据包清单。",
            "0.02 ≤ z < 0.06，恒星质量 2.5×10⁹ 至 4×10¹⁰ M☉，r 波段信噪比 ≥ 5，至少有一个符合条件的观测近邻。样本不代表全部星系。",
            "Mr 沿用原 Petrosian r 星等，已作前景消光和静止系 z=0 的 K 修正。历史标签曾用于研究，不能当作独立验证。",
        ],
    }


def _records(content: bytes):
    # Bound line length before csv.reader can allocate millions of empty fields.
    with io.TextIOWrapper(io.BytesIO(content), encoding="utf-8-sig", newline="") as stream:
        try:
            while line := stream.readline(65537):
                if len(line) > 65536 or "\0" in line:
                    raise ValueError("CSV 包含异常长行或空字符。")
                if line.strip():
                    yield next(csv.reader([line], strict=True))
        except UnicodeDecodeError as exc:
            raise ValueError("请用 UTF-8 编码保存 CSV 文件。") from exc
        except csv.Error as exc:
            raise ValueError("CSV 格式错误，请检查引号和换行。") from exc


def _number(value: str) -> float:
    number = float(value)
    # Reject invalid values and the SDSS missing-data codes (-99, -9999, ...).
    if not math.isfinite(number) or abs(number) >= 90:
        raise ValueError
    return number


def _compute_magnitudes(rows: list[dict]) -> None:
    from astropy.cosmology import FlatLambdaCDM

    model = FlatLambdaCDM(H0=70, Om0=0.3, Tcmb0=0)
    moduli = model.distmod([row["z"] for row in rows]).value
    for row, modulus in zip(rows, moduli, strict=True):
        row["Mr"] = row["Mr"] - float(modulus)
        if not math.isfinite(row["Mr"]) or abs(row["Mr"]) >= 90:
            raise ValueError("无法计算有效的绝对星等，请核对视星等、红移和修正项。")


def load_csv(content: bytes) -> tuple[list[dict], dict]:
    """Read a UTF-8 comma-delimited catalogue. Keep IDs as strings and SFR in dex."""
    if len(content) > MAX_BYTES:
        raise ValueError("CSV 文件不能超过 16 MiB。")
    records = _records(content)
    header = next(records, [])
    if header == ["#Table1"]:  # SkyServer CSV preamble
        header = next(records, [])
    columns = [name.strip().lower() for name in header]
    if not columns or "" in columns or len(columns) != len(set(columns)):
        raise ValueError("请提供 CSV 表头，列名不能为空或重复。")
    if not {"objid", "z", "sfr_tot_p50"} <= set(columns):
        raise ValueError("CSV 必须包含 objID、z 和 sfr_tot_p50（以 10 为底的总恒星形成率对数）。")
    compute = "mr" not in columns
    if compute and not set(_PHOTOMETRY) <= set(columns):
        raise ValueError("请提供已修正的 Mr，或同时提供 petroMag_r、extinction_r、kcorr_r（静止系 z=0）。")
    flags = {key: val for key, val in _FLAGS.items() if key.lower() in columns}
    counts = {"invalid": 0, "quality": 0, "duplicate": 0}
    by_id: dict[str, dict | None] = {}
    total = 0
    for total, fields in enumerate(records, 1):
        if total > MAX_ROWS:
            raise ValueError("CSV 数据不能超过 100,000 行。")
        if len(fields) != len(columns):
            raise ValueError(f"第 {total} 条数据列数与表头不一致。")
        data = dict(zip(columns, fields))
        obj_id = data["objid"].strip()
        try:
            z = _number(data["z"])
            sfr = _number(data["sfr_tot_p50"])
            if not _ID.fullmatch(obj_id) or not 0 < z < 10:
                raise ValueError
            if compute:
                apparent, extinction, correction = (_number(data[key]) for key in _PHOTOMETRY)
                if extinction < 0:
                    raise ValueError
                magnitude = apparent - extinction - correction
            else:
                magnitude = _number(data["mr"])
        except ValueError:
            counts["invalid"] += 1
            continue
        try:
            good = all(_number(data[key.lower()]) == expected for key, expected in flags.items())
        except ValueError:
            good = False
        if not good:
            counts["quality"] += 1
            continue
        if obj_id in by_id:
            # Reject the entire ambiguous group instead of selecting by input order.
            counts["duplicate"] += 1 + int(by_id[obj_id] is not None)
            by_id[obj_id] = None
            continue
        by_id[obj_id] = {"objID": obj_id, "z": z, "Mr": magnitude, "sfr_tot_p50": sfr}

    rows = [row for row in by_id.values() if row is not None]
    if not rows:
        raise ValueError("没有有效星系，请核对 objID 整数文本、红移、星等、SFR、质量标记及重复编号。")
    if compute:
        _compute_magnitudes(rows)
    return rows, {
        "source": "csv",
        "sha256": hashlib.sha256(content).hexdigest(),
        "input_count": total,
        "valid_count": len(rows),
        "excluded": counts,
        "magnitude_method": "computed" if compute else "provided",
        "quality_filters": [f"{key}={val}" for key, val in flags.items()],
        "notes": [
            "SHA-256 对应输入 CSV 的原始字节。请核实来源、样本选择与 SFR 单位。",
            "objID 须为 1 至 19 位正整数文本，0 < z < 10。星等、修正量与 log SFR 须有限且绝对值小于 90，消光须非负。",
            "先排除无效值和质量标记不合格的记录，再排除所有剩余编号重复的记录。",
            ("Mr = petroMag_r − extinction_r − kcorr_r − 距离模数。K 修正应对应静止系 z=0。"
             "采用平直 ΛCDM，H₀=70 km/s/Mpc，Ωₘ=0.3，Tcmb0=0 K。"
             if compute else "直接使用输入的 Mr 列，未重复修正。请核实前景消光与 K 修正。"),
        ],
    }
