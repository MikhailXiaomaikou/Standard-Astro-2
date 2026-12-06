/**
 * Audit regression: several hundred French and Spanish strings were copies of
 * the English text. They are translated now; this file keeps it that way and
 * guards the interpolation tokens (`{name}`), which callers substitute with
 * String.replace and which a translation must therefore keep verbatim.
 */
import { describe, expect, it } from "vitest";
import { ALL_LANGS, TRANSLATIONS } from "../i18n";

const TOKEN = /\{[A-Za-z_][A-Za-z0-9_]*\}/g;

function tokens(text: string): string[] {
  return [...new Set(text.match(TOKEN) ?? [])].sort();
}

// Keys whose text is legitimately spelled as in English: product names,
// technical terms and true cognates. Everything else must be translated.
const SAME_AS_ENGLISH = {
  fr: new Set([
    "tasks.plan", "nav.foundry", "nav.sessions", "nav.anomalies", "nav.observations",
    "cmd.cat_nav", "cmd.cat_action", "cmd.observations",
    "research.tab.sources", "research.tab.evidence", "research.stat.packs", "research.evidence_title", "research.section",
    "foundry.title", "bot.tab.chat", "bot.status.notification", "chat.validation.citation_gate",
    "home.live.api", "home.cap.foundry_candidate_catalog_enabled", "home.chain.citation", "home.tiers.publication",
    "account.log.type.chat", "account.log.type.action", "account.log.type.export",
  ]),
  es: new Set([
    "tasks.plan", "nav.foundry",
    "research.tab.evidence", "research.stat.packs", "research.evidence_title",
    "foundry.title",
    "home.live.api", "home.cap.foundry_candidate_catalog_enabled",
    "tasks.channel.budget.tokens",
    "account.log.type.chat", "account.coordinates.dec",
  ]),
} as const;

const KEYS = Object.keys(TRANSLATIONS);

describe("locale tables (audit regression)", () => {
  it("defines every key as a non-empty string in every locale", () => {
    const incomplete = KEYS.filter((key) => ALL_LANGS.some((lang) => {
      const value = TRANSLATIONS[key][lang];
      return typeof value !== "string" || value.length === 0;
    }));

    expect(incomplete).toEqual([]);
  });

  it("uses the same interpolation tokens in every locale", () => {
    const mismatched = KEYS.flatMap((key) => {
      const expected = tokens(TRANSLATIONS[key].en);
      return ALL_LANGS
        .filter((lang) => tokens(TRANSLATIONS[key][lang]).join(",") !== expected.join(","))
        .map((lang) => `${key} [${lang}]: ${tokens(TRANSLATIONS[key][lang]).join(",")} != ${expected.join(",")}`);
    });

    expect(mismatched).toEqual([]);
    // The check is live: the tables do contain tokens.
    expect(KEYS.filter((key) => tokens(TRANSLATIONS[key].en).length > 0).length).toBeGreaterThan(10);
  });

  it.each(["fr", "es"] as const)("leaves no %s string as an untranslated copy of the English text", (lang) => {
    const untranslated = KEYS.filter((key) => {
      const english = TRANSLATIONS[key].en;
      return /[A-Za-z]{3,}/.test(english) && TRANSLATIONS[key][lang] === english && !SAME_AS_ENGLISH[lang].has(key);
    });

    expect(untranslated).toEqual([]);
  });

  it.each(["fr", "es"] as const)("keeps the %s same-as-English list free of stale entries", (lang) => {
    const stale = [...SAME_AS_ENGLISH[lang]].filter((key) => TRANSLATIONS[key]?.[lang] !== TRANSLATIONS[key]?.en);

    expect(stale).toEqual([]);
  });
});
