import { useId, useState } from "react";
import type { GalaxyExperiment } from "../../api/galaxy";
import GalaxyIcon from "./GalaxyIcon";
import { format } from "./labels";

export default function FitMetrics({ experiment, zh }: { experiment: GalaxyExperiment; zh: boolean }) {
  const [active, setActive] = useState<number | null>(null);
  const description = useId();
  const { n, slope, spearman, r2 } = experiment.analysis;
  const metrics = [
    {
      icon: "galaxies", label: zh ? "星系数" : "Galaxies", value: n.toLocaleString(zh ? "zh-CN" : "en-GB"),
      help: zh ? `通过质量和去重筛选的 ${experiment.metadata.valid_count.toLocaleString("zh-CN")} 个星系中，${n.toLocaleString("zh-CN")} 个落在当前红移区间。拟合使用了全部入选星系。`
        : `Of ${experiment.metadata.valid_count.toLocaleString("en-GB")} valid, unique galaxies, ${n.toLocaleString("en-GB")} fall within the redshift range. The fit uses all of them.`,
    },
    {
      icon: "slope", label: zh ? "拟合斜率" : "Slope", value: format(slope),
      help: zh ? `亮 1 等意味着 Mᵣ 减 1，按定义，r 波段光度变为原来的约 2.512 倍。SFR 的变化取决于样本。斜率以 dex/mag 为单位，沿亮度增加的方向要取反号，所以拟合的 log₁₀ SFR 每亮 1 等变化 ${format(-slope)} dex。`
        : `By definition, subtracting 1 from Mᵣ multiplies r-band luminosity by about 2.512. The change in SFR depends on the sample. Reversing the sign of the slope gives ${format(-slope)} dex per magnitude brighter in fitted log₁₀ SFR.`,
    },
    {
      icon: "rho", label: "Spearman ρ", value: format(spearman),
      help: zh ? "ρ 比较星等数值和 SFR 的排序，范围从 −1 到 1。越接近 −1，星等越小（越亮）的星系越倾向于有更高的 SFR。"
        : "ρ compares the ranks of magnitude and SFR, from −1 to 1. Near −1, smaller magnitudes (brighter galaxies) tend to go with larger SFRs.",
    },
    {
      icon: "fit", label: "R²", value: format(r2),
      help: zh ? `这条直线解释了当前样本中约 ${format(r2 * 100)}% 的 log₁₀ SFR 方差。它不能告诉我们对新星系的预测有多准确。`
        : `This line explains about ${format(r2 * 100)}% of the variance in log₁₀ SFR in this sample. R² does not measure predictive accuracy on new galaxies.`,
    },
  ] as const;
  return (
    <div className="galaxy-metrics">
      <dl className="galaxy-stats">
        {metrics.map((metric, i) => <div key={metric.icon}>
          <dt><button type="button" aria-expanded={active === i} aria-controls={description}
            onClick={() => setActive(active === i ? null : i)}
            onKeyDown={e => { if (e.key === "Escape") setActive(null); }}>
            <GalaxyIcon name={metric.icon} size={16} /><span>{metric.label}</span>
          </button></dt>
          <dd>{metric.value}</dd>
        </div>)}
      </dl>
      <p id={description} className="galaxy-metric-help" hidden={active === null}>
        {active !== null && metrics[active].help}
      </p>
    </div>
  );
}
