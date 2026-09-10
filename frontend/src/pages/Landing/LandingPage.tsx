import { useNavigate } from "react-router-dom";
import { useI18n } from "../../i18n";

// Keep discoverable cards tied to real application routes.
// eslint-disable-next-line react-refresh/only-export-components
export const TOC = [
  { title: "v2.card.study", body: "v2.card.study_body", to: "/tasks", meta: "01 / DESI DR2 BAO" },
  { title: "v2.card.record", body: "v2.card.record_body", to: "/tasks", meta: "02 / RESEARCH RECORD" },
  { title: "v2.card.chat", body: "v2.card.chat_body", to: "/chat", meta: "03 / AI ASSISTANT" },
];

export default function LandingPage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  return <div className="journal-page journal-home">
    <section className="hero">
      <div className="hero-eyebrow">{t("v2.home.eyebrow")}</div>
      <h1 className="hero-title">{t("v2.home.title")}</h1>
      <div className="hero-subtitle">{t("v2.home.subtitle")}</div>
      <p className="hero-lead">{t("v2.home.lead")}</p>
      <div className="hero-cta">
        <button className="btn-journal-primary" onClick={() => navigate("/tasks")}>{t("tasks.new")}</button>
        <button className="btn-journal-ghost" onClick={() => navigate("/chat")}>{t("nav.ai_assistant")}</button>
      </div>
    </section>
    <h2 className="section-head">{t("v2.home.choose")}</h2>
    <div className="toc-grid">{TOC.map((card) => <article className="toc-card" key={card.meta}>
      <div className="toc-cat">{card.meta}</div><h3>{t(card.title)}</h3><p>{t(card.body)}</p>
      <button className="btn-journal-ghost" onClick={() => navigate(card.to)}>{t("v2.home.open")} →</button>
    </article>)}</div>
    <div className="rail"><h2 className="section-head alt">{t("v2.home.principles")}</h2><ol className="rail-list">
      <li><strong>{t("v2.principle.trace")}</strong> {t("v2.principle.trace_body")}</li>
      <li><strong>{t("v2.principle.limit")}</strong> {t("v2.principle.limit_body")}</li>
      <li><strong>{t("v2.principle.independent")}</strong> {t("v2.principle.independent_body")}</li>
    </ol></div>
  </div>;
}
