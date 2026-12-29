import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { downloadGalaxyExperiment, galaxyChatPrompt, type GalaxyExperiment, type GalaxySummary } from "../../api/galaxy";
import GalaxyIcon from "./GalaxyIcon";
import { Icon } from "../../components/shell/Icon";
import PlotWorkspace, { type PlotView } from "./PlotWorkspace";
import { fitted } from "./plot";
import FitMetrics from "./FitMetrics";
import ReadingGuide from "./ReadingGuide";
import { fitWarning, format, oneMagnitudeFactor, redshiftRange, sourceLabel } from "./labels";

type Props = { experiment: GalaxyExperiment; zh: boolean; owner: string };

function DataPreview({ experiment, zh }: Omit<Props, "owner">) {
  const { metadata, analysis } = experiment;
  const { invalid, quality, duplicate } = metadata.excluded;
  const cut = metadata.valid_count - analysis.n;
  return (
    <details className="galaxy-details">
      <summary>{zh ? "预览数据与检查来源" : "Preview data and check provenance"}</summary>
      <p><time dateTime={experiment.created_at}>{new Date(experiment.created_at).toLocaleString(zh ? "zh-CN" : "en-GB")}</time> · {sourceLabel(experiment.source, zh)}</p>
      <p>{zh ? `共 ${metadata.input_count} 行，剔除无效数据 ${invalid} 行、未通过质量筛选 ${quality} 行、编号重复 ${duplicate} 行。另有 ${cut} 行超出红移范围，最终使用 ${analysis.n} 个星系。`
        : `Of ${metadata.input_count} rows, ${invalid} were invalid, ${quality} failed quality cuts, ${duplicate} had duplicate IDs and ${cut} fell outside the redshift range. The fit uses ${analysis.n} galaxies.`}</p>
      <div className="galaxy-table">
        <table>
          <caption>{zh ? "图中星系示例（最多 5 行）" : "Sample of plotted galaxies (up to 5 rows)"}</caption>
          <thead><tr><th>objID</th><th>z</th><th>Mᵣ</th><th>log₁₀ SFR</th></tr></thead>
          <tbody>
            {analysis.points.slice(0, 5).map((row) => (
              <tr key={row.objID}><td>{row.objID}</td><td>{row.z.toFixed(5)}</td><td>{row.Mr.toFixed(3)}</td><td>{row.sfr_tot_p50.toFixed(3)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
      {metadata.quality_filters.length > 0 && <p>{zh ? "质量和样本筛选" : "Sample and quality cuts"} · {metadata.quality_filters.join(", ")}</p>}
      {metadata.notes.map((note, i) => <p key={i}>{note}</p>)}
      <code className="galaxy-code">{experiment.source === "sample" ? (zh ? "冻结数据包清单" : "Bundle manifest") : (zh ? "输入" : "Input")} SHA-256 · {metadata.sha256}</code>
      <code className="galaxy-code">{zh ? "标准化表" : "Normalized table"} SHA-256 · {metadata.normalized_sha256}</code>
      {metadata.sdss && <details><summary>SDSS SQL</summary><pre className="galaxy-code">{metadata.sdss.sql}</pre></details>}
    </details>
  );
}

export default function ExperimentResult({ experiment, history, zh, owner }: Props & { history: GalaxySummary[] }) {
  const navigate = useNavigate();
  const [download, setDownload] = useState<"idle" | "busy" | "error">("idle");
  const [view, setView] = useState<PlotView>("relation");
  const { analysis, id } = experiment;
  const { slope, intercept, r2, rmse, spearman, pearson } = analysis;
  const factor = oneMagnitudeFactor(analysis);
  const example = factor && analysis.mr_min <= -20 && analysis.mr_max >= -19;
  const rate = (mr: number) => format(10 ** fitted(analysis, mr), 3);
  const direction = slope === 0
    ? (zh ? "拟合线水平。" : "The fitted line is flat.")
    : slope < 0
      ? (zh ? "在这批星系中，拟合线向右上方倾斜。越亮的星系，拟合得到的恒星形成率越高。"
        : "The line rises to the right. In this sample, brighter galaxies have a higher fitted star formation rate.")
      : (zh ? "在这批星系中，拟合线向右下方倾斜。越亮的星系，拟合得到的恒星形成率越低。"
        : "The line falls to the right. In this sample, brighter galaxies have a lower fitted star formation rate.");

  async function exportZip() {
    setDownload("busy");
    try {
      await downloadGalaxyExperiment(id);
      setDownload("idle");
    } catch {
      setDownload("error");
    }
  }

  return (
    <article className="galaxy-result">
      <header className="galaxy-result-heading">
        <div>
          <h2>{view === "compare" ? (zh ? "原实验的整体拟合" : "Fit for the saved experiment") : factor
            ? (zh ? <>亮 1 等，拟合 SFR 约为原来的 <strong>{factor} 倍</strong></>
              : <>1 mag brighter, <strong>{factor}×</strong> the fitted SFR</>)
            : (zh ? "绝对星等与恒星形成率" : "Magnitude and star formation")}</h2>
          <p className="galaxy-meta">
            <span className="galaxy-saved galaxy-current" role="status"><GalaxyIcon name="check" size={14} />{zh ? "已保存" : "Saved"}</span>
            <span className="galaxy-saved galaxy-previous" role="status"><GalaxyIcon name="history" size={14} />{zh ? "上次结果" : "Previous fit"}</span>
            <span>{sourceLabel(experiment.source, zh)}</span>
            <span>{redshiftRange(experiment)}</span>
          </p>
        </div>
        <div className="galaxy-actions">
          <button type="button" className="btn-secondary galaxy-ai"
            aria-label={zh ? undefined : "Ask AI to explain"}
            title={zh ? "AI 助手会填入实验摘要，等你确认后再发送。" : "Review the AI draft before sending it."}
            onClick={() => navigate("/chat", {
              state: { galaxyPrompt: galaxyChatPrompt(experiment, zh), galaxyOwner: owner },
            })}>
            <Icon name="sparkle" size={16} />{zh ? "请 AI 解读" : "Ask AI"}
          </button>
          <button type="button" className="btn-secondary"
            disabled={download === "busy"} aria-busy={download === "busy"}
            aria-label={zh || download === "busy" ? undefined : "Download analysis ZIP"}
            title={zh ? "包含标准化数据、Python 脚本、报告和结果。" : "Includes normalized data, Python code, report and results."}
            onClick={exportZip}>
            <GalaxyIcon name="down" size={16} />
            {download === "busy" ? (zh ? "正在导出…" : "Exporting…") : (zh ? "导出复算包 ZIP" : "Analysis ZIP")}
          </button>
        </div>
      </header>
      {download === "error" && <p className="galaxy-error" role="alert">{zh ? "下载失败，请重试。" : "Download failed. Please try again."}</p>}
      <FitMetrics experiment={experiment} zh={zh} />
      <PlotWorkspace experiment={experiment} history={history} zh={zh} view={view} onViewChange={setView} />
      <section className="galaxy-explain">
        <h3><Icon name="observations" size={17} />{zh ? "怎样读这张图？" : "How to read the plot"}</h3>
        {view === "relation" && <>
          <p>{zh ? "向右看，星系更亮，星等数值更小。" : "Moving right means brighter galaxies and smaller magnitudes. "}{direction}</p>
          {example && <p>{zh
            ? `例如，沿拟合线从 Mᵣ = −19 走到 −20，SFR 约从 ${rate(-19)} 变为 ${rate(-20)} M☉/年。点开「残差图」可以看单个星系偏离这条线多远。`
            : `Moving along the fit from Mᵣ = −19 to −20 changes the fitted SFR from about ${rate(-19)} to ${rate(-20)} M☉/yr. Choose Residuals to see how far individual galaxies fall from this line.`}</p>}
          <p>{zh ? `直线能解释样本中约 ${format(r2 * 100)}% 的对数恒星形成率差异。恒星质量、样本选择和测光对总恒星形成率估计的影响，都可能改变趋势。仅凭这张图无法判断因果关系。`
            : `The line accounts for about ${format(r2 * 100)}% of the variance in log SFR. Stellar mass, selection effects and the use of photometry in total SFR estimates can all affect the trend. The plot cannot establish causation.`}</p>
        </>}
        {view === "residual" && <>
          <p>{zh ? "零线上方的星系，恒星形成率高于拟合预期。比如残差为 +0.3 dex 时，SFR 约是拟合值的两倍。"
            : "Galaxies above zero have higher SFR than the fit predicts. A residual of +0.3 dex means roughly twice the fitted SFR."}</p>
          <p>{zh ? "从左往右看，散点是否围绕零线上下分布？如果有连续弯曲的趋势，直线可能漏掉了一些规律。偏离较远的点值得检查测量和样本来源。"
            : "Do the points scatter around zero from left to right? A curved pattern can suggest a trend missed by the line. Check the measurements and sources of distant points."}</p>
        </>}
        {view === "compare" && <>
          <p>{zh ? "先看两条线的方向，再在共同星等范围内比较它们的高度。标记表示每 0.5 等内的中位数。亮度相同的星系也可能有不同的质量，两个样本的差异需要进一步检验。"
            : "Compare the directions of the lines, then their heights at a shared magnitude. Symbols show medians in 0.5 mag bins. Galaxies of the same brightness can still differ in mass. Differences need further testing."}</p>
          <p>{zh ? "对比不会新增实验。下载 SVG 可保存对比图。上方统计量、AI 草稿和 ZIP 以及下方数据与公式都对应原实验。"
            : "Comparing creates no new runs. Download SVG saves this plot. The summary statistics, AI draft, ZIP, data and equation refer to the original experiment."}</p>
        </>}
        {analysis.warnings.map((warning, i) => <p className="galaxy-warning" key={i}>{fitWarning(warning, zh)}</p>)}
      </section>
      <DataPreview experiment={experiment} zh={zh} />
      <details className="galaxy-details">
        <summary>{zh ? "拟合公式与统计量" : "Fit and statistics"}</summary>
        <code className="galaxy-code">log₁₀ SFR = {format(intercept)} {slope < 0 ? "−" : "+"} {format(Math.abs(slope))} × (Mᵣ + 20)</code>
        <p>{zh ? "用所有筛选后的星系做普通最小二乘拟合。截距对应 Mᵣ = −20，斜率单位是 dex/mag。每 0.5 星等一组，菱形标出组内中位数。"
          : "Ordinary least squares uses every selected galaxy. The intercept is at Mᵣ = −20 and the slope is in dex/mag. Diamonds show medians in bins of 0.5 mag."}</p>
        <p>Pearson r = {format(pearson)} · Spearman ρ = {format(spearman)} · RMSE = {format(rmse)} dex</p>
        <p>{zh ? "Pearson r 衡量线性相关，Spearman ρ 衡量排序的一致性。两者都使用星等数值。RMSE 表示散点偏离拟合线的均方根大小。"
          : "Pearson r measures linear association and Spearman ρ measures rank association. Both use magnitude values. RMSE is the root mean square distance from the line in log SFR."}</p>
      </details>
      <details className="galaxy-details">
        <summary>{zh ? "星等、恒星形成率与红移" : "Magnitude, star formation and redshift"}</summary>
        <ReadingGuide zh={zh} />
      </details>
    </article>
  );
}
