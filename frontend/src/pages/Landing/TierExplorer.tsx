import { useState } from "react";
import { useI18n } from "../../i18n";

// The three chain_tier values the backend publication gate assigns to
// cosmology runs (see backend/app/services/cosmology_likelihoods/ and
// cobaya_runner.py). Copy describes the tiers qualitatively; thresholds and
// per-runner rules live in the backend only.
const TIERS = [
  { key: "publication", claimable: true },
  { key: "exploratory", claimable: false },
  { key: "blocked", claimable: false },
] as const;

type TierKey = (typeof TIERS)[number]["key"];

export default function TierExplorer() {
  const { t } = useI18n();
  const [tier, setTier] = useState<TierKey>("exploratory");
  const current = TIERS.find((item) => item.key === tier) ?? TIERS[0];

  return (
    <div className={`tiers tiers-${tier}`}>
      <div className="tiers-switch" role="group" aria-label={t("home.tiers.eyebrow")}>
        {TIERS.map((item) => (
          <button
            key={item.key}
            type="button"
            aria-pressed={tier === item.key}
            className={`tiers-option tiers-option-${item.key}${tier === item.key ? " is-active" : ""}`}
            onClick={() => setTier(item.key)}
          >
            <span className="tiers-dot" aria-hidden="true" />
            {t(`home.tiers.${item.key}`)}
          </button>
        ))}
      </div>

      {/* The live region stays mounted; only its content is re-keyed so the
          entrance animation replays and screen readers announce the change. */}
      <div aria-live="polite" aria-atomic="true">
      <article className="tiers-card" key={tier}>
        <header className="tiers-card-head">
          <span className={`tiers-badge tiers-badge-${tier}`}>{t(`home.tiers.${tier}`)}</span>
          <span className={`tiers-claim ${current.claimable ? "is-yes" : "is-no"}`}>
            {t("home.tiers.claimable")}: <strong>{current.claimable ? t("home.tiers.yes") : t("home.tiers.no")}</strong>
          </span>
        </header>
        <dl className="tiers-facts">
          <div>
            <dt>{t("home.tiers.when")}</dt>
            <dd>{t(`home.tiers.${tier}_when`)}</dd>
          </div>
          <div>
            <dt>{t("home.tiers.shown")}</dt>
            <dd>{t(`home.tiers.${tier}_shown`)}</dd>
          </div>
        </dl>
        <div className="tiers-meter" aria-hidden="true">
          {TIERS.map((item) => (
            <span key={item.key} className={`tiers-meter-seg tiers-meter-${item.key}${item.key === tier ? " is-on" : ""}`} />
          ))}
        </div>
      </article>
      </div>
    </div>
  );
}
