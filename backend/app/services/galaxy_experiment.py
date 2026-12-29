"""Build one immutable exploratory report with a portable replay of the regression."""

import hashlib
import io
import json
from datetime import datetime, timezone
from importlib.metadata import version
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from app.services import galaxy_analysis, galaxy_catalogue, galaxy_sdss


def _report(result: dict) -> str:
    m, a = result["metadata"], result["analysis"]
    counts = m["excluded"]
    notes = [*m["notes"], *a["warnings"]]
    if "sdss" in m:
        notes.extend([m["sdss"]["description"], m["sdss"]["url"]])
    details = "\n".join(f"- {note}" for note in notes)
    return f"""# r 波段绝对星等与总恒星形成率

探索性分析 · {result['created_at']} · 实验 `{result['id']}`

## 数据选择

来源 `{m['source']}`。输入 {m['input_count']} 行，排除无效值 {counts['invalid']} 行、
质量标记不合格 {counts['quality']} 行、编号重复 {counts['duplicate']} 行。
保留 {m['valid_count']} 行，按 {result['z_min']} ≤ z < {result['z_max']} 选出 {a['n']} 个星系。

质量条件 {'、'.join(m['quality_filters']) or '未提供额外质量标记'}。

{details}

- {'冻结数据包清单' if m['source'] == 'sample' else '输入'} SHA-256 `{m['sha256']}`
- 标准化表 SHA-256 `{m['normalized_sha256']}`

## 样本内关系

令 y = log₁₀[SFR / (M☉ yr⁻¹)]。对每个星系等权，用普通最小二乘法拟合。

**y = {a['intercept']:.6g} {a['slope']:+.6g} × (Mᵣ + 20)**

Mᵣ 从 {a['mr_min']:.5g} 到 {a['mr_max']:.5g}。星等数值越小越亮。
拟合线上，每亮一等，y 改变 {-a['slope']:+.5g} dex。

| 统计量 | 结果 |
| --- | ---: |
| Pearson r | {a['pearson']:.5g} |
| Spearman ρ | {a['spearman']:.5g} |
| R² | {a['r2']:.5g} |
| RMSE（dex） | {a['rmse']:.5g} |

散点最多显示 3,000 个星系。回归与 0.5 等分箱中位数使用筛选后的全部星系。
R² 描述样本内对数 SFR 的方差解释比例，无法衡量独立样本上的预测精度。

## 解释边界与下一步

本实验未控制恒星质量、颜色和红移演化，也未拟合测量误差或校正选择效应。
MPA-JHU 总 SFR 的孔径修正使用测光信息，可能引入测量关联。
结果不能说明因果关系，不能直接推及所有星系，未通过独立复核或发表审查。
建议分红移区间复算，再用恒星质量匹配的对照样本检验趋势。

## 离线复算

解压后安装 `reproduce.py` 中注明版本的 NumPy 与 SciPy，再运行
`python reproduce.py normalized.csv > replay.json`，与 `result.json` 的 `analysis` 比较。
标准化表包含红移筛选前的有效记录。复算从标准化表开始，不重新下载或核验原始目录。
运行 `python reproduce.py normalized.csv --split` 可复算按红移区间中点分组的两条线。
请将 objID 作为文本读取，sfr_tot_p50 已为对数值。
"""


def compare_redshifts(archive: bytes) -> dict:
    """Use the archived table and original cut, including for pre-split runs."""
    with ZipFile(io.BytesIO(archive)) as bundle:
        saved = json.loads(bundle.read("result.json"))
        table = bundle.read("normalized.csv")
    if hashlib.sha256(table).hexdigest() != saved["metadata"]["normalized_sha256"]:
        raise ValueError("标准化表校验失败，无法分组。")
    rows = galaxy_analysis.read_normalized(io.StringIO(table.decode("utf-8")))
    result = galaxy_analysis.split_by_redshift(rows, saved["z_min"], saved["z_max"])
    if sum(group["n"] for group in result["groups"]) != saved["n"]:
        raise ValueError("分组星系数与原实验不符。")
    return result


def build_experiment(project_id: UUID, source: str, z_min: float, z_max: float,
                     content: bytes, official: dict | None) -> tuple[dict, bytes]:
    if source == "sample":
        rows, metadata = galaxy_catalogue.load_sample()
    else:
        if len(content) > galaxy_catalogue.MAX_BYTES:
            raise ValueError("CSV 文件不能超过 16 MiB。")
        prepared = galaxy_sdss.prepare_sdss_csv(content)
        rows, metadata = galaxy_catalogue.load_csv(prepared)
        if prepared != content:
            metadata["sha256"] = hashlib.sha256(content).hexdigest()
            metadata["notes"].append(f"使用 kcorrect {version('kcorrect')} 从多波段测光估计静止系 K 修正。")
            if official is None:
                metadata["notes"].append("按 DR18 预设解析用户上传的五波段测光表，未联网核实来源或选样。")
                metadata["notes"].append(galaxy_sdss.sdss_source()["k_method"])
        if official is not None:
            metadata["notes"][0] = "SHA-256 对应 SkyServer 的原始 CSV 响应。"
            metadata["source"] = "sdss"
            metadata["sdss"] = official

    analysis = galaxy_analysis.analyze(rows, z_min, z_max)
    table = galaxy_analysis.normalized_csv(rows).encode("utf-8")
    metadata["normalized_sha256"] = hashlib.sha256(table).hexdigest()
    result = {
        "id": str(uuid4()), "project_id": str(project_id), "source": source,
        "z_min": z_min, "z_max": z_max, "n": analysis["n"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "analysis": analysis, "metadata": metadata,
        "scientific_status": "EXPLORATORY", "publication_ready": False,
    }
    archive = io.BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        bundle.writestr("normalized.csv", table)
        bundle.writestr("result.json", json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        bundle.writestr("report.md", _report(result))
        bundle.writestr("reproduce.py", galaxy_analysis.reproduction_script(z_min, z_max))
        if official is not None:
            bundle.writestr("query.sql", official["sql"])
    return result, archive.getvalue()
