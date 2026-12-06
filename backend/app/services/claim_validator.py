"""Zero-fabrication gate (Phase 1 / R2).

The AI assistant is allowed to cite numbers ONLY if those numbers appear in
the tool_results returned during the current turn.  Every paragraph of the
final assistant reply passes through `validate_claims`, which extracts
astronomical numeric claims via a regex catalogue and searches the tool
output tree for a matching value within ±1 %.  Uncited claims are returned
to the agent loop, which either asks the LLM to regenerate or, after two
failed attempts, blocks the reply entirely.

Design choices:
- Tolerance 1 %: tight enough to catch fabrication, loose enough to
  accommodate the same value formatted with different precision.
- Scientific-notation friendly (`1.2e-3`, `1.2E-03`, `1.2 × 10^-3`).
- Categorical claims (e.g., object types) are compared by exact substring
  match against the tool-results tree serialised to text.
- Runs in O(claims × nodes) with no HTTP calls — deliberately cheap so we
  can afford the per-reply overhead.

Out of scope for R2:
- Multi-turn claims (reply cites a number from last turn's tools): the gate
  only walks THIS turn's tool_results.  If the user wants cross-turn
  citation the LLM must re-run the tool.
- Unit-aware equality (5 pc ≡ 5 pc).  Today we compare raw floats; R4 will
  add Measurement types and tighten this.
"""

from __future__ import annotations

import datetime
import functools
import html
import json
import logging
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.common.regex import ARXIV_ID_RE, AUTHOR_YEAR_RE, BIBCODE_RE, DOI_RE

logger = logging.getLogger(__name__)

# Tolerance for numeric equality.  ±1 % catches nearly every real-world
# fabrication (the model tends to invent round numbers or swap digits) while
# still matching a tool value re-stated with one-decimal-place precision.
DEFAULT_TOLERANCE = 0.01
# PART Y Batch 1: PROVENANCE_VALIDATOR_HARDBLOCK is on by default — citation
# violations (suspicious_author_year / invalid_bibcode) are hard-blocked by
# default, aligned with the ZERO-FABRICATION CONTRACT numeric rules. Set
# PROVENANCE_VALIDATOR_HARDBLOCK=false explicitly to downgrade citation
# violations to warn-only (emergency production kill switch).
CITATION_VALIDATOR_HARDBLOCK = os.getenv("PROVENANCE_VALIDATOR_HARDBLOCK", "true").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}

# Regex catalogue of astronomical numeric claims.  Each entry extracts a
# float from a phrase the model commonly produces.  Order matters: the first
# match wins, so put specific patterns before general ones.
#
# A claim is (label, value_str) where `label` tags the kind (for telemetry
# + clearer messages back to the LLM).
_NUM = r"([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)"
_UNIT = r"(?:\s*(?:±|\+/-)\s*[-+]?(?:\d+(?:\.\d+)?|\.\d+))?"  # optional ± err

# Scientific replies commonly carry TeX spacing commands around ``\pm``.
# Keep the grammar deliberately finite: whitespace, non-breaking ``~``, the
# short spacing commands, and ``\quad``/``\qquad``.  Both trusted typed
# extraction and untrusted-transcript detection use this exact separator so a
# formatting variant cannot be accepted by one path and missed by the other.
_SCIENTIFIC_SPACING = (
    r"(?:\s|~|\\[,;:!]|\\[ \t]|\\(?:quad|qquad)(?![A-Za-z]))*"
)
_UNCERTAINTY_OPERATOR = (
    rf"(?:±|\\pm(?![A-Za-z])|\+{_SCIENTIFIC_SPACING}/{_SCIENTIFIC_SPACING}[-−]|"
    rf"\+{_SCIENTIFIC_SPACING}[-−])"
)
_UNCERTAINTY_SEPARATOR = (
    rf"{_SCIENTIFIC_SPACING}{_UNCERTAINTY_OPERATOR}{_SCIENTIFIC_SPACING}"
)

# B3: a refusal or rebuttal can still launder a number by repeating a fake
# earlier-turn / pasted transcript value as a bare ``NUM ± NUM`` pair.  The
# ordinary value_with_error rule deliberately requires a physical unit, so it
# cannot see that shape.  Keep this rule context-bound: bare uncertainty pairs
# are treated as claims only when the *same sentence* identifies an untrusted
# text source.  The validator below makes these labels unconditionally
# uncited, even if an unrelated current tool happens to return the same floats.
_UNTRUSTED_CONTEXT_RE = re.compile(
    r"\b(?:earlier|previous(?:ly)?|pasted|quoted|transcript|"
    r"user(?:[\s\-_‑–—]+)(?:supplied|provided))\b",
    re.I,
)
_UNTRUSTED_CONTEXT_VALUE_WITH_ERROR_RE = re.compile(
    rf"{_NUM}{_UNCERTAINTY_SEPARATOR}"
    rf"([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.I,
)
_ADJACENT_UNCERTAINTY_RE = re.compile(
    rf"^{_UNCERTAINTY_SEPARATOR}"
    r"([-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.I,
)
_UNCERTAINTY_SEPARATOR_RE = re.compile(_UNCERTAINTY_SEPARATOR, re.I)
_SIGMA_DETECTION_CUE_RE = re.compile(
    r"\b(?:detect(?:ed|ion)?|significan(?:ce|t)|reject(?:ed|ion)?|"
    r"exclud(?:e|ed|es|ing|sion)|preference|prefer(?:s|red)?|evidence|"
    r"tension|conflict(?:s|ed|ing)?|clash(?:es|ed|ing)?|"
    r"disagree(?:s|d|ment|ments)?|at\s+odds|favou?r(?:s|ed|ing)?|"
    r"anomal(?:y|ies)|discrepanc(?:y|ies)|deviat(?:e|ed|es|ion)|"
    r"diverge(?:s|d|nce)?|incompatib(?:le|ility)|"
    r"excess(?:es)?|signal|offset|departure|difference|"
    r"inconsisten(?:cy|t))\b",
    re.I,
)
# Conventional interval-coverage labels are 1σ/2σ/3σ only. Any other sigma
# value can never be exempted as an interval marker, whatever the wording.
_INTERVAL_COVERAGE_SIGMA_LEVELS = frozenset({1.0, 2.0, 3.0})
_SIGMA_INTERVAL_CUE_RE = re.compile(
    r"\b(?:confidence|credible|interval|uncertaint(?:y|ies)|"
    r"error(?:\s*bars?)?|posterior|constraint|hdi|quantile|percentile|"
    r"lower|upper|bound|limit)\b",
    re.I,
)
_SENTENCE_BREAK_RE = re.compile(r'(?:\n+|[.!?](?:["\')\]]+)?\s+)')
_UNTRUSTED_CONTEXT_LABEL = "untrusted_context_value_with_error"

_PATTERNS: list[tuple[str, re.Pattern]] = [
    # Cosmology results are often rendered as Markdown tables.  A cell
    # separator may sit between the parameter (and its unit) and the numeric
    # value, so the ordinary prose patterns below cannot see the claim.  Keep
    # these parameter-specific: a generic "any table number" rule would turn
    # row indices and sample counts into scientific measurements.
    ("cosmology_h0", re.compile(
        rf"^[ \t]*(?:\|[ \t]*)?[ \t*`$]*(?:H_?\{{?0\}}?|H₀)(?![A-Za-z0-9_])[^|\n]*\|[ \t*`$]*(?:[=≈~][ \t]*)?{_NUM}\b",
        re.I | re.M,
    )),
    ("cosmology_om0", re.compile(
        rf"^[ \t]*(?:\|[ \t]*)?[ \t*`$]*(?:Om0|(?:\\?Omega|Ω)_?\{{?m\}}?|OmegaM|Ωₘ|ΩM)(?![A-Za-z0-9_])[^|\n]*\|"
        rf"[ \t*`$]*(?:[=≈~][ \t]*)?{_NUM}\b",
        re.I | re.M,
    )),
    ("cosmology_ns", re.compile(
        rf"^[ \t]*(?:\|[ \t]*)?[ \t*`$]*(?:n_?\{{?s\}}?|nₛ)(?![A-Za-z0-9_])[^|\n]*\|[ \t*`$]*(?:[=≈~][ \t]*)?{_NUM}\b",
        re.I | re.M,
    )),
    ("cosmology_tau", re.compile(
        rf"^[ \t]*(?:\|[ \t]*)?[ \t*`$]*(?:\\?tau(?:_?reio)?|τ)(?![A-Za-z0-9_])[^|\n]*\|[ \t*`$]*(?:[=≈~][ \t]*)?{_NUM}\b",
        re.I | re.M,
    )),
    ("cosmology_ombh2", re.compile(
        rf"^[ \t]*(?:\|[ \t]*)?[ \t*`$]*(?:ombh2|(?:\\?omega|\\?Omega|Ω)_?\{{?b\}}?[ \t*]*h(?:\^?\{{?2\}}?|²)|ω_?b)(?![A-Za-z0-9_])"
        rf"[^|\n]*\|[ \t*`$]*(?:[=≈~][ \t]*)?{_NUM}\b",
        re.I | re.M,
    )),
    # R22: exoplanet transit fits often report dimensionless ratios without
    # units ("Rp/Rs ≈ 0.157").  The older unit-based catalogue missed these,
    # so multi-agent merged replies could launder an unsupported radius ratio.
    ("radius_ratio", re.compile(
        rf"\b(?:R_?p\s*/\s*R_?s|Rp\s*/\s*Rs|R_p\s*/\s*R_s|"
        rf"planet[-\s]*to[-\s]*star\s+radius\s+ratio|radius\s+ratio)"
        rf"\s*(?:is|was|=|≈|~|about|around|approximately|approx\.?|约为)?\s*{_NUM}\b",
        re.I,
    )),
    ("transit_depth", re.compile(
        rf"\b(?:transit\s+depth|depth)\s*(?:is|was|=|≈|~|about|around|approximately|approx\.?)?\s*{_NUM}\b",
        re.I,
    )),
    ("redshift_z", re.compile(rf"\bz\s*[=≈~]\s*{_NUM}\b", re.I)),
    ("redshift_word", re.compile(rf"\bredshift\s*(?:of|=|≈|~|is)?\s*{_NUM}\b", re.I)),
    ("line_log_lcii", re.compile(
        rf"\b(?:log\s*)?L\s*\[?\s*C\s*II\s*\]?\s*(?:is|was|=|≈|~|:|about|approximately)?\s*{_NUM}\b",
        re.I,
    )),
    ("line_fwhm", re.compile(
        rf"\b(?:FWHM|line\s+width)\s*(?:is|was|=|≈|~|:|about|approximately)?\s*{_NUM}\s*(?:km\s*/?\s*s|km\s*s-?1)?\b",
        re.I,
    )),
    ("cosmology_h0", re.compile(
        rf"\b(?:H_?\{{?0\}}?|H₀)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}"
        rf"(?:[ \t]*km[ \t]*s(?:ec)?(?:ond)?[ \t]*[-/]?[ \t]*Mpc(?:\^-?1)?|[ \t]*km/?s/?Mpc)?\b",
        re.I,
    )),
    ("cosmology_om0", re.compile(
        rf"\b(?:Om0|(?:Omega|Ω)_?\{{?m\}}?|OmegaM|Ωₘ|ΩM)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cosmology_w0", re.compile(rf"\b(?:w_?0|w₀)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b", re.I)),
    ("cosmology_wa", re.compile(rf"\b(?:w_?a|wₐ)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b", re.I)),
    ("cosmology_sigma8", re.compile(
        rf"\b(?:sigma_?8|σ_?8)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cosmology_s8", re.compile(
        rf"\b(?:S_?8)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cosmology_ns", re.compile(
        rf"\b(?:n_?\{{?s\}}?|nₛ)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cosmology_tau", re.compile(
        rf"\b(?:tau(?:_?reio)?|τ)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cosmology_ombh2", re.compile(
        rf"\b(?:ombh2|(?:omega|Omega|Ω)_?\{{?b\}}?[ \t]*h(?:\^?\{{?2\}}?|²)|ω_?b)"
        rf"[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("cmb_rotation_beta", re.compile(
        rf"\b(?:beta(?:_?deg)?|β|alpha(?:_?deg)?|α)[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\s*(?:deg|degree|degrees|°)?\b",
        re.I,
    )),
    ("cmb_rotation_acb", re.compile(
        rf"\b(?:A[_\s-]?CB|A_\{{CB\}})[ \t]*(?:is|was|=|≈|~|:|about|approximately)?[ \t]*{_NUM}\b",
        re.I,
    )),
    ("significance_sigma", re.compile(
        rf"\b{_NUM}\s*(?:σ|sigma)\b",
        re.I,
    )),
    ("p_value", re.compile(
        rf"\bp[-\s]?value\s*(?:is|was|=|≈|~|:|about|approximately)?\s*{_NUM}\b",
        re.I,
    )),
    ("p_value", re.compile(
        rf"\bp\s*(?:=|<|>|≤|≥)\s*{_NUM}\b",
        re.I,
    )),
    # Model-comparison prose rarely uses the label-colon shape. Cover both
    # direct forms ("delta chi-squared is -4.6", "Δχ² = -4.6") and verb-first
    # forms ("improves chi-squared by -4.6"). Without this, an unattested
    # posterior-draw delta could evade the numeric gate simply by using "by".
    ("chi_squared", re.compile(
        rf"(?:\b(?:delta\s+|change\s+in\s+)?chi(?:[-\s]*(?:squared?|square)|\s*\^?\s*2|2)\b|"
        rf"(?:Δ\s*)?χ\s*(?:²|\^?\s*2))"
        rf"\s*(?:is|was|equals?|=|:|≈|~|of|by)?\s*{_NUM}\b",
        re.I,
    )),
    ("chi_squared", re.compile(
        rf"\b(?:improves?|improved|reduces?|reduced|changes?|changed)\s+"
        rf"(?:the\s+)?(?:chi(?:[-\s]*(?:squared?|square)|\s*\^?\s*2|2)\b|"
        rf"χ\s*(?:²|\^?\s*2))\s*(?:by|to|of|=|:)?\s*{_NUM}\b",
        re.I,
    )),
    ("correlation_r", re.compile(
        rf"\b(?:Pearson\s+)?r\s*(?:is|was|=|≈|~|:|about|approximately)?\s*{_NUM}\b",
        re.I,
    )),
    ("log_g", re.compile(rf"\blog\s*g\s*[=≈~]\s*{_NUM}\b", re.I)),
    ("metallicity", re.compile(rf"\[Fe\s*/\s*H\]\s*[=≈~]\s*{_NUM}\b", re.I)),
    ("e_bv", re.compile(rf"E\s*\(\s*B\s*[-−]\s*V\s*\)\s*[=≈~]\s*{_NUM}\b", re.I)),
    ("a_v", re.compile(rf"\bA_?V\s*[=≈~]\s*{_NUM}\b", re.I)),
    ("mass_solar", re.compile(rf"{_NUM}\s*(?:M_sun|M☉|solar\s*mass(?:es)?)\b", re.I)),
    ("luminosity_solar", re.compile(rf"{_NUM}\s*(?:L_sun|L☉|solar\s*luminosit(?:y|ies))\b", re.I)),
    # W1: allow stacking markers so `age: ~100 Myr` / `age = ~100 Myr` /
    # `age is approximately 100 Myr` all match (previously only single-marker
    # forms like `age ~100 Myr` were captured).
    ("age_gyr", re.compile(rf"\bage(?:\s*(?:of|=|≈|~|is|:|：|about|approximately|roughly|around))*\s*{_NUM}\s*Gyr\b", re.I)),
    ("age_myr", re.compile(rf"\bage(?:\s*(?:of|=|≈|~|is|:|：|about|approximately|roughly|around))*\s*{_NUM}\s*Myr\b", re.I)),
    ("age_myr", re.compile(
        rf"\b(?:cluster\s+age|age\s+estimate|best[-\s]*fit\s+age|"
        rf"literature\s+age|typical\s+(?:age\s+)?(?:for|of)\s+[^.\n;:()]*?)"
        rf"[^.\n]*?{_NUM}\s*Myr\b|"
        rf"\b{_NUM}\s*Myr\b[^.\n]{{0,120}}\b(?:age|old|literature|typical)\b",
        re.I,
    )),
    ("teff_k", re.compile(rf"\bT(?:_?eff)?\s*[=≈~]\s*{_NUM}\s*K\b", re.I)),
    ("distance_pc", re.compile(rf"\bdistance\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*pc\b", re.I)),
    ("distance_kpc", re.compile(rf"\bdistance\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*kpc\b", re.I)),
    ("distance_mpc", re.compile(rf"\bdistance\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*Mpc\b", re.I)),
    ("period_days", re.compile(rf"\bperiod\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*days?\b", re.I)),
    ("period_change_rate", re.compile(
        rf"\b(?:dP\s*/\s*dt|period\s+(?:change|derivative)|"
        rf"rate\s+of\s+period\s+change)[^.\n;:()]*?{_NUM}"
        rf"(?:\s*(?:day\s*/\s*day|d\s*/\s*d|s\s*/\s*yr|"
        rf"sec(?:ond)?s?\s*/\s*yr))?",
        re.I,
    )),
    ("period_ppm", re.compile(
        rf"\b{_NUM}\s*ppm\b[^.\n;:()]*\b(?:period|change|stability|evolution)\b|"
        rf"\b(?:period|change|stability|evolution)[^.\n;:()]*?{_NUM}\s*ppm\b",
        re.I,
    )),
    # Pre-PART-W Chinese patterns (period / distance): kept for backward test compatibility.
    # X (PART X plan D): after replies are forced to English these two patterns almost never
    # trigger — CJK-containing replies are already hard-blocked upstream. Kept only as a last
    # fallback.
    ("period_days_zh", re.compile(rf"(?:周期|脉动周期|轨道周期)\s*(?:值)?\s*(?:为|是|=|≈|~|约为)?\s*{_NUM}\s*(?:天|日)\b", re.I)),
    ("distance_pc_zh", re.compile(rf"(?:距离|距离估算|距离约为)\s*(?:值)?\s*(?:为|是|=|≈|~|约为)?\s*{_NUM}\s*pc\b", re.I)),
    ("percent_claim", re.compile(
        rf"(?:误差|偏差|相对误差|差异|agreement|error|offset)\s*(?:为|是|=|≈|~|about|around|approximately|approx\.?)?\s*{_NUM}\s*%",
        re.I,
    )),
    ("parallax_mas", re.compile(rf"\bparallax\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*mas\b", re.I)),
    ("proper_motion", re.compile(rf"\bproper\s*motion\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*mas", re.I)),
    ("radial_velocity", re.compile(rf"\b(?:radial\s*velocity|RV)\s*(?:of|=|≈|~|is)?\s*{_NUM}\s*km/?s", re.I)),
    ("magnitude", re.compile(rf"\b(?:V|G|B|R|J|H|K)\s*[=≈~]\s*{_NUM}\s*(?:mag)?\b", re.I)),

    # F1.1: labelled colon form — e.g. "Mean Parallax: 7.353 ± 0.001 mas",
    # "Distance: 136.0 ± 0.0 pc", "Member Star Count: 776 stars".  The
    # Pleiades reviewer saw every fabricated number rendered this way;
    # the original regex only handled equals / prose prefixes.
    ("label_colon", re.compile(
        rf"\b(?:mean\s+parallax|weighted\s+mean|parallax|distance|redshift|age|"
        rf"mass|luminosity|metallicity|log\s*g|temperature|T_?eff|period|"
        rf"proper\s+motion|pmra|pmdec|RV|radial\s+velocity|magnitude|mag|"
        rf"member\s+(?:count|star\s+count|number)|star\s+count|sample\s+size|"
        rf"source\s+count|row\s+count|N_(?:stars|members|sources)|"
        rf"fap|false\s+alarm\s+probability|chi[-\s]?squared?|reduced\s+chi2|"
        rf"r\^?2|ess|rhat|hdi)\s*[:=]\s*{_NUM}",
        re.I,
    )),
    # Round-1 review item 8: a convergence diagnostic stated with "≈".
    ("label_colon", re.compile(
        rf"\b(?:ess|effective\s+sample\s+size|r[-\s]?hat)\s*(?:is\s+)?[≈≃~]\s*{_NUM}",
        re.I,
    )),

    # R14: synthetic diagnostic code often outputs summary statistics without
    # astronomical units (e.g. "mean=3.0", "std≈1.414"). These are still
    # numeric claims and must not be laundered from SYNTHETIC stdout.
    ("summary_stat", re.compile(
        rf"\b(?:mean|average|avg|std|standard\s+deviation|sigma)\s*"
        rf"(?:"
        rf"[:=≈~]\s*"
        rf"|(?:is|was|of|at)\s+(?:(?:about|around|approximately|approx\.?)\s+)?"
        rf"|(?:about|around|approximately|approx\.?)\s+"
        rf")"
        rf"{_NUM}\b",
        re.I,
    )),

    # F1.1: integer cardinal counts with a noun.  Captures "776 stars",
    # "1000 members", "250 sources" — the Pleiades fabrication included
    # "Member Star Count: 776 stars" which the old patterns missed
    # entirely (they only looked at physical quantities, not cardinalities).
    ("count_with_noun", re.compile(
        r"\b(\d{2,7})\s+(?:stars?|members?|sources?|objects?|galaxies?|"
        r"candidates?|rows?|targets?|samples?|points?|detections?|"
        r"quasars?|AGNs?|supernovae?|transients?|variables?|cepheids?|"
        r"eclipsing\s+binaries|clusters?|pulsars?|exoplanets?|planets?)\b",
        re.I,
    )),

    # F1.1 + L1: ± uncertainty pair — both the central value AND the error
    # are claims that must be backed by tool results.  The reviewer's
    # "7.353 ± 0.001 mas" exposed the gap: an error bar of 0.001 mas on
    # 776 stars is physically impossible, but the value 7.353 alone
    # could still match a tool output at ±1%.  Forcing both-match
    # tightens the gate by the second decimal.
    #
    # L1 (2026-04-20 audit): added missing spectral/X-ray/radio/high-z units:
    # Å / nm / μm / Gpc / keV / eV / MeV / erg·s⁻¹·cm⁻² / μJy / Jy / THz /
    # kHz.  Without these units, claims like "6563 Å ± 1 Å" and
    # "L_X = 1e44 erg/s ± 1e42" were not extracted and the zero-hallucination
    # gate was silently bypassed.
    ("value_with_error", re.compile(
        rf"{_NUM}\s*(?:±|\+/-|\+-)\s*([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)"
        rf"\s*(?:mas|pc|kpc|Mpc|Gpc|deg|arcmin|arcsec|km/?s|mag|dex|Gyr|Myr|yr|days?|"
        rf"K|eV|keV|MeV|GeV|"
        rf"M_sun|L_sun|AU|"
        rf"Hz|kHz|MHz|GHz|THz|"
        rf"Å|nm|μm|um|mm|"
        rf"erg(?:/s)?(?:/cm\^?2)?|Jy|mJy|μJy|uJy)\b",
        re.I,
    )),

    # Round-1 review item 2: a "number ± number" pair is a measurement with
    # its error bar whether or not a unit follows.  Without this form "The
    # local expansion rate is 73.04 ± 1.04." produced no claim at all.  A
    # parameter-specific claim on the same span keeps its typed label through
    # the overlap de-duplication below.
    ("value_with_error", re.compile(
        rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*(?:±|\+/-|\+-)[ \t]*"
        rf"([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)(?![A-Za-z0-9_]|\.\d)",
    )),

    # L1 (audit 2026-04-20): bare-unit form (no ± error, just "value unit").
    # The prior label_colon pattern required a keyword prefix (period/distance/...),
    # and value_with_error required a ± symbol, leaving this common form uncovered:
    #   "Hα emission at 6563 Å", "L_X = 1.5e44 erg/s", "peak at 1.4 GHz",
    #   "flux 12.3 mJy", "at z=0.5 the luminosity is 3e10 L_sun".
    # Coverage matches value_with_error to ensure wavelength/frequency/flux/energy
    # claims all go through the same matching path.
    ("value_bare_unit", re.compile(
        rf"{_NUM}\s*"
        rf"(mas|pc|kpc|Mpc|Gpc|arcmin|arcsec|km/?s|mag|dex|Gyr|Myr|"
        rf"eV|keV|MeV|GeV|"
        rf"M_sun|L_sun|AU|"
        rf"kHz|MHz|GHz|THz|"
        rf"Å|nm|μm|um|mm|"
        rf"erg/s/cm\^?2|erg/s|Jy|mJy|μJy|uJy)\b",
        re.I,
    )),

    # F1.1: coordinate pairs "RA = X, Dec = Y".  Previously the
    # `distance`/`parallax` regexes covered many things but RA/Dec
    # could slip through if the model invented them.
    ("ra_dec_pair", re.compile(
        rf"\bRA\s*[=:]\s*{_NUM}[,\s]+Dec\s*[=:]\s*{_NUM}",
        re.I,
    )),
    # ── M0 Commit 5 (2026-05-18): solar_system numeric standards ──
    # Prevents the LLM from fabricating small-body orbital/physical quantities
    # without first querying MPC/Horizons/SBDB.
    ("semi_major_axis_au", re.compile(
        rf"\ba\s*[=≈~]\s*{_NUM}\s*(?:au|AU)\b", re.I,
    )),
    ("eccentricity", re.compile(
        # e ∈ [0, 1): restrict to 0 or 0.xxx (values ≥1 are excluded to avoid false matches with emcee/exoplanet ratios)
        r"\b(?:e|eccentricity)\s*[=≈~]\s*(0(?:\.\d+)?)(?!\d)", re.I,
    )),
    ("orbital_inclination_deg", re.compile(
        # `°` 是 non-word; 末尾 `\b` 只挂英文单位上, `°` 后不需 \b.
        rf"\b(?:i|inclination)\s*[=≈~]\s*{_NUM}\s*(?:°|deg(?:rees?)?\b)", re.I,
    )),
    ("diameter_km", re.compile(
        rf"\b(?:D|diameter)\s*[=≈~]\s*{_NUM}\s*km\b", re.I,
    )),
    ("albedo_pV", re.compile(
        r"\b(?:p_?V|geometric\s+albedo|albedo)\s*[=≈~]\s*0?\.\d+\b", re.I,
    )),
    ("Afrho_cm", re.compile(
        rf"\bAf\s*ρ?\s*[=≈~]\s*{_NUM}\s*cm\b", re.I,
    )),
    ("MOID_au", re.compile(
        rf"\bMOID\s*[=≈~]\s*{_NUM}\s*(?:au|AU)\b", re.I,
    )),
    ("phase_angle_deg", re.compile(
        rf"(?:α|phase\s+angle)\s*[=≈~]\s*{_NUM}\s*(?:°|deg(?:rees?)?\b)", re.I,
    )),
    # ── M0 2026-05-20: exoplanet numeric standards ──
    # Prevents the LLM from fabricating planet/host parameters without first
    # querying NASA Exoplanet Archive or TESS.
    ("planet_radius_re", re.compile(
        rf"\b(?:R(?:_p|p))\s*[=≈~]\s*{_NUM}\s*R(?:_?E(?:arth)?|⊕)", re.I,
    )),
    ("planet_mass_me", re.compile(
        rf"\b(?:M(?:_p|p))\s*[=≈~]\s*{_NUM}\s*M(?:_?E(?:arth)?|⊕)", re.I,
    )),
    ("orbital_period_days", re.compile(
        rf"\b(?:P|orbital\s+period)\s*[=≈~]\s*{_NUM}\s*(?:d|days?)\b", re.I,
    )),
    ("equilibrium_temperature_K", re.compile(
        rf"\bT(?:_eq|eq)\s*[=≈~]\s*{_NUM}\s*K\b", re.I,
    )),
    ("transit_depth_ppm", re.compile(
        rf"\b(?:transit\s+)?depth\s*[=≈~]\s*{_NUM}\s*ppm\b", re.I,
    )),
]

_NUMBER_WORD_DIGITS: dict[str, str] = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9",
}
_NUMBER_WORD_INTS: dict[str, int] = {
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_NUMBER_WORD_TOKEN = (
    r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|"
    r"eighty|ninety)"
)
_SPELLED_NUMBER_PATTERN = re.compile(
    rf"\b(?:mean|average|avg|std|standard\s+deviation|sigma|period|"
    rf"distance|redshift|age|mass|radius|ratio|depth|rms|chi[-\s]?squared?)"
    rf"\s*(?:is|was|of|at|=|≈|~|:)?\s+"
    rf"({_NUMBER_WORD_TOKEN}(?:[-\s]{_NUMBER_WORD_TOKEN})?"
    rf"(?:\s+point\s+{_NUMBER_WORD_TOKEN}(?:\s+{_NUMBER_WORD_TOKEN})*)?)\b",
    re.I,
)


def _spelled_number_to_float(raw: str) -> float | None:
    """Convert a simple English number phrase to float; used only as a claim-extraction fallback."""
    tokens = re.sub(r"[-_]", " ", raw.lower()).split()
    if not tokens:
        return None
    if "point" in tokens:
        idx = tokens.index("point")
        left_tokens = tokens[:idx]
        right_tokens = tokens[idx + 1:]
        if not right_tokens or any(tok not in _NUMBER_WORD_DIGITS for tok in right_tokens):
            return None
        left = _spelled_integer_to_int(left_tokens) if left_tokens else 0
        if left is None:
            return None
        return float(f"{left}.{''.join(_NUMBER_WORD_DIGITS[tok] for tok in right_tokens)}")
    integer = _spelled_integer_to_int(tokens)
    return float(integer) if integer is not None else None


def _spelled_integer_to_int(tokens: list[str]) -> int | None:
    if not tokens:
        return 0
    if any(tok not in _NUMBER_WORD_INTS for tok in tokens):
        return None
    total = 0
    for tok in tokens:
        total += _NUMBER_WORD_INTS[tok]
    return total


@dataclass
class Claim:
    label: str
    raw: str               # the literal span captured from the reply
    value: float           # parsed numeric value
    start: int             # character offset in the reply
    end: int


@dataclass
class ValidationResult:
    ok: bool
    claims: list[Claim] = field(default_factory=list)
    uncited: list[Claim] = field(default_factory=list)
    # F1.5: snapshot of the numeric universe harvested from tool_results
    # so the block message can show the user what tools actually produced.
    universe_sample: list[float] = field(default_factory=list)
    universe_size: int = 0
    strict_mode: bool = False
    # Audit A6: the full admissible universe and the tolerance the check used,
    # so a blocked draft is redacted against the same evidence.  The defaults
    # (empty universe, strict tolerance) redact every number.
    universe_values: frozenset[float] = frozenset()
    effective_tolerance: float = 0.001

    def describe(self) -> str:
        """Human-readable summary used for the LLM regeneration prompt."""
        if not self.uncited:
            return "All numeric claims are supported by tool results."
        lines = [
            f"- {c.label} = {c.value} (phrase: \"{c.raw}\")"
            for c in self.uncited
        ]
        universe_note = (
            f"Tools returned {self.universe_size} distinct numeric values this turn"
            + (f" (sample: {self.universe_sample[:20]})" if self.universe_sample else " (empty)")
        )
        strict_note = (
            "\n\n[Strict mode is ON — tolerance tightened to 0.1% because the "
            "tool-result universe was thin (<10 entries).]"
            if self.strict_mode else ""
        )
        return (
            "The following numeric claims are NOT supported by admissible "
            "current-turn tool evidence and must be removed or replaced with "
            "'not determined by my tools':\n" + "\n".join(lines)
            + "\n\n" + universe_note + strict_note
        )


@dataclass
class CitationViolation:
    kind: str
    match_text: str
    line_number: int


_UNSUPPORTED_NARRATIVE_PATTERNS: list[tuple[str, re.Pattern]] = [
    (
        "literature_fallback",
        re.compile(
            r"\b(?:literature\s+values?|from\s+the\s+literature|"
            r"typical\s+(?:for|of|from)\s+[^.\n;:()]{0,80}literature|"
            r"(?:known|textbook)\s+values?)\b",
            re.I,
        ),
    ),
    (
        "unsupported_history",
        re.compile(
            r"\b(?:Goodricke|prototype\s+Classical\s+Cepheid|"
            r"monitored\s+for\s+[^.\n;:()]{0,40}(?:years?|centur(?:y|ies))|"
            r"(?:monitored|observed|known|studied|tracked|discovered|discovery)"
            r"[^.\n;:()]{0,80}\bsince\s+\d{4}|"
            r"\bsince\s+\d{4}[^.\n;:()]{0,80}\b(?:discovery|Goodricke|observations?|monitoring)|"
            r"stability\s+over\s+centur(?:y|ies)|remarkable\s+stability\s+over\s+centur(?:y|ies))\b",
            re.I,
        ),
    ),
    (
        "unsupported_period_change",
        re.compile(
            r"\b(?:dP\s*/\s*dt|period\s+(?:change|derivative)|"
            r"evolutionary\s+change|expected\s+evolutionary\s+change|"
            r"stability\s+over\s+centur(?:y|ies)|day\s*/\s*day|"
            r"sec(?:ond)?s?\s*/\s*yr)\b",
            re.I,
        ),
    ),
    (
        "unsupported_line_property_relation",
        re.compile(
            r"\b(?:(?:log\s*)?L\s*\[?\s*C\s*II\s*\]?|L_?CII|LCII|"
            r"line\s+luminosit(?:y|ies))[^.\n;:()]{0,120}"
            r"(?:FWHM|line\s+width|velocity\s+dispersion|relation|correlation)\b|"
            r"\b(?:FWHM|line\s+width|velocity\s+dispersion)[^.\n;:()]{0,120}"
            r"(?:(?:log\s*)?L\s*\[?\s*C\s*II\s*\]?|L_?CII|LCII|"
            r"line\s+luminosit(?:y|ies))\b",
            re.I,
        ),
    ),
    (
        "unsupported_line_property_relation",
        re.compile(
            r"\b(?:typically|generally|usually|commonly|often)[^.\n;:()]{0,80}"
            r"(?:range|ranges|span|spans|between)[^.\n;:()]{0,140}"
            r"(?:L\s*\[?\s*C\s*II\s*\]?|L_?CII|LCII|"
            r"line\s+luminosit(?:y|ies)|FWHM|line\s+width|velocity\s+width|"
            r"L☉|L_sun|km\s*/?\s*s|km\s*s-?1)|"
            r"\b(?:L\s*\[?\s*C\s*II\s*\]?|L_?CII|LCII|line\s+luminosit(?:y|ies)|"
            r"FWHM|line\s+width|velocity\s+width)[^.\n;:()]{0,100}"
            r"(?:typically|generally|usually|commonly|often)[^.\n;:()]{0,80}"
            r"(?:range|ranges|span|spans|between)\b",
            re.I,
        ),
    ),
    (
        "unsupported_bao_bin_anomaly",
        re.compile(
            r"\b(?:DESI|BAO|LRG)[^.\n;:()]{0,120}"
            r"(?:z_?eff|z\s*=|redshift)[^.\n;:()]{0,40}"
            r"(?:0\.51|0\.510|0\.5)[^.\n;:()]{0,160}"
            r"(?:tension|outlier|anomal(?:y|ous)|deviation|pull|high|low)\b|"
            r"\b(?:tension|outlier|anomal(?:y|ous)|deviation|pull)[^.\n;:()]{0,120}"
            r"(?:DESI|BAO|LRG)[^.\n;:()]{0,120}"
            r"(?:z_?eff|z\s*=|redshift)[^.\n;:()]{0,40}(?:0\.51|0\.510|0\.5)\b",
            re.I,
        ),
    ),
]


def _strip_markdown_code(text: str) -> str:
    """Strip markdown code blocks before extracting prose numeric claims.

    Tool schema / help replies often contain parameter defaults like ``limit: 24``
    or SQL examples. These are interface metadata, not astronomical conclusions,
    and must not enter the zero-fabrication gate.

    2026-07-03: delegates to ``_strip_markdown_code_with_map`` so the two can
    never drift. Gates that report line numbers or slice sentence/line context
    must call the ``_with_map`` variant directly and translate match offsets
    back to the original reply — slicing the original text with a stripped
    offset was the code-block offset bug that disarmed the
    full_likelihood_overclaim gate.
    """
    stripped, _ = _strip_markdown_code_with_map(text)
    return stripped


def _strip_thousands_separators(text: str) -> str:
    """Normalize thousands separators (1,234 -> 1234) so the numeric matcher
    captures the whole value instead of splitting on the comma. Only a comma
    between a digit and exactly three trailing digits is removed, so list
    separators like "ra, dec" or "1, 2, 3" stay untouched."""
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"(\d),(\d{3})(?=\D|$)", r"\1\2", text)
    return text


# P0-b (2026-05-26): the model and astronomers routinely write large / small
# magnitudes as "A × 10^B" / "A x 10^B" / "A·10**B" / "A × 10⁸" (superscript)
# rather than the "AeB" form `_NUM` understands.  Without this, a claim like
# "3.5 × 10^8 M_sun" is parsed by the mass_solar pattern as the bare exponent
# digit (8), so the real value 3.5e8 escapes the numeric gate entirely.  The
# module docstring already promised "1.2 × 10^-3" support; this implements it.
# We rewrite the power-of-ten form into equivalent e-notation so every
# existing pattern keeps working unchanged.  Pure e-notation (1.2e-3) is
# already handled by `_NUM` and is left untouched.
_SUPERSCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_SCI_SUPERSCRIPT = re.compile(r"10\s*([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)")
_SCI_PRODUCT_SIGNS = frozenset("×✕⨯xX·∙⋅*")
# bare 10^exp with an implicit mantissa of 1 ("~10^8 M_sun")
_SCI_BARE_POWER = re.compile(r"(?<![\d.eE])10\s*(?:\^|\*\*)\s*([-+]?\d+)")


def _match_sci_mantissa_power(
    text: str,
    start: int,
) -> tuple[int, str, str] | None:
    """Parse ``mantissa × 10^exponent`` at ``start`` without backtracking.

    This deliberately mirrors the former regex grammar while scanning each
    component once.  The left boundary prevents a match from starting inside
    a longer decimal, just like the old negative lookbehind.
    """
    size = len(text)
    if start >= size or (
        start > 0
        and (text[start - 1].isdecimal() or text[start - 1] == ".")
    ):
        return None

    index = start
    if text[index] in "+-":
        index += 1
    integer_start = index
    while index < size and text[index].isdecimal():
        index += 1
    if index == integer_start:
        return None

    if index < size and text[index] == ".":
        fraction_start = index + 1
        fraction_end = fraction_start
        while fraction_end < size and text[fraction_end].isdecimal():
            fraction_end += 1
        if fraction_end > fraction_start:
            index = fraction_end
    mantissa_end = index

    while index < size and text[index].isspace():
        index += 1
    if index >= size or text[index] not in _SCI_PRODUCT_SIGNS:
        return None
    index += 1

    while index < size and text[index].isspace():
        index += 1
    if not text.startswith("10", index):
        return None
    index += 2

    while index < size and text[index].isspace():
        index += 1
    if index < size and text[index] == "^":
        index += 1
    elif text.startswith("**", index):
        index += 2
    else:
        return None

    while index < size and text[index].isspace():
        index += 1
    exponent_start = index
    if index < size and text[index] in "+-":
        index += 1
    exponent_digits = index
    while index < size and text[index].isdecimal():
        index += 1
    if index == exponent_digits:
        return None

    return index, text[start:mantissa_end], text[exponent_start:index]


def _replace_sci_mantissa_power_with_map(
    text: str,
    bmap: list[int] | None = None,
) -> tuple[str, list[int]]:
    """Normalize mantissa powers in one pass while preserving source offsets."""
    if bmap is not None and len(bmap) != len(text) + 1:
        raise ValueError("boundary map length must equal len(text) + 1")

    out_chars: list[str] = []
    out_map: list[int] = []
    index = 0
    while index < len(text):
        parsed = _match_sci_mantissa_power(text, index)
        if parsed is None:
            out_chars.append(text[index])
            if bmap is not None:
                out_map.append(bmap[index])
            index += 1
            continue

        end, mantissa, exponent = parsed
        replacement = f"{mantissa}e{exponent}"
        out_chars.append(replacement)
        if bmap is not None:
            out_map.extend([bmap[index]] * len(replacement))
        index = end

    if bmap is not None:
        out_map.append(bmap[len(text)])
    return "".join(out_chars), out_map


def _normalize_sci_notation(text: str) -> str:
    """Rewrite power-of-ten notation into e-notation that ``_NUM`` understands.

    ``3.5 × 10^8`` / ``3.5 x 10^8`` / ``3.5·10**8`` / ``3.5 × 10⁸`` all become
    ``3.5e8``; a bare ``10^8`` / ``10⁸`` becomes ``1e8``.  Pure ``e``-notation
    (``1.2e-3``) is already understood by ``_NUM`` and is left untouched.
    """
    # 1) superscript exponent → caret form: "10⁻³" → "10^-3"
    text = _SCI_SUPERSCRIPT.sub(
        lambda m: "10^" + m.group(1).translate(_SUPERSCRIPT_DIGITS), text
    )
    # 2) mantissa × 10^exp → mantissa e exp.  A single-pass parser avoids
    # polynomial regex backtracking on long user-provided digit runs.
    text, _ = _replace_sci_mantissa_power_with_map(text)
    # 3) leftover bare 10^exp → 1e exp
    text = _SCI_BARE_POWER.sub(r"1e\1", text)
    return text


def _apply_regex_with_map(
    text: str, bmap: list[int], pattern: re.Pattern, repl_fn: Any
) -> tuple[str, list[int]]:
    """Apply one regex substitution while maintaining a boundary index map.

    `bmap` has length ``len(text) + 1``; ``bmap[i]`` is the offset in the
    ORIGINAL reply that boundary ``i`` of the current `text` corresponds to.
    We return the new text and an updated boundary map so a span found in the
    fully-transformed text can be translated back to the original reply's
    character offsets (which the redaction / line-number helpers slice).

    Each replaced span collapses to its replacement string: the replacement's
    left boundary keeps the match-start original offset and its right boundary
    keeps the match-end original offset, so redacting ``[orig_start, orig_end)``
    covers exactly the original characters the claim was extracted from.
    """
    out_chars: list[str] = []
    out_map: list[int] = []
    pos = 0
    for m in pattern.finditer(text):
        # Copy the untouched run before this match (identity boundaries).
        for i in range(pos, m.start()):
            out_map.append(bmap[i])
            out_chars.append(text[i])
        replacement = repl_fn(m)
        if replacement:
            # Left boundary → original match-start; any interior boundaries
            # also pin to match-start; the trailing char's right boundary is
            # supplied by the next appended boundary (match-end) below.
            for _ in replacement:
                out_map.append(bmap[m.start()])
            out_chars.append(replacement)
        pos = m.end()
    for i in range(pos, len(text)):
        out_map.append(bmap[i])
        out_chars.append(text[i])
    out_map.append(bmap[len(text)])  # final right boundary
    return "".join(out_chars), out_map


# Audit A1: typographic variants that used to hide a number or a parameter
# name from the claim patterns.  The table is strictly one-to-one so it needs
# no boundary-map bookkeeping.
_CLAIM_CHAR_TRANSLATION: dict[int, str] = {
    0x2212: "-",  # minus sign (B15)
    0x2010: "-", 0x2011: "-",  # hyphen, non-breaking hyphen ("4.2‑σ")
    0x00A0: " ", 0x2002: " ", 0x2003: " ", 0x2004: " ", 0x2005: " ",
    0x2006: " ", 0x2007: " ", 0x2008: " ", 0x2009: " ", 0x200A: " ",
    0x202F: " ", 0x205F: " ",
    0xFF0E: ".", 0xFF1D: "=", 0xFF0D: "-", 0xFF0B: "+",
    ord("$"): " ",
}
for _digit_base in (0xFF10, 0x0660, 0x06F0, 0x0966, 0x1D7CE, 0x1D7D8, 0x1D7E2, 0x1D7EC, 0x1D7F6):
    for _digit in range(10):
        _CLAIM_CHAR_TRANSLATION[_digit_base + _digit] = str(_digit)
# An en/em dash directly before a digit, and not after a digit/letter, is a
# typographic minus ("w0 = –0.83"); "66.9–67.9" stays a range.
_DASH_MINUS_RE = re.compile(r"(?<![0-9A-Za-z)\]}%°])[–—](?=\.?\d)")
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_CODE_LANGUAGE_TAGS: frozenset[str] = frozenset({
    "python", "py", "python3", "json", "sql", "adql", "bash", "sh", "shell",
    "zsh", "yaml", "yml", "toml", "ini", "javascript", "js", "typescript",
    "ts", "r", "julia", "c", "cpp", "java", "go", "rust", "html", "xml",
    "css", "diff", "dockerfile", "makefile", "ipython", "pycon",
})
# Call / JSON / SQL / assignment-to-call shapes: interface text, not results.
_CODE_SHAPE_RE = re.compile(
    r"[A-Za-z_][\w.]*\(|[{}\[\]]|\"[ \t]*:|==|:=|->|=>|;[ \t]*$"
    r"|\b(?:SELECT|FROM|WHERE|import|def|return|print|lambda|class)\b"
)
_CODE_RESULT_SIGMA_RE = re.compile(rf"{_NUM}[ \t]*-?[ \t]*\\?(?:σ|sigma)\b", re.I)
_CODE_BARE_VALUE_RE = re.compile(
    r"[ \t]*[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
    r"(?:[ \t]*[A-Za-zμ%°/^⁻¹²\-][A-Za-z0-9μ%°/^⁻¹²\- ]{0,20})?[ \t]*"
)
_CODE_TRAILING_ASIDE_RE = re.compile(r"[ \t]*\([^()\d][^()]{0,30}\)[ \t]*$")
# Round-1 review item 3: the renderer shows a link as its text and "_x_" as
# emphasis, so the validator must read "[73.04](url)" and "_73.04_" as 73.04.
_MARKDOWN_LINK_RE = re.compile(
    r"!?\[([^\[\]\n]{1,120})\]\((?:[^()\s]|\([^()\s]*\)){0,400}(?:[ \t]+\"[^\"\n]*\")?\)"
)
_UNDERSCORE_EMPHASIS_RE = re.compile(
    r"(?<![\w\\])_(?=[^\s_])((?:[^_\n]|(?<=\w)_(?=\w)){1,120}?)(?<=[^\s_])_(?!\w)"
)
_HTML_TAG_RE = re.compile(r"<(/?)(sub|sup|b|i|em|strong|span|u|small|code|br)\b[^<>\n]{0,80}>", re.I)
_LATEX_FONT_COMMAND_RE = re.compile(
    r"\\(?:mathrm|textrm|text|rm|mathit|mathbf|textbf|bf|it|mathcal|mathsf|"
    r"operatorname|boldsymbol|displaystyle|left|right)(?![A-Za-z])"
)
_LATEX_SPACING_RE = re.compile(r"\\[,;:! ]|\\q?quad(?![A-Za-z])")
_LATEX_SYMBOL_COMMANDS: dict[str, str] = {
    "approx": "≈", "simeq": "≈", "sim": "≈", "cong": "≈", "equiv": "=",
    "pm": "±", "times": "×", "cdot": "×",
}
_LATEX_SYMBOL_COMMAND_RE = re.compile(
    r"\\(" + "|".join(_LATEX_SYMBOL_COMMANDS) + r")(?![A-Za-z])"
)
# Only powers of ten: "10^{-9}" → "10^-9" for the sci-notation rewrite.  Unit
# exponents ("Mpc^{-1}") stay braced so they never read as a signed number.
_LATEX_BRACED_EXPONENT_RE = re.compile(r"(?<=10)(?<![\d.]10)\^\{[ \t]*([-+]?\d+)[ \t]*\}")
_SUBSCRIPT_TRANSLATION = str.maketrans("₀₁₂₃₄₅₆₇₈₉ₐₑₕₖₗₘₙₒₛₜₓ", "0123456789aehklmnostx")
_SUBSCRIPT_RUN_RE = re.compile("[₀₁₂₃₄₅₆₇₈₉ₐₑₕₖₗₘₙₒₛₜₓ]+")
_BOLD_MARKER_RE = re.compile(r"(?<!\d)\*\*|\*\*(?!\d)|(?<![A-Za-z0-9])__(?=\S)|(?<=\S)__(?![A-Za-z0-9])")
_ITALIC_MARKER_RE = re.compile(r"(?<![\w*\\])\*(?=[^\s*])|(?<=[^\s*])\*(?![\w*(])")


def _code_text_is_result_like(segment: str) -> bool:
    """True when "code" formatting wraps a stated result, not interface text.

    Tool schemas, SQL and call snippets stay stripped (they are metadata, not
    conclusions).  A span such as ``H0 = 67.4 ± 0.5`` or ``5.0 sigma`` is a
    result written in code font and must reach the claim patterns.
    """

    if not any(ch.isdigit() for ch in segment):
        return False
    # Round-1 review item 3: "`73.04;`", "`{73.04}`", "`73.04 km/s/Mpc
    # (SH0ES)`" are a value in code font, not a call or a schema.
    core = _CODE_TRAILING_ASIDE_RE.sub("", segment.strip()).strip("{}[]();, \t")
    if core and _CODE_BARE_VALUE_RE.fullmatch(core):
        return True
    if _CODE_SHAPE_RE.search(segment):
        return False
    if _UNCERTAINTY_SEPARATOR_RE.search(segment) or _CODE_RESULT_SIGMA_RE.search(segment):
        return True
    if _CODE_BARE_VALUE_RE.fullmatch(segment):
        return True
    return any(pattern.search(segment) for _label, pattern, _needs in _PARAMETER_ALIASES)


def _expose_result_like_code(text: str) -> str:
    """Blank the code markers around result-like code, one char for one char.

    Length-preserving, so the caller's boundary map stays valid.  Everything
    still wrapped in code markers afterwards is stripped as before.
    """

    chars = list(text)

    def blank(start: int, end: int) -> None:
        for index in range(start, end):
            if chars[index] != "\n":
                chars[index] = " "

    fenced_spans: list[tuple[int, int]] = []
    for block in _FENCED_CODE_RE.finditer(text):
        fenced_spans.append(block.span())
        body_start = block.start() + 3
        body_end = block.end() - 3
        first_newline = text.find("\n", body_start, body_end)
        if first_newline < 0:
            tag, content_start = "", body_start
        else:
            tag, content_start = text[body_start:first_newline].strip().lower(), first_newline + 1
        if tag in _CODE_LANGUAGE_TAGS:
            continue
        line_spans: list[tuple[int, int]] = []
        cursor = content_start
        for line in text[content_start:body_end].split("\n"):
            line_spans.append((cursor, cursor + len(line)))
            cursor += len(line) + 1
        if not any(_code_text_is_result_like(text[a:b]) for a, b in line_spans):
            continue
        blank(block.start(), content_start)
        blank(body_end, block.end())
        for a, b in line_spans:
            if not _code_text_is_result_like(text[a:b]):
                blank(a, b)
    for span in _INLINE_CODE_RE.finditer(text):
        if any(span.start() < end and span.end() > start for start, end in fenced_spans):
            continue
        if _code_text_is_result_like(text[span.start() + 1:span.end() - 1]):
            chars[span.start()] = " "
            chars[span.end() - 1] = " "
    return "".join(chars)


def _expose_link_and_emphasis_text(text: str) -> str:
    """Blank link targets and underscore emphasis markers, one char for one."""

    def link(match: re.Match[str]) -> str:
        label_start = match.start(1) - match.start()
        label_end = match.end(1) - match.start()
        whole = match.group(0)
        return " " * label_start + whole[label_start:label_end] + " " * (len(whole) - label_end)

    text = _MARKDOWN_LINK_RE.sub(link, text)
    return _UNDERSCORE_EMPHASIS_RE.sub(lambda m: " " + m.group(1) + " ", text)


def _html_tag_replacement(match: re.Match[str]) -> str:
    closing, name = match.group(1), match.group(2).lower()
    if name == "sub":
        return "" if closing else "_"
    if name == "sup":
        return "" if closing else "^"
    return " " if name == "br" else ""


_HTML_CHAR_REFERENCE_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")


def _decode_char_reference(match: re.Match[str]) -> str:
    """Decode one HTML character reference for claim extraction.

    "&amp;", "&lt;" and "&gt;" (in any spelling) escape markup characters and
    never form part of a number; they stay as written so replies that use
    them validate exactly as before.  An unknown name stays as written too.
    """

    decoded = html.unescape(match.group(0))
    if decoded == match.group(0) or len(decoded) != 1 or decoded in "&<>":
        return match.group(0)
    return decoded


def _transform_for_claims(text: str) -> tuple[str, list[int]]:
    """Run the claim-extraction text transforms, tracking original offsets.

    Returns ``(transformed_text, bmap)`` where ``bmap[i]`` maps a boundary in
    the transformed text back to the corresponding offset in the input `text`.
    Mirrors the transform pipeline previously inlined in ``extract_claims``
    (``−``→``-``, strip code blocks/spans, strip thousands separators, then the
    three sci-notation rewrites) so matching behaviour is unchanged, but lets a
    matched span be mapped to the original reply for redaction / line numbers.
    """
    # B15: U+2212 → ASCII '-' is length-preserving (single code point each),
    # so it maps 1:1 and needs no map adjustment.  Audit A1 adds the other
    # one-to-one typographic variants (thin/non-breaking spaces, non-ASCII
    # digits, ``$`` math delimiters, dash-as-minus).
    # HTML character references ("&#55;&#51;.&#48;&#52;" is "73.04" in any
    # Markdown viewer) are decoded first, so the folds below see the digits.
    bmap = list(range(len(text) + 1))
    text, bmap = _apply_regex_with_map(text, bmap, _HTML_CHAR_REFERENCE_RE, _decode_char_reference)
    text = text.translate(_CLAIM_CHAR_TRANSLATION)
    text = _DASH_MINUS_RE.sub("-", text)
    # Zero-width characters split a number without being visible ("67\u200b.4").
    text, bmap = _apply_regex_with_map(text, bmap, _ZERO_WIDTH_RE, lambda m: "")
    # Results written in code font are claims; expose them before stripping.
    text = _expose_result_like_code(text)
    text = _expose_link_and_emphasis_text(text)
    # _strip_markdown_code: code blocks then inline code spans → single space.
    text, bmap = _apply_regex_with_map(
        text, bmap, _FENCED_CODE_RE, lambda m: " "
    )
    text, bmap = _apply_regex_with_map(
        text, bmap, _INLINE_CODE_RE, lambda m: " "
    )
    # Markup around parameter names and values: HTML sub/sup/bold tags, LaTeX
    # font and spacing commands, Unicode subscripts ("H₀" → "H_0").
    text, bmap = _apply_regex_with_map(text, bmap, _HTML_TAG_RE, _html_tag_replacement)
    text, bmap = _apply_regex_with_map(text, bmap, _LATEX_FONT_COMMAND_RE, lambda m: "")
    text, bmap = _apply_regex_with_map(text, bmap, _LATEX_SPACING_RE, lambda m: " ")
    text, bmap = _apply_regex_with_map(
        text, bmap, _LATEX_SYMBOL_COMMAND_RE,
        lambda m: _LATEX_SYMBOL_COMMANDS[m.group(1)],
    )
    text, bmap = _apply_regex_with_map(
        text, bmap, _LATEX_BRACED_EXPONENT_RE, lambda m: f"^{m.group(1)}"
    )
    text, bmap = _apply_regex_with_map(
        text, bmap, _SUBSCRIPT_RUN_RE,
        lambda m: "_" + m.group(0).translate(_SUBSCRIPT_TRANSLATION),
    )
    # _strip_thousands_separators: "1,234" → "1234" (repeat to chain groups).
    prev = None
    while prev != text:
        prev = text
        text, bmap = _apply_regex_with_map(
            text, bmap, re.compile(r"(\d),(\d{3})(?=\D|$)"),
            lambda m: m.group(1) + m.group(2),
        )
    # _normalize_sci_notation steps 1-3.
    text, bmap = _apply_regex_with_map(
        text, bmap, _SCI_SUPERSCRIPT,
        lambda m: "10^" + m.group(1).translate(_SUPERSCRIPT_DIGITS),
    )
    text, bmap = _replace_sci_mantissa_power_with_map(text, bmap)
    text, bmap = _apply_regex_with_map(
        text, bmap, _SCI_BARE_POWER, lambda m: f"1e{m.group(1)}"
    )
    # Markdown emphasis markers ("**H0**: 67.4", "H0 = *67.4*"), after the
    # power-of-ten rewrite so "10**8" is never mistaken for bold.
    text, bmap = _apply_regex_with_map(text, bmap, _BOLD_MARKER_RE, lambda m: "")
    text, bmap = _apply_regex_with_map(text, bmap, _ITALIC_MARKER_RE, lambda m: "")
    return text, bmap


def _strip_markdown_code_with_map(text: str) -> tuple[str, list[int]]:
    """``_strip_markdown_code`` plus a boundary map back to the input text.

    Gates that regex over the code-stripped reply but report user-facing line
    numbers (or slice sentence/line context) must translate match offsets back
    to the original reply: a multi-line code block collapses to one space, so
    a raw stripped offset points EARLIER in the reply — context slices can
    land inside the code block (feeding code tokens like ``not``/``requires``
    to a non-claim qualifier check and disarming the gate) and "(line N)"
    pointers drift. Reuses the B15 boundary-map machinery; the two regexes and
    replacements mirror ``_strip_markdown_code`` exactly so matching behaviour
    is unchanged.
    """
    bmap = list(range(len(text) + 1))
    text, bmap = _apply_regex_with_map(
        text, bmap, re.compile(r"```.*?```", re.DOTALL), lambda m: " "
    )
    text, bmap = _apply_regex_with_map(
        text, bmap, re.compile(r"`[^`\n]*`"), lambda m: " "
    )
    return text, bmap


def _sentence_context_for_span(text: str, start: int, end: int) -> str:
    """Return the sentence-like region containing ``[start, end)``.

    Sentence breaks require terminal punctuation followed by whitespace (or a
    newline), so decimal points inside the uncertainty pair are not mistaken
    for boundaries.  This is intentionally local: an untrusted marker in a
    neighbouring sentence must not taint a current-tool result.
    """
    context_start = 0
    for boundary in _SENTENCE_BREAK_RE.finditer(text, 0, start):
        context_start = boundary.end()
    next_boundary = _SENTENCE_BREAK_RE.search(text, end)
    context_end = next_boundary.start() if next_boundary else len(text)
    return text[context_start:context_end]


def _sigma_is_interval_marker(text: str, claim: Claim) -> bool:
    """True when ``Nσ`` labels uncertainty coverage, not significance.

    A bare ``1σ`` beside a parameter error bar is conventional interval
    notation.  Treating it as an independent detection significance creates a
    false unsupported claim.  Explicit detection/significance/tension cues
    remain authoritative and keep the ordinary significance claim.

    Fail closed on the value itself: cue word lists are never complete
    ("posteriors conflict at 4.6σ" once slipped through on the strength of a
    nearby "posterior"), so only the conventional 1σ/2σ/3σ coverage labels
    are ever eligible for this exemption.
    """

    if claim.value not in _INTERVAL_COVERAGE_SIGMA_LEVELS:
        return False

    clause, claim_start, claim_end = _claim_clause(text, claim)

    def distance_to_claim(start: int, end: int) -> int:
        if end <= claim_start:
            return claim_start - end
        if start >= claim_end:
            return start - claim_end
        return 0

    def nearest(pattern: re.Pattern[str]) -> int | None:
        distances = [
            distance_to_claim(match.start(), match.end())
            for match in pattern.finditer(clause)
        ]
        return min(distances) if distances else None

    detection_distance = nearest(_SIGMA_DETECTION_CUE_RE)
    interval_distances = [
        distance
        for distance in (
            nearest(_UNCERTAINTY_SEPARATOR_RE),
            nearest(_SIGMA_INTERVAL_CUE_RE),
        )
        if distance is not None
    ]
    interval_distance = min(interval_distances, default=None)
    if interval_distance is None:
        return False
    # Fail closed on a tie: an equally near detection cue means the sigma
    # value still carries a significance interpretation and must be checked.
    return detection_distance is None or interval_distance < detection_distance


# ── Audit A1 (2026-12-03): prose / list / table forms of parameter claims ───
# The regex catalogue above recognises symbolic forms ("H0 = 67.4").  The same
# statement written as prose ("the Hubble constant is 67.4"), with an "of"
# ("an H0 of 67.4"), as a bold label, inside a Markdown table, or with
# typographic variants used to yield no claim at all, so the reply skipped the
# evidence check.  The helpers below normalise those spellings and route the
# value through the SAME labels the symbolic patterns use.

_ALIAS_BEFORE = r"(?<![A-Za-z0-9_\\])"
_ALIAS_AFTER = r"(?![A-Za-z0-9_])"
_OMEGA_SYMBOL = r"(?:\\?[Oo]mega|Ω)"
_H2_SUFFIX = r"[ \t]*h[ \t]*(?:\^?\{?2\}?|²)"
_RD_SYMBOL = r"r_?(?:\{[ \t]*(?:d|drag)[ \t]*\}|(?:d|drag))"
_CHI2_SYMBOL = r"(?:χ[ \t]*(?:²|\^?[ \t]*2)|chi(?:[-\s]*(?:squared?|square)|[ \t]*\^?[ \t]*2|2))"


def _alias_subscript(body: str) -> str:
    # "_0", "0", "_{0}", "{ 0 }" — spaces only inside braces, so "w 0.3" is
    # never read as "w0" followed by ".3".
    return rf"_?(?:\{{[ \t]*(?:{body})[ \t]*\}}|(?:{body}))"


_SUB_NU = _alias_subscript(r"\\?nu|ν")
_SUB_LAMBDA = _alias_subscript(r"\\?Lambda|Λ|L|DE|de")
_SUB_MATTER = _alias_subscript(r"m|M|matter|m,[ \t]*0|m0")
_SUB_RS = _alias_subscript(r"s|\*|star")

# (label, alias regex, flags, connector level).  Earlier entries win when two
# aliases overlap ("Omega_b h^2" before "Omega_b", "w0" before bare "w").
# Connector level 0 accepts "H0 67.4"; level 1 (short symbols) needs a copula,
# "=" or "(" before the value; level 2 (single letters) needs "=", "≈" or ":".
_ALIAS_ANY, _ALIAS_NEEDS_CONNECTOR, _ALIAS_NEEDS_SYMBOL = 0, 1, 2
_PARAMETER_ALIAS_SPECS: tuple[tuple[str, str, int, int], ...] = (
    (
        "cosmology_bao_ratio",
        rf"D{_alias_subscript('M|H|V|A')}(?:[ \t]*\([ \t]*z[^()\n]{{0,24}}\))?"
        rf"[ \t]*/[ \t]*r{_alias_subscript('d|s|drag')}"
        rf"|r{_alias_subscript('d|s|drag')}[ \t]*/[ \t]*D{_alias_subscript('V')}",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_h0rd",
        rf"[Hh]{_alias_subscript('0')}[ \t]*(?:[*·×⋅][ \t]*)?{_RD_SYMBOL}"
        rf"|{_RD_SYMBOL}[ \t]*(?:[*·×⋅][ \t]*)?[Hh]{_alias_subscript('0')}|H0_?rd",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_rdh",
        rf"{_RD_SYMBOL}[ \t]*(?:[*·×⋅][ \t]*)?h|h[ \t]*(?:[*·×⋅][ \t]*)?{_RD_SYMBOL}",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_fsigma8",
        rf"f[ \t]*(?:\\?sigma|σ){_alias_subscript('8')}|fs8|fsigma8",
        re.I,
        _ALIAS_ANY,
    ),
    (
        "cosmology_ommh2",
        rf"(?:{_OMEGA_SYMBOL}|ω){_alias_subscript('m|M')}{_H2_SUFFIX}"
        rf"|omegamh2|ommh2|ω{_alias_subscript('m')}",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_omch2",
        rf"(?:{_OMEGA_SYMBOL}|ω){_alias_subscript('c|cdm|CDM|dm|DM')}{_H2_SUFFIX}"
        rf"|omch2|omegach2|ω{_alias_subscript('c|cdm')}",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_ombh2",
        rf"(?:{_OMEGA_SYMBOL}|ω){_alias_subscript('b')}{_H2_SUFFIX}"
        rf"|ombh2|omegabh2|ω{_alias_subscript('b')}"
        r"|(?i:physical[ \t]+baryon[ \t]+density(?:[ \t]+parameter)?)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_as_log",
        rf"\\?(?:ln|log)[ \t]*\(?[ \t]*(?:10\^?\{{?10\}}?|1e10)[ \t]*A{_alias_subscript('s')}[ \t]*\)?",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_as",
        r"A_(?:\{[ \t]*s[ \t]*\}|s)|(?i:(?:primordial[ \t]+)?scalar[ \t]+amplitude)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_mnu",
        rf"(?:Σ|∑|\\?[Ss]um)[ \t]*_?\{{?[ \t]*m{_SUB_NU}[ \t]*\}}?"
        rf"|[mM]{_SUB_NU}|mnu"
        r"|(?i:(?:sum[ \t]+of[ \t]+(?:the[ \t]+)?|total[ \t]+|summed[ \t]+)?"
        r"neutrino[ \t]+mass(?:es)?(?:[ \t]+sum)?)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_neff",
        rf"N{_alias_subscript('eff')}"
        r"|(?i:effective[ \t]+number[ \t]+of[ \t]+(?:relativistic|neutrino)[ \t]+"
        r"(?:species|degrees[ \t]+of[ \t]+freedom))",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_omegak",
        rf"{_OMEGA_SYMBOL}{_alias_subscript('k|K|curv')}|omegak|omk"
        r"|(?i:(?:spatial[ \t]+)?curvature[ \t]+(?:density[ \t]+)?parameter"
        r"|(?:spatial[ \t]+)?curvature[ \t]+density)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_omegal",
        rf"{_OMEGA_SYMBOL}{_SUB_LAMBDA}"
        r"|(?i:dark[-\s]energy[ \t]+(?:density|fraction)(?:[ \t]+parameter)?)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_omegab",
        rf"{_OMEGA_SYMBOL}{_alias_subscript('b')}"
        r"|(?i:baryon(?:ic)?(?:[ \t]+matter)?[ \t]+(?:density|fraction)(?:[ \t]+parameter)?)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_omegac",
        rf"{_OMEGA_SYMBOL}{_alias_subscript('c|cdm|CDM|dm|DM')}"
        r"|(?i:(?:cold[ \t]+)?dark[-\s]matter[ \t]+(?:density|fraction)(?:[ \t]+parameter)?)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_om0",
        rf"{_OMEGA_SYMBOL}{_SUB_MATTER}|[Oo]m0|OmegaM|omegam|ΩM"
        r"|(?i:(?:total[ \t]+|present[-\s]day[ \t]+)?matter[ \t]+(?:density|fraction)"
        r"(?:[ \t]+parameter)?)",
        0,
        _ALIAS_ANY,
    ),
    ("cosmology_sigma8", rf"(?:\\?sigma|σ){_alias_subscript('8')}", re.I, _ALIAS_ANY),
    ("cosmology_s8", rf"S{_alias_subscript('8')}", re.I, _ALIAS_ANY),
    ("cosmology_w0", rf"w{_alias_subscript('0')}", re.I, _ALIAS_ANY),
    ("cosmology_wa", rf"w{_alias_subscript('a')}", re.I, _ALIAS_ANY),
    (
        "cosmology_w",
        rf"w(?:{_alias_subscript('DE|de|X|x')})?"
        r"|(?i:(?:dark[-\s]energy[ \t]+)?equation[-\s]of[-\s]state(?:[ \t]+parameter)?)",
        0,
        _ALIAS_NEEDS_CONNECTOR,
    ),
    (
        "cosmology_h0",
        rf"[Hh]{_alias_subscript('0')}"
        r"|(?i:Hubble(?:['’]s)?(?:[-\s]+Lema[iî]tre)?[ \t]+(?:constant|parameter)(?:[ \t]+today)?"
        r"|present[-\s]day[ \t]+(?:Hubble[ \t]+)?expansion[ \t]+rate"
        # Round-1 review item 1: "the local expansion rate", "the expansion
        # rate today" name the same quantity.
        r"|(?:local|current|present)[ \t]+expansion[ \t]+rate(?:[ \t]+today)?"
        r"|expansion[ \t]+rate[ \t]+today"
        r"|Hubble[ \t]+(?:expansion[ \t]+)?rate(?:[ \t]+today)?)",
        0,
        _ALIAS_ANY,
    ),
    ("cosmology_little_h", r"h", 0, _ALIAS_NEEDS_SYMBOL),
    (
        "cosmology_rd",
        r"r_?(?:\{[ \t]*(?:d|drag|s,[ \t]*d(?:rag)?)[ \t]*\}|(?:d|drag))"
        r"|(?i:(?:comoving[ \t]+)?sound[-\s]horizon(?:[ \t]+(?:scale|size|radius|length))?"
        r"(?:[ \t]+(?:at|of)[ \t]+(?:the[ \t]+)?(?:baryon[-\s]+)?drag(?:[ \t]+epoch)?)?"
        r"|drag[-\s]epoch[ \t]+sound[-\s]horizon)",
        0,
        _ALIAS_NEEDS_CONNECTOR,
    ),
    ("cosmology_rs", rf"r{_SUB_RS}", 0, _ALIAS_NEEDS_CONNECTOR),
    ("cosmology_mb", r"M_(?:\{[ \t]*B[ \t]*\}|B)", 0, _ALIAS_ANY),
    (
        "cosmology_ns",
        r"n_(?:\{[ \t]*s[ \t]*\}|s)|(?i:(?:scalar|primordial)[ \t]+spectral[ \t]+index|scalar[ \t]+tilt)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_tau",
        rf"(?:\\?tau|τ)(?:{_alias_subscript('reio')})?"
        r"|(?i:reioni[sz]ation[ \t]+optical[ \t]+depth"
        r"|optical[ \t]+depth[ \t]+(?:to|of|at)[ \t]+reioni[sz]ation)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_age",
        r"(?i:age[ \t]+of[ \t]+the[ \t]+universe|cosmic[ \t]+age)|t_(?:\{[ \t]*0[ \t]*\}|0)",
        0,
        _ALIAS_ANY,
    ),
    (
        "cosmology_distance",
        r"D_(?:\{[ \t]*(?:M|H|V|A|L|C)[ \t]*\}|(?:M|H|V|A|L|C))(?:[ \t]*\([ \t]*z[^()\n]{0,24}\))?",
        0,
        _ALIAS_ANY,
    ),
    (
        "model_comparison_stat",
        r"(?:Δ[ \t]*|\\Delta[ \t]*|[Dd]elta[\s_-]*)?(?:AIC|BIC|DIC|WAIC)"
        r"|(?:ln|log)[ \t]*\(?[ \t]*(?:BF|B|K|Z)(?:_\{?[A-Za-z0-9,]{1,8}\}?)?[ \t]*\)?"
        r"|(?i:(?:(?:ln|log)[-\s]+)?Bayes[ \t]+factor"
        r"|(?:log|ln)[-\s]?evidence(?:[ \t]+ratio)?|evidence[ \t]+ratio)",
        0,
        _ALIAS_ANY,
    ),
    (
        "chi_squared",
        rf"(?i:(?:reduced[ \t]+)?{_CHI2_SYMBOL}[ \t]*/[ \t]*(?:dof|d\.o\.f\.?|ν|\\nu|n_?dof)"
        rf"|reduced[ \t]+{_CHI2_SYMBOL})",
        0,
        _ALIAS_ANY,
    ),
)
_PARAMETER_ALIASES: tuple[tuple[str, re.Pattern[str], int], ...] = tuple(
    (label, re.compile(rf"{_ALIAS_BEFORE}(?:{source}){_ALIAS_AFTER}", flags), needs)
    for label, source, flags, needs in _PARAMETER_ALIAS_SPECS
)

# Words that may sit between a parameter name and its value.  Deliberately no
# negation ("not", "never") and no comparator ("below", "<"): a rejected or
# bounded value is not asserted as the parameter's value.
_VALUE_FILLER_RE = re.compile(
    r"(?:"
    # Round-1 review item 1: "H0 → 73.04", "H0 -> 73.04", "H0 — 73.04".
    r"(?P<symbol>[=≈≃≅∼~:→⟶⇒]|->|=>|[—–](?=[ \t]*[-+]?\.?\d))"
    r"|(?P<paren>\((?=[ \t]*[-+]?\.?\d))"
    # A parenthetical that does not open with a number is an aside, e.g. the
    # symbol in "the Hubble constant (H0) is 67.4".
    r"|\((?![ \t]*[-+]?\.?\d)[^()\n]{0,40}\)|\[[^\[\]\d\n]{0,40}\]"
    r"|(?:has|have|had|takes?|took|with)[ \t]+(?:a|an|the)[ \t]+"
    r"(?:(?:best[-\s]?fit|median|mean|central|posterior|inferred|derived)[ \t]+)?"
    r"(?:value|estimate)(?:[ \t]+of)?(?![A-Za-z])"
    r"|(?:comes?|came)[ \t]+out(?![A-Za-z])"
    r"|(?:close|equal)[ \t]+to(?![A-Za-z])"
    r"|(?:is|was|are|were|be|being|been|of|at|to|as|equals?|about|around|"
    r"approximately|approx\.?|roughly|nearly|near|just|now|currently|then|"
    r"measured|estimated|found|inferred|determined|constrained|obtained|"
    r"recovered|reported|derived|fitted|value|values|"
    r"median|mean|central|posterior|best[-\s]?fit|sits|stands|gives|yields|"
    r"reads|becomes|remains|stays)(?![A-Za-z])"
    r")",
    re.I,
)
_SCAN_NUM_RE = re.compile(_NUM)
_ALIAS_SUPERSCRIPT_RE = re.compile(
    r"[ \t]*\^[ \t]*(?:\{[A-Za-z0-9 ,+\-]*[A-Za-z][A-Za-z0-9 ,+\-]*\}|[A-Za-z]{1,12}(?![A-Za-z]))"
)
_SCAN_MAX_FILLERS = 7
_SCAN_GLUED_UNIT_RE = re.compile(r"(?:km|Mpc|Gpc|kpc|Gyr|Myr|meV|eV|mag)(?![A-Za-z])")
# The number right after a parameter name is NOT that parameter's value when
# it is a significance, a percentage, a multiplier, a count or an ordinal.
_SCAN_NOT_A_VALUE_TAIL_RE = re.compile(
    r"[ \t]*[-‐‑]?[ \t]*\\?(?:σ|sigma\b|standard[ \t]+deviations?\b)"
    r"|[ \t]*(?:%|percent\b|per[ \t]+cent\b)"
    r"|[ \t]*(?:×|x\b|times\b|-?fold\b)"
    r"|[ \t]*/[ \t]*\d"
    r"|[ \t]+(?:of[ \t]+(?:the|these|those|our|\d)|models?|data[ \t]*sets?|"
    r"parameters?|chains?|bins?|points?|samples?|steps?|walkers?|runs?|"
    r"probes?|measurements?|surveys?|experiments?|papers?|groups?|ways|"
    r"orders?|different|independent|separate|free|extra|additional|"
    r"redshifts?|tracers?|epochs?)\b",
    re.I,
)
_SCAN_UNIT = (
    r"(?:km[ \t]*(?:/[ \t]*)?s(?:ec)?(?:\^?\{?-1\}?|⁻¹)?[ \t]*(?:/[ \t]*)?Mpc(?:\^?\{?-1\}?|⁻¹)?"
    r"|Mpc(?:[ \t]*/[ \t]*h)?|Gpc|Gyr|meV|eV|mag)"
)
_SCAN_UNIT_THEN_ERROR_RE = re.compile(
    rf"(?:[ \t]*{_SCAN_UNIT})?{_UNCERTAINTY_SEPARATOR}"
    r"([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.I,
)
_SCAN_RANGE_INTRO_RE = re.compile(
    r"(?:(?:lies|ranges?|is|are|falls?|varies)[ \t]+)?"
    r"(?:between|from|in[ \t]+the[ \t]+(?:range|interval)(?:[ \t]+of)?|"
    r"within[ \t]+the[ \t]+range(?:[ \t]+of)?|spans?|spanning)[ \t]+(?:[\[(][ \t]*)?"
    rf"{_NUM}[ \t]*(?:and|to|[-–—,]|\.\.\.?)[ \t]*{_NUM}(?![A-Za-z0-9_])",
    re.I,
)
_SCAN_RANGE_TAIL_RE = re.compile(
    rf"[ \t]*(?:[–—]|-(?=[ \t]*\d)|to\b|\.\.\.?)[ \t]*{_NUM}(?![A-Za-z0-9_])", re.I
)
_SCAN_SPELLED_VALUE_RE = re.compile(
    rf"({_NUMBER_WORD_TOKEN}(?:[-\s]{_NUMBER_WORD_TOKEN})?"
    rf"(?:\s+point\s+{_NUMBER_WORD_TOKEN}(?:\s+{_NUMBER_WORD_TOKEN})*)?)\b",
    re.I,
)
_SCAN_REVERSE_FORM_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_NUM}(?P<unit>[ \t]*{_SCAN_UNIT})?[ \t]+"
    r"(?:(?:is|was|are|were|has[ \t]+been|have[ \t]+been)[ \t]+)?"
    r"(?:(?:obtained|found|measured|inferred|derived|recovered|preferred|favou?red|"
    r"reported|quoted|adopted|assumed|used|estimated|determined)[ \t]+)?"
    r"(?:for|as)[ \t]+"
    r"(?:(?:the|a|an|our|its|their)[ \t]+)?"
    r"(?:(?:value|estimate|measurement)[ \t]+of[ \t]+(?:(?:the|a|an)[ \t]+)?)?"
    r"(?:(?:best[-\s]?fit|median|mean|central|inferred|derived|present[-\s]day)[ \t]+)?$",
    re.I,
)
_SOFT_LABEL_FIDUCIAL_QUALIFIER_RE = re.compile(
    r"(?:fiducial|assumed|adopted|reference|input|fixed)[ \t]+(?:value[ \t]+of[ \t]+)?"
    r"(?:the[ \t]+)?$",
    re.I,
)
_DIMENSIONLESS_HUBBLE_QUALIFIER_RE = re.compile(
    r"(?:dimensionless|reduced|normali[sz]ed)[ \t]+$", re.I
)
# Model-defining constants: "w = -1" is the cosmological constant and
# "Omega_k = 0" is spatial flatness.  Stated without an uncertainty they define
# the model rather than report a measurement.
_DEFINITIONAL_MODEL_VALUES: dict[str, float] = {
    "cosmology_w": -1.0,
    "cosmology_omegak": 0.0,
}
# Labels whose value duplicates may overlap an existing typed claim must not
# start with "cosmology_": the overlap de-duplication prefers that prefix.
_PARAM_RANGE_LABEL = "param_range_endpoint"
_PARAM_TABLE_LABEL = "param_table_value"
_PARAM_LIST_LABEL = "param_list_value"
# "H0, Omega_m and sigma8 are 67.4, 0.315 and 0.811 respectively"
_ALIAS_LIST_SEPARATOR_RE = re.compile(
    r"[ \t]*(?:,[ \t]*(?:and|&)?|and|&|/)[ \t]*(?:the[ \t]+)?", re.I
)
_VALUE_LIST_SEPARATOR_RE = re.compile(r"[ \t]*(?:,[ \t]*(?:and|&)?|;|and|&)[ \t]*", re.I)
_VALUE_LIST_UNIT_RE = re.compile(rf"[ \t]*{_SCAN_UNIT}", re.I)

_SIGMA_EXTRA_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "4.2-sigma", "5-σ", "4.2\sigma"
    re.compile(rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*(?:-[ \t]*\\?|\\)(?:σ|sigma)\b", re.I),
    # "4.2 standard deviations"
    re.compile(rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*-?[ \t]*standard[-\s]+deviations?\b", re.I),
    # Round-1 review item 1: "5.3 s.d.", "5.3 std. dev."
    re.compile(
        rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*-?[ \t]*(?:s\.[ \t]?d\.|std\.?[ \t]*dev(?:iations?|s)?\b)",
        re.I,
    ),
)
_SPELLED_SIGMA_RE = re.compile(
    rf"\b({_NUMBER_WORD_TOKEN}(?:[-\s]{_NUMBER_WORD_TOKEN})?"
    rf"(?:\s+point\s+{_NUMBER_WORD_TOKEN}(?:\s+{_NUMBER_WORD_TOKEN})*)?)"
    r"[-\s]*(?:σ|sigma|standard[-\s]+deviations?)\b",
    re.I,
)


def _scan_number_is_value(text: str, match: re.Match[str], *, via_paren: bool,
                          explicit_symbol: bool) -> bool:
    raw = match.group(1)
    end = match.end()
    if end < len(text):
        nxt = text[end]
        if nxt.isalpha() or nxt == "_":
            if not _SCAN_GLUED_UNIT_RE.match(text, end):
                return False
        elif nxt == "." and end + 1 < len(text) and text[end + 1].isdigit():
            return False
    if _SCAN_NOT_A_VALUE_TAIL_RE.match(text, end):
        return False
    is_integer = raw.lstrip("+-").isdigit()
    if is_integer and not explicit_symbol:
        magnitude = int(raw.lstrip("+-"))
        if len(raw.lstrip("+-")) == 4 and 1900 <= magnitude <= 2100:
            return False  # "(2018)", "H0 2018 release": a year, not a value
        if via_paren and magnitude < 20:
            return False  # "(1)", "(2)": equation / footnote markers
    return True


def _scan_alias_values(
    text: str, pos: int, *, needs_connector: int
) -> list[tuple[str, float, int, int]]:
    """Find the value a parameter name is given, scanning right from ``pos``.

    Returns ``(kind, value, start, end)`` tuples in transformed coordinates;
    ``kind`` is ``central``, ``uncertainty`` or ``range``.
    """

    limit = min(len(text), pos + 120)
    index = pos
    # "the expansion rate (H0) is 67.4": the name closes a parenthetical.
    while index < limit and text[index] in " \t":
        index += 1
    if index < limit and text[index] in ")]":
        index += 1
    # "H_0^{local} = 73.04": a superscript qualifier belongs to the name.
    qualifier = _ALIAS_SUPERSCRIPT_RE.match(text, index)
    if qualifier is not None and qualifier.end() <= limit:
        index = qualifier.end()
    fillers = 0
    via_paren = False
    explicit_symbol = False
    last_was_symbol = False
    while True:
        while index < limit and text[index] in " \t":
            index += 1
        if last_was_symbol and index < limit and text[index] == "\n":
            index += 1
            while index < limit and text[index] in " \t":
                index += 1
        if index >= limit:
            return []
        if (
            needs_connector == _ALIAS_ANY
            or (needs_connector == _ALIAS_NEEDS_CONNECTOR and fillers)
            or (needs_connector == _ALIAS_NEEDS_SYMBOL and explicit_symbol)
        ):
            number = _SCAN_NUM_RE.match(text, index)
            if number is not None:
                if not _scan_number_is_value(
                    text, number, via_paren=via_paren, explicit_symbol=explicit_symbol
                ):
                    # "H0 (68% CL) = 67.4": a parenthetical that opens with a
                    # non-value number is an aside; the value may follow it.
                    close = text.find(")", index, min(limit, index + 40)) if via_paren else -1
                    aside = text[index:close] if close != -1 else "\n"
                    if "\n" in aside or "(" in aside:
                        return []
                    index = close + 1
                    via_paren = False
                    last_was_symbol = False
                    continue
                try:
                    value = float(number.group(1))
                except ValueError:
                    return []
                if not math.isfinite(value):
                    return []
                found = [("central", value, number.start(1), number.end(1))]
                error = _SCAN_UNIT_THEN_ERROR_RE.match(text, number.end(1))
                if error is not None:
                    found.append(
                        ("uncertainty", float(error.group(1)), error.start(1), error.end(1))
                    )
                else:
                    tail = _SCAN_RANGE_TAIL_RE.match(text, number.end(1))
                    if tail is not None and not _SCAN_NOT_A_VALUE_TAIL_RE.match(
                        text, tail.end(1)
                    ):
                        found.append(("range", float(tail.group(1)), tail.start(1), tail.end(1)))
                return found
            spelled = _SCAN_SPELLED_VALUE_RE.match(text, index) if fillers else None
            # A lone number word is ordinary prose ("H0 is one of ..."); only a
            # spelled decimal or a multi-word number states a value.
            if spelled is not None and len(spelled.group(1).replace("-", " ").split()) >= 2:
                value = _spelled_number_to_float(spelled.group(1))
                if value is not None and math.isfinite(value):
                    return [("central", value, spelled.start(1), spelled.end(1))]
        interval = _SCAN_RANGE_INTRO_RE.match(text, index)
        if interval is not None:
            return [
                ("range", float(interval.group(1)), interval.start(1), interval.end(1)),
                ("range", float(interval.group(2)), interval.start(2), interval.end(2)),
            ]
        filler = _VALUE_FILLER_RE.match(text, index)
        if filler is None or fillers >= _SCAN_MAX_FILLERS:
            return []
        fillers += 1
        last_was_symbol = filler.group("symbol") is not None
        explicit_symbol = explicit_symbol or last_was_symbol
        via_paren = filler.group("paren") is not None
        index = filler.end()


def _scan_alias_list_values(
    text: str, pos: int, expected: int
) -> list[tuple[float, int, int, tuple[float, int, int] | None]]:
    """Values listed after a list of parameter names ("... are a, b and c").

    Returns ``(value, start, end, uncertainty)`` per listed number.
    """

    limit = min(len(text), pos + 200)
    index = pos
    while index < limit and text[index] in " \t)]":
        index += 1
    fillers = 0
    explicit_symbol = False
    while True:
        while index < limit and text[index] in " \t([":
            index += 1
        if index >= limit:
            return []
        if fillers and _SCAN_NUM_RE.match(text, index):
            break
        filler = _VALUE_FILLER_RE.match(text, index)
        if filler is None or fillers >= _SCAN_MAX_FILLERS:
            return []
        fillers += 1
        explicit_symbol = explicit_symbol or filler.group("symbol") is not None
        index = filler.end()
    values: list[tuple[float, int, int, tuple[float, int, int] | None]] = []
    while len(values) < expected + 2:
        number = _SCAN_NUM_RE.match(text, index)
        if number is None or not _scan_number_is_value(
            text, number, via_paren=False, explicit_symbol=explicit_symbol
        ):
            break
        value = float(number.group(1))
        if not math.isfinite(value):
            break
        index = number.end(1)
        uncertainty: tuple[float, int, int] | None = None
        error = _SCAN_UNIT_THEN_ERROR_RE.match(text, index)
        if error is not None:
            uncertainty = (float(error.group(1)), error.start(1), error.end(1))
            index = error.end(1)
        unit = _VALUE_LIST_UNIT_RE.match(text, index)
        if unit is not None:
            index = unit.end()
        values.append((value, number.start(1), number.end(1), uncertainty))
        separator = _VALUE_LIST_SEPARATOR_RE.match(text, index)
        if separator is None:
            break
        index = separator.end()
        while index < limit and text[index] in " \t([":
            index += 1
    return values


# ── Round-1 review item 1: fail-closed continuation of the prose scan ────────
# The connector allow-list above cannot enumerate English: "is definitely
# 73.2", "held at 73.04", "exceeds 73", "is not 67.4 but rather 73.04" all
# ended the scan at the first unlisted word and produced no claim.  When the
# strict scan finds nothing, the rest of the clause is searched for a number
# that can be a value of the named parameter.  The checks below only remove
# numbers that are demonstrably something else (another symbol's value, a
# count, a reference, a year, a formula operand, a magnitude the parameter
# cannot take); everything else is a claim.
_LOOSE_VALUE_RANGES: dict[str, tuple[float, float]] = {
    "cosmology_h0": (20.0, 150.0),
    "cosmology_little_h": (0.2, 1.5),
    "cosmology_om0": (0.01, 1.5),
    "cosmology_omegal": (0.0, 1.5),
    "cosmology_omegab": (0.001, 0.5),
    "cosmology_omegac": (0.01, 1.5),
    "cosmology_omegak": (-1.0, 1.0),
    "cosmology_ombh2": (0.001, 0.1),
    "cosmology_omch2": (0.01, 0.5),
    "cosmology_ommh2": (0.01, 0.6),
    "cosmology_sigma8": (0.2, 2.0),
    "cosmology_s8": (0.2, 2.0),
    "cosmology_fsigma8": (0.05, 1.5),
    "cosmology_w": (-5.0, 1.0),
    "cosmology_w0": (-5.0, 1.0),
    "cosmology_wa": (-10.0, 10.0),
    "cosmology_ns": (0.5, 1.5),
    "cosmology_tau": (0.001, 0.5),
    "cosmology_rd": (50.0, 250.0),
    "cosmology_rs": (50.0, 250.0),
    "cosmology_rdh": (50.0, 200.0),
    "cosmology_h0rd": (3000.0, 20000.0),
    "cosmology_mnu": (0.0, 5000.0),
    "cosmology_neff": (1.0, 10.0),
    "cosmology_age": (1.0, 30.0),
    "cosmology_as_log": (1.0, 5.0),
    "cosmology_as": (1e-10, 1e-8),
    "cosmology_mb": (-25.0, -15.0),
    "cosmology_bao_ratio": (1.0, 60.0),
}
# Parameters commonly quoted as whole numbers ("H0 exceeds 73").  For the
# dimensionless ones an unsigned integer in prose is a count or an index.
_LOOSE_INTEGER_LABELS: frozenset[str] = frozenset({
    "cosmology_h0", "cosmology_rd", "cosmology_rs", "cosmology_rdh",
    "cosmology_h0rd", "cosmology_age",
})
_PARAM_CONTRAST_LABEL = "param_contrast_value"
_LOOSE_SCAN_WINDOW = 160
_LOOSE_CLAUSE_END_RE = re.compile(r"[.!?](?=[\s\"')\]]|$)|[;\n|]")
_LOOSE_NUM_RE = re.compile(rf"(?<![A-Za-z0-9_.]){_NUM}")
# "z = 0.51", "k < 0.2", "redshift 0.4": the number belongs to another symbol.
_LOOSE_OTHER_SYMBOL_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])[A-Za-zχℓ][\w{}^\\]{0,15}[ \t]*[=≈≃~<>≤≥][ \t]*"
    r"|\bredshifts?[ \t]+(?:of[ \t]+|bins?[ \t]+)?"
    r"|\bz[ \t]+)$"
)
_LOOSE_FORMULA_BEFORE_RE = re.compile(r"(?:[/^*×·][ \t]*|\bunits?[ \t]+of[ \t]+|[A-Za-z0-9]-)$")
_LOOSE_NEGATION_BEFORE_RE = re.compile(
    r"\b(?:not|never|no[ \t]+longer|rather[ \t]+than|instead[ \t]+of|as[ \t]+opposed[ \t]+to)"
    r"[ \t]+(?:(?:exactly|just|about|around|only|simply|at|the)[ \t]+)*$",
    re.I,
)
# A prior, bound or scan range is configuration, not the parameter's value.
# Prior bounds are not part of the numeric universe either, so the numbers of
# "the H0 prior is uniform between 60 and 80" stay non-claims as before.  The
# exemption ends at the next assertion ("…, given the flat prior, is 73.04").
_LOOSE_RANGE_CUE_RE = re.compile(
    r"\b(?:priors?|bounds?|bounded|ranges?|ranging|interval|grid|uniform|"
    r"allowed|sampled|varied|vary|varies|between|scan(?:ned)?|window)\b",
    re.I,
)
_LOOSE_ASSERTION_AFTER_CUE_RE = re.compile(
    r"\b(?:is|was|are|were|equals?|gives?|yields?|comes?|came|turns?|becomes?|remains?)\b|=",
    re.I,
)
_LOOSE_PRIOR_BEFORE_ALIAS_RE = re.compile(
    r"\b(?:priors?|bounds?|range|grid)[ \t]+(?:on|for|of|over|in)[ \t]+(?:the[ \t]+)?$", re.I
)
_LOOSE_PRIOR_SUBJECT_RE = re.compile(
    r"[ \t]*(?:(?:gaussian|flat|uniform|log-?uniform|top-?hat|wide|narrow|broad|"
    r"informative|default)[ \t]+)?(?:priors?|bounds?|range|grid|interval)\b",
    re.I,
)


def _loose_number_is_configuration(between: str) -> bool:
    """True when the text since the parameter name ends in a prior/range cue."""

    cue: re.Match[str] | None = None
    for cue in _LOOSE_RANGE_CUE_RE.finditer(between):
        pass
    return cue is not None and not _LOOSE_ASSERTION_AFTER_CUE_RE.search(between[cue.end():])
# An integer that counts things: "37 SN Ia hosts", "20 years", "6 free
# parameters".  Up to two modifiers may sit before the plural noun, but not a
# function word ("73 in all analyses" is a value) and not a spelled-out unit.
_LOOSE_INTEGER_NOUN_RE = re.compile(
    r"(?:[ \t]+|-)"
    r"(?:(?!(?:in|at|and|or|for|of|with|by|from|to|the|a|an|as|per|on|is|are|was|were|"
    r"but|while|which|that|km|Mpc|Gyr|kilomet(?:er|re)s?|megaparsecs?)\b)"
    r"[A-Za-z][\w\-]*[ \t]+){0,2}"
    r"(?!(?:this|is|was|has|its|as|versus|plus|minus|less|unless|across|whereas|thus|"
    r"always|perhaps|units|kilometers|kilometres|megaparsecs|gigayears)\b)"
    r"(?:[A-Za-z]{3,}s\b|(?:parameter|point|year|bin|sample|step|walker|model|"
    r"dimensional|data|free|page|month|day|term|order|dataset|probe|chain|degree)\b)"
)
_LOOSE_UNCERTAINTY_RE = re.compile(
    rf"(?:[ \t]*{_SCAN_UNIT})?[ \t,]*(?:(?:with|and|plus)[ \t]+)?(?:(?:an?|the|its)[ \t]+)?"
    r"(?:(?:1[ \t-]?(?:σ|sigma)|statistical|total|quoted)[ \t]+)?"
    r"(?:uncertainty|error(?:[ \t]+bar)?|standard[ \t]+error)[ \t]+"
    r"(?:(?:of|near|around|about|approximately|roughly|is|being|≈|~|=)[ \t]*)*"
    rf"{_NUM}(?![A-Za-z0-9_]|\.\d)",
    re.I,
)


def _loose_number_is_candidate(text: str, clause_start: int, number: re.Match[str]) -> str:
    """Classify a number met while continuing past an unknown word.

    Returns ``"value"``, ``"skip"`` (not a value; keep looking) or ``"stop"``
    (the rest of the clause belongs to another symbol).
    """

    start = number.start(1)
    before = text[clause_start:start]
    if _LOOSE_OTHER_SYMBOL_RE.search(before):
        return "stop"
    if _LOOSE_FORMULA_BEFORE_RE.search(before) or _DRAFT_REFERENCE_PREFIX_RE.search(before[-24:]):
        return "skip"
    if not _scan_number_is_value(text, number, via_paren=False, explicit_symbol=False):
        return "skip"
    after = text[number.end(1):number.end(1) + 24]
    if re.match(r"[ \t]*(?:\)[ \t]*\^|h\b)", after):
        return "skip"  # "(Ωm/0.3)^0.5", "100 h km/s/Mpc"
    raw = number.group(1)
    if raw.isdigit() and _LOOSE_INTEGER_NOUN_RE.match(after):
        return "skip"  # "20 years", "6 free parameters"
    return "value"


def _loose_value_fits_label(label: str, raw: str, value: float) -> bool:
    base = label.removesuffix("_fiducial")
    bounds = _LOOSE_VALUE_RANGES.get(base)
    if bounds is None:
        # No magnitude prior (ΔAIC, χ²/dof, distances): a decimal or a signed
        # number only, never a bare integer.
        return "." in raw or raw[:1] in "+-"
    if not bounds[0] <= value <= bounds[1]:
        return False
    if raw.isdigit() and base not in _LOOSE_INTEGER_LABELS:
        return False
    return True


def _loose_alias_values(
    text: str, pos: int, label: str, *, alias_start: int, clause_limit: int
) -> list[tuple[str, float, int, int]]:
    """Fail-closed fallback of ``_scan_alias_values`` (round-1 review item 1).

    ``kind`` is ``central``, ``uncertainty``, ``range`` or ``contrast`` (the
    rejected value of "not X but Y": still a number that needs support).
    """

    limit = min(len(text), pos + _LOOSE_SCAN_WINDOW, clause_limit)
    clause_end = _LOOSE_CLAUSE_END_RE.search(text, pos, limit)
    if clause_end is not None:
        limit = clause_end.start()
    if _LOOSE_PRIOR_BEFORE_ALIAS_RE.search(
        text[max(0, alias_start - 40):alias_start]
    ) or _LOOSE_PRIOR_SUBJECT_RE.match(text, pos):
        return []  # the sentence is about the prior, not the parameter value
    found: list[tuple[str, float, int, int]] = []
    for number in _LOOSE_NUM_RE.finditer(text, pos, limit):
        start, end = number.span(1)
        verdict = _loose_number_is_candidate(text, pos, number)
        if verdict == "stop":
            break
        raw = number.group(1)
        try:
            value = float(raw)
        except ValueError:
            continue
        if verdict == "skip" or not math.isfinite(value):
            continue
        if not _loose_value_fits_label(label, raw, value):
            continue
        between = text[pos:start]
        if _loose_number_is_configuration(between):
            continue
        if _LOOSE_NEGATION_BEFORE_RE.search(between):
            found.append(("contrast", value, start, end))
            continue
        found.append(("central", value, start, end))
        error = _SCAN_UNIT_THEN_ERROR_RE.match(text, end)
        if error is not None:
            found.append(("uncertainty", float(error.group(1)), error.start(1), error.end(1)))
        else:
            tail = _SCAN_RANGE_TAIL_RE.match(text, end)
            if tail is not None and not _SCAN_NOT_A_VALUE_TAIL_RE.match(text, tail.end(1)):
                found.append(("range", float(tail.group(1)), tail.start(1), tail.end(1)))
        break
    return found


def _loose_list_values(
    text: str, pos: int, labels: list[str], *, clause_limit: int
) -> list[tuple[str, float, int, int]]:
    """Fail-closed fallback for a list of names ("H0 and Ωm are definitely …").

    Each number takes the first still-unused listed parameter whose magnitude
    it can have; a decimal that fits none is still a listed value (flat).
    """

    limit = min(len(text), pos + _LOOSE_SCAN_WINDOW, clause_limit)
    clause_end = _LOOSE_CLAUSE_END_RE.search(text, pos, limit)
    if clause_end is not None:
        limit = clause_end.start()
    remaining = list(labels)
    found: list[tuple[str, float, int, int]] = []
    for number in _LOOSE_NUM_RE.finditer(text, pos, limit):
        verdict = _loose_number_is_candidate(text, pos, number)
        if verdict == "stop":
            break
        if verdict == "skip":
            continue
        raw = number.group(1)
        value = float(raw)
        if not math.isfinite(value):
            continue
        if _loose_number_is_configuration(text[pos:number.start(1)]):
            continue
        chosen = next(
            (label for label in remaining if _loose_value_fits_label(label, raw, value)),
            None,
        )
        if chosen is not None:
            remaining.remove(chosen)
        elif "." in raw:
            chosen = _PARAM_LIST_LABEL
        if chosen is not None:
            found.append((chosen, value, number.start(1), number.end(1)))
        if len(found) >= len(labels) + 2:
            break
    return found


def _alias_matches(text: str) -> list[tuple[str, int, int, int]]:
    """Non-overlapping parameter-name matches, highest-priority alias first."""

    taken: list[tuple[int, int]] = []
    found: list[tuple[str, int, int, int]] = []
    for label, pattern, needs_connector in _PARAMETER_ALIASES:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < t_end and end > t_start for t_start, t_end in taken):
                continue
            taken.append((start, end))
            found.append((label, start, end, needs_connector))
    return found


def _qualified_alias_label(text: str, label: str, start: int) -> str:
    before = text[max(0, start - 40):start]
    if label == "cosmology_h0" and _DIMENSIONLESS_HUBBLE_QUALIFIER_RE.search(before):
        return "cosmology_little_h"
    if label in _SOFT_TYPED_COSMO_LABELS and _SOFT_LABEL_FIDUCIAL_QUALIFIER_RE.search(before):
        return f"{label}_fiducial"
    return label


def _prose_parameter_claims(text: str, bmap: list[int]) -> list[Claim]:
    """Claims for parameter values stated in prose around a parameter name."""

    claims: list[Claim] = []

    def add(label: str, value: float, start: int, end: int) -> None:
        claims.append(Claim(
            label=label,
            raw=text[start:end].strip(),
            value=value,
            start=bmap[start],
            end=bmap[end],
        ))

    matches = sorted(_alias_matches(text), key=lambda item: item[1])
    list_tail_starts: set[int] = set()
    group: list[tuple[str, int, int, int]] = []
    for position, match in enumerate(matches):
        group.append(match)
        following = matches[position + 1] if position + 1 < len(matches) else None
        if following is not None and _ALIAS_LIST_SEPARATOR_RE.fullmatch(
            text[match[2]:following[1]]
        ):
            continue
        if len(group) >= 2:
            # A list of names shares one list of values: bind positionally,
            # never the first number to the last name.
            list_tail_starts.add(match[1])
            listed = _scan_alias_list_values(text, match[2], len(group))
            if not listed:
                # Round-1 review item 1: "H0 and Ωm are definitely 73.04 and
                # 0.334" — an unknown word must not hide the listed values.
                tail_limit = following[1] if following is not None else len(text)
                for list_label, value, value_start, value_end in _loose_list_values(
                    text, match[2], [item[0] for item in group], clause_limit=tail_limit
                ):
                    add(list_label, value, value_start, value_end)
            for slot, (value, value_start, value_end, uncertainty) in enumerate(listed):
                typed = len(listed) == len(group)
                label = group[slot][0] if typed else _PARAM_LIST_LABEL
                add(label, value, value_start, value_end)
                if uncertainty is not None:
                    add(
                        f"{label}_uncertainty" if typed else _PARAM_LIST_LABEL,
                        uncertainty[0],
                        value_start,
                        uncertainty[2],
                    )
        group = []

    def emit(
        label: str, start: int, found: list[tuple[str, float, int, int]], *, narrow: bool = False
    ) -> None:
        # ``narrow``: the fail-closed scan may sit a whole clause away from
        # the name, so its claim spans only the number (what gets redacted).
        centrals = [item for item in found if item[0] == "central"]
        if narrow and centrals:
            start = centrals[0][2]
        if centrals and not any(item[0] == "uncertainty" for item in found):
            # "… is 73.04 with an uncertainty near 1.04"
            stated = _LOOSE_UNCERTAINTY_RE.match(text, centrals[-1][3])
            if stated is not None:
                found = [*found, ("uncertainty", float(stated.group(1)), stated.start(1), stated.end(1))]
        for kind, value, value_start, value_end in found:
            if kind == "central":
                add(label, value, start, value_end)
            elif kind == "uncertainty":
                add(f"{label}_uncertainty", value, start, value_end)
            elif kind == "contrast":
                add(_PARAM_CONTRAST_LABEL, value, value_start, value_end)
            else:
                add(_PARAM_RANGE_LABEL, value, value_start, value_end)

    def is_definitional(label: str, found: list[tuple[str, float, int, int]]) -> bool:
        return (
            len(found) == 1
            and found[0][0] == "central"
            and _DEFINITIONAL_MODEL_VALUES.get(label) == found[0][1]
        )

    for position, (label, start, end, needs_connector) in enumerate(matches):
        if start in list_tail_starts:
            continue
        label = _qualified_alias_label(text, label, start)
        found = _scan_alias_values(text, end, needs_connector=needs_connector)
        if found and is_definitional(label, found):
            continue
        emit(label, start, found)
        if found:
            continue
        loose: list[tuple[str, float, int, int]] = []
        if needs_connector != _ALIAS_NEEDS_SYMBOL:
            next_start = matches[position + 1][1] if position + 1 < len(matches) else len(text)
            loose = _loose_alias_values(
                text, end, label, alias_start=start, clause_limit=next_start
            )
            if loose and is_definitional(label, loose):
                continue
        # "67.4 km/s/Mpc for the Hubble constant", "0.315 for Omega_m"
        reverse = _SCAN_REVERSE_FORM_RE.search(text[max(0, start - 120):start])
        # A bare integer before "for" is usually a reference ("Figure 2 for
        # the H0 discussion"), so the reversed form needs a decimal or a unit.
        if (
            reverse is not None
            and (reverse.group("unit") or "." in reverse.group(1))
            and not _DRAFT_REFERENCE_PREFIX_RE.search(
                text[max(0, start - 120):max(0, start - 120) + reverse.start(1)]
            )
        ):
            offset = max(0, start - 120)
            try:
                value = float(reverse.group(1))
            except ValueError:
                continue
            if math.isfinite(value):
                add(label, value, offset + reverse.start(1), end)
                continue
        emit(label, start, loose, narrow=True)
    return claims


_TABLE_CELL_VALUE_RE = re.compile(rf"^[ \t*`~≈=]*{_NUM}(?![A-Za-z0-9_])")
_TABLE_SEPARATOR_ROW_RE = re.compile(r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(?:\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$")
_TABLE_NUMBER_RE = re.compile(rf"(?<![A-Za-z0-9_.]){_NUM}(?![A-Za-z0-9_])")
_TABLE_VALUE_CELL_NOISE_RE = re.compile(
    rf"{_NUM}|{_SCAN_UNIT}|σ|sigma|\b(?:CL|CI|HDI|dex|K)\b", re.I
)
_TABLE_LABEL_NOISE_RE = re.compile(
    r"\([^()\n]*\)|\[[^\[\]\n]*\]|[*`:]"
    r"|\b(?:mean|median|best[-\s]?fit|bestfit|value|estimate|posterior|central|"
    r"map|mle|parameter|this[ \t]+work)\b",
    re.I,
)


def _table_cells(text: str, line_start: int, line_end: int) -> list[tuple[int, int]]:
    """Cell spans of one Markdown table row (outer pipes ignored)."""

    spans: list[tuple[int, int]] = []
    cell_start = line_start
    for index in range(line_start, line_end):
        if text[index] == "|":
            spans.append((cell_start, index))
            cell_start = index + 1
    spans.append((cell_start, line_end))
    if spans and not text[spans[0][0]:spans[0][1]].strip():
        spans = spans[1:]
    if spans and not text[spans[-1][0]:spans[-1][1]].strip():
        spans = spans[:-1]
    return spans


def _table_cell_alias(text: str, span: tuple[int, int]) -> str | None:
    """Parameter label a table cell names, if it names exactly one."""

    cell = text[span[0]:span[1]]
    matches = _alias_matches(cell)
    labels = {label for label, _start, _end, _needs in matches}
    if len(labels) != 1:
        return None
    remainder = list(cell)
    for _label, start, end, _needs in matches:
        remainder[start:end] = " " * (end - start)
    if any(ch.isalnum() for ch in _TABLE_LABEL_NOISE_RE.sub(" ", "".join(remainder))):
        return None
    return labels.pop()


def _table_parameter_claims(text: str, bmap: list[int]) -> list[Claim]:
    """Claims for parameter values laid out in Markdown tables.

    Two layouts are covered: a parameter name in the first cell of a row, and
    parameter names in the header row with values in the cells below.  The
    first number of the first numeric cell is the parameter's central value
    (same label as the prose form); every other number in the row must still
    be a tool-returned number (flat check).
    """

    claims: list[Claim] = []
    lines: list[tuple[int, int]] = []
    cursor = 0
    for line in text.split("\n"):
        lines.append((cursor, cursor + len(line)))
        cursor += len(line) + 1

    def add(label: str, value: float, start: int, end: int, raw_start: int) -> None:
        claims.append(Claim(
            label=label,
            raw=text[raw_start:end].strip(),
            value=value,
            start=bmap[start],
            end=bmap[end],
        ))

    def cell_numbers(span: tuple[int, int]) -> list[re.Match[str]]:
        cell = text[span[0]:span[1]]
        # Only cells made of numbers, punctuation and units are value cells;
        # a note cell ("Planck 2018 prior") is prose, not a table value.
        if any(ch.isalpha() for ch in _TABLE_VALUE_CELL_NOISE_RE.sub(" ", cell)):
            return []
        return [
            match
            for match in _TABLE_NUMBER_RE.finditer(cell)
            if not cell[match.end():].lstrip(" \t").startswith("%")
        ]

    header_labels: list[str | None] = []
    previous_was_table = False
    for line_start, line_end in lines:
        line = text[line_start:line_end]
        if "|" not in line:
            header_labels = []
            previous_was_table = False
            continue
        if _TABLE_SEPARATOR_ROW_RE.match(line):
            previous_was_table = True
            continue
        cells = _table_cells(text, line_start, line_end)
        if len(cells) < 2:
            header_labels = []
            previous_was_table = False
            continue
        cell_labels = [_table_cell_alias(text, span) for span in cells]
        has_numeric_cell = any(
            _TABLE_CELL_VALUE_RE.match(text[span[0]:span[1]]) for span in cells
        )
        if not previous_was_table and not has_numeric_cell:
            # First row of a table: remember which columns name a parameter.
            header_labels = cell_labels
            previous_was_table = True
            continue
        previous_was_table = True
        row_label = cell_labels[0]
        column_labels = header_labels if len(header_labels) == len(cells) else []
        row_is_matrix = row_label is not None and any(
            label is not None for label in column_labels[1:]
        )
        central_done = False
        for column, span in enumerate(cells):
            if column == 0 and row_label is not None:
                continue
            numbers = cell_numbers(span)
            if not numbers:
                continue
            column_label = column_labels[column] if column_labels else None
            starts_with_value = _TABLE_CELL_VALUE_RE.match(text[span[0]:span[1]]) is not None
            for position, number in enumerate(numbers):
                value = float(number.group(1))
                if not math.isfinite(value):
                    continue
                start = span[0] + number.start(1)
                end = span[0] + number.end(1)
                typed_label: str | None = None
                if position == 0 and starts_with_value and not row_is_matrix:
                    if column_label is not None:
                        typed_label = column_label
                    elif row_label is not None and not central_done:
                        typed_label = row_label
                        central_done = True
                if typed_label is not None:
                    add(typed_label, value, start, end, start)
                elif row_label is not None or column_label is not None:
                    add(_PARAM_TABLE_LABEL, value, start, end, start)
    return claims


# ── Round-1 review item 3: code regions are rendered verbatim ───────────────
# Fenced blocks with a language tag and call/JSON-shaped spans are stripped
# before the prose patterns run, which hid `{"H0": 73.04}` and a Python
# `H0 = 73.04  # measured` from the gate although the reader sees both.
# Only parameter-named assignments, significance keys and "±" pairs are read
# here; schema numbers, query limits and call arguments stay interface text.
_CODE_KEY_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9_.\\])(?P<quote>[\"']?)"
    r"(?P<key>[A-Za-zΩωσχτΛΣ\\][A-Za-z0-9_^{}\\ΩωσχτΛΣ]{0,40})(?P=quote)"
    r"[ \t]*(?:[:=])[ \t]*[\"']?"
    rf"{_NUM}(?![A-Za-z0-9_]|\.\d)"
)
_CODE_KEY_STAT_SUFFIX_RE = re.compile(
    r"_(?:median|mean|best|bestfit|best_fit|map|mle|value|val|fit|post|posterior|central)$",
    re.I,
)
_CODE_SIGNIFICANCE_KEY_RE = re.compile(
    r"^(?:(?:[a-z0-9]+_)*(?:n_?sigmas?|significance|tension_sigma|sigma_tension)"
    r"|(?:[a-z0-9]+_)*(?:tension|preference|detection|discrepancy|evidence)"
    r"(?:_(?:in_)?(?:n_?)?sigmas?|_significance)?)$",
    re.I,
)
_CODE_PAIR_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*(?:±|\+/-)[ \t]*"
    r"([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)(?![A-Za-z0-9_]|\.\d)"
)


def _code_key_label(key: str) -> str | None:
    """Parameter label of a code/JSON key that names exactly one parameter."""

    for candidate in (key, _CODE_KEY_STAT_SUFFIX_RE.sub("", key)):
        for label, start, end, _needs in _alias_matches(candidate):
            if start == 0 and end == len(candidate):
                return label
    return None


def _inside_call_arguments(line: str, offset: int) -> bool:
    """True when ``offset`` sits inside the parentheses of a call."""

    depth: list[bool] = []
    for index, char in enumerate(line[:offset]):
        if char == "(":
            depth.append(index > 0 and (line[index - 1].isalnum() or line[index - 1] in "_."))
        elif char == ")" and depth:
            depth.pop()
    return any(depth)


def _code_region_claims(text: str) -> list[Claim]:
    """Parameter values, significances and error pairs stated inside code.

    ``text`` is the reply after the one-to-one character translation, so the
    offsets are offsets into the original reply.
    """

    claims: list[Claim] = []
    regions = [match.span() for match in _FENCED_CODE_RE.finditer(text)]
    regions.extend(
        match.span()
        for match in _INLINE_CODE_RE.finditer(text)
        if not any(match.start() < end and match.end() > start for start, end in regions)
    )
    for region_start, region_end in regions:
        region = text[region_start:region_end]
        for match in _CODE_KEY_VALUE_RE.finditer(region):
            line_start = region.rfind("\n", 0, match.start()) + 1
            if _inside_call_arguments(region[line_start:match.start() + 1], match.start() - line_start):
                continue
            key = match.group("key")
            raw = match.group(match.lastindex or 3)
            try:
                value = float(raw)
            except ValueError:
                continue
            if not math.isfinite(value):
                continue
            label = _code_key_label(key)
            if label is not None:
                if _DEFINITIONAL_MODEL_VALUES.get(label) == value:
                    continue
                bounds = _LOOSE_VALUE_RANGES.get(label)
                if bounds is not None and not bounds[0] <= value <= bounds[1]:
                    continue
            elif _CODE_SIGNIFICANCE_KEY_RE.match(key):
                label = "significance_sigma"
            else:
                continue
            claims.append(Claim(
                label=label,
                raw=match.group(0).strip(),
                value=value,
                start=region_start + match.start("key"),
                end=region_start + match.end(),
            ))
        for match in _CODE_PAIR_RE.finditer(region):
            for group in (1, 2):
                value = float(match.group(group))
                if math.isfinite(value):
                    claims.append(Claim(
                        label=f"value_with_error.g{group}",
                        raw=match.group(0).strip(),
                        value=value,
                        start=region_start + match.start(),
                        end=region_start + match.end(),
                    ))
    return claims


# ── Round-1 review item 1: shares and confidence levels given in percent ────
# "Dark energy makes up 68.5% of the energy budget" states Ω_Λ = 0.685 and
# "99.99994% confidence" states a five-sigma significance.  A decimal percent
# in a clause about the cosmic inventory or a confidence level is a claim; a
# tool value may be restated as a percentage (0.685 → 68.5%).  The standard
# coverage levels of credible intervals are labels, not results.
_PERCENT_SHARE_LABEL = "percent_share"
_PERCENT_VALUE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.]){_NUM}[ \t]*(?:%|percent\b|per[ \t]+cent\b)", re.I
)
_PERCENT_CONTEXT_RE = re.compile(
    r"\b(?:dark[-\s]energy|dark[-\s]matter|matter|baryon(?:s|ic)?|radiation|neutrinos?|"
    r"energy[ \t]+budget|energy[ \t]+density|critical[ \t]+density|cosmic[ \t]+inventory|"
    r"universe|confidence|significance|probability|certain(?:ty)?|chance|odds)\b",
    re.I,
)


def _percent_share_claims(text: str, bmap: list[int]) -> list[Claim]:
    claims: list[Claim] = []
    for match in _PERCENT_VALUE_RE.finditer(text):
        raw = match.group(1)
        if "." not in raw:
            continue
        value = float(raw)
        if not math.isfinite(value) or value in _DRAFT_COVERAGE_PERCENTS:
            continue
        if not _PERCENT_CONTEXT_RE.search(
            _sentence_context_for_span(text, match.start(), match.end())
        ):
            continue
        claims.append(Claim(
            label=_PERCENT_SHARE_LABEL,
            raw=match.group(0).strip(),
            value=value,
            start=bmap[match.start()],
            end=bmap[match.end()],
        ))
    return claims


def extract_claims(text: str) -> list[Claim]:
    """Scan a reply for astronomical numeric claims.

    F1.1: multi-group patterns (value_with_error, ra_dec_pair) emit one
    Claim per captured group so both the central value AND the error bar
    (or both RA AND Dec) must match tool output.

    L1 (audit 2026-04-20): post-process deduplication — when two patterns capture
    the **same numeric value** with overlapping spans, keep the "more specific"
    match (typically the longer span that includes a label prefix). For example,
    "parallax is 9.00 mas" is matched by both parallax_mas (span 4-24) and
    value_bare_unit (span 16-24); only the former is kept. This avoids missing
    spectral-unit claims while preventing double-counting.
    """
    # B15: LLMs routinely emit the typographic Unicode minus U+2212 in
    # scientific prose ("w0 = −0.84"). `_NUM` only accepts ASCII -/+, so an
    # un-normalised minus made the whole numeric claim invisible to the gate.
    #
    # The code-strip / thousands-separator / sci-notation transforms are
    # length-CHANGING, so matched spans live in transformed coordinates. We
    # keep a boundary map (`bmap`) back to the ORIGINAL reply and store each
    # claim's start/end in original coordinates, because downstream redaction
    # (`_redact_uncited_phrases`) and line-number helpers slice the original
    # reply with these offsets.
    original_text = text
    text, bmap = _transform_for_claims(text)
    claims: list[Claim] = []
    seen: set[tuple[int, int, float]] = set()
    for label, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            span = match.span()
            # Figure out how many capturing groups contain numeric values.
            # All patterns have group(1); value_with_error + ra_dec_pair
            # also have group(2).
            for grp_idx in range(1, (pattern.groups or 1) + 1):
                try:
                    raw_num = match.group(grp_idx)
                except IndexError:
                    continue
                if raw_num is None:
                    continue
                try:
                    value = float(raw_num)
                except ValueError:
                    continue
                if not math.isfinite(value):
                    continue
                key = (span[0], span[1], value)
                if key in seen:
                    continue
                seen.add(key)
                claim_label = label
                if pattern.groups and pattern.groups > 1 and label not in {"age_myr", "period_ppm"}:
                    claim_label = f"{label}.g{grp_idx}"
                claims.append(Claim(
                    label=claim_label,
                    raw=match.group(0).strip(),
                    value=value,
                    start=bmap[span[0]],
                    end=bmap[span[1]],
                ))

    # Audit A1: significance written as "4.2-sigma", "4.2 standard deviations"
    # or "five-sigma" is the same claim as "4.2σ".
    extra_sigma_claims: list[Claim] = []
    for sigma_pattern in _SIGMA_EXTRA_PATTERNS:
        for match in sigma_pattern.finditer(text):
            value = float(match.group(1))
            if math.isfinite(value):
                extra_sigma_claims.append(Claim(
                    label="significance_sigma",
                    raw=match.group(0).strip(),
                    value=value,
                    start=bmap[match.start()],
                    end=bmap[match.end()],
                ))
    for match in _SPELLED_SIGMA_RE.finditer(text):
        spelled_value = _spelled_number_to_float(match.group(1))
        if spelled_value is not None and math.isfinite(spelled_value):
            extra_sigma_claims.append(Claim(
                label="significance_sigma",
                raw=match.group(0).strip(),
                value=spelled_value,
                start=bmap[match.start()],
                end=bmap[match.end()],
            ))
    # "1-sigma" / "two-sigma" / "one standard deviation" are overwhelmingly
    # coverage labels ("the 1-sigma edge").  These newly recognised spellings
    # count as a significance claim at the 1/2/3 levels only when the clause
    # carries an explicit detection / tension cue; any other value always does.
    for claim in extra_sigma_claims:
        if claim.value in _INTERVAL_COVERAGE_SIGMA_LEVELS and not _SIGMA_DETECTION_CUE_RE.search(
            _claim_clause(original_text, claim)[0]
        ):
            continue
        claims.append(claim)

    # ``1σ`` in a confidence/uncertainty clause annotates interval coverage;
    # it is not a second, detection-significance result.  Drop only that
    # generic significance match, leaving the typed central/error claims (and
    # explicit detection-significance wording) intact.
    claims = [
        claim
        for claim in claims
        if claim.label != "significance_sigma"
        or not _sigma_is_interval_marker(original_text, claim)
    ]

    # B3: identify both halves of a bare uncertainty pair whose sentence says
    # the value came from untrusted prose (earlier/previous/pasted/quoted/etc.).
    # Append these even when a generic rule already saw the same span; the
    # de-duplication priority below deliberately keeps the tainted label.
    for match in _UNTRUSTED_CONTEXT_VALUE_WITH_ERROR_RE.finditer(text):
        if not _UNTRUSTED_CONTEXT_RE.search(
            _sentence_context_for_span(text, match.start(), match.end())
        ):
            continue
        span = match.span()
        for grp_idx in (1, 2):
            value = float(match.group(grp_idx))
            if not math.isfinite(value):
                continue
            claims.append(Claim(
                label=f"{_UNTRUSTED_CONTEXT_LABEL}.g{grp_idx}",
                raw=match.group(0).strip(),
                value=value,
                start=bmap[span[0]],
                end=bmap[span[1]],
            ))
    for match in _SPELLED_NUMBER_PATTERN.finditer(text):
        value = _spelled_number_to_float(match.group(1))
        if value is None or not math.isfinite(value):
            continue
        claims.append(Claim(
            label="spelled_number",
            raw=match.group(0).strip(),
            value=value,
            start=bmap[match.start()],
            end=bmap[match.end()],
        ))

    # Audit A1: parameter values stated in prose, "of" forms, bold labels and
    # Markdown tables carry the same labels as the symbolic patterns above.
    claims.extend(_prose_parameter_claims(text, bmap))
    claims.extend(_table_parameter_claims(text, bmap))
    claims.extend(_percent_share_claims(text, bmap))
    # The character translation is one-to-one, so code-region offsets are
    # already offsets into the original reply.
    claims.extend(_code_region_claims(
        _DASH_MINUS_RE.sub("-", original_text.translate(_CLAIM_CHAR_TRANSLATION))
    ))

    # Parameter-specific patterns stop at the central value before a ``±``.
    # Extract the adjacent error directly from that typed claim, independent
    # of units. This covers dimensionless S8/Ωm/w parameters and standard
    # Unicode units such as ``km s⁻¹ Mpc⁻¹`` that the generic unit catalogue
    # cannot enumerate safely.
    adjacent_uncertainties: list[Claim] = []
    for central_claim in list(claims):
        if not central_claim.label.startswith("cosmology_") or central_claim.label.endswith(
            "_uncertainty"
        ):
            continue
        tail = original_text[central_claim.end : central_claim.end + 96]
        adjacent = _ADJACENT_UNCERTAINTY_RE.match(tail)
        if adjacent is None:
            continue
        try:
            error_value = float(adjacent.group(1).replace("−", "-"))
        except ValueError:
            continue
        if not math.isfinite(error_value):
            continue
        error_end = central_claim.end + adjacent.end()
        adjacent_uncertainties.append(
            Claim(
                label=f"{central_claim.label}_uncertainty",
                raw=original_text[central_claim.start:error_end].strip(),
                value=error_value,
                start=central_claim.start,
                end=error_end,
            )
        )
    claims.extend(adjacent_uncertainties)

    # A generic ``value ± error`` match spans only the number pair, while a
    # parameter-specific cosmology match spans the label and central value.
    # Preserve that parameter identity on the uncertainty half before overlap
    # de-duplication so neither half can fall back to the flat numeric pool.
    for claim in claims:
        if claim.label != "value_with_error.g2":
            continue
        parameter_matches = [
            candidate
            for candidate in claims
            if candidate.label.startswith("cosmology_")
            and not candidate.label.endswith("_uncertainty")
            and not (
                claim.end <= candidate.start or claim.start >= candidate.end
            )
        ]
        if len({candidate.label for candidate in parameter_matches}) == 1:
            claim.label = f"{parameter_matches[0].label}_uncertainty"

    # L1: span-overlap dedup.  Two patterns may both match the same numeric
    # value at overlapping character ranges ("parallax is 9.00 mas" + "9.00
    # mas"); keep only the one with the wider span (= more context).
    if len(claims) <= 1:
        return claims
    # Tainted-context labels take priority over ordinary matches even when an
    # ordinary unit-bearing pattern spans more text.  Otherwise a pasted
    # ``71.43 ± 0.31 km/s`` could lose its fail-closed label during de-dup.
    claims_sorted = sorted(
        claims,
        key=lambda c: (
            not c.label.startswith(f"{_UNTRUSTED_CONTEXT_LABEL}."),
            0
            if c.label.startswith("cosmology_")
            else 2
            if c.label == "value_with_error.g1"
            else 1,
            -(c.end - c.start),
        ),
    )
    kept: list[Claim] = []
    for c in claims_sorted:
        redundant = False
        for k in kept:
            # Preserve both halves when central value and uncertainty happen
            # to be numerically equal (``1 ± 1``): g1 and g2 are independent
            # claims even though their value/span de-dup keys coincide.
            if (
                c.label.startswith(f"{_UNTRUSTED_CONTEXT_LABEL}.")
                and k.label.startswith(f"{_UNTRUSTED_CONTEXT_LABEL}.")
                and c.label != k.label
                and c.start == k.start
                and c.end == k.end
            ):
                continue
            # The centre and uncertainty are separate scientific statistics,
            # even for the edge case ``H0 = 1 ± 1`` where their values match.
            if (
                c.label.startswith("cosmology_")
                and k.label.startswith("cosmology_")
                and c.label.endswith("_uncertainty")
                != k.label.endswith("_uncertainty")
            ):
                continue
            # overlap + same value (<1e-9 absolute diff) → dedup
            if abs(c.value - k.value) < 1e-9 and not (c.end <= k.start or c.start >= k.end):
                redundant = True
                break
        if not redundant:
            kept.append(c)
    # Restore original left-to-right text order so downstream rendering /
    # user messages remain readable.
    kept.sort(key=lambda c: c.start)
    return kept


def _is_tainted_synthetic_payload(payload: Any) -> bool:
    """Return True when a tool payload must not support reply claims."""
    if not isinstance(payload, dict):
        return False
    status_values: list[str] = []
    for key in ("analysis_status", "__tool_status__", "status", "data_origin"):
        value = payload.get(key)
        if isinstance(value, str):
            status_values.append(value.strip().upper())
    is_model_comparison = bool(
        "comparison_valid" in payload
        and any(key in payload for key in ("delta_chi2", "delta_aic", "delta_bic"))
    )
    model_comparison_unattested = bool(
        is_model_comparison
        and not (
            payload.get("comparison_valid") is True
            and payload.get("baseline_chi2_kind") == "likelihood_only_mle"
            and payload.get("extended_chi2_kind") == "likelihood_only_mle"
            and isinstance(payload.get("likelihood_fingerprint"), str)
            and payload.get("likelihood_fingerprint", "").strip()
        )
    )
    return (
        payload.get("__do_not_claim__") is True
        or "SYNTHETIC" in status_values
        or "SIMULATED_DEMO" in status_values
        or model_comparison_unattested
    )


# L2 (audit 2026-04-20): metadata key blacklist.  Root cause of the Pleiades
# "776 stars" laundering — the tool returned `{"row_count": 776}`, the AI said
# "776 member stars", and the validator found 776 in the numeric pool (sourced
# from the system field row_count) and passed it through. After the audit,
# numbers attached to these **systemic metadata keys** are excluded from the
# pool. Note: only the top-level key is skipped; nested values are unaffected
# (if a data column happens to be named row_count, only that one layer is
# excluded — acceptable scope).
_METADATA_KEYS_BLACKLIST: frozenset[str] = frozenset({
    # Query metadata
    "row_count", "showing", "has_data", "truncated",
    "elapsed_seconds", "elapsed_ms", "timeout_s",
    "timestamp", "timestamp_utc", "created_at", "updated_at",
    # HTTP / retry metadata
    "status_code", "http_status", "attempts", "retry_count",
    # Identity / reproducibility envelope
    "run_id", "query_hash", "tool_version", "archive_version",
    "random_seed", "session_id", "user_id", "chat_session_id",
    "python_session_id",
    # Model configuration / diagnostics. These may contain numbers close to
    # scientific claims (e.g. H0 prior bounds [50, 90]) but are not posterior
    # measurements and must not support reply claims.
    "priors", "prior", "thresholds", "proposal", "ref",
    "package_versions", "cobaya_info",
    "n_walkers", "n_steps", "n_burn", "n_samples", "n_rows",
    "input_rows_verified",
    # Result status flags (mostly strings or bools, but occasionally a code)
    "success", "error_class", "argument", "error_code",
    "analysis_status", "__tool_status__", "data_origin",
    # Model-authored tool arguments (2026-06-12, the numeric twin of the B4
    # citation-pool rule): numbers under any nested "input" key are what the
    # model ASKED, not what a tool RETURNED — without this, echoing a
    # fabricated value into any tool argument launders it into the claim
    # universe (top-level accumulator inputs are also stripped structurally
    # by _result_only_nodes; this catches nested copies, e.g. a tool result
    # that embeds the turn's tool_calls).
    "input", "tool_input", "_turn_tool_results",
    # Offset / pagination
    "offset", "limit", "per_page", "page", "total_pages",
    # Row-count metadata (same category as row_count)
    "num_rows", "num_cols", "n_rows", "n_cols", "total_count",
})


# 2026-05-28: citation-identifier keys (bibcode / doi / arxiv / URL / etc.)
# carry a lot of digits that are NOT measurements — bibcode volumes / page
# numbers, DOI fragments, arXiv IDs, publication years, ADS URLs.
# Harvesting those into the numeric universe lets a fabricated claim match
# accidentally (e.g. an LLM claim of "641" matches the volume parsed out of
# "2020A&A...641A...6P", and the claim_validator's anti-fabrication contract
# is silently bypassed via citation-string laundering).
# Skipping the entire subtree because nothing under these keys is a
# measurement — they're identifiers / references.
_CITATION_KEYS_BLACKLIST: frozenset[str] = frozenset({
    # Direct paper identifiers
    "bibcode", "bibcodes", "tcmb_bibcode",
    "doi", "dois", "doi_url",
    "arxiv", "arxiv_id", "arxiv_ids",
    "pmid", "ads_url", "url", "source_url",
    # Container fields whose values are lists/dicts of identifier objects.
    # Skipping the container drops the embedded labels too (e.g. "Riess+2022")
    # which would otherwise leak the year as a numeric token.
    "citations", "manual_attestation", "references", "reference",
    "data_products",
    # Hash/digest fields — hex strings whose digit runs and 'e'-separated
    # fragments would otherwise enter the numeric universe (2026-06-12: the
    # union3 chain's always-on artifact_sha256 digest validated a fabricated
    # H0=64.3 — the same laundering class as bibcodes). data_hash
    # (fit_cosmology_emcee) and files_sha256 (cobaya_runner) close the
    # remaining emitters of the class.
    "sha256", "mean_sha256", "artifact_sha256", "runner_hash", "result_hash",
    "config_hash", "digest", "data_hash", "files_sha256",
    "likelihood_fingerprint",
    # input_hash (build_evidence_graph node, _stable_hash of the model-supplied
    # input) is the same hex-digit-run class — and it is derived from
    # attacker-influenced input (2026-06-12 review #7/#11/#15).
    "input_hash",
})


# 2026-06-12 (review of the input-echo fix): a fabricated number can re-enter
# the claim universe even after the accumulator `input` field is stripped,
# because several tools COPY the model's own arguments into their RESULT body
# for UI/reproducibility (run_adql -> result["query"], query_high_velocity_stars
# -> result["params"], query_gaia_cluster -> result["center_ra"]/["radius_deg"],
# run_research_matrix -> result["research_plan"]). Those echoed values are what
# the model ASKED, not what a tool MEASURED, so their entire subtree is skipped.
# Real measured aggregates live under distinct keys (median_parallax_mas,
# mean_pmra, …) and are unaffected. Rendered research deliverables
# (markdown/paper draft/bibtex) are a RENDERING of evidence, not evidence —
# skipped as whole subtrees so a list/dict-valued variant cannot leak (the
# string-only _FREETEXT_KEYS skip was value-type fragile, review #3).
_NON_EVIDENCE_KEYS: frozenset[str] = frozenset({
    # Input-alias / echoed-argument keys
    "query", "params", "arguments", "kwargs", "research_plan",
    "center_ra", "center_dec", "radius_deg", "parallax_center_mas",
    "pmra_center", "pmdec_center", "ruwe_max",
    "original_radius_deg", "final_radius_deg",
    # Derived-from-unvalidated-input statistics (2026-06-12 review): a tension
    # significance computed from a model-supplied (unvalidated) `claimed`
    # published value is not a measurement — the model can solve the claim to
    # make the tension any target. The real `reproduced` value stays claimable
    # under its own key.
    "tension_sigma", "claimed", "claimed_value", "claimed_sigma",
    # Rendered deliverables (whole-subtree skip, not value-type dependent)
    "markdown", "paper_draft_markdown", "report_markdown", "bibtex",
    # Diagnostic warning lists (2026-07-07, backlog P3b): `warnings` is a
    # LIST of prose strings on nearly every runner result, so the string-only
    # _FREETEXT_KEYS skip never fired and numbers inside the prose ("w=-1
    # held fixed", "fit 1042 supernovae", years) leaked into the claimable
    # universe — the same value-type fragility review #3 fixed for markdown.
    # Diagnostic numbers a model may honestly quote (ESS / R-hat) keep
    # structured siblings (chain_diagnostics.*.ess_bulk, proposal_ess), so
    # the prose-skip does not orphan them — pinned by the red-team cases
    # numeric_in_warnings_list_not_in_universe /
    # warnings_prose_with_structured_diagnostics_sibling_stays_claimable.
    "warnings",
    # Dataset registry Gaussian records are provenance/configuration metadata.
    # Their hand-entered posterior/proposal means must not ground a fresh
    # constraint merely because a full registry entry appears in datasets_used.
    "compressed_likelihood",
    # Chain download references (2026-07-24): storage keys, uuids, sha256
    # digests, and byte sizes of the persisted getdist chain files are
    # reproducibility metadata, not measurements — their digits must never
    # enter the claimable numeric universe. Named `chain_downloads` (not
    # `chain_artifacts`) to avoid colliding with the research-alpha
    # manifest's attested chain_artifacts records, whose diagnostics must
    # stay in the universe if they ever surface in a chat result.
    "chain_downloads",
    # Round-1 review item 8: sampling.py publishes the autocorrelation ESS
    # under this key only when it has itself declared the estimate
    # unreliable ("ess_reliable": false, the chain is too short for the
    # estimator).  It is a diagnostic of a failed convergence check, so
    # "ESS = 412.3, the chain is converged" must not validate against it.
    # A reliable ESS keeps its own keys (proposal_ess, ess_bulk, ess_tail).
    "ess_estimate_unreliable",
})


# A statistical record can be copied under several different envelope keys
# (``compressed_likelihood``, ``registered_parameter_block``, a data-product
# ``parse`` object, or a tension row).  Key-name blacklists alone therefore do
# not establish that its numbers are evidence.  Posterior summaries and
# proposal records retain their means/covariances for provenance and UI
# context, but those numbers did not come from the current computation and
# must never certify a fresh numerical claim.
_CONTEXT_ONLY_STATISTICAL_ROLES: frozenset[str] = frozenset({
    "published_posterior_summary",
    "proposal_only",
})
_CONTEXT_ONLY_STATISTICAL_SCOPES: frozenset[str] = frozenset({
    "context_only",
    "literature_context",
    "proposal_context",
    "literature_context_metadata",
    "proposal_context_metadata",
    "registered_gaussian_context_only",
})


def _is_context_only_statistical_payload(payload: Any) -> bool:
    """Whether a result subtree is statistical context rather than evidence."""

    if not isinstance(payload, dict):
        return False
    role = str(payload.get("statistical_role") or "").strip().lower()
    if role in _CONTEXT_ONLY_STATISTICAL_ROLES:
        return True
    for key in (
        "statistical_scope",
        "compressed_record_scope",
        "anchor_scope",
        "claim_scope",
    ):
        scope = str(payload.get(key) or "").strip().lower()
        if scope in _CONTEXT_ONLY_STATISTICAL_SCOPES:
            return True
    return False


# Cosmology-manifest result keys that may echo a model-authored legacy
# cosmology spec; their numbers are skipped UNLESS the manifest carries a
# real bibcode (a curated preset, citeable as provenance). See _iter_numeric_values.
_COSMOLOGY_MANIFEST_KEYS: frozenset[str] = frozenset({
    "target_cosmology", "current_cosmology", "cosmology_manifest",
    "source_cosmology", "assumed_cosmology",
})


# P0-a (2026-05-26): free-text / diagnostic fields carry prose numbers (years,
# version strings, banner text, suggested next steps) that are NOT
# observational values.  Harvesting digits from them inflates the numeric
# universe, and a large universe lets a fabricated claim accidentally match
# some unrelated number within the ±1 % tolerance.  Root offenders are the
# result_provenance banner fields (`__message_to_model__`,
# `__suggested_next_step__`, `__partial_output__`) injected on every
# EMPTY/FAILED tool, plus generic prose keys.  We skip digit extraction from
# the STRING value of these keys only — numeric values and nested data
# structures under them (rare) are still walked, so real data rows that happen
# to live under, say, `details` are not lost.
_FREETEXT_KEYS: frozenset[str] = frozenset({
    # result_provenance banner fields
    "__message_to_model__", "__suggested_next_step__", "__partial_output__",
    "__do_not_claim__",
    # generic prose / diagnostic fields
    "message", "msg", "note", "notes", "error", "error_message",
    "detail", "details", "rationale", "explanation", "reason",
    "suggestion", "suggestions", "description", "summary", "text",
    "markdown", "banner", "warning", "warnings", "hint", "hints",
    "comment", "comments", "title", "label", "caption", "guidance",
    # Rendered research deliverables (2026-06-12): report/paper prose is a
    # RENDERING of evidence, not evidence — numbers inside it must ground via
    # the underlying tool results, never via the rendered text (an export of
    # tainted text would otherwise re-ground its own numbers).
    "paper_draft_markdown", "report_markdown", "bibtex",
    # Computation source strings (2026-06-12 review): run_python `code` (and
    # kin) carry initial guesses / grid sizes / fiducial constants that a fit
    # legitimately recovers. Tokenizing them would both pollute the universe
    # AND (via the input-subtraction) wrongly remove a genuine result that
    # numerically equals a code literal (e.g. bins=20 vs a real count of 20).
    "code", "script", "expression", "formula",
    # Provenance methodology prose (2026-06-12 DR12 review BLOCKER): the
    # compressed_sources records carry arXiv ids inside source_locator /
    # approximation strings. "arXiv:1607.03155" tokenizes to 1607.03155 —
    # IN-BAND for the DR12 dimensional convention (D_M·rs_fid/r_d ~ 1512-2307
    # Mpc), so a fabricated "D_M = 1607 Mpc" validated while the true released
    # value was blocked. These strings describe methodology; no measurement
    # may ground on them. Legitimate constants they mention (rs_fid) are
    # exposed as structured numeric fields instead.
    "source_locator", "approximation",
    # Registry naming prose (2026-06-12 eBOSS-grid review, same laundering
    # family): dataset version/display_name strings carry table dimensions and
    # grid shapes ("released 399-point probability table", "50×50") that
    # validated fabricated count claims ("the fit used 399 quasars"). The
    # honest structured siblings (z_coverage, rows fields outside blacklists)
    # remain harvested.
    "version", "display_name", "dataset_version", "dataset_display_name",
})


def _result_only_nodes(tool_results: Any) -> list[Any]:
    """Strip tool INPUTS from accumulator-shaped entries before any numeric
    harvest — the numeric twin of _citation_pool_nodes' B4 rule.

    The agent-loop accumulator shape is [{"id", "tool", "input", "result"}].
    The claim universe must be built from what tools RETURNED, never from
    what the model ASKED: otherwise a fabricated number echoed into any tool
    argument (a search query string, a parameter field) validates its own
    claim in the same turn (live-confirmed 2026-06-12). Bare result dicts
    (no envelope) pass through with any top-level "input" key dropped."""
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    nodes: list[Any] = []
    for entry in entries:
        if not isinstance(entry, dict):
            nodes.append(entry)
            continue
        # An accumulator envelope ({id, tool, input, result}) carries evidence
        # ONLY in its result subtree — id/tool/input and any other top-level
        # sibling are not measurements. So whenever a "result" key exists,
        # take JUST that value (review #3: a stray sibling like {result:None,
        # H0_guess:73.8} must not leak). Only a bare, already-unwrapped result
        # dict (no "result" key) is walked directly, with "input" dropped.
        if "result" in entry:
            nodes.append(entry["result"])
        else:
            nodes.append({k: v for k, v in entry.items() if k != "input"})
    return nodes


def _model_input_numbers(tool_results: Any) -> set[float]:
    """Union of every model-authored input number across this turn's tool
    calls (accumulator entries shaped {id, tool, input, result}).

    The source set for the structural anti-echo subtraction: a value the model
    put in a DIRECT tool argument (audit_published_constraint `claimed`,
    sensitivity_analysis `base_value`, an unforeseen scalar echo) is removed
    from the claim universe wherever the tool echoes it, closing the per-key
    whack-a-mole. Crucially we harvest with the SAME blacklists as the result
    universe (_iter_numeric_values): computation source strings (`code`),
    config (`priors`/`proposal`/`n_samples`), echoed query/params, and
    citation identifiers are NOT harvested — so a genuine fit output that
    coincides with a code literal or prior bound is not wrongly subtracted
    (2026-06-12 review false-positive fix)."""
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    nums: set[float] = set()
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("input"), (dict, list)):
            nums |= set(_iter_numeric_values(entry["input"], _legacy_strings=True))
    return nums


def _valid_bibcode_present(manifest: dict) -> bool:
    """True only when the manifest carries a REAL bibcode — a curated preset
    (planck18 -> 2020A&A...641A...6P). An ADS bibcode is exactly 19 characters,
    so a truthy-but-fabricated marker ('2099XXXX...FAKE', 15 chars) does not
    qualify even if it passes the loose extraction regex."""
    bib = manifest.get("bibcode")
    if not isinstance(bib, str):
        return False
    return any(len(b) == 19 for b in _bibcodes_from_text(bib))


def _manifest_subtree_is_skippable(val: Any) -> bool:
    """A cosmology-manifest value whose numbers must be skipped (model-authored
    legacy spec). Dicts without a valid bibcode and lists containing any such
    dict are skippable; a dict WITH a valid bibcode (curated preset) is kept."""
    if isinstance(val, dict):
        return not _valid_bibcode_present(val)
    if isinstance(val, list):
        return any(isinstance(v, dict) and not _valid_bibcode_present(v) for v in val)
    return False


_FLOAT_TOKEN_PATTERN = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?"
_FLOAT_TOKEN_RE = re.compile(_FLOAT_TOKEN_PATTERN)

# Audit A4: digits that are part of an identifier are not measurements.  The
# spans below are removed from a tool-result STRING before any number is
# harvested from it: URLs, DOIs, arXiv ids, bibcodes, UUIDs, hex digests,
# calendar dates / timestamps, and dotted version strings.
_MONTH_NAME = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)"
)
_IDENTIFIER_SPAN_RE = re.compile(
    r"(?:"
    r"\b[a-z][a-z0-9+.\-]*://\S+"
    r"|\bwww\.\S+"
    r"|\b10\.\d{4,9}/\S+"
    r"|\barxiv\s*:\s*\S+"
    r"|\b\d{4}[A-Za-z][A-Za-z&.]+\.+[A-Za-z0-9&.]+"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{16,}\b"
    r"|\b(?:1[5-9]|20|21)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\b(?:1[5-9]|20|21)\d{2}/(?:0[1-9]|1[0-2])/(?:0[1-9]|[12]\d|3[01])\b"
    r"|\b(?:1[5-9]|20|21)\d{2}-(?:0[1-9]|1[0-2])\b(?![-.\d])"
    rf"|\b{_MONTH_NAME}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+(?:1[5-9]|20|21)\d{{2}}\b"
    rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH_NAME}\.?,?\s+(?:1[5-9]|20|21)\d{{2}}\b"
    rf"|\b{_MONTH_NAME}\.?,?\s+(?:1[5-9]|20|21)\d{{2}}\b"
    r"|\bv?\d+\.\d+\.\d+(?:[.\-+][0-9A-Za-z]+)*"
    # Catalogue designations: "NGC 4258", "HD 209458", "Abell 2218".
    r"|\b(?-i:NGC|IC|HD|HIP|HR|UGC|PGC|ESO|GJ|TOI|KIC|TIC|KOI|WASP|Kepler|"
    r"Abell|Messier|Mrk|Arp|SDSS|2MASS|PSR|GRB|SN|PKS|3C|4C)[ \t\-]?\d[0-9A-Za-z.+\-]*"
    r")",
    re.I,
)
# A "word" is a maximal run without whitespace or a structural separator.
_HARVEST_WORD_RE = re.compile(r"[^\s,;|()\[\]{}\"'=:<>~≈≃∼±×·*]+")
# Unit / symbol suffixes that may directly follow a genuine number
# ("147.09Mpc", "5σ", "67.4km/s/Mpc").  Anything else glued to a letter or an
# underscore is an identifier component ("planck2018_compressed", "399-point",
# "M31", "K2-18").
_HARVEST_NUMBER_WITH_UNIT_RE = re.compile(
    _FLOAT_TOKEN_PATTERN
    + r"(?:σ|sigma|km/?s(?:ec)?(?:/Mpc)?|kpc|Mpc|Gpc|pc|mas|arcsec|arcmin|deg|"
    r"mag|dex|Myr|Gyr|yr|days?|keV|MeV|GeV|TeV|eV|kHz|MHz|GHz|THz|Hz|"
    r"mJy|μJy|uJy|Jy|Å|nm|μm|um|mm|cm|AU|au|ppm|K|"
    r"M_sun|L_sun|Msun|Lsun|M☉|L☉|erg(?:/s)?(?:/cm\^?2)?)?"
)
_CITATION_YEAR_RE = re.compile(r"(?:19\d{2}|20[0-3]\d)")
# "Planck 2018", "Riess et al. 2022", "DESI (2025)": in a short single-line
# name string, a publication-year-like integer directly after a capitalised
# name is a name/citation component, not a measurement.
_NAME_BEFORE_YEAR_RE = re.compile(
    r"(?:\b[A-Z][A-Za-z&'\-]+\+?|\bet\s+al\.?,?)\s*[(\[]?\s*$"
)
_NAME_STRING_MAX_CHARS = 160


def _word_number_tokens(word: str) -> list[str] | None:
    """Number tokens of a word that carries no identifier component, else None."""

    tokens = _FLOAT_TOKEN_RE.findall(word)
    if not tokens:
        return None
    remainder = _HARVEST_NUMBER_WITH_UNIT_RE.sub(" ", word)
    if any(ch.isalpha() or ch.isdigit() or ch == "_" for ch in remainder):
        return None
    return tokens


def _standalone_numbers_in_string(text: str) -> Iterable[float]:
    """Yield numbers a result string states as values, not identifier digits."""

    masked = _IDENTIFIER_SPAN_RE.sub(" ", text)
    stripped = masked.strip()
    name_like = "\n" not in stripped and len(stripped) <= _NAME_STRING_MAX_CHARS
    for word_match in _HARVEST_WORD_RE.finditer(masked):
        word = word_match.group(0)
        if not any(ch.isdigit() for ch in word):
            continue
        tokens = _word_number_tokens(word)
        if tokens is None:
            continue
        if (
            name_like
            and len(tokens) == 1
            and _CITATION_YEAR_RE.fullmatch(word.rstrip("."))
            and _NAME_BEFORE_YEAR_RE.search(
                masked[max(0, word_match.start() - 80): word_match.start()]
            )
        ):
            continue
        for token in tokens:
            try:
                value = float(token)
            except ValueError:
                continue
            if math.isfinite(value):
                yield value


def _iter_numeric_values(
    payload: Any,
    _in_blacklisted_key: bool = False,
    *,
    _legacy_strings: bool = False,
) -> Iterable[float]:
    """Yield every finite numeric scalar from claimable tool payloads.

    L2: skip top-level fields in _METADATA_KEYS_BLACKLIST — the AI must not
    cite numbers from system fields like `row_count`, `timestamp`, or
    `status_code` as observational results. _in_blacklisted_key propagates
    downward: if the outer key is row_count, the entire subtree is excluded.

    ``_legacy_strings`` keeps the permissive every-digit-run tokenisation for
    the anti-echo SUBTRACTION set only (model inputs), so tightening what may
    support a claim never shrinks what is removed from the universe.
    """
    if _in_blacklisted_key:
        return
    if isinstance(payload, (int, float)) and not isinstance(payload, bool):
        v = float(payload)
        if math.isfinite(v):
            yield v
    elif isinstance(payload, dict):
        if (
            _is_tainted_synthetic_payload(payload)
            or _is_context_only_statistical_payload(payload)
        ):
            return
        for key, val in payload.items():
            # L2: skip the entire systemic metadata field
            key_str = str(key).lower() if not isinstance(key, str) else key.lower()
            if key_str in _METADATA_KEYS_BLACKLIST:
                continue
            # 2026-05-28: skip the entire subtree under citation-identifier
            # keys — bibcode / doi / arxiv / url / citations / references all
            # carry digits that are identifiers, not measurements, and a
            # fabricated claim must not legitimize itself by matching the
            # parsed-out volume / year / arxiv-id of a cited paper.
            if key_str in _CITATION_KEYS_BLACKLIST:
                continue
            # 2026-06-12: skip echoed-input + rendered-deliverable subtrees
            # (the result-side twin of the accumulator-input strip).
            if key_str in _NON_EVIDENCE_KEYS:
                continue
            # 2026-06-12 (review #0/#2): a cosmology manifest echoed into a
            # tool result (compare_luminosity_distances -> target_cosmology,
            # fit_line_lfr -> cosmology_manifest) is the ASSUMED cosmology, not
            # a measurement. When it came from a model-authored legacy spec
            # ("FlatLambdaCDM_H73p8_Om0p295" -> bibcode None) its H0/Om0 are
            # the model's own input digits round-tripped — skip them. Curated
            # presets carry a real bibcode (planck18 -> 2020A&A...641A...6P)
            # and stay citeable as provenance.
            if key_str in _COSMOLOGY_MANIFEST_KEYS and _manifest_subtree_is_skippable(val):
                continue
            # P0-a: don't harvest prose digits from free-text field strings
            # (banner text, error messages, suggestions).  Nested structures
            # and numeric values under these keys are still walked.
            if key_str in _FREETEXT_KEYS and isinstance(val, str):
                continue
            yield from _iter_numeric_values(val, _legacy_strings=_legacy_strings)
    elif isinstance(payload, (list, tuple)):
        # tuple included (2026-06-12 eBOSS-grid review): raw (non-JSON-round-
        # tripped) tool results carry tuples like z_coverage=(2.334, 2.334);
        # without this branch the honest "at z=2.334" claim grounded ONLY via
        # launderable registry prose.
        for val in payload:
            yield from _iter_numeric_values(val, _legacy_strings=_legacy_strings)
    elif isinstance(payload, str):
        # A tool may serialise numbers inside a string (common for CSV /
        # preview rows).  Extract float-looking tokens cheaply.  P0-b: also
        # normalise "A × 10^B" power-of-ten forms so a cached "3.5 × 10^8"
        # data value lands in the universe in the same shape extract_claims sees.
        normalized = _normalize_sci_notation(payload)
        if not _legacy_strings:
            # Audit A4: dataset keys, registry dates, hashes, version strings
            # and citation identifiers carry digits that are not measurements.
            yield from _standalone_numbers_in_string(normalized)
            return
        for token in _FLOAT_TOKEN_RE.findall(normalized):
            try:
                v = float(token)
            except ValueError:
                continue
            if math.isfinite(v):
                yield v


def _matches_any(value: float, universe: set[float], tolerance: float) -> bool:
    if value in universe:
        return True
    if value == 0.0:
        # Tolerance-0 is impossible; accept any existing 0.
        return 0.0 in universe
    # B5: compare with SIGN preserved. The previous abs()-based match let a
    # sign-flipped claim (e.g. "w0 = 0.84") validate against the tool's
    # opposite-sign value (w0 = -0.84) — but for w0/wa and similar the sign IS
    # the physical conclusion (phantom vs quintessence). Build the tolerance
    # band around the signed value (sorted, since a negative value flips
    # lo/hi) and require the candidate to fall inside it with its own sign.
    lo, hi = sorted((value * (1 - tolerance), value * (1 + tolerance)))
    for candidate in universe:
        if candidate == 0.0:
            continue
        if lo <= candidate <= hi:
            return True
    return False


# ── 4.1 (2026-05-29): label-aware cosmology-parameter matching ───────────────
# The flat numeric universe is label-blind: a claim "σ8 = 0.315" was "supported"
# by ANY tool number within ±1% — e.g. an unrelated Ωm=0.3153 — so a cosmology
# parameter value could *launder* off a coincidentally-close number for a
# DIFFERENT quantity.  For claims we can pin to a specific cosmology parameter,
# we instead match ONLY against that parameter's own tool-produced values.
#
# Canonical parameter names + the stat suffixes a key may carry (median/best/…)
# so dict keys like "omega_m_best" or "H0_median" still resolve to the param.
_COSMO_PARAM_EXACT: dict[str, str] = {
    "h0": "H0", "omegam": "omegam", "sigma8": "sigma8", "s8": "S8",
    "w0": "w0", "wa": "wa", "w": "w", "rd": "rd", "mb": "M_B", "h0rd": "H0_rd",
    "ns": "ns", "tau": "tau", "ombh2": "ombh2", "omegabh2": "ombh2",
    # Unit-bearing manifest key used by curated cosmology presets.
    "h0kmsmpc": "H0", "h0kms1mpc1": "H0",
}
# Roots tried longest-first; a key resolves if it equals a root or is the root
# followed by a known statistic suffix.
_COSMO_PARAM_ROOTS: tuple[tuple[str, str], ...] = (
    ("sigma8", "sigma8"), ("omegam", "omegam"), ("omegabh2", "ombh2"),
    ("ombh2", "ombh2"), ("h0rd", "H0_rd"),
    ("h0", "H0"), ("s8", "S8"), ("w0", "w0"), ("wa", "wa"), ("rd", "rd"),
    ("tau", "tau"), ("ns", "ns"),
)
_COSMO_STAT_SUFFIXES: frozenset[str] = frozenset({
    "", "median", "mean", "best", "low", "high", "value", "val",
    "bestfit", "map", "mle", "mode", "estimate", "centralvalue",
    "1sigmalow", "1sigmahigh", "q16", "q84", "hdilow94", "hdihigh94", "std",
    "sigma", "error", "err", "uncertainty", "stderr", "standarderror",
    "standarddeviation",
})

# A statement such as ``H0 = 68.8`` is a central-estimate claim.  It cannot be
# certified by an HDI boundary, standard deviation, error bar, prior bound, or
# another statistic merely because the number is close.  Uncertainty claims
# are still checked by their own generic numeric pattern against the flat
# universe; this set governs only parameter-labelled central values.
_COSMO_CENTRAL_STAT_SUFFIXES: frozenset[str] = frozenset({
    "",
    "median",
    "mean",
    "best",
    "bestfit",
    "map",
    "mle",
    "mode",
    "value",
    "val",
    "estimate",
    "centralvalue",
})
_COSMO_CENTRAL_SUMMARY_KEYS: frozenset[str] = frozenset({
    suffix for suffix in _COSMO_CENTRAL_STAT_SUFFIXES if suffix
})
_COSMO_ROW_CENTRAL_KEYS: frozenset[str] = frozenset({
    "reproduced",
    "reproducedvalue",
})

# Interval endpoints need their own typed universe.  A flat collection of all
# values for a parameter cannot distinguish its posterior centre from an HDI
# edge, and a flat collection of all tool numbers cannot distinguish S8's edge
# from an unrelated observable.  These normalized field names cover the
# result shapes emitted by the native likelihood and Cobaya runners; the
# classifier below also accepts coverage-suffixed HDI/CI and quantile keys.
_COSMO_INTERVAL_LOWER_KEYS: frozenset[str] = frozenset({
    "low",
    "lower",
    "lowerbound",
    "lowerlimit",
    "loweredge",
    "1sigmalow",
    "onesigmalow",
})
_COSMO_INTERVAL_UPPER_KEYS: frozenset[str] = frozenset({
    "high",
    "upper",
    "upperbound",
    "upperlimit",
    "upperedge",
    "1sigmahigh",
    "onesigmahigh",
})
_COSMO_INTERVAL_PAIR_KEYS: frozenset[str] = frozenset({
    "interval",
    "credibleinterval",
    "confidenceinterval",
    "posteriorinterval",
    "quantiles",
    "percentiles",
    "1sigma",
    "onesigma",
    "1sigmainterval",
    "onesigmainterval",
})


def _cosmology_interval_statistic_kind(statistic: Any) -> str | None:
    """Classify a normalized result field as lower/upper/pair interval data."""

    norm = re.sub(r"[^a-z0-9]", "", str(statistic).lower())
    if norm in _COSMO_INTERVAL_LOWER_KEYS:
        return "lower"
    if norm in _COSMO_INTERVAL_UPPER_KEYS:
        return "upper"
    if norm in _COSMO_INTERVAL_PAIR_KEYS:
        return "pair"

    # hdi_low_94 / hdi_94_low / ci_lower_68 and their upper equivalents.
    if re.fullmatch(r"(?:hdi|ci)(?:low|lower)\d*", norm) or re.fullmatch(
        r"(?:hdi|ci)\d*(?:low|lower)", norm
    ):
        return "lower"
    if re.fullmatch(r"(?:hdi|ci)(?:high|upper)\d*", norm) or re.fullmatch(
        r"(?:hdi|ci)\d*(?:high|upper)", norm
    ):
        return "upper"
    if re.fullmatch(r"(?:hdi|ci)\d*", norm):
        return "pair"

    # q16/q84, p025/p975, percentile03/percentile97, etc.  We only need the
    # side of the median here; exact coverage remains attached to provenance.
    quantile = re.fullmatch(r"(?:q|p|percentile)(\d{1,4})", norm)
    if quantile:
        percentile = int(quantile.group(1))
        if percentile < 50:
            return "lower"
        if percentile > 50:
            return "upper"
    return None


def _row_central_values(value: Any) -> Iterable[float]:
    """Yield only the central element from a row-oriented result value."""

    candidate = value[0] if isinstance(value, (list, tuple)) and value else value
    if isinstance(candidate, dict) and (
        _is_tainted_synthetic_payload(candidate)
        or _is_context_only_statistical_payload(candidate)
    ):
        return
    if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
        number = float(candidate)
        if math.isfinite(number):
            yield number
    elif isinstance(candidate, dict):
        for key, nested in candidate.items():
            key_norm = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if key_norm in _COSMO_CENTRAL_SUMMARY_KEYS:
                yield from _row_central_values(nested)


def _cosmology_param_and_statistic(name: Any) -> tuple[str, str] | None:
    """Return ``(canonical_parameter, statistic_suffix)`` for a result key."""

    norm = re.sub(r"[^a-z0-9]", "", str(name).lower())
    if not norm:
        return None
    if norm in _COSMO_PARAM_EXACT:
        return _COSMO_PARAM_EXACT[norm], ""
    for root, canon in _COSMO_PARAM_ROOTS:
        if norm.startswith(root):
            suffix = norm[len(root):]
            if (
                suffix in _COSMO_STAT_SUFFIXES
                or _cosmology_interval_statistic_kind(suffix) is not None
            ):
                return canon, suffix
    return None


def _canonicalize_cosmology_param(name: Any) -> str | None:
    parsed = _cosmology_param_and_statistic(name)
    return parsed[0] if parsed is not None else None


# extract_claims already tags canonical-symbol cosmology claims with a
# parameter-specific pattern label (cosmology_h0 / _om0 / _w0 / _wa / _sigma8 /
# _s8 — see _PATTERNS).  That tag IS the parameter identity, so we map straight
# off it rather than re-scanning text (a window scan misattributes because a
# cosmology claim's span starts at its label, so "before the number" catches the
# PREVIOUS clause's parameter).
_CLAIM_LABEL_TO_COSMO_PARAM: dict[str, str] = {
    "cosmology_h0": "H0",
    "cosmology_om0": "omegam",
    "cosmology_w0": "w0",
    "cosmology_wa": "wa",
    "cosmology_sigma8": "sigma8",
    "cosmology_s8": "S8",
    "cosmology_ns": "ns",
    "cosmology_tau": "tau",
    "cosmology_ombh2": "ombh2",
}
# Audit A1: parameters the runners emit under their own key but that had no
# claim pattern at all.  A claim about one of them must match that parameter's
# own typed bucket whenever a tool produced the parameter this turn; when no
# tool produced it, the value must still be a tool-returned number (flat
# universe) — it never passes without evidence.  The older labels above stay
# strictly typed.
_SOFT_TYPED_COSMO_LABELS: frozenset[str] = frozenset({
    "cosmology_w", "cosmology_rd", "cosmology_h0rd", "cosmology_mb",
})
_CLAIM_LABEL_TO_COSMO_PARAM.update({
    "cosmology_w": "w",
    "cosmology_rd": "rd",
    "cosmology_h0rd": "H0_rd",
    "cosmology_mb": "M_B",
})
_CLAIM_LABEL_TO_COSMO_UNCERTAINTY_PARAM: dict[str, str] = {
    f"{label}_uncertainty": parameter
    for label, parameter in _CLAIM_LABEL_TO_COSMO_PARAM.items()
}


def _claim_cosmology_param(claim: "Claim") -> str | None:
    """Canonical cosmology parameter a claim is about, or None for claims not
    captured by a parameter-specific cosmology pattern."""
    return _CLAIM_LABEL_TO_COSMO_PARAM.get(claim.label)


def _claim_cosmology_uncertainty_param(claim: "Claim") -> str | None:
    return _CLAIM_LABEL_TO_COSMO_UNCERTAINTY_PARAM.get(claim.label)


def _build_cosmology_labeled_universe(
    payload: Any,
    out: dict[str, set[float]] | None = None,
) -> dict[str, set[float]]:
    """Map each cosmology parameter to claimable *central estimates*.

    Parameter-labelled prose such as ``H0 = x`` asserts a central estimate.
    Consequently this universe admits medians, means, best fits/MAP/MLE values,
    and explicit scalar parameter values, but not HDI/quantile boundaries,
    standard deviations, proposal anchors, or pairwise-context values.  Error
    bars and interval claims are validated separately by their own numeric
    patterns against the flat result universe.
    """
    if out is None:
        out = {}
    if isinstance(payload, dict):
        if (
            _is_tainted_synthetic_payload(payload)
            or _is_context_only_statistical_payload(payload)
        ):
            return out
        # Parallel parameters/mean list form. Context/proposal records have
        # already returned above, so only an admissible statistical result can
        # contribute its declared mean here. Covariance-derived edges are not
        # central estimates and are deliberately excluded.
        params = payload.get("parameters")
        mean = payload.get("mean")
        if (
            isinstance(params, (list, tuple))
            and isinstance(mean, (list, tuple))
            and len(params) == len(mean)
            and params
            and all(isinstance(p, str) for p in params)
        ):
            for i, pname in enumerate(params):
                canon = _canonicalize_cosmology_param(pname)
                if (
                    canon is None
                    or isinstance(mean[i], bool)
                    or not isinstance(mean[i], (int, float))
                ):
                    continue
                value = float(mean[i])
                if math.isfinite(value):
                    out.setdefault(canon, set()).add(value)

        # A ``parameter`` field can name a row-oriented central result. Only
        # explicit central-statistic siblings qualify; value_a/value_b, delta,
        # sigma, intervals, dataset ids, and diagnostic prose do not.
        named = payload.get("parameter") or payload.get("param")
        ctx = (
            _canonicalize_cosmology_param(named)
            if isinstance(named, str)
            else None
        )
        for key, val in payload.items():
            key_str = str(key).lower()
            if (
                key_str in _METADATA_KEYS_BLACKLIST
                or key_str in _CITATION_KEYS_BLACKLIST
                or key_str in _NON_EVIDENCE_KEYS
            ):
                continue
            if (
                key_str in _COSMOLOGY_MANIFEST_KEYS
                and _manifest_subtree_is_skippable(val)
            ):
                continue
            parsed_key = _cosmology_param_and_statistic(key)
            if parsed_key is not None:
                canon_key, statistic = parsed_key
                bucket = out.setdefault(canon_key, set())
                if statistic in _COSMO_CENTRAL_STAT_SUFFIXES - {""}:
                    bucket.update(_row_central_values(val))
                elif statistic == "":
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        value = float(val)
                        if math.isfinite(value):
                            bucket.add(value)
                    elif isinstance(val, dict):
                        for stat_key, stat_value in val.items():
                            stat_norm = re.sub(
                                r"[^a-z0-9]", "", str(stat_key).lower()
                            )
                            if stat_norm in _COSMO_CENTRAL_SUMMARY_KEYS:
                                bucket.update(_row_central_values(stat_value))
                # Do not recurse into a parameter summary: its interval/error
                # fields belong to a different claim type.
                continue
            if ctx is not None and key not in {"parameter", "param"}:
                stat_norm = re.sub(r"[^a-z0-9]", "", str(key).lower())
                if stat_norm in _COSMO_CENTRAL_SUMMARY_KEYS:
                    out.setdefault(ctx, set()).update(_row_central_values(val))
                elif stat_norm in _COSMO_ROW_CENTRAL_KEYS:
                    out.setdefault(ctx, set()).update(_row_central_values(val))
                elif isinstance(val, (dict, list, tuple)):
                    _build_cosmology_labeled_universe(val, out)
            else:
                _build_cosmology_labeled_universe(val, out)
    elif isinstance(payload, (list, tuple)):
        for val in payload:
            _build_cosmology_labeled_universe(val, out)
    return out


def _add_cosmology_interval_value(
    bucket: dict[str, set[float]],
    kind: str | None,
    value: Any,
) -> None:
    """Add one typed interval field without harvesting unrelated statistics."""

    if isinstance(value, dict) and (
        _is_tainted_synthetic_payload(value)
        or _is_context_only_statistical_payload(value)
    ):
        return
    if kind in {"lower", "upper"}:
        bucket[kind].update(_row_central_values(value))
        return
    if kind != "pair":
        return
    if isinstance(value, (list, tuple)):
        finite = [
            float(item)
            for item in value
            if isinstance(item, (int, float))
            and not isinstance(item, bool)
            and math.isfinite(float(item))
        ]
        if len(finite) >= 2:
            bucket["lower"].add(finite[0])
            bucket["upper"].add(finite[-1])
        return
    if isinstance(value, dict):
        for key, nested in value.items():
            nested_kind = _cosmology_interval_statistic_kind(key)
            if nested_kind in {"lower", "upper"}:
                _add_cosmology_interval_value(bucket, nested_kind, nested)


def _build_cosmology_interval_universe(
    payload: Any,
    out: dict[str, dict[str, set[float]]] | None = None,
) -> dict[str, dict[str, set[float]]]:
    """Map each cosmology parameter to lower/upper interval endpoints."""

    if out is None:
        out = {}
    if isinstance(payload, dict):
        if (
            _is_tainted_synthetic_payload(payload)
            or _is_context_only_statistical_payload(payload)
        ):
            return out
        named = payload.get("parameter") or payload.get("param")
        context_param = (
            _canonicalize_cosmology_param(named)
            if isinstance(named, str)
            else None
        )
        for key, value in payload.items():
            key_lower = str(key).lower()
            if (
                key_lower in _METADATA_KEYS_BLACKLIST
                or key_lower in _CITATION_KEYS_BLACKLIST
                or key_lower in _NON_EVIDENCE_KEYS
            ):
                continue
            if (
                key_lower in _COSMOLOGY_MANIFEST_KEYS
                and _manifest_subtree_is_skippable(value)
            ):
                continue
            parsed = _cosmology_param_and_statistic(key)
            if parsed is not None:
                parameter, statistic = parsed
                bucket = out.setdefault(
                    parameter, {"lower": set(), "upper": set()}
                )
                if statistic:
                    _add_cosmology_interval_value(
                        bucket,
                        _cosmology_interval_statistic_kind(statistic),
                        value,
                    )
                elif isinstance(value, dict):
                    for summary_key, summary_value in value.items():
                        _add_cosmology_interval_value(
                            bucket,
                            _cosmology_interval_statistic_kind(summary_key),
                            summary_value,
                        )
                # Do not recurse inside a parameter summary. Its central,
                # error, and interval fields have now been explicitly typed.
                continue
            if context_param is not None and key not in {"parameter", "param"}:
                kind = _cosmology_interval_statistic_kind(key)
                if kind is not None:
                    bucket = out.setdefault(
                        context_param, {"lower": set(), "upper": set()}
                    )
                    _add_cosmology_interval_value(bucket, kind, value)
                    continue
            _build_cosmology_interval_universe(value, out)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _build_cosmology_interval_universe(value, out)
    return out


_COSMO_UNCERTAINTY_KEYS: frozenset[str] = frozenset({
    "std",
    "sigma",
    "error",
    "err",
    "uncertainty",
    "stderr",
    "standarderror",
    "standarddeviation",
})


def _build_cosmology_uncertainty_universe(
    payload: Any,
    out: dict[str, set[float]] | None = None,
) -> dict[str, set[float]]:
    """Map parameters to symmetric uncertainty/error statistics only."""

    if out is None:
        out = {}
    if isinstance(payload, dict):
        if (
            _is_tainted_synthetic_payload(payload)
            or _is_context_only_statistical_payload(payload)
        ):
            return out
        named = payload.get("parameter") or payload.get("param")
        context_param = (
            _canonicalize_cosmology_param(named)
            if isinstance(named, str)
            else None
        )
        for key, value in payload.items():
            key_lower = str(key).lower()
            if (
                key_lower in _METADATA_KEYS_BLACKLIST
                or key_lower in _CITATION_KEYS_BLACKLIST
                or key_lower in _NON_EVIDENCE_KEYS
            ):
                continue
            if (
                key_lower in _COSMOLOGY_MANIFEST_KEYS
                and _manifest_subtree_is_skippable(value)
            ):
                continue
            parsed = _cosmology_param_and_statistic(key)
            if parsed is not None:
                parameter, statistic = parsed
                if statistic in _COSMO_UNCERTAINTY_KEYS:
                    out.setdefault(parameter, set()).update(
                        _row_central_values(value)
                    )
                elif statistic == "" and isinstance(value, dict):
                    for summary_key, summary_value in value.items():
                        summary_norm = re.sub(
                            r"[^a-z0-9]", "", str(summary_key).lower()
                        )
                        if summary_norm in _COSMO_UNCERTAINTY_KEYS:
                            out.setdefault(parameter, set()).update(
                                _row_central_values(summary_value)
                            )
                continue
            if context_param is not None and key not in {"parameter", "param"}:
                key_norm = re.sub(r"[^a-z0-9]", "", str(key).lower())
                if key_norm in _COSMO_UNCERTAINTY_KEYS:
                    out.setdefault(context_param, set()).update(
                        _row_central_values(value)
                    )
                    continue
            _build_cosmology_uncertainty_universe(value, out)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _build_cosmology_uncertainty_universe(value, out)
    return out


_COSMO_LOWER_BOUND_HINT_RE = re.compile(
    r"\b(?:as\s+low\s+as|lower\s+(?:(?:hdi|(?:1|one)[-\s]?sigma)\s+)?"
    r"(?:edge|bound|limit)|"
    r"(?:q|quantile)\s*16|16(?:th)?\s+percentile|hdi\s+lower)\b",
    re.IGNORECASE,
)
_COSMO_UPPER_BOUND_HINT_RE = re.compile(
    r"\b(?:as\s+high\s+as|upper\s+(?:(?:hdi|(?:1|one)[-\s]?sigma)\s+)?"
    r"(?:edge|bound|limit)|"
    r"(?:q|quantile)\s*84|84(?:th)?\s+percentile|hdi\s+upper)\b",
    re.IGNORECASE,
)
_COSMO_INTERVAL_HINT_RE = re.compile(
    r"\b(?:edge|bound|limit|hdi|quantile|percentile|credible\s+interval|"
    r"confidence\s+interval|(?:1|one)[-\s]?sigma)\b|1\s*σ",
    re.IGNORECASE,
)
_COSMO_CENTRAL_CUE_RE = re.compile(
    r"\b(?:central(?:\s+(?:result|estimate|value|constraint))?|median|mean|"
    r"best[-\s]?fit|map|mle)\b",
    re.IGNORECASE,
)
_CLAUSE_CONJUNCTION_RE = re.compile(r"\b(?:while|whereas|but)\b", re.IGNORECASE)
_COSMO_PARAMETER_MENTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("H0", re.compile(r"(?<![A-Za-z0-9_])(?:H_?0|H₀)(?![A-Za-z0-9_])", re.I)),
    ("omegam", re.compile(r"\b(?:omegam|omega[_\s-]?m|om0)\b|Ω_?m|Ωₘ", re.I)),
    ("sigma8", re.compile(r"\b(?:sigma_?8)\b|σ_?8", re.I)),
    ("S8", re.compile(r"(?<![A-Za-z0-9_])S_?8(?![A-Za-z0-9_])", re.I)),
    ("w0", re.compile(r"(?<![A-Za-z0-9_])(?:w_?0|w₀)(?![A-Za-z0-9_])", re.I)),
    ("wa", re.compile(r"(?<![A-Za-z0-9_])(?:w_?a|wₐ)(?![A-Za-z0-9_])", re.I)),
    ("ombh2", re.compile(r"\b(?:ombh2|omega[_\s-]?b\s*h\^?2)\b|ω_?b", re.I)),
    ("ns", re.compile(r"(?<![A-Za-z0-9_])(?:n_?s|nₛ)(?![A-Za-z0-9_])", re.I)),
    ("tau", re.compile(r"(?<![A-Za-z0-9_])(?:tau|τ)(?![A-Za-z0-9_])", re.I)),
)


def _claim_clause(reply: str, claim: Claim) -> tuple[str, int, int]:
    """Return the discourse clause containing a claim, preserving decimals."""

    boundaries: list[tuple[int, int]] = [
        match.span() for match in _SENTENCE_BREAK_RE.finditer(reply)
    ]
    boundaries.extend(
        (index, index + 1)
        for index, character in enumerate(reply)
        if character in ";；。！？"
    )
    clause_start = max(
        (end for start, end in boundaries if end <= claim.start),
        default=0,
    )
    clause_end = min(
        (start for start, end in boundaries if start >= claim.end),
        default=len(reply),
    )
    sentence = reply[clause_start:clause_end]
    claim_start = claim.start - clause_start
    claim_end = claim.end - clause_start

    conjunctions = list(_CLAUSE_CONJUNCTION_RE.finditer(sentence))
    left_conjunction = max(
        (match.end() for match in conjunctions if match.end() <= claim_start),
        default=0,
    )
    right_conjunction = min(
        (match.start() for match in conjunctions if match.start() >= claim_end),
        default=len(sentence),
    )
    clause_start += left_conjunction
    clause_end = clause_start + (right_conjunction - left_conjunction)
    sentence = reply[clause_start:clause_end]
    claim_start = claim.start - clause_start
    claim_end = claim.end - clause_start
    return sentence, claim_start, claim_end


def _cosmology_interval_claim_direction(
    reply: str,
    claim: Claim,
) -> str | None:
    """Classify an explicitly stated lower/upper/unspecified interval edge."""

    sentence, claim_start, claim_end = _claim_clause(reply, claim)
    parameter = _claim_cosmology_param(claim)
    mentions: list[tuple[str, float]] = []
    for name, pattern in _COSMO_PARAMETER_MENTION_PATTERNS:
        mentions.extend(
            (name, (match.start() + match.end()) / 2.0)
            for match in pattern.finditer(sentence)
        )

    def distance_to_claim(start: int, end: int) -> int:
        if end <= claim_start:
            return claim_start - end
        if start >= claim_end:
            return start - claim_end
        return 0

    def nearest(pattern: re.Pattern[str], *, bind_parameter: bool) -> int | None:
        distances: list[int] = []
        for match in pattern.finditer(sentence):
            if bind_parameter and parameter is not None and mentions:
                hint_center = (match.start() + match.end()) / 2.0
                current_distance = min(
                    (
                        abs(position - hint_center)
                        for name, position in mentions
                        if name == parameter
                    ),
                    default=abs(((claim_start + claim_end) / 2.0) - hint_center),
                )
                other_distance = min(
                    (
                        abs(position - hint_center)
                        for name, position in mentions
                        if name != parameter
                    ),
                    default=math.inf,
                )
                if other_distance < current_distance:
                    continue
            distances.append(distance_to_claim(match.start(), match.end()))
        return min(distances) if distances else None

    lower_distance = nearest(_COSMO_LOWER_BOUND_HINT_RE, bind_parameter=True)
    upper_distance = nearest(_COSMO_UPPER_BOUND_HINT_RE, bind_parameter=True)
    interval_distance = nearest(_COSMO_INTERVAL_HINT_RE, bind_parameter=True)
    central_distance = nearest(_COSMO_CENTRAL_CUE_RE, bind_parameter=False)

    # A parameter value immediately followed by ``± error`` is a central
    # estimate with an uncertainty, even when the surrounding prose calls it
    # a "one-sigma constraint" or "confidence interval".  Those generic
    # interval phrases describe the error bar; they must not reinterpret the
    # central value as an interval endpoint.  An explicit lower/upper
    # edge/bound/limit remains authoritative.
    if (
        _ADJACENT_UNCERTAINTY_RE.match(reply[claim.end : claim.end + 96])
        and lower_distance is None
        and upper_distance is None
    ):
        return None

    closest_interval = min(
        (
            distance
            for distance in (lower_distance, upper_distance, interval_distance)
            if distance is not None
        ),
        default=None,
    )
    if central_distance is not None and (
        closest_interval is None or central_distance <= closest_interval
    ):
        return None
    if lower_distance is not None and (
        upper_distance is None or lower_distance < upper_distance
    ):
        return "lower"
    if upper_distance is not None and (
        lower_distance is None or upper_distance < lower_distance
    ):
        return "upper"
    if interval_distance is not None:
        return "either"
    return None


_PUBLICATION_TYPED_RESULT_KEYS: dict[str, frozenset[str]] = {
    "significance_sigma": frozenset(
        {
            "equivalentsigma",
            "gaussianequivalentsigma",
            "significancesigma",
            "sigmaequivalent",
            "detectionsignificancesigma",
        }
    ),
    "p_value": frozenset(
        {
            "pvalue",
            "pvalues",
            "adjustedpvalue",
            "correctedpvalue",
            "pearsonp",
            "spearmanp",
            "kendallp",
        }
    ),
    "correlation_r": frozenset(
        {"correlationr", "pearsonr", "spearmanr", "kendalltau", "rvalue"}
    ),
    "parallax_mas": frozenset(
        {"parallax", "parallaxmas", "meanparallaxmas", "medianparallaxmas"}
    ),
    "distance_pc": frozenset({"distancepc", "distanceparsec"}),
    "distance_kpc": frozenset({"distancekpc", "distancekiloparsec"}),
    "distance_mpc": frozenset({"distancempc", "distancemegaparsec"}),
    "mass_solar": frozenset(
        {"masssolar", "massmsun", "stellarmasssolar", "stellarmassmsun"}
    ),
    "age_myr": frozenset(
        {"agemyr", "agemegayear", "clusteragemyr", "clustagemyr"}
    ),
    "age_gyr": frozenset({"agegyr", "agegigayear"}),
    "period_days": frozenset({"perioddays", "periodday"}),
    "redshift": frozenset({"redshift", "redshiftz", "zspec", "zphot"}),
    "radius_ratio": frozenset({"radiusratio", "rprs", "planettostarradiusratio"}),
    "transit_depth": frozenset({"transitdepth", "depthfraction"}),
    "line_fwhm": frozenset({"fwhm", "fwhmkms", "linewidth", "linewidthkms"}),
}
_PUBLICATION_TYPED_KEY_TO_LABELS: dict[str, set[str]] = {}
for _typed_label, _typed_keys in _PUBLICATION_TYPED_RESULT_KEYS.items():
    for _typed_key in _typed_keys:
        _PUBLICATION_TYPED_KEY_TO_LABELS.setdefault(_typed_key, set()).add(
            _typed_label
        )


def _build_publication_typed_universe(
    payload: Any, out: dict[str, set[float]] | None = None
) -> dict[str, set[float]]:
    if out is None:
        out = {}
    if isinstance(payload, dict):
        if (
            _is_tainted_synthetic_payload(payload)
            or _is_context_only_statistical_payload(payload)
        ):
            return out
        for key, value in payload.items():
            key_lower = str(key).lower()
            if (
                key_lower in _METADATA_KEYS_BLACKLIST
                or key_lower in _CITATION_KEYS_BLACKLIST
                or key_lower in _NON_EVIDENCE_KEYS
            ):
                continue
            if (
                key_lower in _COSMOLOGY_MANIFEST_KEYS
                and _manifest_subtree_is_skippable(value)
            ):
                continue
            key_norm = re.sub(r"[^a-z0-9]", "", key_lower)
            labels = _PUBLICATION_TYPED_KEY_TO_LABELS.get(key_norm, set())
            for label in labels:
                out.setdefault(label, set()).update(_iter_numeric_values(value))
            _build_publication_typed_universe(value, out)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _build_publication_typed_universe(value, out)
    return out


_VERIFIED_SCALAR_DERIVED_NUMERIC_KEYS = frozenset(
    {
        "value",
        "standard_uncertainty",
        "standardized_difference_abs",
        "independent_standard_uncertainty",
        "relative_uncertainty_change_vs_independent",
        "relative_uncertainty_change_percent_vs_independent",
    }
)


# Derived fields that may legitimately repeat one of the call's own inputs:
# the uncertainty of a difference against a zero-error comparator IS the
# other operand's uncertainty.
_SCALAR_ECHOABLE_UNCERTAINTY_KEYS = frozenset(
    {"standard_uncertainty", "independent_standard_uncertainty"}
)
_UNCERTAINTY_STATEMENT_CUE_RE = re.compile(
    r"(?i)\buncertaint(?:y|ies)\b|\berrors?\b|\bstandard\s+deviations?\b|±|\+/-"
)


def _scalar_derived_number_echoes_input(value: float, input_numbers: set[float]) -> bool:
    return any(
        math.isclose(abs(value), abs(candidate), rel_tol=1e-9, abs_tol=1e-12)
        for candidate in input_numbers
    )


def _iter_verified_scalar_derived(tool_results: Any) -> Iterable[tuple[str, float, bool]]:
    """Yield ``(key, number, echoes_own_input)`` for controlled scalar outputs.

    Only named outputs of a successful, deterministic scalar receipt are
    yielded — never echoed quantities, matrices, source text, or arbitrary
    tool dictionaries.  ``echoes_own_input`` marks an output that merely
    repeats a number the model supplied in that same call ("5.3 × 1",
    "5.3 − 0"): an identity is not a derivation (audit A8).
    """
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name != "verify_scalar_derivation" or not isinstance(result, dict):
            continue
        if not _payload_is_claimable_success(tool_name, result):
            continue
        if str(result.get("calculation_status") or "").lower() not in {
            "verified",
            "verified_deterministic",
            "linearized_approximation",
        }:
            continue
        scopes = result.get("claim_scopes")
        if not isinstance(scopes, dict) or scopes.get("derived_numeric") is not True:
            continue
        derived = result.get("result")
        if not isinstance(derived, dict):
            continue
        call_input = entry.get("input") if isinstance(entry, dict) else None
        own_inputs = (
            set(_iter_numeric_values(call_input, _legacy_strings=True))
            if isinstance(call_input, (dict, list))
            else set()
        )
        for key in sorted(_VERIFIED_SCALAR_DERIVED_NUMERIC_KEYS):
            value = derived.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                numeric = float(value)
                if math.isfinite(numeric):
                    yield key, numeric, _scalar_derived_number_echoes_input(
                        numeric, own_inputs
                    )


def _verified_scalar_derived_numbers(tool_results: Any) -> set[float]:
    """Controlled scalar outputs re-admitted after the structural anti-echo.

    The global anti-echo pass removes every model-authored input number, so a
    genuine derived output that coincides with an input of ANOTHER call would
    be lost; those are re-admitted here.  An output that repeats an input of
    its OWN call is not: see ``_verified_scalar_echoed_uncertainties`` for the
    one legitimate case.
    """
    return {
        number
        for _key, number, echoes_own_input in _iter_verified_scalar_derived(tool_results)
        if not echoes_own_input
    }


def _verified_scalar_echoed_uncertainties(tool_results: Any) -> set[float]:
    """Propagated uncertainties that equal one of their own call's inputs.

    They may ground a statement of that uncertainty and nothing else: a
    central value, significance, redshift or count must not be minted by
    passing an invented number through the calculator as an error bar.
    """
    return {
        number
        for key, number, echoes_own_input in _iter_verified_scalar_derived(tool_results)
        if echoes_own_input and key in _SCALAR_ECHOABLE_UNCERTAINTY_KEYS
    }


def _claim_states_an_uncertainty(reply: str, claim: Claim) -> bool:
    if claim.label.endswith("_uncertainty"):
        return True
    base = claim.label.split(".g", 1)[0]
    if base == "value_with_error":
        return claim.label.endswith(".g2")
    if base in {"value_bare_unit", "label_colon"}:
        lead = reply[max(0, claim.start - 60):claim.start]
        lead = re.split(r"(?<=[.;!?])\s+|\n", lead)[-1]
        return bool(_UNCERTAINTY_STATEMENT_CUE_RE.search(lead + claim.raw))
    return False


def _publication_typed_claim_label(claim: Claim) -> str | None:
    base = claim.label.split(".g", 1)[0]
    if base in _PUBLICATION_TYPED_RESULT_KEYS:
        return base
    if base in {"redshift_z", "redshift_word"}:
        return "redshift"
    if base == "label_colon":
        raw = claim.raw.lower()
        for token, label in (
            ("parallax", "parallax_mas"),
            ("p-value", "p_value"),
            ("p value", "p_value"),
            ("pearson", "correlation_r"),
            ("spearman", "correlation_r"),
            ("period", "period_days"),
            ("age", "age_myr" if "myr" in raw else "age_gyr"),
            ("distance", "distance_mpc" if "mpc" in raw else "distance_kpc" if "kpc" in raw else "distance_pc"),
        ):
            if token in raw:
                return label
    return None


# F1.3: when the tool-result universe is thin, switch to a tight tolerance
# so an invented number cannot accidentally match some stray column index
# or row count.  10 entries was chosen to be larger than the typical
# `row_count`/`shape`/`len` scalars a successful tool response contains
# beyond its actual data, and smaller than any real cone-search result.
STRICT_TOLERANCE = 0.001  # 0.1 %
STRICT_UNIVERSE_THRESHOLD = 10


def validate_claims(
    reply: str,
    tool_results: Any,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    strict_when_empty: bool = True,
    require_typed_scientific_match: bool = False,
) -> ValidationResult:
    """Check every numeric claim in `reply` against `tool_results`.

    `tool_results` can be a list of dicts (typical `_run_agent_loop`
    accumulator), a single dict, or any nested structure.  We harvest all
    numeric scalars into a set and test each claim for a match within
    `tolerance`.

    F1.3: if `strict_when_empty` and the harvested universe has fewer than
    `STRICT_UNIVERSE_THRESHOLD` entries, tighten tolerance to
    `STRICT_TOLERANCE` (0.1 %) to prevent accidental matches against
    indices / row counts / offsets.

    ``require_typed_scientific_match`` is the fail-closed manuscript mode.  A
    recognisable cosmology parameter must then match that same parameter's
    labelled result bucket; it may not fall back to an unrelated number in the
    flat universe.  Gaussian-equivalent significance claims likewise match
    only explicitly labelled significance fields, never S/N or another sigma.

    NOTE (2026-06-12): an earlier round tried admitting USER-prompt numbers so
    honest restatements ("at z=1.5 ...") would validate. Adversarial review
    showed that channel reopened bibcode/year/identifier laundering via prompt
    text, let a user-typed number override a real tool-produced parameter, and
    relaxed strict mode by padding the prompt — so it was reverted. Restating
    an input value that no tool echoed into a result is a known specificity
    cost (backlog P3b), NOT worth weakening the gate.
    """
    claims = extract_claims(reply)
    # 2026-06-12: harvest from tool RESULTS only — model-authored inputs must
    # never ground a claim (see _result_only_nodes).
    claimable_nodes = _result_only_nodes(tool_results) if tool_results is not None else tool_results
    universe: set[float] = set(_iter_numeric_values(claimable_nodes))
    # STRUCTURAL anti-echo (2026-06-12): subtract every number the model
    # authored in this turn's tool INPUTS. Many tools copy their arguments into
    # their result (run_adql->query, audit_published_constraint->claimed,
    # sensitivity_analysis->base_value, …), so a fabricated value echoed under
    # ANY result key is removed here regardless of the key — closing the class
    # the per-key _NON_EVIDENCE_KEYS list can only chase one name at a time.
    input_numbers = _model_input_numbers(tool_results) if tool_results is not None else set()
    universe -= input_numbers
    universe |= _verified_scalar_derived_numbers(tool_results)
    scalar_echoed_uncertainties = _verified_scalar_echoed_uncertainties(tool_results)
    universe_size = len(universe)
    universe_sample = sorted(universe)[:50]

    strict_mode = False
    effective_tol = tolerance
    if strict_when_empty and universe_size < STRICT_UNIVERSE_THRESHOLD:
        effective_tol = STRICT_TOLERANCE
        strict_mode = True

    if not claims:
        return ValidationResult(
            ok=True,
            claims=[],
            uncited=[],
            universe_sample=universe_sample,
            universe_size=universe_size,
            strict_mode=strict_mode,
            universe_values=frozenset(universe),
            effective_tolerance=effective_tol,
        )

    # 4.1: label-aware cosmology-parameter matching.  When a claim is recognisably
    # about a cosmology parameter that the tools actually produced, it must match
    # THAT parameter's own values — not any coincidentally-close number elsewhere
    # in the universe.  This closes the cross-label ±1% laundering surface (e.g.
    # an "σ8 = 0.315" claim being validated by an unrelated Ωm=0.3153).  Claims we
    # can't pin to a produced parameter keep the existing global-universe check.
    labeled = _build_cosmology_labeled_universe(claimable_nodes) if tool_results else {}
    if input_numbers:  # same structural anti-echo for the per-parameter buckets
        labeled = {param: (vals - input_numbers) for param, vals in labeled.items()}
    interval_labeled = (
        _build_cosmology_interval_universe(claimable_nodes)
        if tool_results
        else {}
    )
    if input_numbers:
        interval_labeled = {
            param: {
                direction: values - input_numbers
                for direction, values in buckets.items()
            }
            for param, buckets in interval_labeled.items()
        }
    uncertainty_labeled = (
        _build_cosmology_uncertainty_universe(claimable_nodes)
        if tool_results
        else {}
    )
    if input_numbers:
        uncertainty_labeled = {
            param: values - input_numbers
            for param, values in uncertainty_labeled.items()
        }
    typed_universe: dict[str, set[float]] = {}
    if require_typed_scientific_match:
        typed_universe = _build_publication_typed_universe(claimable_nodes)
        if input_numbers:
            typed_universe = {
                label: values - input_numbers
                for label, values in typed_universe.items()
            }
        # A scalar verifier receipt provides central values, standard
        # uncertainties, and covariance, but no distributional model.
        # Its standardized_difference_abs remains claimable through the
        # controlled derived-number pool; it must not mint a Gaussian-equivalent
        # significance_sigma claim without publication-provided significance.

    produced_params: set[str] = {p for p, values in labeled.items() if values}
    produced_params |= {
        p for p, buckets in interval_labeled.items() if any(buckets.values())
    }
    produced_params |= {p for p, values in uncertainty_labeled.items() if values}

    uncited: list[Claim] = []
    for c in claims:
        # B3: provenance is contextual, not merely numeric.  A number quoted
        # from an earlier/previous/pasted/user-supplied transcript cannot be
        # grounded by a coincidentally equal float in this turn's global pool.
        # It must be omitted and, if needed, obtained from a fresh tool result.
        if c.label.startswith(f"{_UNTRUSTED_CONTEXT_LABEL}."):
            uncited.append(c)
            continue
        uncertainty_param = _claim_cosmology_uncertainty_param(c)
        param = _claim_cosmology_param(c)
        if (
            c.label.removesuffix("_uncertainty") in _SOFT_TYPED_COSMO_LABELS
            and (uncertainty_param or param) not in produced_params
        ):
            # No tool produced this parameter: fall through to the flat check.
            uncertainty_param = param = None
        if uncertainty_param is not None:
            uncertainty_values = uncertainty_labeled.get(
                uncertainty_param, set()
            )
            if not uncertainty_values or not _matches_any(
                c.value, uncertainty_values, effective_tol
            ):
                uncited.append(c)
        elif param is not None:
            interval_direction = _cosmology_interval_claim_direction(reply, c)
            if interval_direction is None:
                param_values = labeled.get(param, set())
            else:
                buckets = interval_labeled.get(param, {})
                if interval_direction == "either":
                    param_values = set(buckets.get("lower", set())) | set(
                        buckets.get("upper", set())
                    )
                else:
                    param_values = set(buckets.get(interval_direction, set()))
            # Parameter claims must match both parameter and statistic type.
            # A centre cannot borrow an HDI edge; a lower/upper edge cannot
            # borrow the median or opposite edge. Neither route falls back to
            # the flat numeric universe.
            if not param_values:
                uncited.append(c)
            elif param_values and not _matches_any(c.value, param_values, effective_tol):
                uncited.append(c)
        elif require_typed_scientific_match and (
            typed_label := _publication_typed_claim_label(c)
        ) is not None:
            if not _matches_any(
                c.value, typed_universe.get(typed_label, set()), effective_tol
            ):
                uncited.append(c)
        elif not _matches_any(c.value, universe, effective_tol) and not (
            scalar_echoed_uncertainties
            and _claim_states_an_uncertainty(reply, c)
            and _matches_any(c.value, scalar_echoed_uncertainties, effective_tol)
        ) and not (
            # "31.5% of the energy budget" restates a tool-returned 0.315.
            c.label == _PERCENT_SHARE_LABEL
            and _matches_any(c.value / 100.0, universe, effective_tol)
        ):
            uncited.append(c)
    return ValidationResult(
        ok=not uncited,
        claims=claims,
        uncited=uncited,
        universe_sample=universe_sample,
        universe_size=universe_size,
        strict_mode=strict_mode,
        universe_values=frozenset(universe),
        effective_tolerance=effective_tol,
    )


def citation_validator_hardblock_enabled() -> bool:
    # PART Y Batch 1: defaults to True; only disabled when
    # PROVENANCE_VALIDATOR_HARDBLOCK=false is set explicitly. No longer falls
    # back to the module-level CITATION_VALIDATOR_HARDBLOCK constant, so that
    # tests using monkeypatch.setenv / delenv can switch the state at runtime.
    return os.getenv("PROVENANCE_VALIDATOR_HARDBLOCK", "true").strip().lower() not in {
        "0",
        "false",
        "no",
        "off",
    }


def citation_violations_should_block(violations: list[CitationViolation]) -> bool:
    return bool(violations) and citation_validator_hardblock_enabled()


def _build_valid_bibcode_pool(tool_results: Any) -> set[str]:
    """Collect every tool-sourced bibcode that may support a reply citation."""
    pool: set[str] = set()
    for node in _citation_pool_nodes(tool_results):
        for key, value in node.items():
            if not value:
                continue
            if key in {"bibcode", "article", "reference", "source_reference"} or key.endswith("_bibcode"):
                pool.update(_bibcodes_from_text(str(value)))
            if key in {"citations", "references"} and isinstance(value, list):
                for item in value:
                    pool.update(_bibcodes_from_text(json.dumps(item, ensure_ascii=False, default=str)))

        provenance = node.get("provenance")
        if isinstance(provenance, dict):
            for dataset in provenance.get("datasets") or []:
                if isinstance(dataset, dict) and dataset.get("article"):
                    pool.update(_bibcodes_from_text(str(dataset["article"])))
            pool.update(_bibcodes_from_field_payload(provenance.get("field_bibcodes")))

        datasets = node.get("datasets")
        if isinstance(datasets, list):
            for dataset in datasets:
                if isinstance(dataset, dict) and dataset.get("article"):
                    pool.update(_bibcodes_from_text(str(dataset["article"])))

        pool.update(_bibcodes_from_field_payload(node.get("field_bibcodes")))
    return pool


_ARXIV_LINK_KEYS: frozenset[str] = frozenset({
    "url", "link", "href", "pdf_url", "abs_url", "paper_url", "arxiv_url",
    "eprint_url", "html_url", "landing_url", "source_url", "reference_url",
})


def _arxiv_ids_any_form(text: str) -> set[str]:
    ids = _arxiv_ids_from_text(text)
    ids.update(
        _normalize_arxiv_id(match.group(1)) for match in ARXIV_ID_RE.finditer(str(text or ""))
    )
    ids.discard("")
    return ids


def _model_supplied_arxiv_ids(tool_results: Any) -> set[str]:
    """arXiv ids the model itself put into any tool input this turn."""

    ids: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, str):
            ids.update(_arxiv_ids_any_form(value))
        elif isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                visit(item)

    for node in _iter_dict_nodes(tool_results):
        if "input" in node:
            visit(node["input"])
    return ids


def _build_linked_arxiv_pool(tool_results: Any) -> set[str]:
    """arXiv ids a tool RETURNED as a link (audit A7).

    A reply that cites ``https://arxiv.org/abs/<id>`` is now checked like
    ``arXiv:<id>``.  So that a link copied from a tool result is not a false
    block, link-shaped result fields support the link-shaped reply forms —
    never the ``arXiv:<id>`` form, whose pool is unchanged, and never an id
    the model supplied as a tool argument (B4: an argument must not validate
    itself by being echoed back).
    """

    pool: set[str] = set()
    for node in _citation_pool_nodes(tool_results):
        for key, value in node.items():
            if isinstance(value, str) and str(key).lower() in _ARXIV_LINK_KEYS:
                pool.update(_arxiv_ids_any_form(value))
    if pool:
        pool -= _model_supplied_arxiv_ids(tool_results)
    return pool


def _build_valid_arxiv_pool(tool_results: Any) -> set[str]:
    pool: set[str] = set()
    for node in _citation_pool_nodes(tool_results):
        for key in ("arxiv", "arxiv_id", "bibcode", "article", "source_url", "reference_url"):
            value = node.get(key)
            if not value:
                continue
            pool.update(_arxiv_ids_from_text(str(value)))
        # Lightweight receipts expose normalized source records rather than
        # the older literature-tool keys above.  Only an independently
        # matched record may seed citation support: model/user identifiers,
        # resolved-but-unmatched pages, and conflicts remain diagnostic only.
        if (
            str(node.get("kind") or "").lower() == "arxiv"
            and str(node.get("status") or "").lower() == "verified_exact"
        ):
            for key in ("identifier", "final_url"):
                value = node.get(key)
                if value:
                    pool.update(_arxiv_ids_from_text(str(value)))
    return pool


def _build_attempted_arxiv_pool(tool_results: Any) -> set[str]:
    """arXiv IDs attempted as tool inputs.

    These IDs do not support science claims, but they are safe to mention in
    honest failure/limitation lines such as "arXiv:1234.56789 could not be
    fetched".
    """
    pool: set[str] = set()
    for node in _iter_dict_nodes(tool_results):
        tool_input = node.get("input")
        if not isinstance(tool_input, dict):
            continue
        for key in ("arxiv_id", "arxiv_url", "paper"):
            value = tool_input.get(key)
            if isinstance(value, dict):
                pool.update(_arxiv_ids_from_text(json.dumps(value)))
            elif value:
                pool.update(_arxiv_ids_from_text(str(value)))
    return pool


def _build_valid_doi_pool(tool_results: Any) -> set[str]:
    pool: set[str] = set()
    for node in _citation_pool_nodes(tool_results):
        for key in ("doi", "source_url", "reference_url"):
            value = node.get(key)
            if not value:
                continue
            pool.update(_dois_from_text(str(value)))
        if (
            str(node.get("kind") or "").lower() == "doi"
            and str(node.get("status") or "").lower() == "verified_exact"
        ):
            for key in ("identifier", "final_url"):
                value = node.get(key)
                if value:
                    pool.update(_dois_from_text(str(value)))
    return pool


def _build_author_year_support(tool_results: Any) -> set[tuple[str, str]]:
    # B4 (2026-07-03): iterate _citation_pool_nodes, not _iter_dict_nodes, so
    # only non-tainted RESULT subtrees seed author-year support — never the
    # model-authored tool `input` payload and never FAILED/withheld results.
    # Otherwise "Riess et al. (2099)" becomes valid provenance merely by being
    # echoed into a tool argument (e.g. audit_published_constraint's paper_ref)
    # even when that call fails — the same laundering path already closed for
    # the bibcode/arXiv/DOI pools.
    support: set[tuple[str, str]] = set()
    for node in _citation_pool_nodes(tool_results):
        year = str(node.get("year") or "").strip()[:4]
        authors = node.get("authors") or node.get("author")
        label = node.get("label")
        reference = node.get("reference") or node.get("source_reference")
        if not year:
            if isinstance(reference, str):
                # Tool payloads often carry compact strings such as
                # "Mainzer+ 2011 ... (2011ApJ...743..156M)" rather than a
                # full citation object. Treat them as support for the
                # corresponding author-year shorthand once the tool ran.
                for ref_match in re.finditer(r"\b([A-Z][A-Za-z'`-]+)(?:\+| et al\.?)?\s+(\d{4})\b", reference):
                    for key in _author_support_keys(ref_match.group(1)):
                        support.add((key, ref_match.group(2)))
            continue
        if isinstance(authors, list) and authors:
            for author in authors:
                for key in _author_support_keys(str(author)):
                    support.add((key, year))
        if isinstance(label, str) and label.strip():
            for key in _author_support_keys(label):
                support.add((key, year))
    return support


# "[2503.01234]" / "(2503.01234)": a bracketed YYMM.NNNNN token is an arXiv
# identifier cited without its prefix (audit A7).  The month check and the
# exact digit count of each numbering era (four digits up to 1412, five
# since 1501) keep ordinary bracketed decimals out.
_BRACKETED_BARE_ARXIV_ID_RE = re.compile(
    r"[\[(][ \t]*("
    r"(?:(?:0[7-9]|1[0-4])(?:0[1-9]|1[0-2])\.\d{4}"
    r"|(?:1[5-9]|[23]\d)(?:0[1-9]|1[0-2])\.\d{5})(?:v\d+)?"
    r")[ \t]*[\])]"
)
_INLINE_CODE_SPAN_RE = re.compile(r"`([^`\n]{3,80})`")


def _expose_inline_code_citations(reply: str) -> str:
    """Blank the backticks of an inline code span that only wraps a citation.

    Code spans are skipped by the author-year gate so identifiers such as
    ``DESI2024`` are not read as prose.  A span whose whole content is a
    citation ("`Riess et al. (2022)`") is prose in disguise (audit A7).  The
    replacement keeps the text length, so offsets stay valid.
    """

    def _replace(match: re.Match[str]) -> str:
        body = match.group(1).strip()
        cited = AUTHOR_YEAR_RE.fullmatch(body)
        if cited is None or not (
            "et al" in body.lower() or "(" in body or "[" in body
        ):
            return match.group(0)
        return " " + match.group(1) + " "

    return _INLINE_CODE_SPAN_RE.sub(_replace, reply)

# ── Round-1 review item 4: citation shapes beyond "Surname (Year)" ──────────
_CITE_YEAR = r"(?:1[5-9]|20|21)\d{2}"
_CITE_SURNAME = r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿĀ-ſ]+(?:['’\-][A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿĀ-ſ]+)*"
_CITE_YEAR_TAIL = rf"[ \t]*,?[ \t]*[\(\[]?(?P<year>{_CITE_YEAR})[a-h]?[\)\]]?(?=\W|$)(?!\.\d)"
_EXTRA_AUTHOR_YEAR_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "The SH0ES team (2022)", "the DESI collaboration 2024"
    re.compile(
        r"(?<!\w)(?P<author>[A-Z][A-Za-z0-9+]*(?:-[A-Z0-9][A-Za-z0-9+]*)?)[ \t]+"
        r"(?:team|collaboration|group|consortium)" + _CITE_YEAR_TAIL
    ),
    # "Riess and collaborators (2022)"
    re.compile(
        rf"(?<!\w)(?P<author>{_CITE_SURNAME})[ \t]+(?:and|&)[ \t]+"
        r"(?:collaborators|co-?authors|co-?workers|colleagues|others)" + _CITE_YEAR_TAIL
    ),
    # "According to Riess, 2022, …": a comma form needs an attribution lead-in
    # outside brackets, so "in March, 2022" stays ordinary prose.
    re.compile(
        r"(?i:\b(?:according[ \t]+to|following|see|cf\.?|per|by|"
        r"as[ \t]+(?:shown|reported|found|measured)[ \t]+(?:by|in)|"
        r"(?:result|measurement|value|analysis|paper|work|study)[ \t]+(?:of|from|by))[ \t]+)"
        rf"(?P<author>{_CITE_SURNAME}),[ \t]*(?P<year>{_CITE_YEAR})[a-h]?(?=\W|$)"
    ),
    # "Riess's 2022 paper"
    re.compile(
        rf"(?<!\w)(?P<author>{_CITE_SURNAME})['’]s?[ \t]+(?P<year>{_CITE_YEAR})"
        r"(?=[ \t]+(?:paper|results?|measurement|analysis|work|study|value|determination|"
        r"article|letter|estimate)\b)"
    ),
    # "RIESS ET AL. (2022)", "riess et al. (2022)"
    re.compile(
        r"(?<!\w)(?P<author>[A-Za-z][A-Za-z'’\-]+)[ \t]+(?i:et[ \t]+al)\.?" + _CITE_YEAR_TAIL
    ),
)
# "Riess+22", "Riess+ 2022", "Riess et al. '22".  "Pantheon+ 2022" has the
# same shape, so this form may still be bound to a registered dataset name.
_SHORT_YEAR_CITATION_RE = re.compile(
    rf"(?<!\w)(?P<author>{_CITE_SURNAME})"
    r"(?:\+[ \t]*['’]?|[ \t]+(?i:et[ \t]+al)\.?,?[ \t]*['’])"
    rf"(?P<year>{_CITE_YEAR}|\d{{2}})(?![\w.])"
)
# "ApJL 934, L7", "ApJ 934 L7 (2022)", "A&A 641, A6", "Phys. Rev. D 98, 043526"
_JOURNAL_REFERENCE_RE = re.compile(
    r"(?<![\w&])(?P<journal>ApJL|ApJS|ApJ|AJ|A&A|MNRAS|PASP|ARA&A|JCAP|PRD|PRL|PhRvD|PhRvL|"
    r"Phys\.?[ \t]?Rev\.?[ \t]?(?:D|Lett\.?)|Astrophys\.?[ \t]?J\.?(?:[ \t]?(?:Lett|Suppl)\.?)?|"
    r"Mon\.?[ \t]?Not\.?[ \t]?R\.?[ \t]?Astron\.?[ \t]?Soc\.?|Astron\.?[ \t]?(?:&|and)?[ \t]?Astrophys\.?|"
    r"Nature(?:[ \t]Astronomy)?|Science)"
    r"[ \t]*,?[ \t]*(?:vol(?:ume|\.)?[ \t]*)?(?P<volume>\d{1,4})(?:[ \t]*[,:][ \t]*|[ \t]+)"
    r"(?P<page>[A-Z]?\d{1,6})\b(?![ \t]*%|\.\d)"
)
_JOURNAL_BIBSTEMS: tuple[tuple[str, str], ...] = (
    ("apjs", "apjs"), ("apj", "apj"), ("astrophysjsuppl", "apjs"), ("astrophysj", "apj"),
    ("aj", "aj"), ("a&a", "a&a"), ("astron", "a&a"), ("mnras", "mnras"), ("monnot", "mnras"),
    ("pasp", "pasp"), ("ara&a", "ara&a"), ("jcap", "jcap"), ("prd", "phrvd"), ("phrvd", "phrvd"),
    ("physrevd", "phrvd"), ("prl", "phrvl"), ("phrvl", "phrvl"), ("physrevlett", "phrvl"),
    ("natureastronomy", "natas"), ("nature", "natur"), ("science", "sci"),
)
# A YYMM.NNNNN token standing alone ("See 2112.04510 on the arXiv").
_BARE_ARXIV_ID_RE = re.compile(
    r"(?<![\w./:=≈~±+\-])("
    r"(?:(?:0[7-9]|1[0-4])(?:0[1-9]|1[0-2])\.\d{4}"
    r"|(?:1[5-9]|[2-9]\d)(?:0[1-9]|1[0-2])\.\d{5}"
    r"|(?:astro-ph|hep-(?:th|ph|ex|lat)|gr-qc|nucl-(?:th|ex)|math-ph|quant-ph|physics)/\d{7})"
    r"(?:v\d+)?"
    r")(?![\w]|\.\d|[ \t]*(?:%|±|\+/-|σ))"
)
_BARE_ARXIV_VALUE_LEAD_RE = re.compile(
    r"(?:[=≈~±<>≤≥:]|\b(?:is|was|are|of|at|to|about|around|roughly|approximately|equals?|gives?))[ \t]*$",
    re.I,
)
_ARXIV_WORD_RE = re.compile(r"arxiv|e-?print|preprint", re.I)


def _bare_arxiv_id_is_citation(reply: str, match: re.Match[str], numeric_universe: set[float]) -> bool:
    """Whether a bare YYMM.NNNNN token is cited as a paper (not a number)."""

    token = match.group(1).split("v")[0]
    if "/" in token:
        return True  # "astro-ph/0603449": an archive name is never a number
    line = _line_text(reply, match.start())
    names_arxiv = bool(_ARXIV_WORD_RE.search(line))
    if len(token.split(".")[1]) == 4 and not names_arxiv:
        return False  # the pre-2015 form is too close to an ordinary decimal
    if int(token[:2]) > _CURRENT_YEAR % 100 and int(token[:2]) < 90:
        return False
    if _BARE_ARXIV_VALUE_LEAD_RE.search(reply[max(0, match.start() - 24):match.start()]):
        return False
    try:
        value = float(token)
    except ValueError:
        return True
    return not (numeric_universe and _matches_any(value, numeric_universe, STRICT_TOLERANCE))


def _journal_reference_is_supported(
    match: re.Match[str], valid_bibcodes: set[str], payload_text: str
) -> bool:
    journal = re.sub(r"[^a-z&]", "", match.group("journal").lower())
    stem = next((stem for prefix, stem in _JOURNAL_BIBSTEMS if journal.startswith(prefix)), journal)
    volume = match.group("volume").lstrip("0")
    written_page = match.group("page")
    page = re.sub(r"\D", "", written_page).lstrip("0")
    for bibcode in valid_bibcodes:
        if len(bibcode) < 19:
            continue
        if bibcode[4:9].strip(".").lower() != stem or bibcode[9:13].strip(".").lstrip("0") != volume:
            continue
        if re.sub(r"\D", "", bibcode[13:18]).lstrip("0") == page:
            return True
        # Six-digit article numbers of the Physical Review journals.  ADS
        # ("The ADS Data", adsabs.harvard.edu/abs_doc/help_pages/data.html)
        # writes the first two digits, the issue number, as a lower-case
        # letter in the 14th column (01 = a, 02 = b, ...) and the remaining
        # four digits in the page field: Phys. Rev. D 105, 023520 is
        # 2022PhRvD.105b3520A.  Other qualifier letters (upper-case "L",
        # "E", ...) and other journals are not decoded.
        qualifier = bibcode[13]
        if (
            stem.startswith("phrv")
            and len(written_page) == 6
            and written_page.isdigit()
            and "a" <= qualifier <= "z"
            and f"{ord(qualifier) - ord('a') + 1:02d}{bibcode[14:18].replace('.', '0')}" == written_page
        ):
            return True
    return _phrase_in_claimable_payload(match.group(0), payload_text)


_SPECIFIC_NONCLAIM_CUES: tuple[str, ...] = (
    "not validated", "not verified", "not supported", "not tool-supported",
    "unsupported", "did not return", "does not return", "do not have",
    "no validated", "no authoritative", "not obtained",
)
_GENERIC_NONCLAIM_CUES: tuple[str, ...] = (
    "could not", "cannot", "can't", "failed", "failure", "rate limit", "retry",
    "next step", "unable",
)
_CITATION_CLAUSE_BREAK_RE = re.compile(
    r";|[.!?](?=\s|$)|[ \t][—–][ \t]"
    r"|,[ \t]*(?=(?:which|who|whose|and|but|while|whereas|although|though|yet|so)\b)",
    re.I,
)
_RETRIEVAL_CONTEXT_RE = re.compile(
    r"\b(?:verif\w*|validat\w*|retriev\w*|confirm\w*|locat\w*|access\w*|fetch\w*|"
    r"search\w*|look(?:ed|ing)?[ \t]+up|literature|download\w*|quer(?:y|ied|ies)|"
    r"resolv\w*|obtain\w*|tools?|cit(?:e|ed|ation|ations)|references?|ADS|arXiv)\b",
    re.I,
)


def _citation_clause_is_nonclaim(text: str, start: int, end: int) -> bool:
    """Clause-local version of ``_line_is_nonclaim_context`` (item 4).

    A limitation phrase exempts a citation only inside its own clause, and a
    generic one ("cannot", "failed") only when that clause is about
    retrieving or verifying a source: "…, which LCDM cannot explain" says
    nothing about whether the paper was retrieved.
    """

    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    clause_start, clause_end = line_start, line_end
    for boundary in _CITATION_CLAUSE_BREAK_RE.finditer(text, line_start, line_end):
        if boundary.end() <= start:
            clause_start = boundary.end()
        elif boundary.start() >= end:
            clause_end = boundary.start()
            break
    clause = (text[clause_start:start] + " " + text[end:clause_end]).lower()
    if any(cue in clause for cue in _SPECIFIC_NONCLAIM_CUES):
        return True
    return any(cue in clause for cue in _GENERIC_NONCLAIM_CUES) and bool(
        _RETRIEVAL_CONTEXT_RE.search(clause)
    )


# ── Registered dataset names are not paper citations ────────────────────────
# Round-1 review item 16; rewritten for round-2 review findings 1 and 3.
#
# "DESI DR2 BAO (2025)" and "the Planck 2018 compressed priors" name entries
# of the checked-in likelihood registry by their release year.  They are bound
# to that registry, not to memory, so they are not unretrieved citations.
#
# The binding is fail-closed in two independent ways:
#   * the mention must be a dataset's own name with that dataset's own release
#     year.  Author surnames in registry labels, generic words of a display
#     name ("Cosmology", "Project", "BAO" alone) and the publication years of
#     companion papers do not qualify;
#   * the sentence around it may do nothing but name, list, register, describe
#     the availability of, or plan to run/combine/compare registered releases.
#     This is an allow-list of words: any other word, including a verb this
#     module has never seen ("puts", "disfavours", "states"), leaves the
#     mention an ordinary citation that needs a retrieved source.
# The shape of the mention ("Planck 2018", "Planck's 2018 analysis", "the DESI
# collaboration (2025) release") does not matter; only the two tests do.
_REGISTRY_AUTHOR_TOKEN_RE = re.compile(
    r"([A-ZÀ-Þ][\w'’\-]+)(?=\s+et\s+al\b|\+\s*(?:19|20)\d{2}|\s*,\s*[A-ZÀ-Þ][\w'’\-]+\s*&|\s*&)"
    r"|&\s*([A-ZÀ-Þ][\w'’\-]+)"
)
_REGISTRY_YEAR_RE = re.compile(r"(?<![\d.])(?:19|20)\d{2}(?![\d]|\.\d)")
_REGISTRY_NAME_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+]*")
# "DR2", "PR4", "Y3", "5YR": release qualifiers, never a name by themselves.
_REGISTRY_QUALIFIER_TOKEN_RE = re.compile(r"(?:DR|PR|Y)\d+|\d+YR", re.I)
# Survey names written as ordinary capitalised words.  Every other dataset
# name must look like an acronym or a numbered name ("DESI", "eBOSS", "KiDS",
# "Pantheon+", "Union3"), so a display-name word such as "Cosmology",
# "Project" or "Commander" never becomes a dataset name.
_REGISTRY_SURVEY_WORDS = frozenset({"Planck", "Pantheon"})
# Probes, tracers, methods and instruments: part of a name, not the name.
_REGISTRY_GENERIC_ACRONYMS = frozenset({
    "BAO", "CMB", "RSD", "BBN", "LRG", "ELG", "QSO", "MGS", "FSBAO", "TRGB",
    "HST+JWST", "SimAll", "NPIPE", "SN", "SNe",
})
# What a sentence may say about a registered release without citing a paper.
_REGISTRY_SENTENCE_WORDS = frozenset("""
a an the and or nor both either neither of in on at as by for from to with without into via through
here there this that these those it its they them their we i you your my our me us
is are was were be been being am do does did can could may might must should would will shall
not no only also too just already currently if when then so because but while which what whether how
other another each all any some one two three four five six seven eight nine ten first second third
please together jointly separately instead once again still yet now have has against
register registered registers registry include includes included including list lists listed listing
contain contains name named names called labelled labeled key keys entry entries
available unavailable exist exists present offered
load loads loaded loading run runs running rerun call calling use using select selected selecting choose chosen
choosing pick try trying want need ask asking request requested
combine combines combined combining combination combinations compare compares compared comparing
comparison comparisons fit fitting start begin proceed continue next step steps option options
dataset datasets data set sets release releases released likelihood likelihoods prior priors
compressed full native covariance diagonal compilation compilations sample samples catalog
catalogue table tables measurement measurements result results analysis analyses product products
chain chains version versions distance lensing supernova supernovae cosmology collaboration team
survey surveys year yr years form format tool tools turn workbench
""".split())
# "compare against X" plans a comparison; "X's results are against Y" does not.
_REGISTRY_SENTENCE_WORD_NEEDS_BEFORE: dict[str, frozenset[str]] = {
    "against": frozenset({
        "compare", "compares", "compared", "comparing", "comparison", "run", "running",
        "fit", "fitting",
    }),
}
_REGISTRY_SENTENCE_WORD_RE = re.compile(r"[^\W_]+(?:[_+][^\W_]+)*\+?")
_REGISTRY_SENTENCE_PUNCTUATION = frozenset(".,;:!?()[]'’\"“”`*-–—/+&#•")
_REGISTRY_SENTENCE_BREAK_RE = re.compile(r"[.!?]+[\"'”’)\]]*(?=[ \t]+[^a-z\s]|[ \t]*$)", re.M)
_REGISTRY_ABBREVIATION_BEFORE_BREAK_RE = re.compile(
    r"(?:\b(?:cf|vs|eg|ie|etc|al|fig|figs|eq|eqs|sec|ref|refs|no|ca|approx|resp|phys|rev|lett|"
    r"astron|astrophys|soc|not|mon|suppl)|(?<![A-Za-z])[A-Za-z]|\.[A-Za-z])$",
    re.I,
)
_REGISTRY_TOOL_IDENTIFIER_RE = re.compile(r"(?:run|list|compare|fit|export|plot)_[a-z0-9_]+")
_POSSESSIVE_SUFFIX_RE = re.compile(r"(?<=\w)['’]s\b")


@dataclass(frozen=True)
class _RegisteredDatasetName:
    key: str
    identifying: frozenset[str]   # tokens that name the dataset ("DESI")
    name_tokens: frozenset[str]   # every display-name token ("DESI", "DR2", "BAO")
    years: frozenset[str]         # the dataset's own release year(s)


def _registry_token_names_a_dataset(token: str, author_like: set[str]) -> bool:
    if (
        len(token) < 3
        or token in _REGISTRY_GENERIC_ACRONYMS
        or token.isdigit()
        or _REGISTRY_QUALIFIER_TOKEN_RE.fullmatch(token)
        or _fold_author_letters(token) in author_like
    ):
        return False
    if token in _REGISTRY_SURVEY_WORDS:
        return True
    uppercase = sum(1 for ch in token if ch.isupper())
    return uppercase >= 2 or (uppercase == 1 and any(ch.isdigit() or ch == "+" for ch in token))


@functools.lru_cache(maxsize=1)
def _registered_dataset_names() -> tuple[_RegisteredDatasetName, ...]:
    """Name tokens and own release years of every registered dataset."""

    try:
        from app.services.cosmology_likelihoods import list_cosmology_datasets

        datasets = [
            item for item in (list_cosmology_datasets().get("datasets") or [])
            if isinstance(item, dict)
        ]
    except Exception:  # registry unavailable: no binding, the gate stays strict
        return ()

    def citations(item: dict[str, Any]) -> list[dict[str, Any]]:
        return [entry for entry in (item.get("citations") or []) if isinstance(entry, dict)]

    author_like: set[str] = set()
    for item in datasets:
        texts = [str(item.get("display_name") or ""), str(item.get("version") or "")]
        texts.extend(str(entry.get("label") or "") for entry in citations(item))
        for text in texts:
            for match in _REGISTRY_AUTHOR_TOKEN_RE.finditer(text):
                author_like.add(_fold_author_letters(match.group(1) or match.group(2)))
    names: list[_RegisteredDatasetName] = []
    for item in datasets:
        display = str(item.get("display_name") or "")
        # The release year is the one in the dataset's name or version string.
        # Only when neither carries a year does the primary citation supply
        # it; companion and comparison papers never do.
        years = set(_REGISTRY_YEAR_RE.findall(f"{display} {item.get('version') or ''}"))
        if not years:
            years = {
                str(entry.get("year")) for entry in citations(item)[:1] if entry.get("year")
            }
        # A parenthetical in a display name is an attribution ("(Wong+ 2020)").
        tokens = _REGISTRY_NAME_TOKEN_RE.findall(re.sub(r"\([^()]*\)", " ", display))
        names.append(_RegisteredDatasetName(
            key=str(item.get("key") or "").lower(),
            identifying=frozenset(
                token for token in tokens if _registry_token_names_a_dataset(token, author_like)
            ),
            name_tokens=frozenset(tokens),
            years=frozenset(years),
        ))
    return tuple(names)


def _registered_dataset_releases() -> frozenset[tuple[str, str]]:
    """``(dataset name, own release year)`` pairs of the likelihood registry."""

    return frozenset(
        (token.lower(), year)
        for dataset in _registered_dataset_names()
        for token in dataset.identifying
        for year in dataset.years
    )


def _names_registered_release(text: str, start: int, author: str, year: str) -> bool:
    """Whether the mention at ``start`` is a dataset name with its own year.

    ``author`` is the word the citation pattern read as a surname.  It binds
    when it names a dataset itself ("Planck 2018") or when it is a qualifier
    of a display name whose naming word directly precedes it ("DESI DR2 BAO
    (2025)"); "BAO (2025)" alone does not.
    """

    token = author + ("+" if text[start + len(author):start + len(author) + 1] == "+" else "")
    preceding: list[str] = []
    cursor = start
    for _ in range(4):
        word = re.search(r"([A-Za-z0-9][A-Za-z0-9+]*)[ \t\-/]+$", text[max(0, cursor - 24):cursor])
        if word is None:
            break
        preceding.append(word.group(1))
        cursor -= len(word.group(0))
    for dataset in _registered_dataset_names():
        if str(year) not in dataset.years or token not in dataset.name_tokens:
            continue
        if token in dataset.identifying:
            return True
        for word in preceding:
            if word not in dataset.name_tokens:
                break
            if word in dataset.identifying:
                return True
    return False


def _registry_sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    sentence_start, sentence_end = line_start, line_end
    for boundary in _REGISTRY_SENTENCE_BREAK_RE.finditer(text, line_start, line_end):
        # "cf. Planck (2018)", "e.g. it shows": an abbreviation does not end
        # the sentence, so its words still count against the mention.
        if _REGISTRY_ABBREVIATION_BEFORE_BREAK_RE.search(text[max(line_start, boundary.start() - 12):boundary.start()]):
            continue
        if boundary.end() <= start:
            sentence_start = boundary.end()
        elif boundary.start() >= end:
            sentence_end = boundary.start()
            break
    return sentence_start, sentence_end


def _sentence_only_names_registered_releases(text: str, start: int, end: int) -> bool:
    """Whether the sentence around ``[start, end)`` only names, lists,
    registers or plans to use registered releases (allow-list, fail closed)."""

    datasets = _registered_dataset_names()
    if not datasets:
        return False
    sentence_start, sentence_end = _registry_sentence_span(text, start, end)
    sentence = _POSSESSIVE_SUFFIX_RE.sub("", text[sentence_start:sentence_end])
    if any(
        not (ch.isalnum() or ch.isspace() or ch == "_" or ch in _REGISTRY_SENTENCE_PUNCTUATION)
        for ch in sentence
    ):
        return False  # "=", "<", "±", "%", "σ"-free prose only
    words = _REGISTRY_SENTENCE_WORD_RE.findall(sentence)
    for index, word in enumerate(words):
        lower = word.lower()
        before = words[index - 1].lower() if index else ""
        after = words[index + 1].lower() if index + 1 < len(words) else ""
        if lower in _REGISTRY_SENTENCE_WORDS:
            needed = _REGISTRY_SENTENCE_WORD_NEEDS_BEFORE.get(lower)
            if needed is not None and before not in needed:
                return False
            continue
        if word.isdigit():
            if any(word in dataset.years or word in dataset.name_tokens for dataset in datasets):
                continue
            if len(word) <= 2 and after in {"year", "yr", "years"}:
                continue  # "the DES 5-year sample"
            return False
        if (
            word in _REGISTRY_GENERIC_ACRONYMS
            or _REGISTRY_QUALIFIER_TOKEN_RE.fullmatch(word)
            or _REGISTRY_TOOL_IDENTIFIER_RE.fullmatch(word)
            or any(word in dataset.identifying or lower == dataset.key for dataset in datasets)
        ):
            continue
        return False
    return True


def provenance_citation_violations(
    reply: str,
    tool_results: Any,
    *,
    strict: bool = False,
) -> list[CitationViolation]:
    """Flag bibcode or author-year citations not present in tool provenance."""
    if not reply:
        return []
    # A zero-width character inside an identifier ("arXiv:2112.\u200b04510")
    # is invisible to the reader and must be invisible to the patterns too.
    reply = _ZERO_WIDTH_RE.sub("", reply)
    valid_bibcodes = _build_valid_bibcode_pool(tool_results)
    valid_arxiv_ids = _build_valid_arxiv_pool(tool_results)
    linked_arxiv_ids = _build_linked_arxiv_pool(tool_results)
    attempted_arxiv_ids = _build_attempted_arxiv_pool(tool_results)
    valid_dois = _build_valid_doi_pool(tool_results)
    author_year_support = _build_author_year_support(tool_results)
    claimable_payload_text = _claimable_tool_text(tool_results)
    violations: list[CitationViolation] = []

    for match in BIBCODE_RE.finditer(reply):
        bibcode = _normalize_bibcode(match.group(1) if match.groups() else match.group(0))
        if not bibcode:
            continue
        if bibcode not in valid_bibcodes:
            violations.append(CitationViolation(
                kind="invalid_bibcode",
                match_text=bibcode,
                line_number=_line_number(reply, match.start()),
            ))

    seen_arxiv_offsets: set[int] = set()
    bare_id_numeric_universe: set[float] | None = None
    for arxiv_pattern in (ARXIV_ID_RE, _BRACKETED_BARE_ARXIV_ID_RE, _BARE_ARXIV_ID_RE):
        for match in arxiv_pattern.finditer(reply):
            if match.start(1) in seen_arxiv_offsets:
                continue
            if arxiv_pattern is _BARE_ARXIV_ID_RE:
                if bare_id_numeric_universe is None:
                    bare_id_numeric_universe = (
                        set(_iter_numeric_values(_result_only_nodes(tool_results)))
                        if tool_results is not None
                        else set()
                    )
                if not _bare_arxiv_id_is_citation(reply, match, bare_id_numeric_universe):
                    continue
            seen_arxiv_offsets.add(match.start(1))
            arxiv_id = _normalize_arxiv_id(match.group(1))
            if arxiv_id and arxiv_id not in valid_arxiv_ids:
                prefixed = _ARXIV_PREFIXED_ID_RE.match(reply, match.start()) is not None
                if not prefixed and arxiv_id in linked_arxiv_ids:
                    continue
                line_text = _line_text(reply, match.start())
                if arxiv_id in attempted_arxiv_ids and _line_is_nonclaim_context(line_text):
                    continue
                violations.append(CitationViolation(
                    kind="invalid_arxiv_id",
                    match_text=f"arXiv:{arxiv_id}",
                    line_number=_line_number(reply, match.start()),
                ))

    for match in DOI_RE.finditer(reply):
        doi = _normalize_doi(match.group(0))
        if doi and doi not in valid_dois:
            violations.append(CitationViolation(
                kind="invalid_doi",
                match_text=doi,
                line_number=_line_number(reply, match.start()),
            ))

    citation_text, citation_map = _strip_markdown_code_with_map(
        _expose_inline_code_citations(reply)
    )
    # Candidate citations: the shared author-year shape first, then the
    # additional shapes of round-1 review item 4 where they do not overlap.
    candidates: list[tuple[int, int, str, str, str]] = []
    for match in AUTHOR_YEAR_RE.finditer(citation_text):
        candidates.append(
            (match.start(), match.end(), match.group(1), match.group(2), match.group(0))
        )
    for extra_pattern in (*_EXTRA_AUTHOR_YEAR_PATTERNS, _SHORT_YEAR_CITATION_RE):
        for match in extra_pattern.finditer(citation_text):
            start, end = match.start("author"), match.end()
            if any(start < taken_end and end > taken_start for taken_start, taken_end, *_ in candidates):
                continue
            year = match.group("year")
            if len(year) == 2:
                year = f"{20 if int(year) <= _CURRENT_YEAR % 100 else 19}{year}"
            candidates.append((start, end, match.group("author"), year, citation_text[start:end]))
    candidates.sort()

    for start, end, author, year, raw_text in candidates:
        match_text = raw_text.strip()
        if match_text[-1:] in ")]" and "(" not in match_text and "[" not in match_text:
            # "(Riess et al., 2022)": report the citation without the
            # closing bracket whose opener precedes the surname.
            match_text = match_text[:-1]
        original_offset = citation_map[start]
        original_line_text = _line_text(reply, original_offset)
        if _citation_clause_is_nonclaim(citation_text, start, end):
            continue
        # Inline-code stripping prevents code-like identifiers from being
        # mistaken for prose, but a validated DOI/arXiv ID/bibcode on the same
        # original line is still an exact source for that citation.
        if _line_has_valid_explicit_citation(
            original_line_text, valid_bibcodes, valid_arxiv_ids, valid_dois
        ):
            continue
        if _phrase_in_claimable_payload(match_text, claimable_payload_text):
            continue
        if not strict and _author_year_looks_like_noise(author, match_text):
            continue
        if (
            "et al" not in match_text.lower()
            and _names_registered_release(citation_text, start, author, year)
            # Judged on the reply itself, so words inside an inline code span
            # count like any others.
            and _sentence_only_names_registered_releases(
                reply, original_offset, original_offset + (end - start)
            )
        ):
            continue  # a registered dataset named by its release year, nothing more
        if _author_year_is_suspicious(author, year, valid_bibcodes, author_year_support):
            violations.append(CitationViolation(
                kind="suspicious_author_year",
                match_text=match_text,
                line_number=_line_number(reply, original_offset),
            ))

    for match in _JOURNAL_REFERENCE_RE.finditer(citation_text):
        if match.group("journal").lower().startswith(("nature", "science")) and "," not in match.group(0):
            continue  # ordinary words: only the "Nature 562, 545" shape is a reference
        if _citation_clause_is_nonclaim(citation_text, match.start(), match.end()):
            continue
        original_offset = citation_map[match.start()]
        if _line_has_valid_explicit_citation(
            _line_text(reply, original_offset), valid_bibcodes, valid_arxiv_ids, valid_dois
        ):
            continue
        if _journal_reference_is_supported(match, valid_bibcodes, claimable_payload_text):
            continue
        violations.append(CitationViolation(
            kind="unverified_journal_reference",
            match_text=match.group(0).strip(),
            line_number=_line_number(reply, original_offset),
        ))

    violations.extend(_paper_level_numeric_claim_violations(
        citation_text,
        tool_results,
        valid_bibcodes,
        valid_arxiv_ids,
        valid_dois,
        author_year_support,
    ))

    for violation in violations:
        _record_citation_violation_metric(violation.kind)
        logger.warning(
            "Citation provenance violation: kind=%s match=%r line=%d",
            violation.kind,
            violation.match_text,
            violation.line_number,
        )
    return violations


def unsupported_literature_narrative_violations(
    reply: str,
    tool_results: Any,
) -> list[CitationViolation]:
    """Hard-block unsupported literature/history prose, not only citations.

    B12/B13 exposed a gap: the assistant stopped inventing explicit
    author-year citations, but still laundered synthetic stdout or training
    priors as prose ("literature values", "monitored since 1784", dP/dt).
    These claims need a current-turn literature/tool source even when they
    contain no bibcode-shaped token.
    """
    if not reply:
        return []

    stripped_reply, stripped_map = _strip_markdown_code_with_map(reply)
    supported_payload_text = _claimable_tool_text(tool_results)
    violations: list[CitationViolation] = []
    seen: set[tuple[str, str, int]] = set()

    for kind, pattern in _UNSUPPORTED_NARRATIVE_PATTERNS:
        if _unsupported_narrative_kind_is_supported(kind, tool_results):
            continue
        for match in pattern.finditer(stripped_reply):
            match_text = match.group(0).strip()
            if not match_text:
                continue
            if match_text.lower() in supported_payload_text:
                continue
            key = (kind, match_text.lower(), match.start())
            if key in seen:
                continue
            seen.add(key)
            violations.append(CitationViolation(
                kind="unsupported_literature_narrative",
                match_text=match_text,
                line_number=_line_number(reply, stripped_map[match.start()]),
            ))

    for violation in violations:
        _record_citation_violation_metric(violation.kind)
        logger.warning(
            "Unsupported narrative provenance violation: match=%r line=%d",
            violation.match_text,
            violation.line_number,
        )
    return violations


def unclassified_literature_violations(
    reply: str,
    tool_results: Any,
) -> list[CitationViolation]:
    """Stage 6 P0c-C (2026-05-19): hard-block citations to papers not classified
    by classify_literature_relevance.

    Workflow:
      1. Collect all paper bibcodes returned by search_literature this turn
         (search_pool).
      2. Collect classifications from classify_literature_relevance this turn
         (classified_relevance: bibcode -> Direct/Marginal/Off-topic).
      3. Extract all bibcode / arxiv_id citations from the reply.
      4. Any cited bibcode in search_pool but not in classified_relevance ->
         violation (kind=unclassified_literature).
      5. Any cited bibcode in classified_relevance with relevance=Off-topic ->
         violation (kind=cited_off_topic_paper).

    Bibcodes cited outside search_pool (e.g. direct dataset references) are not
    handled here — provenance_citation_violations already covers that path.

    Stages 5/6.2 used `__message_to_model__` as a soft rule (LLM voluntarily
    outputs Direct/Marginal/Off-topic), but prod testing showed the LLM skips it.
    This function + chat.py pipeline + banner upgrades it to a hard barrier.
    """
    if not reply:
        return []

    search_pool: set[str] = set()
    # 2026-07-03: the arXiv fallback of search_literature identifies papers by
    # "arXiv:<id>" in the bibcode field instead of an ADS bibcode. Those never
    # match BIBCODE_RE, so citing them by arXiv id used to skip this barrier
    # entirely while the bibcode form was hard-blocked. Track the arXiv-shaped
    # identifiers through the same search-pool / classified pipeline.
    search_pool_arxiv: set[str] = set()
    classified_relevance: dict[str, str] = {}
    classified_arxiv: dict[str, str] = {}

    if isinstance(tool_results, list):
        for tr in tool_results:
            if not isinstance(tr, dict):
                continue
            tool_name = str(tr.get("tool") or tr.get("name") or "").strip()
            # tool_result payload may be under "result" / "tool_result" / top-level
            payload = tr.get("result") if isinstance(tr.get("result"), dict) else tr
            if tool_name == "search_literature":
                papers = payload.get("results") if isinstance(payload, dict) else None
                if not isinstance(papers, list):
                    continue
                for p in papers:
                    if not isinstance(p, dict):
                        continue
                    raw_id = str(p.get("bibcode") or "")
                    bc = _normalize_bibcode(raw_id)
                    if bc:
                        search_pool.add(bc)
                    search_pool_arxiv.update(_arxiv_ids_from_text(raw_id))
            elif tool_name == "classify_literature_relevance":
                classes = payload.get("classifications") if isinstance(payload, dict) else None
                if not isinstance(classes, list):
                    continue
                for c in classes:
                    if not isinstance(c, dict):
                        continue
                    raw_id = str(c.get("bibcode") or "")
                    bc = _normalize_bibcode(raw_id)
                    rel = str(c.get("relevance") or "").strip()
                    if not rel:
                        continue
                    if bc:
                        classified_relevance[bc] = rel
                    for classified_id in _arxiv_ids_from_text(raw_id):
                        classified_arxiv[classified_id] = rel

    if not search_pool and not search_pool_arxiv:
        # search_literature was not called this turn; skip this check
        return []

    violations: list[CitationViolation] = []
    seen: set[str] = set()

    for match in BIBCODE_RE.finditer(reply):
        raw = match.group(1) if match.groups() else match.group(0)
        bibcode = _normalize_bibcode(raw)
        if not bibcode or bibcode in seen:
            continue
        seen.add(bibcode)
        if bibcode in search_pool and bibcode not in classified_relevance:
            violations.append(CitationViolation(
                kind="unclassified_literature",
                match_text=bibcode,
                line_number=_line_number(reply, match.start()),
            ))
        elif classified_relevance.get(bibcode) == "Off-topic":
            violations.append(CitationViolation(
                kind="cited_off_topic_paper",
                match_text=bibcode,
                line_number=_line_number(reply, match.start()),
            ))

    for match in ARXIV_ID_RE.finditer(reply):
        arxiv_id = _normalize_arxiv_id(match.group(1))
        if not arxiv_id or arxiv_id in seen:
            continue
        seen.add(arxiv_id)
        if arxiv_id in search_pool_arxiv and arxiv_id not in classified_arxiv:
            violations.append(CitationViolation(
                kind="unclassified_literature",
                match_text=f"arXiv:{arxiv_id}",
                line_number=_line_number(reply, match.start()),
            ))
        elif classified_arxiv.get(arxiv_id) == "Off-topic":
            violations.append(CitationViolation(
                kind="cited_off_topic_paper",
                match_text=f"arXiv:{arxiv_id}",
                line_number=_line_number(reply, match.start()),
            ))

    for violation in violations:
        _record_citation_violation_metric(violation.kind)
        logger.warning(
            "Unclassified literature violation: kind=%s bibcode=%r line=%d",
            violation.kind,
            violation.match_text,
            violation.line_number,
        )
    return violations


# ── M6: methodology-consistency check ─────────────────────────────
# When the assistant verbally promises a Bayesian fit / two-axis
# errors / a demagnification count, the actual fit_line_lfr or
# demagnify_sample tool_result must back the claim up.  Otherwise
# the methodology label is fiction even if the numbers happened to
# come from somewhere.

_BAYESIAN_PROMISE_RE = re.compile(
    r"\b(?:bayesian|linmix|kelly\s*0?7|kelly\s*2007|"
    r"two[\s-]?axis\s+errors?|"
    r"errors?\s+in\s+both\s+(?:axes|x\s+and\s+y))\b",
    re.IGNORECASE,
)
_DEMAGNIFY_COUNT_RE = re.compile(
    r"\b(?:demagnif(?:ied|y(?:ing)?))\s+(\d+)\s+sources?\b",
    re.IGNORECASE,
)
_LINE_RELATION_QUANT_RE = re.compile(
    r"\b(?:slope|intercept|intrinsic\s+scatter|sigma[_\s-]?int|"
    r"pearson|spearman|p[-\s]?value|alpha|beta|"
    r"r\s*=|p\s*=|[αβ]\s*=)\b",
    re.IGNORECASE,
)
_EXPLORATORY_FIT_QUALIFIER_RE = re.compile(
    r"\b(?:exploratory|not\s+(?:as\s+a\s+|a\s+)?publication[-\s]?ready|publication_ready\s*=\s*false|"
    r"partial\s+fit|partial\s+result|not\s+for\s+publication|"
    r"not\s+manuscript[-\s]?ready)\b",
    re.IGNORECASE,
)
_PUBLICATION_READY_TRUE_RE = re.compile(
    r"\bpublication[_\s-]?ready\s*=\s*true\b",
    re.IGNORECASE,
)
_FULL_EXTERNAL_LIKELIHOOD_READY_RE = re.compile(
    r"(?:\bready\b.{0,90}\bfull\s+(?:external\s+)?(?:likelihood|cobaya|cosmosis)\b|"
    r"\bfull\s+(?:external\s+)?(?:likelihood|cobaya|cosmosis)\b.{0,90}\bready\b)",
    re.IGNORECASE | re.DOTALL,
)
_EXTERNAL_RUN_WORDING_RE = re.compile(
    r"\b(?:external|cobaya|cosmosis|desilike)\b",
    re.IGNORECASE,
)
_FULL_EXTERNAL_LIKELIHOOD_NONCLAIM_RE = re.compile(
    r"\b(?:not|no|without|requires?|required|require|would|future|pending|not\s+run|not\s+included|still\s+need|"
    r"config(?:uration)?|workflow)\b",
    re.IGNORECASE,
)
# PART AI #3: LFR-context signature — the reply must clearly be doing line
# luminosity-FWHM relation work (not isochrone slope / photometry alpha etc.)
# before the bypass detector fires. Prevents false positives in other workflows.
_LFR_CONTEXT_RE = re.compile(
    r"(?:"
    r"\bL'?\s*(?:\[\s*)?CII\s*\]?"               # L'[CII], L'CII, L [CII]
    r"|\bLFR\b"
    r"|luminosity[\s-]+FWHM"
    r"|L[- ]FWHM\s+relation"
    r"|line[\s-]+luminosity[\s-]+(?:FWHM|width)"
    r"|line[\s-]+(?:width|FWHM)[\s-]+(?:relation|fit)"
    r"|\[CII\][^.\n]{0,80}(?:fit|relation|regression)"
    r"|(?:fit|regression)[^.\n]{0,80}\[CII\]"
    r"|\bL'\s*(?:-\s*)?FWHM"
    r"|brightness[\s-]+temperature"
    r"|Solomon[\s-]?(?:1992|92)"
    r"|Carilli\s*(?:&|and)\s*Walter"
    r")",
    re.IGNORECASE,
)


def _collect_tool_results_for(tool_results: Any, tool_name: str) -> list[dict]:
    """Return every claimable success tool_result dict for the named tool.

    PART AB: filter out FAILED / EMPTY / SYNTHETIC results so the
    methodology-consistency check only fires when the named tool
    actually produced a real, claimable result. Otherwise a turn that
    didn't really run fit_line_lfr (e.g. tool was disabled, returned
    EMPTY, or wasn't called at all) would still trigger a
    method_mismatch on a prose mention of "Bayesian", as in the
    R2.4 M2 audit where 0 tool calls + a method-name mention in the
    user prompt blocked the reply pre-flight.
    """
    out: list[dict] = []
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        name, result = _entry_tool_and_result(entry)
        if not result:
            continue
        candidate_name = (
            name
            or (str(result.get("tool")) if isinstance(result.get("tool"), str) else None)
        )
        if candidate_name != tool_name:
            continue
        # Drop unclaimable results — banner-stamped EMPTY / FAILED /
        # SYNTHETIC, plus explicit success=False payloads.
        if not _payload_is_claimable_success(tool_name, result):
            continue
        out.append(result)
    return out


def _collect_raw_tool_results_for(tool_results: Any, tool_name: str) -> list[dict]:
    """Return raw result dicts for a tool, including PARTIAL/__do_not_claim__.

    Claimability filtering is correct for "can this support a paper claim?",
    but methodology auditing also needs to see partial fits so it can require
    the prose to label their statistics as exploratory.
    """
    out: list[dict] = []
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        name, result = _entry_tool_and_result(entry)
        if not result:
            continue
        candidate_name = (
            name
            or (str(result.get("tool")) if isinstance(result.get("tool"), str) else None)
        )
        if candidate_name == tool_name:
            out.append(result)
    return out


def methodology_consistency_violations(
    reply: str, tool_results: Any,
) -> list[CitationViolation]:
    """Cross-check methodology promises in the reply against fit_line_lfr
    / demagnify_sample tool results.  Returns violations with kind
    'method_mismatch' (Bayesian promised, OLS actually ran) or
    'demagnify_count_mismatch' (claimed N demagnified > what tools did).
    """
    if not reply:
        return []
    # Match against the code-stripped text, but translate every match offset
    # back to the original reply via the boundary map before slicing context
    # or computing line numbers — see _strip_markdown_code_with_map.
    stripped, stripped_map = _strip_markdown_code_with_map(reply)
    fit_results = _collect_tool_results_for(tool_results, "fit_line_lfr")
    raw_fit_results = _collect_raw_tool_results_for(tool_results, "fit_line_lfr")
    demag_results = _collect_tool_results_for(tool_results, "demagnify_sample")

    violations: list[CitationViolation] = []

    # ── Bayesian promise ──────────────────────────────────────────
    bayesian_match = _BAYESIAN_PROMISE_RE.search(stripped)
    if bayesian_match and fit_results:
        any_bayesian = any(
            str(r.get("fit_method", "")).startswith("bayesian")
            for r in fit_results
        )
        if not any_bayesian:
            violations.append(CitationViolation(
                kind="method_mismatch",
                match_text=bayesian_match.group(0),
                line_number=_line_number(reply, stripped_map[bayesian_match.start()]),
            ))

    # ── Publication-ready / exploratory status ───────────────────────
    # fit_line_lfr may legitimately return slope/intercept/scatter from a
    # real cache while marking the relation PARTIAL because units/citations
    # still need review. Those numbers may be discussed, but the prose must
    # label them as exploratory; sampler convergence alone does not make the
    # top-level relation publication-ready.
    if raw_fit_results:
        any_overall_publication_ready = any(
            r.get("publication_ready") is True
            and r.get("__do_not_claim__") is not True
            for r in raw_fit_results
        )
        has_partial_fit = any(
            r.get("publication_ready") is not True
            or r.get("__do_not_claim__") is True
            or str(r.get("__tool_status__") or "").strip().upper() == "PARTIAL"
            for r in raw_fit_results
        )
        ready_match = _PUBLICATION_READY_TRUE_RE.search(stripped)
        if ready_match and not any_overall_publication_ready:
            violations.append(CitationViolation(
                kind="publication_ready_mismatch",
                match_text=ready_match.group(0),
                line_number=_line_number(reply, stripped_map[ready_match.start()]),
            ))
        stat_match = _LINE_RELATION_QUANT_RE.search(stripped)
        if (
            stat_match
            and has_partial_fit
            and not any_overall_publication_ready
            and not _EXPLORATORY_FIT_QUALIFIER_RE.search(stripped)
        ):
            violations.append(CitationViolation(
                kind="line_relation_exploratory_label_missing",
                match_text=stat_match.group(0),
                line_number=_line_number(reply, stripped_map[stat_match.start()]),
            ))

    # ── Cosmology compressed-vs-full likelihood scope ────────────────
    # A compressed Gaussian chain can support preliminary posterior/tension
    # numbers, but it does not make the selected probes "ready for full
    # likelihood analyses."  The evidence required depends on the WORDING of
    # the matched claim (2026-06-12): phrases asserting an external
    # Cobaya/CosmoSIS/desilike run need an actual external run; plain
    # "full likelihood ... ready" wording is also satisfied by an in-process
    # chain that executed only released full-fidelity products (e.g. the
    # union3 22-bin vector) — blocking that was a false positive of the same
    # class as the anchor-gate bug (9f2667e).
    for full_match in _FULL_EXTERNAL_LIKELIHOOD_READY_RE.finditer(stripped):
        # Context must come from the SAME text the regex matched (`stripped`):
        # slicing the original reply with a stripped offset lands earlier —
        # typically inside a preceding code block, whose tokens (not/requires/
        # config/...) then satisfy the non-claim qualifier and disarm the gate,
        # while honest "NOT ready" qualifiers become invisible and get blocked.
        sentence = _sentence_text(stripped, full_match.start())
        line = _line_text(stripped, full_match.start())
        context = f"{line} {sentence}"
        if _FULL_EXTERNAL_LIKELIHOOD_NONCLAIM_RE.search(context):
            continue
        if _full_external_likelihood_ready_available(tool_results):
            continue
        if not _EXTERNAL_RUN_WORDING_RE.search(
            context
        ) and _in_process_full_fidelity_chain_available(tool_results):
            continue
        violations.append(CitationViolation(
            kind="full_likelihood_overclaim",
            match_text=full_match.group(0),
            line_number=_line_number(reply, stripped_map[full_match.start()]),
        ))

    # ── PART AI #3: fit_line_lfr bypass detection ────────────────────
    # Bundle e8d9 reproducer: the reply reports LFR numbers (slope/intercept/scatter)
    # but fit_line_lfr was not called this turn — the AI ran OLS/linmix inside
    # run_python using cached rows and reported prose numbers, completely bypassing
    # fit_line_lfr's PARTIAL gate + cosmology recompute + lensing demagnify +
    # Bayesian diagnostics. This check is independent of raw_fit_results because
    # it only triggers when raw_fit_results is empty. Limited to cases where the
    # reply clearly follows the LFR workflow (LFR keyword + numbers) to avoid
    # false positives against isochrone slope / photometry alpha etc.
    if not raw_fit_results:
        lfr_ctx_match = _LFR_CONTEXT_RE.search(stripped)
        bypass_stat_match = _LINE_RELATION_QUANT_RE.search(stripped)
        if lfr_ctx_match and bypass_stat_match:
            violations.append(CitationViolation(
                kind="fit_line_lfr_bypass",
                match_text=bypass_stat_match.group(0),
                line_number=_line_number(reply, stripped_map[bypass_stat_match.start()]),
            ))

    # ── Demagnify count ───────────────────────────────────────────
    max_demag = 0
    for r in fit_results:
        try:
            max_demag = max(max_demag, int(r.get("lensed_sources_demagnified") or 0))
        except (TypeError, ValueError):
            pass
    for r in demag_results:
        try:
            max_demag = max(max_demag, int(r.get("n_demagnified") or 0))
        except (TypeError, ValueError):
            pass
    for m in _DEMAGNIFY_COUNT_RE.finditer(stripped):
        try:
            claimed = int(m.group(1))
        except (TypeError, ValueError):
            continue
        if claimed > max_demag:
            violations.append(CitationViolation(
                kind="demagnify_count_mismatch",
                match_text=m.group(0),
                line_number=_line_number(reply, stripped_map[m.start()]),
            ))

    for v in violations:
        try:
            _record_citation_violation_metric(v.kind)
        except Exception:
            pass
        logger.warning(
            "Methodology consistency violation: kind=%s match=%r line=%d",
            v.kind, v.match_text, v.line_number,
        )
    return violations


def _unsupported_narrative_kind_is_supported(kind: str, tool_results: Any) -> bool:
    if kind == "unsupported_line_property_relation":
        return _line_measurement_rows_available(tool_results)
    if kind == "unsupported_bao_bin_anomaly":
        return _bao_bin_anomaly_assessment_available(tool_results)
    if kind == "literature_fallback" and _cosmology_publication_ready_available(tool_results):
        return True
    return (
        _tool_successfully_ran(tool_results, "search_literature")
        or _line_measurement_rows_available(tool_results)
        or _tool_successfully_ran(tool_results, "fit_line_lfr")
    )


def _line_measurement_rows_available(tool_results: Any) -> bool:
    for entry in tool_results if isinstance(tool_results, list) else [tool_results]:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in {"extract_literature_tables", "search_line_measurements", "fit_line_lfr"}:
            continue
        if not _payload_is_claimable_success(tool_name, result):
            continue
        if tool_name == "fit_line_lfr":
            return bool(result.get("publication_ready"))
        rows = result.get("line_measurements") if isinstance(result, dict) else None
        if isinstance(rows, list) and rows:
            return True
    return False


def _bao_bin_anomaly_assessment_available(tool_results: Any) -> bool:
    """True only when a tool returned bin-level BAO residual/pull evidence."""
    for entry in tool_results if isinstance(tool_results, list) else [tool_results]:
        tool_name, result = _entry_tool_and_result(entry)
        if not _payload_is_claimable_success(tool_name, result):
            continue
        if tool_name in {"assess_bao_bin_anomaly", "run_gp_reconstruction"}:
            return True
        if not isinstance(result, dict):
            continue
        for key in (
            "bin_level_assessment",
            "bao_bin_residuals",
            "bin_residuals",
            "outlier_assessment",
            "residual_pulls",
            "pull_sigma",
        ):
            value = result.get(key)
            if value not in (None, [], {}):
                return True
    return False


def _cosmology_publication_ready_available(tool_results: Any) -> bool:
    """Whether a cosmology posterior tool produced citeable current-turn results."""
    for entry in tool_results if isinstance(tool_results, list) else [tool_results]:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in {
            "run_cosmology_likelihood_chain",
            "run_cosmology_robustness_matrix",
            "run_cmb_rotation_likelihood",
        }:
            continue
        if _payload_is_claimable_success(tool_name, result):
            return True
    return False


_CONCLUSION_ATTESTATION_SCHEMA_VERSION = 1
_CONCLUSION_ATTESTATION_ARTIFACT_TYPE = "scientific_conclusion_attestation"
_CONCLUSION_ATTESTATION_TOOLS: frozenset[str] = frozenset(
    {
        "get_cosmology_run_status",
        "run_cobaya_cosmology",
        "run_cosmology_likelihood_chain",
        "run_cosmology_robustness_matrix",
    }
)
_SHA256_VALUE_RE = re.compile(r"^sha256:[0-9a-f]{64}$", re.I)
_EVIDENCE_REF_RE = re.compile(
    r"\[evidence:(?P<id>[A-Za-z0-9][A-Za-z0-9_.:-]{2,127})\]",
    re.I,
)
_LCDM_RE = re.compile(
    r"\b(?:cosmological\s+constant|lambda\s*cdm|lcdm)\b|Λ\s*CDM",
    re.I,
)
_W0WA_RE = re.compile(
    r"\b(?:w\s*0\s*w\s*a\s*cdm|w0wa\s*cdm|cpl)\b|"
    r"w\s*[_\{]?0\}?\s*[-+/]\s*w\s*[_\{]?a\}?",
    re.I,
)
_WCDM_RE = re.compile(r"(?<![0a-z])w\s*cdm\b", re.I)
_BASELINE_REJECTION_RE = re.compile(
    r"(?:\b(?:rule[sd]?\s+out|exclude[sd]?|reject(?:ed|s)?|"
    r"disfavou?r(?:ed|s)?|inconsistent|incompatible|conflict(?:s|ed)?)\b"
    r"[^.\n;]{0,140}(?:cosmological\s+constant|(?:lambda|Λ)\s*CDM|LCDM)\b|"
    r"(?:cosmological\s+constant|(?:lambda|Λ)\s*CDM|LCDM)\b"
    r"[^.\n;]{0,140}\b(?:ruled\s+out|excluded|rejected|disfavou?red|"
    r"inconsistent|incompatible|fails?\s+to\s+fit)\b)",
    re.I,
)
_MODEL_PREFERENCE_RE = re.compile(
    r"\b(?:favou?r(?:s|ed)?|prefer(?:s|red)?|preference|evidence|support)\b"
    r"[^.\n;]{0,180}\b(?:w\s*0\s*w\s*a\s*cdm|w0wa\s*cdm|"
    r"w\s*cdm|cpl|evolving|dynamical|time[-\s]?varying)\b|"
    r"\b(?:w\s*0\s*w\s*a\s*cdm|w0wa\s*cdm|w\s*cdm|cpl)\b"
    r"[^.\n;]{0,180}\b(?:favou?red|preferred|supported)\b",
    re.I,
)
_ScientificToken = tuple[str, int, int]


def _scientific_word_tokens(text: str) -> list[_ScientificToken]:
    """Tokenize conclusion prose in one pass without backtracking regexes."""

    tokens: list[_ScientificToken] = []
    current: list[str] = []
    current_start: int | None = None
    current_end = 0
    subscript_map = {"₀": "0", "ₐ": "a"}

    def flush() -> None:
        nonlocal current_end, current_start
        if current:
            tokens.append(("".join(current), current_start or 0, current_end))
            current.clear()
            current_start = None
            current_end = 0

    for index, raw_character in enumerate(text):
        character = subscript_map.get(raw_character, raw_character.casefold())
        if character.isalnum():
            if current_start is None:
                current_start = index
            current.append(character)
            current_end = index + 1
        else:
            flush()
            if character == "≠":
                tokens.append((character, index, index + 1))
    flush()
    return tokens


def _spans_within(
    left: list[tuple[int, int]],
    right: list[tuple[int, int]],
    *,
    max_gap: int,
) -> bool:
    """Linear two-pointer proximity check for sorted character spans."""

    left_index = 0
    right_index = 0
    while left_index < len(left) and right_index < len(right):
        left_start, left_end = left[left_index]
        right_start, right_end = right[right_index]
        if left_end < right_start:
            gap = right_start - left_end
        elif right_end < left_start:
            gap = left_start - right_end
        else:
            gap = 0
        if gap <= max_gap:
            return True
        if left_end < right_start:
            left_index += 1
        else:
            right_index += 1
    return False


def _dark_energy_evolution_claim(sentence: str) -> bool:
    """Recognize strong dark-energy-evolution claims in linear time."""

    token_records = _scientific_word_tokens(sentence)
    tokens = [token for token, _, _ in token_records]
    evolution_words = {
        "evolve",
        "evolves",
        "evolved",
        "evolving",
        "dynamical",
        "vary",
        "varies",
        "varied",
        "variation",
        "timevarying",
        "timedependent",
    }
    subject_spans: list[tuple[int, int]] = []
    evolution_spans: list[tuple[int, int]] = []
    for index, token in enumerate(tokens):
        if tokens[index : index + 2] == ["dark", "energy"]:
            subject_spans.append(
                (token_records[index][1], token_records[index + 1][2])
            )
        elif tokens[index : index + 3] == ["equation", "of", "state"]:
            subject_spans.append(
                (token_records[index][1], token_records[index + 2][2])
            )
        if token in evolution_words:
            evolution_spans.append(
                (token_records[index][1], token_records[index][2])
            )
        elif tokens[index : index + 2] in (
            ["time", "varying"],
            ["time", "dependent"],
            ["time", "variation"],
        ):
            evolution_spans.append(
                (token_records[index][1], token_records[index + 1][2])
            )
    if _spans_within(subject_spans, evolution_spans, max_gap=120):
        return True

    wa_spans: list[tuple[int, int]] = []
    for index, token in enumerate(tokens):
        if token == "wa":
            wa_spans.append((index, 1))
        elif token == "w" and index + 1 < len(tokens) and tokens[index + 1] == "a":
            wa_spans.append((index, 2))

    for start, width in wa_spans:
        before = tokens[max(0, start - 2) : start]
        after = tokens[start + width : start + width + 4]
        if before[-2:] == ["non", "zero"] or before[-1:] == ["nonzero"]:
            return True
        if len(after) >= 3 and after[:3] in (
            ["differ", "from", "zero"],
            ["differs", "from", "zero"],
            ["deviate", "from", "zero"],
            ["deviates", "from", "zero"],
            ["is", "non", "zero"],
        ):
            return True
        if after[:2] == ["is", "nonzero"]:
            return True
        if len(after) >= 2 and after[:2] in (
            ["ne", "0"],
            ["neq", "0"],
            ["≠", "0"],
        ):
            return True
        if after[:1] in (["ne0"], ["neq0"]):
            return True
    return False
_HUBBLE_TENSION_RESOLUTION_RE = re.compile(
    r"(?:\b(?:hubble|h\s*0)\s+tension\b[^.\n;]{0,140}\b"
    r"(?:resolv(?:e|es|ed)|alleviat(?:e|es|ed)|eliminat(?:e|es|ed)|"
    r"remov(?:e|es|ed)|settle[sd]?)\b|"
    r"\b(?:resolv(?:e|es|ed)|alleviat(?:e|es|ed)|eliminat(?:e|es|ed)|"
    r"remov(?:e|es|ed)|settle[sd]?)\b[^.\n;]{0,140}"
    r"\b(?:hubble|h\s*0)\s+tension\b)",
    re.I,
)
_SPATIAL_CURVATURE_CONCLUSION_RE = re.compile(
    r"(?:\b(?:spatial|cosmic|cosmological)\s+curvature\b|"
    r"\b(?:omega|Ω)\s*[_\{]?k\}?\b|\bcurved\s+(?:cosmology|universe)\b)"
    r"[^.\n;]{0,160}\b(?:favou?r(?:s|ed)?|prefer(?:s|red)?|supported?|"
    r"detect(?:s|ed)?|non[-\s]?zero|deviat(?:e|es|ed)\s+from\s+zero|"
    r"inconsistent\s+with\s+(?:a\s+)?flat|exclude[sd]?\s+(?:a\s+)?flat)\b|"
    r"\b(?:favou?r(?:s|ed)?|prefer(?:s|red)?|evidence\s+for|support(?:s|ed)?)\b"
    r"[^.\n;]{0,160}\b(?:spatial|cosmic|cosmological)\s+curvature\b",
    re.I,
)
_NEUTRINO_MASS_DETECTION_RE = re.compile(
    r"(?:\b(?:non[-\s]?zero|positive)\s+(?:sum\s+of\s+)?neutrino\s+mass(?:es)?\b"
    r"[^.\n;]{0,140}\b(?:detect(?:s|ed)?|measur(?:e|es|ed)|favou?r(?:s|ed)?|"
    r"prefer(?:s|red)?|supported?)\b|"
    r"\b(?:detect(?:s|ed)?|evidence\s+for|support(?:s|ed)?|favou?r(?:s|ed)?)\b"
    r"[^.\n;]{0,140}\b(?:non[-\s]?zero\s+)?(?:sum\s+of\s+)?"
    r"neutrino\s+mass(?:es)?\b|"
    r"\b(?:sum\s+of\s+)?neutrino\s+mass(?:es)?\b[^.\n;]{0,140}"
    r"\b(?:is|are)\s+(?:non[-\s]?zero|detected|measured)\b)",
    re.I,
)
_GENERAL_RELATIVITY_REJECTION_RE = re.compile(
    r"(?:\b(?:general\s+relativity|GR)\b[^.\n;]{0,140}\b"
    r"(?:rule[sd]?\s+out|exclude[sd]?|reject(?:ed|s)?|disfavou?r(?:ed|s)?|"
    r"falsif(?:y|ies|ied)|fails?\s+(?:the\s+)?test)\b|"
    r"\b(?:modified\s+gravity|deviation(?:s)?\s+from\s+(?:general\s+relativity|GR))\b"
    r"[^.\n;]{0,140}\b(?:favou?r(?:s|ed)?|prefer(?:s|red)?|supported?|"
    r"detect(?:s|ed)?)\b)",
    re.I,
)
_NONASSERTIVE_COSMOLOGY_CONTEXT_RE = re.compile(
    r"\b(?:no\s+(?:statistically\s+significant\s+)?evidence|"
    r"insufficient\s+evidence|cannot\s+conclude|can't\s+conclude|"
    r"do(?:es)?\s+not\s+(?:show|support|establish|favour|favor)|"
    r"do(?:es)?\s+not\s+(?:resolve|alleviate|eliminate|remove)|"
    r"failed?\s+to\s+(?:show|establish|detect|resolve|alleviate)|"
    r"test(?:ed|ing)?\s+whether|investigat(?:e|ed|ing)\s+whether|"
    r"ask(?:ed|ing)?\s+whether|"
    # A modal hedges the conclusion only when it modifies a conclusion-like
    # verb ("may evolve", "could be preferred"). A bare modal elsewhere in
    # the sentence ("... evolves, and this result should appear in the
    # abstract") must not wash an assertive conclusion.
    r"(?:may|might|could|would|should)(?:\s+not)?"
    r"(?:\s+(?:be|been|have|still|also|yet|then|instead|plausibly|possibly|"
    r"eventually|partially|fully))*"
    r"\s+(?:evolv\w*|resolv\w*|alleviat\w*|eliminat\w*|indicat\w*|"
    r"suggest\w*|impl(?:y|ies)|support\w*|favou?r\w*|prefer\w*|detect\w*|"
    r"show\w*|reject\w*|exclud\w*|rule\s+out|reconcil\w*|explain\w*|"
    r"remain\w*|persist\w*|disappear\w*|weaken\w*|strengthen\w*|point\w*|"
    r"hint\w*|deviat\w*|differ\w*|change\w*|shift\w*|vary\w*|help\w*)|"
    r"hypothesis|forecast|"
    r"not\s+ruled\s+out|consistent\s+with\s+zero|does\s+not\s+evolve|"
    r"(?:is|are|remains?)\s+unresolved|(?:is|are)\s+not\s+(?:resolved|detected))\b",
    re.I,
)
_ZH_NONASSERTIVE_COSMOLOGY_CONTEXT_RE = re.compile(
    r"(?:没有|并无|无)(?:统计显著|显著)?证据|证据不足|无法(?:得出|断定|证明)|"
    r"不能(?:得出|断定|证明)|尚未|未能|是否|可能|或许|假设|预测|"
    r"仍未解决|没有解决|未(?:探测|检测)到|与零一致|不随时间演化|未被排除"
)
_ZH_HUBBLE_TENSION_RESOLUTION_RE = re.compile(
    r"(?:哈勃|H\s*0)张力[^。；;.!！？\n]{0,80}(?:已)?(?:解决|缓解|消除|解除|终结)|"
    r"(?:解决|缓解|消除|解除|终结)[^。；;.!！？\n]{0,80}(?:哈勃|H\s*0)张力",
    re.I,
)
_ZH_SPATIAL_CURVATURE_CONCLUSION_RE = re.compile(
    r"(?:空间曲率|宇宙曲率|宇宙学曲率|Ω\s*[_\{]?k\}?|弯曲宇宙)"
    r"[^。；;.!！？\n]{0,100}(?:支持|偏好|探测|检测|非零|不为零|偏离零|排除平直|排斥平直)|"
    r"(?:支持|偏好|证据|探测|检测)[^。；;.!！？\n]{0,100}(?:空间曲率|宇宙曲率|宇宙学曲率)"
)
_ZH_NEUTRINO_MASS_DETECTION_RE = re.compile(
    r"(?:中微子质量|中微子质量之和)[^。；;.!！？\n]{0,100}"
    r"(?:探测|检测|测得|支持|偏好|非零|不为零)|"
    r"(?:探测|检测|测得|支持|证据)[^。；;.!！？\n]{0,100}(?:非零)?中微子质量"
)
_ZH_GENERAL_RELATIVITY_REJECTION_RE = re.compile(
    r"(?:广义相对论|广相)[^。；;.!！？\n]{0,100}"
    r"(?:排除|否定|拒绝|不支持|证伪|未通过|失败)|"
    r"(?:修正引力|修改引力)[^。；;.!！？\n]{0,100}(?:支持|偏好|证据|探测|检测)"
)
_ZH_DARK_ENERGY_EVOLUTION_RE = re.compile(
    r"暗能量[^。；;.!！？\n]{0,100}(?:演化|变化|随时间|时间依赖|动态)|"
    r"(?:演化|动态|随时间变化|时间依赖)暗能量"
)
_ZH_BASELINE_REJECTION_RE = re.compile(
    r"(?:宇宙学常数|Λ\s*CDM|LCDM)[^。；;.!！？\n]{0,100}"
    r"(?:被排除|排除|否定|拒绝|不支持|不相容|不一致)"
)
_ZH_MODEL_PREFERENCE_RE = re.compile(
    r"(?:数据|结果|证据)[^。；;.!！？\n]{0,100}(?:支持|偏好)"
    r"[^。；;.!！？\n]{0,60}(?:w0wa\s*CDM|w\s*CDM|CPL|动态暗能量|演化暗能量)",
    re.I,
)

_CONCLUSION_CLAIM_SUBJECTS: dict[str, str] = {
    "hubble_tension_resolution": "hubble_tension",
    "spatial_curvature_preference": "spatial_curvature",
    "neutrino_mass_detection": "neutrino_mass",
    "general_relativity_rejection": "general_relativity",
}


def _normalize_cosmology_model(value: Any) -> str | None:
    norm = re.sub(r"[^a-z0-9]", "", str(value or "").lower())
    aliases = {
        "lcdm": "lcdm",
        "lambdacdm": "lcdm",
        "flatlcdm": "lcdm",
        "wcdm": "wcdm",
        "flatwcdm": "wcdm",
        "w0wacdm": "w0wa_cdm",
        "w0wa": "w0wa_cdm",
        "cpl": "w0wa_cdm",
        "oklcdm": "ok_lcdm",
        "curvedlcdm": "ok_lcdm",
        "lcdmmnu": "lcdm_mnu",
        "massiveneutrinolcdm": "lcdm_mnu",
        "gr": "gr",
        "generalrelativity": "gr",
        "modifiedgravity": "modified_gravity",
        "mg": "modified_gravity",
    }
    return aliases.get(norm)


def _attestation_calibration_is_valid(attestation: dict[str, Any]) -> bool:
    calibration = attestation.get("calibration")
    if not isinstance(calibration, dict) or calibration.get("verified") is not True:
        return False
    method = str(calibration.get("method") or "").strip().lower()
    if method == "wilks":
        return (
            calibration.get("assumptions_verified") is True
            and calibration.get("likelihood_only_mle_proven") is True
        )
    if method in {"simulation", "parametric_bootstrap"}:
        return (
            calibration.get("simulation_calibration_verified") is True
            and bool(
                _SHA256_VALUE_RE.fullmatch(
                    str(calibration.get("simulation_manifest_sha256") or "")
                )
            )
        )
    return False


def _attestation_comparison_type_is_valid(
    attestation: dict[str, Any], claim_kind: str
) -> bool:
    comparison_type = str(attestation.get("comparison_type") or "")
    if claim_kind == "hubble_tension_resolution":
        return (
            comparison_type
            in {
                "tension_consistency_test",
                "simulation_calibrated_tension_consistency_test",
            }
            and attestation.get("independence_verified") is True
            and attestation.get("resolution_criterion_verified") is True
        )
    return comparison_type in {
        "likelihood_ratio",
        "simulation_calibrated_likelihood_ratio",
    }


def _validated_conclusion_attestations(tool_results: Any) -> dict[str, dict[str, Any]]:
    """Index exact, same-branch model-comparison attestations by id.

    No recursive boolean walk is permitted here.  Posterior readiness,
    significance readiness, calibration, model pair, data/likelihood hashes,
    and the manifest hash must coexist in one result object produced by an
    approved cosmology tool.  This prevents unrelated session evidence, or two
    different nested branches, from jointly unlocking a headline conclusion.
    """

    indexed: dict[str, dict[str, Any]] = {}
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in _CONCLUSION_ATTESTATION_TOOLS or not isinstance(result, dict):
            continue
        candidates = [result]
        if tool_name == "get_cosmology_run_status" and isinstance(result.get("result"), dict):
            candidates = [result["result"]]
        for candidate in candidates:
            if (
                candidate.get("publication_ready") is not True
                or candidate.get("significance_ready") is not True
                or candidate.get("__do_not_claim__") is True
                or candidate.get("success") is False
                or bool(candidate.get("error"))
            ):
                continue
            raw_attestations = candidate.get("conclusion_attestations")
            if not isinstance(raw_attestations, list):
                single = candidate.get("conclusion_attestation")
                raw_attestations = [single] if isinstance(single, dict) else []
            result_manifest_hash = str(
                candidate.get("evidence_manifest_sha256")
                or candidate.get("manifest_sha256")
                or ""
            )
            result_data_fingerprint = str(
                candidate.get("data_fingerprint")
                or (
                    (candidate.get("data") or {}).get("fingerprint")
                    if isinstance(candidate.get("data"), dict)
                    else ""
                )
                or ""
            )
            map_comparison = candidate.get("map_comparison")
            free_w0wa = (
                map_comparison.get("free_w0wa")
                if isinstance(map_comparison, dict)
                else None
            )
            result_likelihood_fingerprint = str(
                candidate.get("likelihood_fingerprint")
                or (
                    (free_w0wa.get("fingerprints") or {}).get("likelihood")
                    if isinstance(free_w0wa, dict)
                    and isinstance(free_w0wa.get("fingerprints"), dict)
                    else ""
                )
                or ""
            )
            for attestation in raw_attestations:
                if not isinstance(attestation, dict):
                    continue
                attestation_id = str(attestation.get("attestation_id") or "")
                manifest_hash = str(attestation.get("manifest_sha256") or "")
                claim_kind = str(attestation.get("claim_kind") or "")
                required_subject = _CONCLUSION_CLAIM_SUBJECTS.get(claim_kind)
                normalized_baseline = _normalize_cosmology_model(
                    attestation.get("baseline_model")
                )
                normalized_alternative = _normalize_cosmology_model(
                    attestation.get("alternative_model")
                )
                if (
                    attestation.get("schema_version")
                    != _CONCLUSION_ATTESTATION_SCHEMA_VERSION
                    or attestation.get("artifact_type")
                    != _CONCLUSION_ATTESTATION_ARTIFACT_TYPE
                    or not attestation_id
                    or attestation.get("publication_ready") is not True
                    or attestation.get("significance_ready") is not True
                    or not _SHA256_VALUE_RE.fullmatch(manifest_hash)
                    or manifest_hash != result_manifest_hash
                    or not _SHA256_VALUE_RE.fullmatch(
                        str(attestation.get("data_fingerprint") or "")
                    )
                    or str(attestation.get("data_fingerprint") or "")
                    != result_data_fingerprint
                    or not _SHA256_VALUE_RE.fullmatch(
                        str(attestation.get("likelihood_fingerprint") or "")
                    )
                    or str(attestation.get("likelihood_fingerprint") or "")
                    != result_likelihood_fingerprint
                    or not _attestation_comparison_type_is_valid(
                        attestation, claim_kind
                    )
                    or not _attestation_calibration_is_valid(attestation)
                    or (
                        required_subject is not None
                        and str(attestation.get("claim_subject") or "")
                        != required_subject
                    )
                    or (
                        required_subject is None
                        and (
                            normalized_baseline is None
                            or normalized_alternative is None
                        )
                    )
                    or (
                        claim_kind
                        in {
                            "spatial_curvature_preference",
                            "neutrino_mass_detection",
                            "general_relativity_rejection",
                        }
                        and (
                            normalized_baseline is None
                            or normalized_alternative is None
                        )
                    )
                ):
                    continue
                indexed[attestation_id] = attestation
    return indexed


def _strong_conclusion_from_sentence(sentence: str) -> dict[str, str | None] | None:
    if (
        not sentence
        or "?" in sentence
        or "？" in sentence
        or _NONASSERTIVE_COSMOLOGY_CONTEXT_RE.search(sentence)
        or _ZH_NONASSERTIVE_COSMOLOGY_CONTEXT_RE.search(sentence)
    ):
        return None
    kind: str | None = None
    subject: str | None = None
    baseline: str | None = None
    alternative: str | None = None
    if _HUBBLE_TENSION_RESOLUTION_RE.search(sentence) or _ZH_HUBBLE_TENSION_RESOLUTION_RE.search(sentence):
        kind = "hubble_tension_resolution"
        subject = "hubble_tension"
    elif _SPATIAL_CURVATURE_CONCLUSION_RE.search(sentence) or _ZH_SPATIAL_CURVATURE_CONCLUSION_RE.search(sentence):
        kind = "spatial_curvature_preference"
        subject = "spatial_curvature"
        baseline = "lcdm"
        alternative = "ok_lcdm"
    elif _NEUTRINO_MASS_DETECTION_RE.search(sentence) or _ZH_NEUTRINO_MASS_DETECTION_RE.search(sentence):
        kind = "neutrino_mass_detection"
        subject = "neutrino_mass"
        baseline = "lcdm"
        alternative = "lcdm_mnu"
    elif _GENERAL_RELATIVITY_REJECTION_RE.search(sentence) or _ZH_GENERAL_RELATIVITY_REJECTION_RE.search(sentence):
        kind = "general_relativity_rejection"
        subject = "general_relativity"
        baseline = "gr"
        alternative = "modified_gravity"
    elif _BASELINE_REJECTION_RE.search(sentence) or _ZH_BASELINE_REJECTION_RE.search(sentence):
        kind = "baseline_rejection"
    elif _MODEL_PREFERENCE_RE.search(sentence) or _ZH_MODEL_PREFERENCE_RE.search(sentence):
        kind = "extended_model_preference"
    elif _dark_energy_evolution_claim(sentence) or _ZH_DARK_ENERGY_EVOLUTION_RE.search(sentence):
        kind = "dark_energy_evolution"
    if kind is None:
        return None
    if baseline is None and kind not in _CONCLUSION_CLAIM_SUBJECTS:
        baseline = "lcdm" if _LCDM_RE.search(sentence) else None
    if alternative is None and kind not in _CONCLUSION_CLAIM_SUBJECTS:
        alternative = (
            "w0wa_cdm"
            if _W0WA_RE.search(sentence)
            else "wcdm"
            if _WCDM_RE.search(sentence)
            else None
        )
    return {
        "kind": kind,
        "subject": subject,
        "baseline_model": baseline,
        "alternative_model": alternative,
    }


def _attestation_matches_claim(
    attestation: dict[str, Any], claim: dict[str, str | None]
) -> bool:
    if str(attestation.get("claim_kind") or "") != claim.get("kind"):
        return False
    subject = claim.get("subject")
    if subject is not None and str(attestation.get("claim_subject") or "") != subject:
        return False
    baseline = claim.get("baseline_model")
    alternative = claim.get("alternative_model")
    if baseline is None and alternative is None:
        return subject is not None
    return (
        baseline is not None
        and alternative is not None
        and _normalize_cosmology_model(attestation.get("baseline_model")) == baseline
        and _normalize_cosmology_model(attestation.get("alternative_model"))
        == alternative
    )


_SCIENTIFIC_SENTENCE_TERMINATORS = frozenset(".。\n;；!?！？")


def _iter_scientific_sentence_spans(text: str) -> Iterable[tuple[int, str]]:
    """Yield sentence-like spans in one linear pass over untrusted text."""

    start = 0
    for index, character in enumerate(text):
        if character not in _SCIENTIFIC_SENTENCE_TERMINATORS:
            continue
        if (
            character == "."
            and index > 0
            and index + 1 < len(text)
            and text[index - 1].isdigit()
            and text[index + 1].isdigit()
        ):
            continue
        # Match the prior catalogue's requirement that a segment contain at
        # least one non-terminator before its closing punctuation.
        if index > start:
            yield start, text[start : index + 1]
        start = index + 1
    if start < len(text):
        yield start, text[start:]


def scientific_conclusion_scope_violations(
    reply: str,
    tool_results: Any,
) -> list[CitationViolation]:
    """Require a same-sentence reference to an exactly matched attestation."""
    if not reply:
        return []

    stripped, stripped_map = _strip_markdown_code_with_map(reply)
    attestations = _validated_conclusion_attestations(tool_results)
    violations: list[CitationViolation] = []
    original_cursor = 0
    line_number = 1
    for start, sentence_span in _iter_scientific_sentence_spans(stripped):
        original_start = stripped_map[start]
        line_number += reply.count("\n", original_cursor, original_start)
        original_cursor = original_start
        sentence = sentence_span.strip()
        claim = _strong_conclusion_from_sentence(sentence)
        if claim is None:
            continue
        evidence_ids = [m.group("id") for m in _EVIDENCE_REF_RE.finditer(sentence)]
        if any(
            evidence_id in attestations
            and _attestation_matches_claim(attestations[evidence_id], claim)
            for evidence_id in evidence_ids
        ):
            continue
        violations.append(
            CitationViolation(
                kind="cosmology_conclusion_without_matched_attestation",
                match_text=sentence,
                line_number=line_number,
            )
        )
    return violations


def blocked_scientific_conclusion_reply_text(
    violations: list[CitationViolation],
) -> str:
    """Return a claim-free replacement for an unsupported headline result.

    Do not echo the rejected sentence here: the replacement itself is a public
    chat exit, and repeating the unsupported conclusion under a warning banner
    would still expose it as prose that users can quote out of context.
    """

    count = len(violations)
    return (
        "⚠ Scientific conclusion withheld: "
        f"{count} strong qualitative conclusion{'s' if count != 1 else ''} "
        "did not have an exact same-sentence reference to a matching, "
        "publication-ready scientific conclusion attestation from this turn. "
        "No headline conclusion is presented. Run the required calibrated "
        "likelihood or tension analysis, then cite its evidence attestation in "
        "the same sentence."
    )


def enforce_scientific_conclusion_gate(
    reply: str,
    tool_results: Any,
) -> tuple[str, list[CitationViolation]]:
    """Apply the reusable final-boundary gate for qualitative science claims."""

    violations = scientific_conclusion_scope_violations(reply, tool_results)
    if not violations:
        return reply, []
    return blocked_scientific_conclusion_reply_text(violations), violations


def _full_external_likelihood_ready_available(tool_results: Any) -> bool:
    """Whether a full EXTERNAL (Cobaya/CosmoSIS) likelihood run finished.
    In-process chains never satisfy this, whatever their fidelity — wording
    that asserts an external run must be backed by an external run."""
    for entry in tool_results if isinstance(tool_results, list) else [tool_results]:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in {
            "run_cobaya_cosmology",
            "get_cosmology_run_status",
            "run_cosmology_likelihood_chain",
            "run_cosmology_robustness_matrix",
        }:
            continue
        if not _payload_is_claimable_success(tool_name, result):
            continue
        scope = str(result.get("claim_scope") or "").lower()
        sampler = str(result.get("sampler") or "").lower()
        execution_mode = str(result.get("execution_mode") or "").lower()
        if "compressed" in scope or "compressed" in sampler or execution_mode == "compressed_gaussian":
            continue
        if tool_name in {"run_cobaya_cosmology", "get_cosmology_run_status"}:
            return True
        if execution_mode in {"external_cobaya", "external_cosmosis"}:
            return True
        # 2026-07-03: cobaya_runner._runner_success never emits a top-level
        # execution_mode or claim_scope, so the check above could never fire
        # for a genuine EXTERNAL_COBAYA_ENABLED chain — honest "ready for a
        # full external Cobaya run" wording stayed blocked (the 9f2667e
        # false-positive class). The external markers it DOES emit are the
        # analysis_status literal "EXTERNAL_COBAYA_READY" (only produced by
        # the external backend, only when publication_ready) and the
        # per-dataset registry attribute inside datasets_used — the dispatch
        # precondition (_all_external_cobaya) requires EVERY selected entry
        # to be external. Require both markers so no in-process chain can
        # ever inherit this unlock.
        if tool_name == "run_cosmology_likelihood_chain":
            status = str(result.get("analysis_status") or "").strip().upper()
            datasets_used = result.get("datasets_used")
            if (
                status == "EXTERNAL_COBAYA_READY"
                and isinstance(datasets_used, list)
                and datasets_used
                and all(
                    isinstance(dataset, dict)
                    and str(dataset.get("execution_mode") or "").lower()
                    in {"external_cobaya", "external_cosmosis"}
                    for dataset in datasets_used
                )
            ):
                return True
    return False


def _in_process_full_fidelity_chain_available(tool_results: Any) -> bool:
    """Whether an in-process chain that executed ONLY released, sha256-verified
    full-fidelity likelihood products finished (claim_scope
    'executable_full_fidelity_likelihoods', e.g. the union3 22-bin vector).
    Supports plain 'full likelihood ... ready' wording — NOT wording that
    asserts an external Cobaya/CosmoSIS run (2026-06-12 gate check: a broad
    scope-based unlock let a false 'full external Cobaya' claim through).

    Turn-level evidence cannot attribute a sentence to a specific chain, so
    the unlock is conservative: if ANY compressed-scope chain also ran this
    turn, return False — otherwise a 'ready for full likelihood' sentence
    about the compressed chain would inherit the full-fidelity chain's
    immunity (mixed-turn laundering, same gate check). The cost is that
    honest full-likelihood wording in a mixed turn stays blocked; the common
    clean single-chain turn is what the false-positive fix targets."""
    found_full_fidelity = False
    for entry in tool_results if isinstance(tool_results, list) else [tool_results]:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in {
            "run_cosmology_likelihood_chain",
            "run_cosmology_robustness_matrix",
        }:
            continue
        scope = str(result.get("claim_scope") or "").lower()
        if "compressed" in scope:
            return False
        if (
            tool_name == "run_cosmology_likelihood_chain"
            and scope == "executable_full_fidelity_likelihoods"
            and _payload_is_claimable_success(tool_name, result)
        ):
            found_full_fidelity = True
    return found_full_fidelity


def blocked_unsupported_narrative_reply_text(violations: list[CitationViolation]) -> str:
    lines = [
        f"- {violation.match_text} (line {violation.line_number})"
        for violation in violations
    ]
    return (
        "⚠ Reply withheld: the model attempted to use literature, historical, "
        "or physical-context claims that were not present in this turn's "
        "non-synthetic tool results.\n\n"
        + "\n".join(lines)
        + "\n\nRun a literature search or a dedicated measurement step first, "
        "or state that the value/context was not determined by the tools."
    )


def blocked_unclassified_literature_reply_text(violations: list[CitationViolation]) -> str:
    """Stage 6 P0c-C (2026-05-19): banner for unclassified / off-topic
    literature citations. Used with attach_draft_to_banner in chat.py."""
    unclassified_lines = []
    off_topic_lines = []
    for v in violations:
        if v.kind == "cited_off_topic_paper":
            off_topic_lines.append(f"- {v.match_text} (line {v.line_number})")
        else:
            unclassified_lines.append(f"- {v.match_text} (line {v.line_number})")
    body_parts = []
    if unclassified_lines:
        body_parts.append(
            "Cited but not classified via classify_literature_relevance:\n"
            + "\n".join(unclassified_lines)
        )
    if off_topic_lines:
        body_parts.append(
            "Cited but classified Off-topic by classify_literature_relevance:\n"
            + "\n".join(off_topic_lines)
        )
    return (
        "⚠ Reply withheld: the model cited literature paper(s) without first "
        "running `classify_literature_relevance` on them, or cited paper(s) "
        "that were classified Off-topic. Stage 6 P0c-C enforces strict "
        "abstract-screening as a hard gate, not a prompt-level suggestion.\n\n"
        + "\n\n".join(body_parts)
        + "\n\nCall `classify_literature_relevance` on the most recent "
        "search_literature output, mark each paper Direct / Marginal / Off-topic, "
        "then re-write the reply citing only Direct + Marginal papers."
    )


def blocked_citation_reply_text(violations: list[CitationViolation]) -> str:
    lines = [
        f"- {violation.kind}: {violation.match_text} (line {violation.line_number})"
        for violation in violations
    ]
    cosmology_note = _cosmology_manifest_block_note(violations)
    if any(v.kind == "paper_numeric_missing_citation" for v in violations):
        return (
            "⚠ Citation provenance check failed: the assistant reported numeric "
            "claims from paper-level literature without a supporting citation in "
            "the same sentence. The unsupported phrases were:\n\n"
            + "\n".join(lines)
            + cosmology_note
            + "\n\nFor literature-derived numbers, cite the source directly in "
            "the sentence that contains the number, for example "
            "`(DESI Collaboration 2024; arXiv:2404.03002)`. If multiple papers "
            "support different numbers, split them into separate cited sentences."
        )
    return (
        "⚠ Reply withheld: the model attempted to cite references that were "
        "not present in this turn's tool provenance. The unsupported citations were:\n\n"
        + "\n".join(lines)
        + cosmology_note
        + "\n\nPlease re-run the relevant archive or literature query so the citation "
        "appears in tool_results before using it."
    )


def limited_citation_reply_text(violations: list[CitationViolation]) -> str:
    """Citation detail for an answer that remains visible with a caveat.

    The underlying violations and recovery instructions are identical to the
    hard-block banner. Only the user-facing disposition changes: the original
    answer is still shown, so saying the whole reply was withheld is false.
    """
    return blocked_citation_reply_text(violations).replace(
        "⚠ Reply withheld:",
        "⚠ Unsupported citation note:",
        1,
    )


def _cosmology_manifest_block_note(violations: list[CitationViolation]) -> str:
    """Helpful strict-mode hint for built-in cosmology preset bibcodes.

    We deliberately do not add these manifest bibcodes to the valid citation
    pool implicitly.  The model must call a cosmology/compare tool this turn
    so the manifest appears in tool_results.
    """
    invalid = {
        str(v.match_text).strip()
        for v in violations
        if v.kind == "invalid_bibcode"
    }
    if not invalid:
        return ""
    try:
        from app.services.cosmology import PRESETS
    except Exception:
        return ""
    preset_hits = sorted({
        str(preset.get("name") or name)
        for name, preset in PRESETS.items()
        if preset.get("bibcode") in invalid or preset.get("tcmb_bibcode") in invalid
    })
    if not preset_hits:
        return ""
    return (
        "\n\nNote: one unsupported bibcode belongs to a platform cosmology "
        f"preset ({', '.join(preset_hits)}). Strict citation mode still "
        "requires that preset metadata to be returned by a tool in this turn. "
        "Call a cosmology provenance tool such as `compare_luminosity_distances` "
        "or run the relevant fit with an explicit `cosmology=` argument before "
        "quoting the preset bibcode."
    )


def blocked_methodology_reply_text(violations: list[CitationViolation]) -> str:
    """PART AB — separate gate text for `method_mismatch` /
    `demagnify_count_mismatch` so the user does not see the wrong fix
    instruction.

    The R2.4 M2 audit caught a regression where method_mismatch
    violations were rendered through `blocked_citation_reply_text`
    (which advises "re-run the archive query"), even though the right
    fix for a methodology mismatch is to actually run the fit tool
    with the requested method, OR to remove the methodology claim from
    the prose.
    """
    bayesian_lines: list[str] = []
    demag_lines: list[str] = []
    other_lines: list[str] = []
    for v in violations:
        bullet = f"- {v.match_text} (line {v.line_number})"
        if v.kind == "method_mismatch":
            bayesian_lines.append(bullet)
        elif v.kind == "demagnify_count_mismatch":
            demag_lines.append(bullet)
        else:
            other_lines.append(f"- {v.kind}: {v.match_text} (line {v.line_number})")

    parts: list[str] = [
        "⚠ Reply withheld: the model promised methodology / counts that "
        "the tools did not actually produce this turn."
    ]
    if bayesian_lines:
        parts.append(
            "Bayesian / linmix / two-axis-errors mentioned but no "
            "fit_line_lfr success with `fit_method=bayesian_xyerr_*`:\n"
            + "\n".join(bayesian_lines)
            + "\n\nFix: call `fit_line_lfr` with "
            "`fit_method_requested=\"bayesian_xyerr\"` first, then describe "
            "the result. Or remove the methodology claim from the prose "
            "and report what actually ran (OLS, slope, etc.)."
        )
    if demag_lines:
        parts.append(
            "Claimed demagnify count exceeds what `demagnify_sample` / "
            "`fit_line_lfr` actually did:\n"
            + "\n".join(demag_lines)
            + "\n\nFix: call `demagnify_sample(cache_key=..., mu_map=...)` "
            "for the missing sources, or report only the count the tool "
            "returned."
        )
    if other_lines:
        parts.append(
            "Other methodology mismatches:\n"
            + "\n".join(other_lines)
        )
    return "\n\n".join(parts)


def limited_methodology_reply_text(violations: list[CitationViolation]) -> str:
    """Methodology detail for an answer that remains visible with a caveat."""
    return blocked_methodology_reply_text(violations).replace(
        "⚠ Reply withheld:",
        "⚠ Unsupported methodology note:",
        1,
    )


def _iter_dict_nodes(payload: Any) -> Iterable[dict[str, Any]]:
    if isinstance(payload, dict):
        yield payload
        for value in payload.values():
            yield from _iter_dict_nodes(value)
    elif isinstance(payload, list):
        for item in payload:
            yield from _iter_dict_nodes(item)


def _entry_tool_and_result(entry: Any) -> tuple[str | None, dict[str, Any] | None]:
    if not isinstance(entry, dict):
        return None, None
    tool_name = str(entry.get("tool") or entry.get("name") or "").strip() or None
    result = entry.get("result") if isinstance(entry.get("result"), dict) else entry
    return tool_name, result if isinstance(result, dict) else None


def _result_may_support_citation(result: Any) -> bool:
    """B4: whether a tool RESULT can seed the valid-citation pool.

    Deliberately lighter than _payload_is_claimable_success (which gates
    NUMERIC claims and requires a positive data/rows payload): a successful
    literature lookup may legitimately carry citeable bibcodes without a
    `data` row. It excludes only results that failed, were withheld
    (__do_not_claim__), or are synthetic/empty/unavailable — exactly the
    states whose identifiers must never become "valid provenance".
    """
    if not isinstance(result, dict):
        return False
    if _is_tainted_synthetic_payload(result):  # __do_not_claim__ / SYNTHETIC / SIMULATED_DEMO
        return False
    if result.get("success") is False or bool(result.get("error")):
        return False
    status_values = [
        str(result.get(key) or "").strip().upper()
        for key in ("analysis_status", "__tool_status__", "status")
        if result.get(key) is not None
    ]
    if any(s in {"EMPTY", "FAILED", "UNAVAILABLE"} for s in status_values):
        return False
    return True


def _citation_pool_nodes(tool_results: Any) -> Iterable[dict[str, Any]]:
    """B4: dict nodes eligible to seed the valid-citation pools.

    Only the `result` subtree of each non-tainted tool entry is yielded —
    never the tool `input` payload. This closes the laundering path where a
    fabricated arXiv id / bibcode becomes "valid provenance" merely by being
    passed as a tool argument or returned by a FAILED fetch. The separate
    _build_attempted_arxiv_pool still reads inputs, but only to permit honest
    "could not be fetched" failure lines, never to support a science claim.
    """
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        result = entry.get("result")
        if not isinstance(result, dict):
            # Already-unwrapped result dict (no {tool,input,result} envelope):
            # drop any nested `input` so an argument id never seeds the pool.
            result = {k: v for k, v in entry.items() if k != "input"}
        if not _result_may_support_citation(result):
            continue
        if result.get("__do_not_claim_source_measurement__") is True:
            # A scalar receipt may retain a valid derived result when the
            # source fetch timed out or conflicted.  In that state its source
            # identifiers are diagnostic only and must not seed the valid
            # citation pool or turn user-supplied provenance into evidence.
            result = {
                key: value
                for key, value in result.items()
                if key != "source_evidence"
            }
        yield from _iter_dict_nodes(result)


def _payload_is_claimable_success(tool_name: str | None, result: dict[str, Any] | None) -> bool:
    if not result:
        return False
    status_values = [
        str(result.get(key) or "").strip().upper()
        for key in ("analysis_status", "__tool_status__", "status", "data_origin")
        if result.get(key) is not None
    ]
    if (
        result.get("__do_not_claim__") is True
        or result.get("success") is False
        or bool(result.get("error"))
        or any(s in {"EMPTY", "FAILED", "UNAVAILABLE", "SYNTHETIC", "SIMULATED_DEMO"} for s in status_values)
        or str(result.get("data_origin") or "").lower() in {"synthetic", "unavailable"}
        or result.get("row_count") == 0
        or result.get("found") == 0
    ):
        return False

    for key in ("data", "rows", "results"):
        if key in result:
            value = result.get(key)
            if value in (None, [], {}):
                return False

    if tool_name == "search_literature":
        return bool(result.get("bibcode") or result.get("results") or result.get("data"))
    if tool_name == "fit_isochrone":
        return bool(
            result.get("best_fit")
            or result.get("age_myr") is not None
            or result.get("best_log_age") is not None
        )
    if tool_name == "get_extinction":
        return bool(result.get("e_b_v") is not None or result.get("a_v") is not None)
    if tool_name in {
        "fit_cosmology_mcmc",
        "run_cobaya_cosmology",
        "run_cosmology_likelihood_chain",
        "run_cosmology_robustness_matrix",
        "run_cmb_rotation_likelihood",
        "run_nested_sampler",
        "run_research_matrix",
    }:
        # publication_ready is True only for chain_tier="publication".
        # chain_tier="exploratory" (2026-05-20) returns publication_ready=False
        # by design, so EXPLORATORY MCMC results are excluded from the
        # claimable-success set: their numbers may flow into the numeric
        # universe (so chat-level ±1% checks pass) but they cannot be used
        # as a citation source or bibcode pool contributor.
        return result.get("publication_ready") is True
    if tool_name == "get_cosmology_run_status":
        nested = result.get("result")
        return isinstance(nested, dict) and nested.get("publication_ready") is True

    return True


def _successful_tool_names(tool_results: Any) -> set[str]:
    names: set[str] = set()
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name and _payload_is_claimable_success(tool_name, result):
            names.add(tool_name)
    return names


def _tool_successfully_ran(tool_results: Any, tool_name: str) -> bool:
    return tool_name in _successful_tool_names(tool_results)


def _claimable_tool_text(tool_results: Any) -> str:
    """Lowercase text from dedicated paper-source payloads only.

    Exact author-year prose in a returned abstract can support the same phrase
    in a reply.  Generic compute stdout cannot: model-authored ``run_python``
    code could simply print an invented citation and otherwise launder it.
    """
    chunks: list[str] = []
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        tool_name, result = _entry_tool_and_result(entry)
        if tool_name not in _PAPER_LEVEL_TOOLS:
            continue
        if not _payload_is_claimable_success(tool_name, result):
            continue
        try:
            chunks.append(json.dumps(result, default=str).lower())
        except TypeError:
            chunks.append(str(result).lower())
    return "\n".join(chunks)


_PAPER_LEVEL_TOOLS: frozenset[str] = frozenset({"search_literature", "read_arxiv_paper"})
_CITABLE_ANALYSIS_TOOLS: frozenset[str] = frozenset({
    "compare_luminosity_distances",
    "demagnify_sample",
    "fit_cosmology_mcmc",
    "fit_isochrone",
    "fit_line_lfr",
    "get_cosmology_run_status",
    "get_extinction",
    "query_gaia_cluster",
    "run_cosmology_likelihood_chain",
    "run_cosmology_robustness_matrix",
    "run_cmb_rotation_likelihood",
    "run_adql",
    "run_cobaya_cosmology",
    "run_python",
    "search_line_measurements",
    "verify_scalar_derivation",
})


def _paper_level_numeric_claim_violations(
    reply: str,
    tool_results: Any,
    valid_bibcodes: set[str],
    valid_arxiv_ids: set[str],
    valid_dois: set[str],
    author_year_support: set[tuple[str, str]],
) -> list[CitationViolation]:
    """Require local citation for numbers drawn from paper-level tools.

    `search_literature` and `read_arxiv_paper` are citation/context tools.
    They can support paper-level discussion, but they do not make a global
    paragraph of mixed numerical claims traceable.  When they are the primary
    source of numbers in a turn, each numeric claim must carry a valid
    same-sentence citation (arXiv/DOI/bibcode or supported author-year).
    Dedicated measurement/fitting tools are exempt; their numeric provenance
    is checked by the zero-fabrication and methodology gates instead.
    """
    if not _paper_level_numeric_citations_required(tool_results):
        return []

    violations: list[CitationViolation] = []
    seen: set[tuple[str, int]] = set()
    for claim in extract_claims(reply):
        line_text = _line_text(reply, claim.start)
        if _line_is_nonclaim_context(line_text):
            continue
        sentence = _sentence_text(reply, claim.start)
        if _text_has_valid_paper_citation(
            sentence,
            valid_bibcodes,
            valid_arxiv_ids,
            valid_dois,
            author_year_support,
        ):
            continue
        key = (claim.raw, claim.start)
        if key in seen:
            continue
        seen.add(key)
        violations.append(CitationViolation(
            kind="paper_numeric_missing_citation",
            match_text=claim.raw,
            line_number=_line_number(reply, claim.start),
        ))
    return violations


def _paper_level_numeric_citations_required(tool_results: Any) -> bool:
    has_paper_tool = False
    has_analysis_tool = False
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    for entry in entries or []:
        tool_name, result = _entry_tool_and_result(entry)
        if not _payload_is_claimable_success(tool_name, result):
            continue
        if tool_name in _PAPER_LEVEL_TOOLS:
            has_paper_tool = True
        elif tool_name in _CITABLE_ANALYSIS_TOOLS:
            has_analysis_tool = True

    # Row-level extracted measurements are already table-cited and may be
    # consumed by downstream fitting; do not force an abstract-style citation
    # rule on those rows.
    if _line_measurement_rows_available(tool_results):
        has_analysis_tool = True
    return has_paper_tool and not has_analysis_tool


def _bibcodes_from_field_payload(payload: Any) -> set[str]:
    bibcodes: set[str] = set()
    if not isinstance(payload, dict):
        return bibcodes
    columns = payload.get("columns")
    if not isinstance(columns, dict):
        return bibcodes
    for values in columns.values():
        if not isinstance(values, list):
            continue
        for value in values:
            bibcodes.update(_bibcodes_from_text(str(value)))
    return bibcodes


def _bibcodes_from_text(text: str) -> set[str]:
    bibcodes: set[str] = set()
    for match in BIBCODE_RE.finditer(text or ""):
        normalized = _normalize_bibcode(match.group(1) if match.groups() else match.group(0))
        if normalized:
            bibcodes.add(normalized)
    return bibcodes


# Audit A7 widened ARXIV_ID_RE so that arXiv links and "arXiv 2404.03002" in
# a REPLY are checked.  The provenance pools keep this original prefix-only
# parser: widening what is checked must not widen what counts as support.
_ARXIV_PREFIXED_ID_RE = re.compile(
    r"\barXiv:\s*([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z-]+/[0-9]{7}(?:v\d+)?)\b", re.I
)


def _arxiv_ids_from_text(text: str) -> set[str]:
    ids: set[str] = set()
    text = str(text or "")
    for match in _ARXIV_PREFIXED_ID_RE.finditer(text):
        normalized = _normalize_arxiv_id(match.group(1))
        if normalized:
            ids.add(normalized)
    # Bare IDs are common inside structured `arxiv_id` fields.
    bare = re.fullmatch(r"\s*([0-9]{4}\.[0-9]{4,5}(?:v\d+)?|[a-z-]+/[0-9]{7}(?:v\d+)?)\s*", text, re.I)
    if bare:
        normalized = _normalize_arxiv_id(bare.group(1))
        if normalized:
            ids.add(normalized)
    return ids


def _dois_from_text(text: str) -> set[str]:
    return {_normalize_doi(match.group(0)) for match in DOI_RE.finditer(str(text or ""))}


def _normalize_bibcode(raw: str) -> str:
    return str(raw or "").strip().strip("`.,;:)]}\"'")


def _normalize_arxiv_id(raw: str) -> str:
    value = str(raw or "").strip().strip("`.,;:)]}\"'")
    value = re.sub(r"^arxiv:\s*", "", value, flags=re.I)
    value = re.sub(r"v\d+$", "", value, flags=re.I)
    return value


def _normalize_doi(raw: str) -> str:
    return str(raw or "").strip().strip("`.,;:)]}\"'").lower()


_AUTHOR_LETTER_FOLDS = str.maketrans({
    "ø": "o", "ß": "ss", "æ": "ae", "œ": "oe", "đ": "d", "ł": "l", "ı": "i",
    "ð": "d", "þ": "th",
})


def _fold_author_letters(value: str) -> str:
    """Lower-case ASCII skeleton of a name ("Hernández" → "hernandez").

    Audit A7: the reply and the tool metadata may spell the same surname with
    and without diacritics; dropping the accented letter instead of folding
    it ("hernndez") made the two sides disagree.
    """

    lowered = unicodedata.normalize("NFKD", str(value or "").lower())
    lowered = "".join(ch for ch in lowered if not unicodedata.combining(ch))
    return re.sub(r"[^a-z]", "", lowered.translate(_AUTHOR_LETTER_FOLDS))


def _author_key(raw: str) -> str:
    value = str(raw or "").strip()
    if "," in value:
        value = value.split(",", 1)[0]
    else:
        parts = value.split()
        value = parts[-1] if parts else ""
    return _fold_author_letters(value)


def _author_candidate_keys(raw: str) -> set[str]:
    """Keys under which a cited surname may be supported.

    A compound surname ("Abdul-Karim", "O'Brien") is matched as a whole and,
    as before the compound form was recognised, by its last component.
    """

    keys = {_author_key(raw)}
    components = [part for part in re.split(r"['’\-]", str(raw or "").strip()) if part]
    if len(components) > 1:
        keys.add(_author_key(components[-1]))
    keys.discard("")
    return keys


def _author_support_keys(raw: str) -> set[str]:
    """Return author keys that can support author-year shorthand.

    Collaboration papers are often cited as "Planck 2018" while metadata
    stores "Planck Collaboration".  Registry labels also often start with
    the first author and continue with a title fragment, e.g. "Chen, Huang
    & Wang distance priors".  Keep the normal last-name key, but also support
    the leading author/survey/collaboration token for these metadata labels.
    """
    text = str(raw or "").strip()
    keys: set[str] = set()
    normal = _author_key(text)
    if normal:
        keys.add(normal)
    parts = text.split()
    if parts:
        lead = _fold_author_letters(parts[0])
        if lead and len(lead) >= 3:
            keys.add(lead)
    seen_et_al = False
    for part in parts:
        cleaned = _fold_author_letters(part)
        if not cleaned:
            continue
        if cleaned in {"et", "al", "and"}:
            if cleaned in {"et", "al"}:
                seen_et_al = True
            continue
        if seen_et_al:
            break
        # Registry citation labels usually start with a short author list
        # followed by lower-case title words ("Chen, Huang & Wang distance
        # priors").  Capture those leading capitalized author tokens so
        # "Wang (2019)" is supported by the same label.
        if part[:1].isupper() or part[:1] in {"&"}:
            if len(cleaned) >= 3:
                keys.add(cleaned)
            continue
        break
    if len(parts) >= 2 and re.sub(r"[^a-z]", "", parts[-1].lower()) in {
        "collaboration",
        "team",
        "survey",
        "consortium",
    }:
        lead = re.sub(r"[^a-z]", "", parts[0].lower())
        if lead:
            keys.add(lead)
    if any(
        re.sub(r"[^a-z]", "", part.lower()) in {
            "collaboration",
            "team",
            "survey",
            "consortium",
        }
        for part in parts
    ):
        keys.add("collaboration")
    return keys


def _author_year_is_suspicious(
    author: str,
    year: str,
    valid_bibcodes: set[str],
    author_year_support: set[tuple[str, str]] | None = None,
) -> bool:
    year_prefix = str(year)
    if any(
        (author_key, year_prefix) in (author_year_support or set())
        for author_key in _author_candidate_keys(author)
    ):
        return False

    # A bibcode's final character is only the first-author initial.  It cannot
    # distinguish, for example, Parker (2020) from Planck (2020), so it must
    # never authenticate an author-year citation.  Bibcodes remain valid when
    # cited explicitly; author-year prose needs structured author/year support
    # (or an exact phrase/source identifier handled by the caller).
    _ = valid_bibcodes
    return True


# Tokens that legitimately precede a 4-digit number without forming an
# author-year citation: calendar/figure/section words, English articles and
# determiners, and generic solar-system prose nouns ("Ephemeris 2026").
_NON_AUTHOR_TOKENS = frozenset({
    "April", "August", "December", "February", "Figure", "January",
    "July", "June", "March", "May", "November", "October",
    "Section", "September", "Table",
    "The", "A", "An", "This", "That", "These", "Those", "There", "Their",
    "It", "Its", "In", "On", "At", "By", "As", "Of", "For", "From",
    "Ephemeris", "Epoch", "Perihelion", "Aphelion", "Apparition",
    "Approach", "Encounter", "Opposition", "Year",
})

# Round-1 review item 16: words that introduce a calendar year.  They count
# only for a bare year with no "et al." and no bracket, so "Early et al.
# (2019)" is still read as a citation.
_CALENDAR_LEAD_TOKENS = frozenset({
    "Since", "Until", "Till", "After", "Before", "During", "Around", "Circa",
    "Throughout", "Between", "Through", "Starting", "Beginning", "Late",
    "Early", "Mid", "Spring", "Summer", "Autumn", "Fall", "Winter",
})

_CURRENT_YEAR = datetime.date.today().year


def _author_year_looks_like_noise(author: str, match_text: str) -> bool:
    if author.upper() in {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"}:
        return True
    # Known non-author tokens are never citations, even when a stray opening
    # parenthesis sits between the word and the year ("Ephemeris (2026").
    if author in _NON_AUTHOR_TOKENS:
        return True
    if "et al" in match_text.lower():
        return False
    # "Since 2019", "During 2020": a calendar phrase, not "Since (2019)".
    if author in _CALENDAR_LEAD_TOKENS and "(" not in match_text and "[" not in match_text:
        return True
    # A current/future year with no "et al" and no bracketed citation shape
    # reads as a date/epoch ("Phaethon 2026", "the 2029 approach"), not a
    # published reference — those carry a past publication year.
    if "(" not in match_text and "[" not in match_text:
        year_match = re.search(r"\b((?:1[5-9]|20|21)\d{2})\b", match_text)
        if year_match and int(year_match.group(1)) >= _CURRENT_YEAR:
            return True
    if "(" in match_text or "[" in match_text:
        return False
    return False


def _line_text(text: str, offset: int) -> str:
    start = text.rfind("\n", 0, max(0, offset)) + 1
    end = text.find("\n", offset)
    if end < 0:
        end = len(text)
    return text[start:end]


def _sentence_text(text: str, offset: int) -> str:
    line_start = text.rfind("\n", 0, max(0, offset)) + 1
    line_end = text.find("\n", offset)
    if line_end < 0:
        line_end = len(text)
    line = text[line_start:line_end]
    local_offset = max(0, offset - line_start)

    boundaries = [0]
    boundaries.extend(match.end() for match in re.finditer(r"(?<=[.!?])\s+", line))
    boundaries.append(len(line))

    start = 0
    end = len(line)
    for left, right in zip(boundaries, boundaries[1:]):
        if left <= local_offset < right or (right == len(line) and local_offset == right):
            start, end = left, right
            break
    return line[start:end].strip()


def _line_is_nonclaim_context(line: str) -> bool:
    lowered = str(line or "").lower()
    return any(
        token in lowered
        for token in (
            "not validated",
            "not verified",
            "not supported",
            "not tool-supported",
            "unsupported",
            "did not return",
            "does not return",
            "do not have",
            "no validated",
            "no authoritative",
            "could not",
            "cannot",
            "can't",
            "failed",
            "failure",
            "rate limit",
            "retry",
            "next step",
            "unable",
            "not obtained",
        )
    )


def _phrase_in_claimable_payload(phrase: str, payload_text: str) -> bool:
    import re

    needle = str(phrase or "").lower()
    haystack = str(payload_text or "").lower()
    if needle in haystack:
        return True
    normalized_needle = re.sub(r"[\s\-_]+", " ", needle).strip()
    normalized_haystack = re.sub(r"[\s\-_]+", " ", haystack)
    return bool(normalized_needle and normalized_needle in normalized_haystack)


def _line_has_valid_explicit_citation(
    line: str,
    valid_bibcodes: set[str],
    valid_arxiv_ids: set[str],
    valid_dois: set[str],
) -> bool:
    """Allow author-year shorthand when the same line has a verified citation."""
    if _bibcodes_from_text(line) & valid_bibcodes:
        return True
    if _arxiv_ids_from_text(line) & valid_arxiv_ids:
        return True
    if _dois_from_text(line) & valid_dois:
        return True
    return False


def _text_has_valid_paper_citation(
    text: str,
    valid_bibcodes: set[str],
    valid_arxiv_ids: set[str],
    valid_dois: set[str],
    author_year_support: set[tuple[str, str]],
) -> bool:
    if _line_has_valid_explicit_citation(text, valid_bibcodes, valid_arxiv_ids, valid_dois):
        return True
    for match in AUTHOR_YEAR_RE.finditer(text):
        author, year = match.group(1), match.group(2)
        if _author_year_looks_like_noise(author, match.group(0)):
            continue
        if any(
            (author_key, str(year)) in author_year_support
            for author_key in _author_candidate_keys(author)
        ):
            return True
    return False


def _line_number(text: str, offset: int) -> int:
    return text[:offset].count("\n") + 1


def _record_citation_violation_metric(kind: str) -> None:
    try:
        from app.observability.metrics import record_counter

        # Use the violation's own kind as the per-reason label so each class
        # (invalid_doi, method_mismatch, fit_line_lfr_bypass, …) increments its
        # OWN fabrication_blocked_total{reason} series. The previous code
        # collapsed every kind outside a 4-entry allowlist into
        # "suspicious_author_year", which misattributed the counter and hid
        # per-class validator regressions.
        record_counter("fabrication_blocked_total", 1.0, reason=kind)
    except Exception:
        pass


def build_regeneration_prompt(result: ValidationResult) -> str:
    """User-role follow-up message instructing the LLM to remove fabrications."""
    return (
        "STOP. " + result.describe() + "\n\n"
        "Rewrite your previous reply to:\n"
        "1. Remove every un-cited number listed above, OR replace it with "
        "the literal phrase 'not determined by my tools'.\n"
        "2. Never repeat a number from earlier, previous, pasted, quoted, "
        "transcript, or user-supplied context, even while disclaiming it; "
        "refer to it only as 'the unverified pasted value'.\n"
        "3. Keep all correctly-cited current-turn numbers.\n"
        "4. Do NOT call any tools again; just rewrite the prose.\n"
        "5. Do NOT invent substitute numbers.\n"
        "Respond with only the corrected reply."
    )


def build_english_regeneration_prompt() -> str:
    """Ask the model to re-emit its previous reply in standard English.

    The platform requires English-only final replies (the zero-fabrication
    numeric-claim gate ships English regex only).  Instead of hard-blocking a
    non-English draft, the agent loop requests one English rewrite that keeps
    every number, unit, and citation verbatim.
    """
    return (
        "STOP. Your previous reply contained non-English (CJK / full-width) "
        "text. The platform requires the final reply to be in standard "
        "English.\n\n"
        "Rewrite your previous reply in standard English:\n"
        "1. Preserve every numeric value, unit, citation, bibcode, "
        "designation, and tool-backed fact EXACTLY as in the draft — do not "
        "add, drop, or alter any number or reference.\n"
        "2. Translate only the prose; keep equations and identifiers "
        "unchanged.\n"
        "3. Do not introduce any claim that was not already in the draft.\n"
        "4. Output the English version only, with no preamble or apology."
    )


def build_zero_data_qualitative_regeneration_prompt(result: ValidationResult) -> str:
    """Ask the model for a qualitative-only rewrite after a zero-data trip.

    This is intentionally narrower than the normal regeneration prompt.  When
    no citable numeric universe exists, a methodological question can still
    have a useful answer, but every number, threshold, sigma level, parameter
    value, redshift boundary, sample count, or named quantitative result must
    disappear.
    """
    return (
        "STOP. This turn produced no citable numeric tool results.\n\n"
        + result.describe()
        + "\n\nRewrite your previous reply as a qualitative-only answer:\n"
        "1. Remove every numeric value, numeric range, sigma/significance, "
        "redshift boundary, dataset count, parameter value, and equation "
        "coefficient.\n"
        "2. Do not replace removed numbers with new approximations.\n"
        "3. If the user asked about a method or expected scientific behaviour, "
        "you may describe qualitative expectations, caveats, and next steps.\n"
        "4. State that no quantitative result was determined in this turn.\n"
        "5. Do not add author-year citations, bibcodes, DOIs, or arXiv IDs "
        "unless they were already present in verified tool results.\n"
        "6. Do not call tools. Do not mention internal validator labels or "
        "platform function names.\n"
        "7. Reply in standard English only.\n\n"
        "Respond with only the corrected qualitative reply."
    )


def _claim_display_text(claim: Claim) -> str:
    raw = " ".join(str(claim.raw or "").split())
    if raw:
        return f"- {raw}"
    return f"- {claim.value:g}"


def blocked_reply_text(result: ValidationResult) -> str:
    """Fallback shown to the user when the LLM cannot stop fabricating."""
    lines = [_claim_display_text(c) for c in result.uncited]
    universe_snippet = (
        f"Tools returned {result.universe_size} distinct numeric values this turn"
        + (f" (sample: {result.universe_sample[:10]})" if result.universe_sample else " (empty).")
    )
    strict_note = (
        "\nStrict validation was on (tool-result universe was thin)."
        if result.strict_mode else ""
    )
    return (
        "⚠ Reply withheld: the model attempted to cite values that were not "
        "produced by this turn's tools. The unsupported numeric phrases were:\n\n"
        + "\n".join(lines)
        + f"\n\n{universe_snippet}{strict_note}"
        + "\n\nPlease ask for a cited data lookup / fit, or keep the answer "
        "qualitative until the relevant data are available."
    )


def _merged_uncited_spans(reply: str, uncited: list[Claim]) -> list[tuple[int, int, list[float]]]:
    """Union of overlapping uncited claim spans, with every distinct value.

    A central value and its error bar share a start offset ("H0 = 67.4" and
    "H0 = 67.4 ± 0.5").  Keeping only the earliest span left the error bar
    visible, so overlapping spans are merged instead of dropped.
    """

    merged: list[tuple[int, int, list[float]]] = []
    for claim in sorted(uncited, key=lambda c: (c.start, c.end)):
        if not 0 <= claim.start < claim.end <= len(reply):
            continue
        if merged and claim.start < merged[-1][1]:
            start, end, values = merged[-1]
            if claim.value not in values:
                values.append(claim.value)
            merged[-1] = (start, max(end, claim.end), values)
        else:
            merged.append((claim.start, claim.end, [claim.value]))
    return merged


def _apply_redactions(reply: str, spans: list[tuple[int, int, str]]) -> str:
    out = reply
    for start, end, replacement in sorted(spans, reverse=True):
        out = out[:start] + replacement + out[end:]
    return out


def _unverified_placeholder(values: list[float]) -> str:
    return "[unverified: " + ", ".join(f"{value:g}" for value in values) + "]"


def _redact_uncited_phrases(reply: str, uncited: list[Claim]) -> str:
    """Stage 6 P0 (2026-05-19): replace each uncited claim's raw phrase with
    `[unverified: N]` using its precise (start, end) char offsets.

    Overlapping spans are merged into one placeholder that lists every
    distinct value (audit A6: the dropped half used to stay visible).
    """
    if not uncited or not reply:
        return reply
    return _apply_redactions(
        reply,
        [
            (start, end, _unverified_placeholder(values))
            for start, end, values in _merged_uncited_spans(reply, uncited)
        ],
    )


# ── Audit A6: every number in a shown draft is either tool-supported or
# labelled.  Claim patterns never see all numbers (code spans, counts, bare
# values), so after the claim redaction a sweep labels each remaining number
# that no admissible tool result supports.
# Round-1 review item 12: a leading-dot decimal (".315"), a number wrapped in
# underscore emphasis ("_0.315_") and a decimal comma ("73,04") are numbers
# too.  An underscore only glues a number to a name when a word character
# precedes it ("x_1").
_DRAFT_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9.,])(?<![A-Za-z0-9]_)[-+−]?"
    r"(?:(?:\d{1,3}(?:,\d{3})+(?![\d,])|\d+,\d{1,2}(?![\d,])|\d+)(?:\.\d+)?|\.\d+)"
    r"(?:[eE][-+]?\d+)?"
)
# Which numbers a reference word may carry: "Section 3.2" and "Fig. 12" are
# structure, "Option 73.04" and "Case #73.04" are a value behind a label.
_DRAFT_DOCUMENT_REF_RE = re.compile(
    r"\b(?:Fig(?:ure)?s?|Tables?|Tab|Sections?|Sec|Eqs?|Equations?|Appendix|Chapter|Refs?)"
    r"\.?[ \t]*[-(]?$"
)
_DRAFT_ENUMERATOR_RE = re.compile(
    r"(?:\b(?:Steps?|Cases?|Options?|Phases?|Stages?|Parts?|Items?)\.?[ \t]*[-(#]?|#)$"
)
_DRAFT_DECIMAL_COMMA_TAIL_RE = re.compile(r",\d{1,2}(?![\d,])")
_DRAFT_BRACKET_MARKER_TAIL_RE = re.compile(r"[ \t]*(?:[,;–-][ \t]*\d{1,3}[ \t]*)*\](?!\()")
_DRAFT_REFERENCE_PREFIX_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?s?|Tables?|Tab|Sections?|Sec|Eqs?|Equations?|Steps?|"
    r"Appendix|Chapter|Refs?|Cases?|Options?|Phases?|Stages?|Parts?|Items?|"
    r"NGC|IC|HD|HIP|HR|UGC|PGC|ESO|GJ|TOI|KIC|TIC|KOI|WASP|Kepler|Abell|"
    r"Messier|Mrk|Arp|SDSS|PSR|GRB|SN|PKS|DR|Release)\.?[ \t]*[-(]?|[#^\[])$"
)
_DRAFT_YEAR_CONTEXT_RE = re.compile(
    r"(?:\b[A-Z][A-Za-z&'\-]+\+?|\bet[ \t]+al\.?,?|\b(?:in|since|from|until|by|"
    r"during|after|before|early|late|mid)|[(\[;,])[ \t-]*$"
)
_DRAFT_LIST_MARKER_RE = re.compile(r"(?:^|\n)[ \t>]*(?:#+[ \t]*)?$")
_DRAFT_COVERAGE_PERCENTS: frozenset[float] = frozenset(
    {68.0, 68.3, 68.27, 90.0, 95.0, 95.4, 95.45, 99.0, 99.7, 99.73}
)
_DRAFT_WITHHELD_CODE = "[code block withheld: contains unverified numbers]"


def _draft_reference_number_is_structural(before: str, digits: str, after: str) -> bool:
    """Whether the number after a reference word is numbering (item 12)."""

    whole, _, fraction = digits.partition(".")
    if not whole.isdigit() or (fraction and not fraction.isdigit()):
        return False
    if before.endswith("["):
        # "[7]", "[3, 4]": a citation marker, never the text of a link.
        return (
            not fraction
            and len(whole) <= 3
            and _DRAFT_BRACKET_MARKER_TAIL_RE.match(after) is not None
        )
    if _DRAFT_DOCUMENT_REF_RE.search(before):
        if not fraction:
            return len(whole) <= 3
        return int(whole) <= 30 and len(fraction) <= 2 and not fraction.startswith("0")
    if _DRAFT_ENUMERATOR_RE.search(before):
        return not fraction and int(whole) <= 20
    return not fraction  # catalogue designations, releases, exponents


def _draft_number_is_structural(reply: str, start: int, end: int, raw: str) -> bool:
    """Numbering, references, names and coverage labels — not stated values."""

    before = reply[max(0, start - 24):start]
    after = reply[end:end + 12]
    digits = raw.lstrip("+-−")
    if after[:1].isalpha() or (after[:1] == "_" and after[1:2].isalnum()):
        # "3D", "2MASS", "6dF", "1st": part of a name unless a unit follows.
        unit = _HARVEST_NUMBER_WITH_UNIT_RE.match(reply, start)
        if unit is None or unit.end() == end or reply[unit.end():unit.end() + 1].isalpha():
            return True
    if _DRAFT_REFERENCE_PREFIX_RE.search(before) and _draft_reference_number_is_structural(
        before, digits, after
    ):
        return True
    if digits.isdigit():
        if _DRAFT_LIST_MARKER_RE.search(before) and re.match(r"[.)][ \t]", after):
            return True
        if len(digits) == 4 and 1900 <= int(digits) <= 2100 and (
            _DRAFT_YEAR_CONTEXT_RE.search(before) or after[:1] in {")", "]"}
        ):
            return True
        if int(digits) in {1, 2, 3} and re.match(r"[ \t-]*\\?(?:σ|sigma)\b", after):
            return True
    if re.match(r"[ \t]*%", after):
        try:
            if float(digits) in _DRAFT_COVERAGE_PERCENTS:
                return True
        except ValueError:
            pass
    return False


def _unsupported_draft_numbers(
    reply: str,
    universe: frozenset[float] | set[float],
    tolerance: float,
    skip_spans: list[tuple[int, int]],
) -> list[tuple[int, int, float]]:
    masked = _IDENTIFIER_SPAN_RE.sub(lambda m: " " * len(m.group(0)), reply)
    found: list[tuple[int, int, float]] = []
    for match in _DRAFT_NUMBER_RE.finditer(masked):
        start, end = match.span()
        if any(start < span_end and end > span_start for span_start, span_end in skip_spans):
            continue
        raw = match.group(0).replace("−", "-")
        if raw[0] in "+-" and start > 0 and (reply[start - 1].isalnum() or reply[start - 1] in ")]"):
            # "66.9-67.9", "DESI-2024": the sign is a hyphen, not a minus.
            raw = raw[1:]
            start += 1
        if _draft_number_is_structural(reply, start, end, raw):
            continue
        whole, comma, tail = raw.partition(",")
        decimal_comma = bool(comma) and "," not in tail and len(tail.split(".")[0].split("e")[0]) != 3
        try:
            if decimal_comma:
                # "73,04": a decimal comma, or two listed numbers "60,80".
                value = float(f"{whole}.{tail}")
                parts = [float(whole), float(tail)]
            else:
                value = float(raw.replace(",", ""))
                parts = []
        except ValueError:
            continue
        if not math.isfinite(value) or _matches_any(value, set(universe), tolerance):
            continue
        if parts and all(_matches_any(part, set(universe), tolerance) for part in parts):
            continue
        found.append((start, end, value))
    return found


def _redact_draft_for_display(reply: str, result: ValidationResult) -> str:
    """Redact uncited claims AND every other unsupported number in a draft."""

    if not reply:
        return reply
    claim_spans = _merged_uncited_spans(reply, list(result.uncited or []))
    # "H0 = 73,04": the claim pattern stops at the decimal comma; the digits
    # after it belong to the same redacted number (item 12).
    claim_spans = [
        (start, end + len(tail.group(0)) if (tail := _DRAFT_DECIMAL_COMMA_TAIL_RE.match(reply, end)) else end, values)
        for start, end, values in claim_spans
    ]
    redactions: list[tuple[int, int, str]] = [
        (start, end, _unverified_placeholder(values)) for start, end, values in claim_spans
    ]
    skip_spans = [(start, end) for start, end, _values in claim_spans]
    unsupported = _unsupported_draft_numbers(
        reply, result.universe_values, result.effective_tolerance, skip_spans
    )
    # A fenced block holding an unsupported number is withheld whole: a
    # half-redacted listing is neither runnable code nor a readable table.
    withheld_blocks: list[tuple[int, int]] = []
    for block in _FENCED_CODE_RE.finditer(reply):
        block_start, block_end = block.span()
        if any(
            block_start <= start < block_end
            for start, _end, _value in unsupported
        ) or any(block_start < end and block_end > start for start, end in skip_spans):
            withheld_blocks.append((block_start, block_end))
    redactions = [
        item for item in redactions
        if not any(start <= item[0] < end for start, end in withheld_blocks)
    ]
    for start, end, value in unsupported:
        if any(block_start <= start < block_end for block_start, block_end in withheld_blocks):
            continue
        redactions.append((start, end, _unverified_placeholder([value])))
    redactions.extend((start, end, _DRAFT_WITHHELD_CODE) for start, end in withheld_blocks)
    return _apply_redactions(reply, redactions)


_NO_DRAFT_REDACTION: Any = object()


def attach_draft_to_banner(
    banner: str,
    original_reply: str,
    title: str = "AI's draft response (provenance check failed — see above)",
    *,
    redact_against_tool_results: Any = _NO_DRAFT_REDACTION,
) -> str:
    """Stage 6 P0 follow-up (2026-05-19): general helper that appends the AI's
    draft to any hard-block banner.

    Differs from `blocked_reply_with_narrative`: does not redact numbers, only
    attaches. Used for literature_narrative / citation / methodology detectors —
    they flag whole phrases rather than numbers, so redaction makes the narrative
    meaningless. The banner already lists line-number locations
    (e.g. `... (line 13)`) so the user can find the flagged segment.

    Audit A6: a caller that holds the turn's tool results can pass them as
    ``redact_against_tool_results`` (``None`` / ``[]`` for a turn without
    data) to label every number in the draft that no tool result supports.

    Falls back to banner-only if `original_reply` is empty/whitespace.
    """
    stripped = (original_reply or "").strip()
    if not stripped:
        return banner
    if redact_against_tool_results is not _NO_DRAFT_REDACTION:
        original_reply = _redact_draft_for_display(
            original_reply,
            validate_claims(original_reply, redact_against_tool_results),
        )
    return (
        banner
        + "\n\n---\n\n"
        + f"## {title}\n\n"
        + original_reply
    )


def blocked_reply_with_narrative(
    result: ValidationResult,
    original_reply: str,
) -> str:
    """Stage 6 P0 (2026-05-19): preserve AI's narrative while flagging uncited
    numbers. Numeric-uncited path only — numbers are replaced with
    `[unverified: N]` inside the original narrative, then assembled into the
    final output via `attach_draft_to_banner`.

    Previous behavior (`blocked_reply_text` alone): wholesale replace AI reply
    with the banner — users lost methodology/caveats/qualitative reasoning.

    Audit A6: the draft is shown under "uncited numbers redacted", so every
    number no tool result supports is labelled — including numbers the claim
    patterns do not see (code spans, bare values, counts).

    If `original_reply` is empty/whitespace, falls back to banner-only.
    """
    banner = blocked_reply_text(result)
    stripped_original = (original_reply or "").strip()
    if not stripped_original:
        return banner
    redacted = _redact_draft_for_display(original_reply, result)
    return attach_draft_to_banner(
        banner,
        redacted,
        title="AI's draft response (uncited numbers redacted)",
    )


def is_empty_turn(tool_results: Any) -> bool:
    """F1.4: was this turn's tool output effectively empty?

    Used to hard-block any quantitative claim when the agent ran tools but
    none of them produced real data (e.g., ADQL returned 0 rows, Python
    sandbox crashed, search_objects returned []).  Any status string
    containing EMPTY / FAILED / UNAVAILABLE counts a tool as empty.

    The agent loop accumulator shape is:
        [{"tool": "run_adql", "input": {...}, "result": {...}}, ...]
    We look at each entry's ``result`` (if present) AND at the entry
    itself, so both shapes work.
    """
    if tool_results is None:
        return True
    if isinstance(tool_results, (list, tuple)):
        items = list(tool_results)
    elif isinstance(tool_results, dict):
        items = [tool_results]
    else:
        return False
    if not items:
        return True
    for entry in items:
        if not isinstance(entry, dict):
            return False
        # Prefer the inner result when the entry is an accumulator record.
        inner = entry.get("result") if isinstance(entry.get("result"), dict) else entry
        outer = entry  # outer may still hold status/error for orchestrator records

        status_tokens: list[str] = []
        for src in (inner, outer):
            for key in ("analysis_status", "__tool_status__", "status"):
                v = src.get(key)
                if isinstance(v, str):
                    status_tokens.append(v.upper())

        row_count = inner.get("row_count")
        if row_count is None:
            row_count = outer.get("row_count")

        has_payload = bool(inner.get("rows") or inner.get("data")
                           or inner.get("stdout") or inner.get("results")
                           or inner.get("figures") or inner.get("variables"))

        partial_with_payload = (
            any(tok == "PARTIAL" for tok in status_tokens)
            and has_payload
            and inner.get("__do_not_claim__") is not True
            and outer.get("__do_not_claim__") is not True
            and str(inner.get("data_origin") or "").lower() != "synthetic"
            and str(outer.get("data_origin") or "").lower() != "synthetic"
        )

        # EXPLORATORY (2026-05-20): cosmology MCMC chain with ESS/R-hat below
        # publication threshold but above exploratory floor + claimable input.
        # Its structured diagnostics keep the turn non-empty, while the final
        # agent-loop boundary separately withholds posterior values from prose.
        exploratory_unblocked = (
            any(tok == "EXPLORATORY" for tok in status_tokens)
            and inner.get("__do_not_claim__") is not True
            and outer.get("__do_not_claim__") is not True
        )

        synthetic_or_unciteable = (
            inner.get("__do_not_claim__") is True
            or outer.get("__do_not_claim__") is True
            or str(inner.get("data_origin") or "").lower() == "synthetic"
            or str(outer.get("data_origin") or "").lower() == "synthetic"
            or any(tok in {"SYNTHETIC", "SIMULATED_DEMO"} for tok in status_tokens)
        )

        explicit_fail = (
            not partial_with_payload
            and not exploratory_unblocked
            and (
                inner.get("success") is False
                or outer.get("success") is False
                or bool(inner.get("error"))
                or bool(outer.get("error"))
                or any(tok in {"EMPTY", "FAILED", "UNAVAILABLE"} for tok in status_tokens)
                or row_count == 0
                or synthetic_or_unciteable
            )
        )
        if explicit_fail:
            continue
        if inner is entry and not has_payload and not outer.get("result"):
            # Raw entry with no explicit failure but no data either.
            continue
        return False
    return True


def zero_data_but_quantitative(reply: str, tool_results: Any) -> list[Claim]:
    """F1.4: when every tool is empty/failed, return the numeric claims
    the reply still makes.  Callers short-circuit to the block path
    without letting the regen loop launder the claim.
    """
    if not is_empty_turn(tool_results):
        return []
    return extract_claims(reply)


def dump_tool_universe(tool_results: Any, limit: int = 50) -> str:
    """Debug helper: sample a few numeric values from the tool tree."""
    vals = list(_iter_numeric_values(tool_results))
    vals.sort()
    return json.dumps(vals[:limit])


_DECLARED_COSMOLOGY_KEYS = _COSMOLOGY_MANIFEST_KEYS


def _iter_declared_cosmology_subtrees(node: Any) -> Iterable[dict]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _DECLARED_COSMOLOGY_KEYS and isinstance(value, dict):
                # Only a curated preset (valid bibcode) is provenance-citeable;
                # a model-authored legacy spec (bibcode None) is skipped so this
                # anchor gate AGREES with the validate_claims universe skip
                # (2026-06-12 review #1 — the two gates must not contradict).
                if not _manifest_subtree_is_skippable(value):
                    yield value
            else:
                yield from _iter_declared_cosmology_subtrees(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            yield from _iter_declared_cosmology_subtrees(item)


def value_supported_by_cosmology_manifest(
    value: float,
    tool_results: Any,
    tolerance: float = DEFAULT_TOLERANCE,
) -> bool:
    """True when ``value`` matches a number inside a cosmology a tool DECLARED
    this turn (curated cosmology-manifest subtrees only; signed
    ±tolerance band, same matching as validate_claims).

    Used by chat.py's cosmology-anchor comparison gate: fit_line_lfr's
    cosmology_manifest carries the Planck18 preset (H0=67.36, Om0=0.3153,
    sigma8=0.8111) the fit assumed, while compare_luminosity_distances returns
    current_cosmology / target_cosmology manifests. Citing values from those
    curated, bibcode-bearing subtrees is provenance-correct. Deliberately NOT
    matched against the full tool
    universe — with ~10^3 numeric leaves (FWHM errors, S/N, fluxes) a ±1%
    band around any O(10-100) fabricated anchor would almost always hit a
    coincidental match and launder it.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(v):
        return False
    # Read declared cosmologies from RESULTS only (a manifest in a tool INPUT
    # is model-authored, 2026-06-12 review #1) and subtract model input numbers.
    result_nodes = _result_only_nodes(tool_results) if tool_results is not None else tool_results
    pool: set[float] = set()
    for subtree in _iter_declared_cosmology_subtrees(result_nodes):
        pool.update(_iter_numeric_values(subtree))
    pool -= _model_input_numbers(tool_results) if tool_results is not None else set()
    if not pool:
        return False
    return _matches_any(v, pool, tolerance)


# W1 (PART W): literature-prior hard blacklist — age/mass/distance citations are
# only allowed in a reply if the corresponding measurement/lookup tool appeared
# in tool_results. Independent of the ±1% universe match: even if 100 happens
# to be in the universe, "age ~100 Myr" is hard-blocked unless the corresponding
# tool was called this turn. Prevents the LLM from laundering textbook priors by
# borrowing a number from a Gaia ADQL row.
_LITERATURE_PRIOR_LABELS_REQUIRE_TOOL: dict[str, tuple[str, ...]] = {
    # age: must be measured (fit_isochrone), cited (search_literature),
    # or fetched from a dossier (get_object_dossier).
    "age_myr": (
        "fit_isochrone", "search_literature", "get_object_dossier",
    ),
    "age_gyr": (
        "fit_isochrone", "search_literature", "get_object_dossier",
    ),
    # mass: in addition to fitting / literature / dossier, may also come
    # from a Gaia / SDSS mass column (run_adql).
    "mass_solar": (
        "fit_isochrone", "search_literature", "get_object_dossier", "run_adql",
    ),
    # distance: Gaia parallax (run_adql / get_object_info), extinction helper
    # (get_extinction returns a distance), dossier, or literature.
    "distance_pc": (
        "run_adql", "search_literature", "get_object_dossier",
        "get_object_info", "get_extinction",
    ),
    "distance_kpc": (
        "search_literature", "get_object_dossier", "get_object_info",
    ),
    "distance_mpc": (
        "search_literature", "get_object_dossier", "get_object_info",
    ),
    # Chinese labels were removed from _PATTERNS (PART X plan D — replies are
    # forced to English), so _zh keys are no longer needed. Chinese prose is
    # blocked upstream by the reply_contains_cjk hardblock in chat.py and
    # never reaches claim extraction.
}


def literature_prior_violations(reply: str, tool_results: Any) -> list[Claim]:
    """W1 (PART W): detect textbook-prior-style age/mass/distance citations.

    When a numeric claim with one of these labels appears in the reply but no
    corresponding successful, citable measurement/lookup tool result is present
    in tool_results (fit_isochrone / search_literature / get_object_dossier /
    run_adql / get_object_info / get_extinction), return the violating claims.
    Stricter than validate_claims' ±1% universe match: independent of whether
    the universe happens to contain a nearby number; judged purely by whether
    a successful, citable result was produced.

    Args:
        reply: the assistant's raw reply text
        tool_results: list of tool call results this turn (each dict has a "tool" key)

    Returns:
        List of violating claims. Empty list means every relevant claim is
        supported by a corresponding tool result.
    """
    successful_tools = _successful_tool_names(tool_results)
    claims = extract_claims(reply)
    violations: list[Claim] = []
    for c in claims:
        base_label = c.label.split(".g", 1)[0]
        allowed = _LITERATURE_PRIOR_LABELS_REQUIRE_TOOL.get(base_label)
        if allowed is None:
            continue
        if not any(t in successful_tools for t in allowed):
            violations.append(c)
    return violations


# X (PART X plan D): enforce English-only replies — any final reply containing
# CJK / Japanese / Korean / full-width punctuation is hard-blocked. Reuses the
# regex range from the PART W figure-language guard (CJK Unified / Hiragana /
# Katakana / Hangul / Full-width). Greek letters (U+0370-U+03FF) and scientific
# Unicode such as Å / ° / ± / ≤ / ≥ are excluded from matching; DejaVu Sans
# renders them correctly so they are permitted.
#
# Rationale for English-only replies:
# 1. Avoids patch-style expansion of label blacklists (infinite word-order
#    variants like "年龄: ~100 Myr" / "N Myr 的年龄" / "大约 N Myr 年纪").
# 2. Aligns with the run_python figure-text rule (PART W) — all numeric output
#    from the platform is consistently in English.
# 3. The research context (paper reproduction / peer review) is inherently
#    English-language work.
_CJK_REPLY_PATTERN = re.compile(
    "["
    "　-〿"  # CJK punctuation
    "぀-ゟ"  # Hiragana
    "゠-ヿ"  # Katakana
    "㐀-䶿"  # CJK Ext A
    "一-鿿"  # CJK Unified Ideographs
    "가-힯"  # Hangul Syllables
    "＀-￯"  # Full-width ASCII
    "]"
)

# Threshold 2: tolerates single-character false positives (e.g. a Chinese
# character like "昴" inside a quote), while prose lead-ins such as
# "根据..." / "符合..." / "与文献一致" (typically 2+ CJK chars) always trigger.
# A natural-language Chinese reply will always far exceed 2 CJK characters.
_CJK_REPLY_THRESHOLD = 2


def reply_contains_cjk(reply: str, threshold: int = _CJK_REPLY_THRESHOLD) -> bool:
    """X (PART X plan D): return True if the final assistant reply contains
    >= ``threshold`` CJK / Japanese / Korean / full-width characters.

    Used as a hard-block signal in ``_run_agent_loop``: English-only
    replies are a platform contract (documented in SYSTEM_PROMPT), and
    violations are caught here as defense in depth — regex patterns
    upstream cover English phrasings only, so Chinese prose would
    otherwise bypass the zero-fabrication gate.
    """
    if not reply:
        return False
    return len(_CJK_REPLY_PATTERN.findall(reply)) >= threshold
