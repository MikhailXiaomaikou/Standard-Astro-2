import { useState, type FormEvent, type PointerEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useI18n } from "../../i18n";
import { Icon, type IconName } from "../../components/shell/Icon";
import { CHAT_DRAFT_STORAGE_KEY } from "../Chat/chatStorage";
import SkyCanvas from "./SkyCanvas";
import LiveInstrument from "./LiveInstrument";
import EvidenceChain from "./EvidenceChain";
import TierExplorer from "./TierExplorer";
import "./landing.css";

// Keep discoverable cards tied to real application routes.
// eslint-disable-next-line react-refresh/only-export-components
export const TOC: Array<{ title: string; body: string; to: string; meta: string; icon: IconName }> = [
  { title: "v2.card.study", body: "v2.card.study_body", to: "/tasks", meta: "01 / DESI DR2 BAO", icon: "tasks" },
  { title: "v2.card.record", body: "v2.card.record_body", to: "/tasks", meta: "02 / RESEARCH RECORD", icon: "research" },
  { title: "v2.card.chat", body: "v2.card.chat_body", to: "/chat", meta: "03 / AI ASSISTANT", icon: "chat" },
];

const PRINCIPLES: Array<{ key: string; icon: IconName }> = [
  { key: "trace", icon: "link" },
  { key: "limit", icon: "audit" },
  { key: "independent", icon: "database" },
];

/** Card whose highlight follows the pointer. */
function SpotlightCard({ card, onOpen, openLabel }: { card: (typeof TOC)[number]; onOpen: () => void; openLabel: string }) {
  const { t } = useI18n();
  const track = (event: PointerEvent<HTMLButtonElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty("--spot-x", `${event.clientX - rect.left}px`);
    event.currentTarget.style.setProperty("--spot-y", `${event.clientY - rect.top}px`);
  };
  return (
    <button type="button" className="spot-card" onPointerMove={track} onClick={onOpen}>
      <span className="spot-card-icon"><Icon name={card.icon} size={20} /></span>
      <span className="spot-card-meta">{card.meta}</span>
      <span className="spot-card-title">{t(card.title)}</span>
      <span className="spot-card-body">{t(card.body)}</span>
      <span className="spot-card-open">
        {openLabel}
        <Icon name="arrowRight" size={16} />
      </span>
    </button>
  );
}

export default function LandingPage() {
  const navigate = useNavigate();
  const { t } = useI18n();
  const [question, setQuestion] = useState("");

  const ask = (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (text) {
      try {
        // ChatPage reads this legacy cross-page draft key once on mount and
        // places it in the composer; nothing is sent automatically.
        localStorage.setItem(CHAT_DRAFT_STORAGE_KEY, text);
      } catch {
        /* storage unavailable: still open the assistant */
      }
    }
    navigate("/chat");
  };

  return (
    <div className="home">
      <section className="home-hero">
        <SkyCanvas className="home-sky" />
        <div className="home-hero-glow" aria-hidden="true" />
        <div className="home-hero-copy">
          <div className="hero-eyebrow">
            <span className="home-eyebrow-dot" aria-hidden="true" />
            {t("v2.home.eyebrow")}
          </div>
          <h1 className="home-title">{t("v2.home.title")}</h1>
          <p className="home-subtitle">{t("v2.home.subtitle")}</p>
          <p className="home-lead">{t("v2.home.lead")}</p>

          <form className="home-ask" onSubmit={ask}>
            <Icon name="sparkle" size={18} className="home-ask-icon" />
            <input
              className="home-ask-input"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder={t("home.ask.placeholder")}
              aria-label={t("home.ask.placeholder")}
              aria-describedby="home-ask-hint"
            />
            <button type="submit" className="btn-journal-primary home-ask-submit">
              {t("home.ask.submit")}
              <Icon name="arrowRight" size={16} />
            </button>
          </form>
          <p id="home-ask-hint" className="home-ask-hint">{t("home.ask.hint")}</p>

          <div className="home-cta">
            <button type="button" className="btn-journal-primary" onClick={() => navigate("/tasks")}>
              <Icon name="plus" size={16} />
              {t("tasks.new")}
            </button>
            <button type="button" className="btn-journal-ghost" onClick={() => navigate("/chat")}>
              <Icon name="chat" size={16} />
              {t("nav.ai_assistant")}
            </button>
          </div>
        </div>
        <LiveInstrument />
        <span className="home-sky-hint" aria-hidden="true">{t("home.sky.hint")}</span>
      </section>

      <section className="home-section" aria-labelledby="home-start">
        <h2 className="section-head" id="home-start">{t("v2.home.choose")}</h2>
        <div className="spot-grid">
          {TOC.map((card) => (
            <SpotlightCard key={card.meta} card={card} openLabel={t("v2.home.open")} onOpen={() => navigate(card.to)} />
          ))}
        </div>
      </section>

      <section className="home-section home-split" aria-labelledby="home-chain">
        <div className="home-split-intro">
          <div className="hero-eyebrow">{t("home.chain.eyebrow")}</div>
          <h2 className="home-h2" id="home-chain">{t("home.chain.title")}</h2>
          <p className="home-p">{t("home.chain.lead")}</p>
        </div>
        <EvidenceChain />
      </section>

      <section className="home-section home-split home-split-reverse" aria-labelledby="home-tiers">
        <div className="home-split-intro">
          <div className="hero-eyebrow">{t("home.tiers.eyebrow")}</div>
          <h2 className="home-h2" id="home-tiers">{t("home.tiers.title")}</h2>
          <p className="home-p">{t("home.tiers.lead")}</p>
        </div>
        <TierExplorer />
      </section>

      <section className="home-section" aria-labelledby="home-principles">
        <h2 className="section-head" id="home-principles">{t("v2.home.principles")}</h2>
        <ol className="principles">
          {PRINCIPLES.map((item, index) => (
            <li key={item.key} className="principle">
              <span className="principle-icon"><Icon name={item.icon} size={18} /></span>
              <span className="principle-step">{String(index + 1).padStart(2, "0")}</span>
              <strong>{t(`v2.principle.${item.key}`)}</strong>
              <p>{t(`v2.principle.${item.key}_body`)}</p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
