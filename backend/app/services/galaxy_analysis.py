"""Descriptive r-band magnitude vs total log SFR fit on a normalized catalogue."""

import csv
import inspect
import io
from importlib.metadata import version


def analyze(rows: list[dict], z_min: float, z_max: float) -> dict:
    """Fit log10(SFR / (solar masses per year)) = intercept + slope * (Mr + 20)."""
    # Keep this function self-contained so the exported script uses exactly the
    # same calculation, including the redshift cut and the plot sampling policy.
    from hashlib import sha256
    from heapq import nsmallest

    import numpy as np
    from scipy.stats import linregress, spearmanr

    if not (np.isfinite(z_min) and np.isfinite(z_max) and z_min < z_max):
        raise ValueError("红移上下限必须是有限数，且下限小于上限。")
    if any(not np.isfinite(row["z"]) for row in rows):
        raise ValueError("红移中含有无效数值，请检查 z 列。")
    selected = [row for row in rows if z_min <= row["z"] < z_max]
    n = len(selected)
    if n < 3:
        raise ValueError(f"筛选后仅有 {n} 个星系，拟合至少需要 3 个。请扩大红移范围或更换样本。")
    mr = np.array([row["Mr"] for row in selected], dtype=float)
    # MPA-JHU's sfr_tot_p50 is already logarithmic. Negative values are valid.
    y = np.array([row["sfr_tot_p50"] for row in selected], dtype=float)
    if not (np.isfinite(mr).all() and np.isfinite(y).all()):
        raise ValueError("请检查绝对星等和对数恒星形成率，不能含有无效数值。")
    if np.ptp(mr) < 1e-12:
        raise ValueError("所选星系的绝对星等几乎相同，无法拟合斜率。")
    if np.ptp(y) < 1e-12:
        raise ValueError("所选星系的对数恒星形成率几乎相同，无法计算相关系数。")

    fit = linregress(mr + 20, y)
    residuals = y - (fit.intercept + fit.slope * (mr + 20))
    warnings = []
    if n < 20:
        warnings.append("样本少于 20 个，个别星系可能明显影响拟合。")
    if np.unique(mr).size < 5:
        warnings.append("绝对星等取值不足 5 种，请检查测光精度和样本范围。")
    if not mr.min() <= -20 <= mr.max():
        warnings.append("样本未覆盖 Mr = −20，截距为外推值。")

    # Half-open 0.5 mag bins. Both coordinates summarize actual observations.
    bin_id = np.floor(2 * mr)
    bins = []
    for key in np.unique(bin_id):
        mask = bin_id == key
        bins.append({
            "mr": float(np.median(mr[mask])),
            "median": float(np.median(y[mask])),
            "n": int(mask.sum()),
        })

    # Only the scatter layer is capped. Hashing avoids bias from catalogue
    # ordering (for example, an SQL query ordered by redshift).
    points = selected
    if n > 3000:
        points = nsmallest(3000, selected, key=lambda row: sha256(row["objID"].encode()).digest())
    return {
        "n": n,
        "slope": float(fit.slope),
        "intercept": float(fit.intercept),
        "pearson": float(fit.rvalue),
        "spearman": float(spearmanr(mr, y).statistic),
        "r2": float(fit.rvalue ** 2),
        "rmse": float(np.sqrt(np.mean(residuals ** 2))),
        "mr_min": float(mr.min()),
        "mr_max": float(mr.max()),
        "points": [
            {name: row[name] for name in ("objID", "z", "Mr", "sfr_tot_p50")}
            for row in points
        ],
        "bins": bins,
        "warnings": warnings,
    }


def split_by_redshift(rows: list[dict], z_min: float, z_max: float) -> dict:
    """Refit each half of the requested range, never the sampled scatter."""
    from decimal import Decimal

    # Keep an exact decimal boundary (e.g. midpoint of 0.1 and 0.2 is 0.15).
    split = float((Decimal(str(z_min)) + Decimal(str(z_max))) / 2)
    if not z_min < split < z_max:
        raise ValueError("红移区间过窄，无法分组。")
    groups = []
    for lo, hi in ((z_min, split), (split, z_max)):
        group = {"z_min": lo, "z_max": hi}
        try:
            fit = analyze(rows, lo, hi)
        except ValueError as exc:
            # A valid overall fit does not guarantee two usable subgroups.
            count = sum(lo <= row["z"] < hi for row in rows)
            group.update(n=count, analysis=None, reason=str(exc))
        else:
            fit.pop("points")
            group.update(n=fit["n"], analysis=fit)
        groups.append(group)
    return {"split": split, "groups": groups}


def read_normalized(source) -> list[dict]:
    """Read the validated, lossless replay table without converting object IDs."""
    return [
        dict(objID=row["objID"], z=float(row["z"]), Mr=float(row["Mr"]),
             sfr_tot_p50=float(row["sfr_tot_p50"]))
        for row in csv.DictReader(source)
    ]


def normalized_csv(rows: list[dict]) -> str:
    """Save all valid input rows before the redshift cut, keeping text IDs intact."""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["objID", "z", "Mr", "sfr_tot_p50"], extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def reproduction_script(z_min: float, z_max: float) -> str:
    """Recompute the exploratory result offline, without invoking any application code."""
    return f'''#!/usr/bin/env python3
"""Standard Astro · 探索性分析。仅从标准化数据复算，不核验原始数据来源。
用 python -m pip install numpy=={version("numpy")} scipy=={version("scipy")} 安装依赖。
用 python reproduce.py normalized.csv > replay.json 复算原实验。
用 python reproduce.py normalized.csv --split > split.json 按红移区间中点分组复算。
红移按左闭右开区间筛选。sfr_tot_p50 已是以 10 为底的对数。
"""
import argparse
import csv
import json


{inspect.getsource(analyze)}

{inspect.getsource(split_by_redshift)}

{inspect.getsource(read_normalized)}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("table", nargs="?", default="normalized.csv")
    parser.add_argument("--split", action="store_true", help="Fit both halves of the saved redshift range.")
    args = parser.parse_args()
    with open(args.table, encoding="utf-8-sig", newline="") as source:
        rows = read_normalized(source)
    calculate = split_by_redshift if args.split else analyze
    result = calculate(rows, z_min={float(z_min)!r}, z_max={float(z_max)!r})
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
'''
