import { useId } from "react";
import { Icon } from "../../components/shell/Icon";
import "./ReadingGuide.css";

function Magnitude() {
  const halo = useId();
  return (
    <svg viewBox="0 0 128 72" aria-hidden="true" fill="currentColor">
      <defs>
        <radialGradient id={halo}>
          <stop stopColor="currentColor" stopOpacity=".86" />
          <stop offset=".38" stopColor="currentColor" stopOpacity=".3" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </radialGradient>
      </defs>
      <path d="M7 55Q70 50 121 14" fill="none" stroke="currentColor" strokeDasharray="2 3" opacity=".45" />
      {[[17, 53, 8], [50, 46, 16], [95, 29, 30]].map(([x, y, r]) => (
        <g key={x} transform={`translate(${x} ${y})`}>
          <circle r={r} fill={`url(#${halo})`} />
          <circle r={r * .66} fill="none" stroke="currentColor" strokeWidth=".7" opacity=".4" />
          <path d="M0-24Q1-1 21 0Q1 1 0 24Q-1 1-21 0Q-1-1 0-24" transform={`scale(${r / 30})`} />
          <circle r={r * .13} fill="#fff" />
        </g>
      ))}
      <path d="M24 17v6m-3-3h6M66 8v4m-2-2h4m42 47v6m-3-3h6" stroke="currentColor" opacity=".62" />
      <circle cx="40" cy="26" r="1.2" /><circle cx="79" cy="56" r="1" />
    </svg>
  );
}

function StarFormation() {
  const cloud = useId();
  return (
    <svg viewBox="0 0 128 72" aria-hidden="true" fill="currentColor">
      <defs>
        <radialGradient id={cloud}>
          <stop stopColor="currentColor" stopOpacity=".52" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="64" cy="36" rx="63" ry="27" transform="rotate(-17 64 36)" fill={`url(#${cloud})`} />
      <g stroke="currentColor" strokeWidth=".9" fill="none" opacity=".5">
        <path d="M3 46C26 45 23 16 54 22S97 6 120 6M5 55C33 51 29 25 58 30S101 10 126 20" />
        <path d="M14 65C47 51 46 65 66 55S101 23 118 36M37 68C53 57 69 72 88 47S118 43 125 38" />
      </g>
      {[[19, 43, 3], [36, 32, 6], [47, 47, 8], [56, 23, 4], [69, 39, 14], [83, 20, 6], [97, 36, 4], [103, 17, 3]].map(([x, y, r]) => (
        <g key={x} transform={`translate(${x} ${y})`}>
          <circle r={r * 1.6} fill={`url(#${cloud})`} />
          <path d="M0-12Q1-1 10 0Q1 1 0 12Q-1 1-10 0Q-1-1 0-12" transform={`scale(${r / 10})`} />
          <circle r={r * .16} fill="#fff" />
        </g>
      ))}
      <path d="M19 21h.1M42 14h.1M44 38h.1M55 44h.1M36 55h.1M86 54h.1M94 28h.1M105 48h.1M119 26h.1"
        stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" opacity=".65" />
    </svg>
  );
}

function Redshift() {
  const spectrum = useId();
  return (
    <svg viewBox="0 0 128 72" aria-hidden="true">
      <defs>
        <linearGradient id={spectrum}>
          <stop stopColor="#7669d6" /><stop offset=".2" stopColor="#6396ec" />
          <stop offset=".4" stopColor="#39bcb1" /><stop offset=".62" stopColor="#e1cd74" />
          <stop offset=".8" stopColor="#f4a454" /><stop offset="1" stopColor="#eb7065" />
        </linearGradient>
      </defs>
      <g fill={`url(#${spectrum})`}>
        <rect x="6" y="12" width="116" height="13" rx="3" />
        <rect x="6" y="47" width="116" height="13" rx="3" />
      </g>
      {[18, 31, 36, 62, 83].map((x) => {
        const shifted = x * 1.1 + 14;
        return (
          <g key={x}>
            <path d={`M${x} 12v13M${shifted} 47v13`} stroke="#182039" strokeWidth={x === 62 ? 3 : 1.5} />
            <path d={`M${x} 25L${shifted} 47`} stroke="currentColor" strokeDasharray="2 2" opacity=".5" />
          </g>
        );
      })}
      <path d="M95 35h23m-5-5 5 5-5 5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" fill="none" />
    </svg>
  );
}

export default function ReadingGuide({ zh }: { zh: boolean }) {
  return (
    <section className="galaxy-guide">
      <h2><Icon name="observations" />{zh ? "读懂图中的三个量" : "A guide to the measurements"}</h2>
      <ul className="galaxy-guide-list">
        <li>
          <Magnitude />
          <h3><var>M<sub>r</sub></var>{zh ? "r 波段绝对星等" : "Absolute magnitude in the r band"}</h3>
          <p>{zh ? "想象把所有星系放在同样的距离，再比较它们的亮度。沿横轴向右看，星等越来越小，星系越来越亮。"
            : "Picture every galaxy at the same distance. Moving right on the plot, magnitudes get smaller and galaxies get brighter."}</p>
        </li>
        <li>
          <StarFormation />
          <h3><var>log₁₀ SFR</var>{zh ? "恒星形成率的对数" : "Log star formation rate"}</h3>
          <p>{zh ? "恒星形成率衡量每年新形成的恒星总质量，单位是太阳质量每年。纵轴数值每增加 1，形成率就变为原来的 10 倍。"
            : "This rate gives the mass of new stars in solar masses per year. Each unit up the vertical axis means a tenfold increase."}</p>
        </li>
        <li>
          <Redshift />
          <h3><var>z</var>{zh ? "红移" : "Redshift"}</h3>
          <p>{zh ? "谱线向红端移动越多，红移越大，星系通常也越远。远处的暗星系容易漏测，试着缩小红移范围，看趋势是否改变。"
            : "Lines shifted farther toward red usually indicate a more distant galaxy. Faint galaxies are easier to miss at greater distances."}</p>
        </li>
      </ul>
    </section>
  );
}
