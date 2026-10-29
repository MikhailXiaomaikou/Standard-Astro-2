import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useI18n } from "../../i18n";
import { Icon, type IconName } from "../../components/shell/Icon";

const LINKS: Array<{ key: string; icon: IconName }> = [
  { key: "claim", icon: "quote" },
  { key: "result", icon: "chart" },
  { key: "run", icon: "cpu" },
  { key: "dataset", icon: "database" },
  { key: "citation", icon: "papers" },
];

const AUTO_ADVANCE_MS = 4800;

/**
 * Interactive explainer of the claim → result → tool run → dataset →
 * citation chain. Tours itself until the visitor picks a link.
 */
export default function EvidenceChain() {
  const { t } = useI18n();
  const [active, setActive] = useState(0);
  const [touring, setTouring] = useState(true);
  // Hover or keyboard focus inside the chain pauses the tour (WCAG 2.2.2).
  const [held, setHeld] = useState(false);
  const reduceMotion = typeof window !== "undefined"
    && (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const baseId = useId();

  const advancing = touring && !held && !reduceMotion;
  useEffect(() => {
    if (!advancing) return;
    const timer = window.setInterval(() => setActive((index) => (index + 1) % LINKS.length), AUTO_ADVANCE_MS);
    return () => window.clearInterval(timer);
  }, [advancing]);

  const select = (index: number, focus = false) => {
    setTouring(false);
    setActive(index);
    if (focus) tabRefs.current[index]?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const keys: Record<string, number> = {
      ArrowRight: (active + 1) % LINKS.length,
      ArrowDown: (active + 1) % LINKS.length,
      ArrowLeft: (active - 1 + LINKS.length) % LINKS.length,
      ArrowUp: (active - 1 + LINKS.length) % LINKS.length,
      Home: 0,
      End: LINKS.length - 1,
    };
    if (event.key in keys) {
      event.preventDefault();
      select(keys[event.key], true);
    }
  };

  const link = LINKS[active];
  return (
    <div
      className="chain"
      style={{ ["--chain-progress" as string]: active / (LINKS.length - 1) }}
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setHeld(false);
      }}
    >
      {!reduceMotion && (
        <button
          type="button"
          className="chain-tour-toggle"
          aria-pressed={!touring}
          onClick={() => setTouring((value) => !value)}
        >
          <Icon name={touring ? "stop" : "arrowRight"} size={12} />
          {touring ? t("home.chain.pause") : t("home.chain.play")}
        </button>
      )}
      <div className="chain-track" role="tablist" aria-label={t("home.chain.eyebrow")} onKeyDown={onKeyDown}>
        <div className="chain-rail" aria-hidden="true">
          <span className="chain-rail-fill" />
          {advancing && <span className="chain-rail-pulse" key={active} />}
        </div>
        {LINKS.map((item, index) => (
          <button
            key={item.key}
            ref={(node) => { tabRefs.current[index] = node; }}
            type="button"
            role="tab"
            id={`${baseId}-tab-${item.key}`}
            aria-selected={index === active}
            aria-controls={`${baseId}-panel`}
            tabIndex={index === active ? 0 : -1}
            className={`chain-node${index === active ? " is-active" : ""}${index < active ? " is-passed" : ""}`}
            onClick={() => select(index)}
          >
            <span className="chain-node-orb"><Icon name={item.icon} size={20} /></span>
            <span className="chain-node-step">{String(index + 1).padStart(2, "0")}</span>
            <span className="chain-node-label">{t(`home.chain.${item.key}`)}</span>
          </button>
        ))}
      </div>

      <div
        className="chain-panel"
        role="tabpanel"
        id={`${baseId}-panel`}
        aria-labelledby={`${baseId}-tab-${link.key}`}
        key={link.key}
      >
        <div className="chain-panel-head">
          <span className="chain-panel-icon"><Icon name={link.icon} size={22} /></span>
          <div>
            <h3>{t(`home.chain.${link.key}`)}</h3>
            <p>{t(`home.chain.${link.key}_body`)}</p>
          </div>
        </div>
        <div className="chain-panel-grid">
          <div className="chain-fact chain-fact-ok">
            <span className="chain-fact-label">{t("home.chain.records")}</span>
            <p>{t(`home.chain.${link.key}_records`)}</p>
          </div>
          <div className="chain-fact chain-fact-no">
            <span className="chain-fact-label">{t("home.chain.refuses")}</span>
            <p>{t(`home.chain.${link.key}_refuses`)}</p>
          </div>
        </div>
      </div>
    </div>
  );
}
