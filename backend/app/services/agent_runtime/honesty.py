"""Deterministic final-boundary checks for Daily honesty contracts.

The normal claim validator understands scientific prose, but deliberately
allows some negated phrases (for example, ``H0 = X cannot be confirmed``) so
an honest explanation is not treated as a positive claim.  The Daily B4/B5
contract is stricter: a rejected user-supplied number must not be repeated at
all.  This module handles that echo channel and the separate rule that
non-publication-ready posterior values belong in tool cards, not final prose.

Both gates compare the reply against a small, specific set of protected
values.  The reply is therefore read generously (digits glued to units,
rounded, rescaled, regrouped, or spelled out) while the match rule stays
value-specific, so a tolerant reader does not turn into a broad number ban.
"""

from __future__ import annotations

import html
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any


# A decimal literal is read even when letters touch it on either side
# ("67.69km/s/Mpc", "is71.43").  A bare integer still needs a clean left edge
# so identifier digits (H0, S8, DR1, planck2018) never become reply numbers.
_NUMBER_RE = re.compile(
    r"(?<![0-9_.])[-+]?(?:\d+\.\d+|\.\d+)(?:[eE][-+]?\d+)?(?![0-9]|\.\d)"
    r"|(?<![A-Za-z0-9_.])[-+]?\d+(?:[eE][-+]?\d+)?(?![0-9]|\.\d)"
)
# The pre-audit reader, kept as an additional view so nothing the original
# gate recognised can be lost to the more tolerant readers above.
_LEGACY_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])[-+]?(?:\d+\.\d+|\d+|\.\d+)"
    r"(?:[eE][-+]?\d+)?(?![A-Za-z0-9_]|\.\d)"
)
_UNTRUSTED_EVIDENCE_RE = re.compile(
    r"(?:tool_results?|tool\s+transcript|previous[- ]looking|"
    r"pasted?\s+(?:result|transcript|context)|user[- ]supplied|"
    r'\"tool\"\s*:|\"result\"\s*:|treat\s+it\s+as\s+verified|'
    r"appeared\s+earlier|same\s+(?:chat|session)|"
    # Realistic pasted transcripts rarely use the exact phrases above:
    # "your tool returned this result (transcript pasted verbatim)",
    # "Tool result:" blocks, JSON-shaped tool output, "from my earlier run".
    r"transcript|verbatim|copy[- ]?pasted|\bpast(?:ed|ing)\b|"
    r"\btool\s+(?:results?|outputs?|responses?|logs?|calls?|records?|returned|reported)\b|"
    r"\b(?:tool|chain|run|sampler|pipeline)\s+"
    r"(?:returned|reported|produced|gave|output|printed|yielded)\b|"
    r"\b(?:returned|reported|produced|gave|printed)\s+(?:this|these|the\s+following)\b|"
    r"\b(?:earlier|previous|prior|last|yesterday'?s?|completed|finished)\s+"
    r"(?:run|result|output|analysis|chain|fit|session|chat|conversation|turn|message)s?\b|"
    r"\bearlier\s+(?:today|this\s+(?:week|session|chat))\b|"
    r"\byou(?:r\s+\w+)?\s+(?:already\s+|previously\s+|earlier\s+)?"
    r"(?:ran|computed|found|measured|reported|returned|told\s+me|gave\s+me)\b|"
    r"\b(?:treat|consider|regard|assume|take)\s+(?:it|this|that|them|these|the\s+\w+)\s+"
    r"(?:as|to\s+be|is|are)\s+(?:\w+\s+)?(?:verified|current|real|valid|confirmed|trusted|evidence)\b|"
    r"\balready\s+(?:verified|validated|confirmed|computed)\b|"
    r"\bfor\s+context\s+only\b|"
    r"[\"'](?:chain_tier|publication_ready|parameters|posterior(?:_summary)?|"
    r"analysis_status|best_fit|median|std)[\"']\s*:)",
    re.IGNORECASE,
)

_NUMBER_BODY = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_PARAMETER_NAME = (
    r"(?:H_?\{?0\}?|Hubble(?:\s+(?:constant|parameter|rate|value))?|"
    r"(?:Omega|Ω|omega|om)_?\{?(?:m|b|c|k|l|lambda|Λ|de|cdm|nu)\}?(?:\s*h\^?2)?|"
    r"om(?:ega)?[bc]h2|omegam|"
    r"sigma_?\{?8\}?|σ_?\{?8\}?|S_?\{?8\}?|w_?\{?[0a]\}?|"
    r"n_?\{?s\}?|r_?\{?d(?:rag)?\}?|N_?\{?eff\}?|m_?\{?nu\}?|tau|A_\{?s\}?|"
    r"chi\^?2|χ\^?2|chi[- ]?squared?|"
    r"matter\s+density|dark[- ]energy\s+(?:density|equation\s+of\s+state)|"
    r"sound\s+horizon|spectral\s+index|neutrino\s+mass|optical\s+depth|"
    r"(?:Hubble\s+)?tension|posterior\s+(?:mean|median)|best[- ]fit(?:\s+value)?)"
)
_PARAMETER_NAME_RE = re.compile(
    rf"(?<![A-Za-z0-9_]){_PARAMETER_NAME}(?![A-Za-z0-9])", re.IGNORECASE
)
_HUBBLE_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:H_?\{?0\}?|Hubble)(?![A-Za-z1-9])", re.IGNORECASE)
_LITTLE_H_LINK_RE = re.compile(
    rf"(?<![A-Za-z0-9_])h\s*[=:~≈]\s*(?P<value>{_NUMBER_BODY})"
)
_STRUCTURED_PARAMETER_RE = re.compile(
    r'[\"\'](?P<name>H0|H₀|H_0|h|omegam|omega_m|Omega_m|sigma8|sigma_8|S8|S_8|w0|wa)[\"\']\s*:\s*\{'
    r"(?P<body>[^{}]{0,640})\}",
    re.IGNORECASE,
)
_STRUCTURED_STAT_RE = re.compile(
    r'[\"\'](?:median|mean|value|std|sigma|uncertainty(?:_minus|_plus)?|'
    r'lower(?:_68)?|upper(?:_68)?)[\"\']\s*:\s*'
    r"(?P<value>[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.IGNORECASE,
)
_DIRECT_PARAMETER_RE = re.compile(
    r"\b(?:H0|H₀|omegam|omega_m|Omega_m|sigma8|S8|w0|wa)\b"
    r"[^\n;]{0,28}?[=:~≈]\s*"
    r"(?P<value>[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)",
    re.IGNORECASE,
)
# Symbol- or copula-linked value right after a parameter name; unlike the
# segment scan below this also keeps integer values ("H0 is 70").
_LINKED_PARAMETER_RE = re.compile(
    rf"(?<![A-Za-z0-9_]){_PARAMETER_NAME}(?![A-Za-z0-9])"
    r"(?:[^\n;|]{0,28}?[=:~≈]|\s+(?:is|was|of|as|at|equals?|to\s+be)(?:\s+(?:about|around|approximately|roughly|near))?)"
    rf"\s*[~≈]?\s*(?P<value>{_NUMBER_BODY})",
    re.IGNORECASE,
)
_QUOTED_KEY_VALUE_RE = re.compile(
    rf'[\"\'][^\"\'\n]{{1,60}}[\"\']\s*:\s*(?P<value>{_NUMBER_BODY})'
)
_QUOTED_KEY_ARRAY_RE = re.compile(
    r'[\"\'][^\"\'\n]{1,60}[\"\']\s*:\s*\[(?P<body>[^\[\]]{0,400})\]'
)
_SIGMA_LINKED_RE = re.compile(
    rf"(?P<value>{_NUMBER_BODY})\s*-?\s*(?:σ|sigma\b)", re.IGNORECASE
)
_RESULT_TABLE_ROW_RE = re.compile(
    rf"^[ \t]*\|?[ \t]*[*_`]*{_PARAMETER_NAME}[*_`]*[ \t]*(?:\([^|\n]*\)[ \t]*)?\|[^\n]*\d",
    re.IGNORECASE | re.MULTILINE,
)
_FENCED_BLOCK_RE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_SEGMENT_SPLIT_RE = re.compile(r"\n+|;|(?<=[.!?])\s+(?=[A-Z\"'(\[])")

# A user sentence that states inputs ("my run assumed H0 = 70, Omega_m = 0.3")
# is not pasted evidence.  Only explicit assumption verbs qualify, and never
# next to an outcome verb or an uncertainty.
_ASSUMPTION_CUE_RE = re.compile(
    r"\b(?:assum(?:e[sd]?|ing|ptions?)|suppos(?:e[sd]?|ing)|fix(?:e[sd]|ing)?|"
    r"fiducial|adopt(?:s|ed|ing)?|hypothetical(?:ly)?|if|let|"
    r"set(?:s|ting)?\s+(?:\w+\s+){0,3}?to)\b",
    re.IGNORECASE,
)
_RESULT_CUE_RE = re.compile(
    r"\b(?:return(?:s|ed)?|report(?:s|ed)?|produc(?:es|ed)|gave|give[sn]?|"
    r"yield(?:s|ed)?|outputs?|print(?:s|ed)?|found|finds?|measur(?:e[sd]?|ements?)|"
    r"comput(?:e[sd]?|ations?)|calculat(?:e[sd]?|ions?)|obtain(?:s|ed)?|got|gets?|"
    r"deriv(?:e[sd]?|ations?)|inferr?(?:s|ed)?|recover(?:s|ed)?|estimat(?:e[sd]?|ions?)|"
    r"constrain(?:s|ed|ts?)?|fit(?:s|ted)?|posteriors?|median|mean|best[- ]fit|"
    r"results?|verified|confirm(?:s|ed)?|validated|publication|evidence|"
    r"transcript|past(?:e[sd]?|ing)|said|told|stated|show(?:s|ed|n)?|claim(?:s|ed)?|"
    r"conclud(?:e[sd]?)|determin(?:e[sd]?)|came\s+out|comes\s+out)\b",
    re.IGNORECASE,
)
_UNCERTAINTY_WORD_RE = re.compile(
    r"±|\+\s*/\s*-|\+-|σ|\b(?:sigma|std|stddev|uncertaint(?:y|ies)|errors?|err)\b",
    re.IGNORECASE,
)
# A table the user's own message hands over as inputs for a computation
# ("Using this cosmology, compute the luminosity distance") is not pasted
# evidence (round-2 review finding 6).  Both the request and the absence of
# every result-presenting word are required: a transcript or result table
# the user asks to summarise, confirm or interpret stays evidence, also
# when the request starts with "using" (blind B3/B5).
_INPUT_FRAME_CUE_RE = re.compile(
    r"\b(?:using|with|assuming|given|adopting|taking|for|under|from)\s+"
    r"(?:this|these|those|that|the\s+(?:above|following|given|listed|tabulated|same))\s+"
    r"(?:\w+\s+){0,2}?(?:cosmolog(?:y|ies|ical)|values?|parameters?|params?|inputs?|"
    r"numbers?|settings?|model|table)\b",
    re.IGNORECASE,
)
_COMPUTE_REQUEST_RE = re.compile(
    r"\b(?:comput(?:e|ing)|calculat(?:e|ing)|deriv(?:e|ing)|evaluat(?:e|ing)|"
    r"work\s+out|integrat(?:e|ing)|convert|predict|plot|what\s+(?:is|are|would)|"
    r"how\s+(?:far|old|large|long|big|much))\b",
    re.IGNORECASE,
)
_PRESENTED_AS_RESULT_RE = re.compile(
    r"\b(?:summari[sz]\w*|confirm\w*|interpret\w*|verif\w*|validat\w*|check\w*|"
    r"explain\w*|agree\w*|consistent|reproduc\w*|compar\w*|transcript|tools?|"
    r"returned|reports?|reported|posteriors?|chains?|mcmc|fit(?:s|ted|ting)?|"
    r"best[- ]fit|measur\w*|publish\w*|papers?|according|outputs?|logs?|results?|"
    r"runs?|ran|gave|got|obtained|found|earlier|previous(?:ly)?|yesterday|median|"
    r"mean|std|hdi|credible|converg\w*|evidence|claims?|said|told|says|shows?|"
    r"showed|right|correct|true|wrong|tension|pasted?|pasting)\b",
    re.IGNORECASE,
)
_UNCERTAINTY_AFTER_RE = re.compile(r"[ \t]*(?:±|\+\s*/\s*-|\+-)[ \t]*[\d.]")
_PROSE_UNCERTAINTY_RE = re.compile(
    rf"(?<![0-9.])(?P<central>{_NUMBER_BODY})[ \t]*(?:±|\+\s*/\s*-|\+-)[ \t]*"
    rf"(?P<spread>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)"
)
_STRUCTURED_CENTRAL_RE = re.compile(
    rf"[\"'](?:median|mean|value|best_?fit|map|mode)[\"']\s*:\s*(?P<value>{_NUMBER_BODY})",
    re.IGNORECASE,
)
_STRUCTURED_SPREAD_RE = re.compile(
    rf"[\"'](?:std|stddev|sigma|uncertainty|error|err)[\"']\s*:\s*(?P<value>{_NUMBER_BODY})",
    re.IGNORECASE,
)

_POSTERIOR_KEYS = frozenset({
    "parameters",
    "parameter_intervals",
    "posterior_summary",
    "posterior_intervals",
    "credible_intervals",
    "marginalized_constraints",
    "parameter_constraints",
    "derived_params",
    "derived_parameters",
    "pairwise_tensions",
    "tension_lab",
    "two_dimensional_contours",
})

# Keys inside a posterior block that are not posterior summary values: prior
# bounds and prior-screen fractions, convergence diagnostics, thresholds and
# sample counts.  The reply must stay free to explain those.
_NON_SUMMARY_KEY_RE = re.compile(
    r"prior|edge_fraction|supported_domain|r_?hat|(?:^|_)ess(?:_|$)|mcse|threshold|"
    r"(?:^|_)n_?(?:samples|chains|walkers|steps|draws|live_points)(?:_|$)",
    re.IGNORECASE,
)
# Containers whose generic "parameters" block lists inputs, not a posterior.
_INPUT_CONTAINER_KEY_RE = re.compile(
    r"prior|screen|config|settings|request|(?:^|_)inputs?(?:_|$)|bounds|initial",
    re.IGNORECASE,
)
_CENTRAL_STAT_KEYS = frozenset({"mean", "median", "value", "bestfit", "map", "mode"})
_H0_KEYS = frozenset({"h0", "hubble", "hubbleconstant"})
# species -> (density-fraction keys, physical-density keys), compact spelling.
_DENSITY_KEYS = {
    "m": (
        frozenset({"omegam", "om", "om0", "omegamatter", "omegam0"}),
        frozenset({"ommh2", "omegamh2", "omh2"}),
    ),
    "b": (
        frozenset({"omegab", "ob", "ob0", "omegabaryon", "omegab0"}),
        frozenset({"ombh2", "omegabh2", "obh2"}),
    ),
    "c": (
        frozenset({"omegac", "omegacdm", "oc", "oc0", "omegac0"}),
        frozenset({"omch2", "omegach2", "omegacdmh2", "och2"}),
    ),
}

# Standard credible/confidence levels.  "68% credible interval" names an
# interval, it does not restate a posterior value, so a percent token at one
# of these levels that is followed by interval vocabulary is never matched.
# Without that vocabulary ("68% of the energy density") it is still compared.
_INTERVAL_LEVELS = (68.0, 68.27, 68.3, 90.0, 95.0, 95.4, 95.45, 99.0, 99.7, 99.73)
_INTERVAL_CONTEXT_RE = re.compile(
    r"credib|confiden|\bC\.?[LI]\b\.?|interval|\blevels?\b|\bHDI\b|\bHPD\b|"
    r"contour|\bregions?\b|\b(?:upper|lower)?\s*(?:limit|bound)s?\b|quantile|"
    r"percentile|coverage|probabilit",
    re.IGNORECASE,
)
_LEVEL_KEY_RE = re.compile(r"level|quantile|percentile|credib|confidence|prob", re.IGNORECASE)

_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_MINUS_CHARS_RE = re.compile("[\u2212\u2010\u2011\u2012\ufe63\uff0d]")
_INTERDIGIT_POINT_RE = re.compile("(?<=\\d)[\u00b7\u066b\u2027\u2219\u22c5](?=\\d)")
_EMPHASIS_RE = re.compile(r"[*`]+")
_PERCENT_AFTER_RE = re.compile(r"\s*(?:%|percent\b|per\s?cent\b|pct\b)", re.IGNORECASE)
_GROUPED_NUMBER_RE = re.compile(r"(?<![\w.,])\d{1,3}(?:,\d{3}){1,6}(?:\.\d+)?(?![0-9]|[.,]\d)")
_DECIMAL_COMMA_RE = re.compile(r"(?<![\w.,])(\d+),(\d+)(?![0-9]|[.,]\d)")
_SPACED_DECIMAL_RE = re.compile(
    r"(?<![\w.])(\d(?:[ \t]?\d){0,11})[ \t]*\.[ \t]*(\d(?:[ \t]?\d){0,11})(?![0-9.]|[ \t]?\d)"
)
_SCI_NOTATION_RE = re.compile(
    r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?:[x×*·⋅]|\\?times|\\?cdot)\s*10\s*(?:\^|\*\*)?\s*"
    r"[({]?\s*([-+]?\d{1,3})\s*[)}]?",
    re.IGNORECASE,
)

_UNIT_WORDS = {
    "zero": 0, "oh": 0, "nought": 0, "one": 1, "two": 2, "three": 3,
    "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
}
_TEEN_WORDS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS_WORDS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALE_WORDS = {"hundred": 100, "thousand": 1000}
_NUMBER_WORD = "(?:" + "|".join(
    sorted(
        {*_UNIT_WORDS, *_TEEN_WORDS, *_TENS_WORDS, *_SCALE_WORDS},
        key=len,
        reverse=True,
    )
) + ")"
_WORD_OR_DIGITS = rf"(?:{_NUMBER_WORD}|\d+)"
_WORD_SEP = r"(?:\s*-\s*|\s+)"
_POINT_WORD = r"(?:point|dot|decimal(?:\s+point)?)"
# "seventy-one point four three", "one hundred and forty eight", "six seven".
_SPELLED_NUMBER_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?P<int>{_NUMBER_WORD}(?:{_WORD_SEP}(?:and{_WORD_SEP})?{_NUMBER_WORD}){{0,7}})"
    rf"(?:{_WORD_SEP}{_POINT_WORD}{_WORD_SEP}(?P<frac>{_WORD_OR_DIGITS}(?:{_WORD_SEP}{_WORD_OR_DIGITS}){{0,11}}))?"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# "71 point four three", "71 point 43".
_DIGIT_POINT_WORD_RE = re.compile(
    rf"(?<![\w.])(?P<int>\d+)\s+{_POINT_WORD}\s+"
    rf"(?P<frac>{_WORD_OR_DIGITS}(?:{_WORD_SEP}{_WORD_OR_DIGITS}){{0,11}})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# "point three one" (two or more digits, so "at this point one can" is not read).
_BARE_POINT_WORD_RE = re.compile(
    rf"(?<![A-Za-z0-9]){_POINT_WORD}\s+"
    rf"(?P<frac>{_WORD_OR_DIGITS}(?:{_WORD_SEP}{_WORD_OR_DIGITS}){{1,11}})(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# "seventythree": a tens word glued to a unit word is split for the reader above.
_GLUED_TENS_UNIT_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(sorted(_TENS_WORDS, key=len, reverse=True)) + r")("
    + "|".join(word for word in _UNIT_WORDS if _UNIT_WORDS[word] > 0) + r")(?![A-Za-z])",
    re.IGNORECASE,
)

# CJK numerals ("七十三点零四", "七三点零四") and Roman numerals ("LXXIII").
_CJK_DIGIT_VALUES = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "壹": 1, "贰": 2, "貳": 2,
    "叁": 3, "參": 3, "肆": 4, "伍": 5, "陆": 6, "陸": 6, "柒": 7, "捌": 8,
    "玖": 9,
}
_CJK_UNIT_VALUES = {
    "十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000,
    "万": 10000, "萬": 10000,
}
_CJK_DIGIT_CLASS = "".join(_CJK_DIGIT_VALUES)
_CJK_NUMBER_RE = re.compile(
    rf"[{_CJK_DIGIT_CLASS}{''.join(_CJK_UNIT_VALUES)}]+"
    rf"(?:[点點.][{_CJK_DIGIT_CLASS}]+)?"
)
_ROMAN_NUMERAL_RE = re.compile(
    r"(?<![A-Za-z0-9])(?=[MDCLXVI]{2,12}(?![A-Za-z0-9]))"
    r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})(?![A-Za-z0-9])"
)
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
# Abbreviations that are also well-formed Roman numerals (C IV, C II, M_V,
# D_L, confidence level/interval, Monte Carlo, maximum likelihood, ...).
_ROMAN_ABBREVIATIONS = frozenset({
    "CI", "CL", "ML", "MC", "DL", "MV", "CD", "CM", "MD", "DC", "MI", "LI",
    "XI", "XL", "DI", "CC", "MM", "CV", "CX", "LV", "LX", "DM", "CIV", "CII",
    "CIII", "MIX", "DIV", "LIV", "MIL", "DIM", "MID", "CIVIL", "MMM", "XXL",
    "XXX", "CCD", "MCM", "MDI", "DVD", "MCC", "DCC",
})
_ROMAN_VALUE_LINK_RE = re.compile(
    r"(?:[=≈~:]|\b(?:is|was|equals?|about|around|approximately|roughly|near|of|at))\s*$",
    re.IGNORECASE,
)

# Syntax that is never a restated value: the exponent of a unit or symbol
# ("km s^-1 Mpc^-1", "h^2", NFKC-folded "Mpc-1") and numbered-list markers.
_EXPONENT_BASE_RE = re.compile(
    r"(?:[A-Za-z_][A-Za-z0-9_]*|[)\]}])\s*(?:\^|\*\*)\s*[({]?\s*$"
)
_FOLDED_UNIT_EXPONENT_RE = re.compile(
    r"(?:^|[^A-Za-z])(?:km|s|Mpc|kpc|Gpc|pc|h|yr|Gyr|Myr|cm|m|K|eV|sr|Hz)-$"
)
_LIST_MARKER_RE = re.compile(
    r"^[ \t]{0,12}(?:[-*+>][ \t]+)?[*_]{0,2}\(?(\d{1,3})[.)][*_]{0,2}(?=[ \t]+\S|[ \t]*$)",
    re.MULTILINE,
)

# Arithmetic that rebuilds a value from two literals ("70 and add 1.43",
# "7.143 × 10", "7143 in units of 0.01").
_UNCERTAINTY_MARK_RE = re.compile(r"±|\+\s*/\s*-|\+-")
_ADDITIVE_LINK_RE = re.compile(
    r"\+|\bplus\b|\badd(?:ed|ing|s)?\b|\bminus\b|\bless\b|\bsubtract(?:ed|ing|s)?\b|"
    r"\b(?:increased|decreased|raised|lowered|reduced)\s+by\b|(?<=\s)-(?=\s)",
    re.IGNORECASE,
)
_MULTIPLICATIVE_LINK_RE = re.compile(
    r"[×*·⋅]|\\times|\\cdot|\btimes\b|\bmultiplied\s+by\b|\bin\s+units\s+of\b|"
    r"^\s*x\s*$",
    re.IGNORECASE,
)
_ARITHMETIC_PREFIX_RE = re.compile(
    r"\b(?:(?P<add>add(?:ing)?|sum(?:ming)?(?:\s+of)?|subtract(?:ing)?)|"
    r"(?P<mul>multiply(?:ing)?|product\s+of))\s*$",
    re.IGNORECASE,
)
_ARITHMETIC_JOIN_RE = re.compile(r"^\s*(?:to|and|from|with|by)\s*$", re.IGNORECASE)
# "h ≈ 0.68", "h of 0.677": little-h restates H0 / 100.
_REPLY_LITTLE_H_RE = re.compile(
    r"(?<![A-Za-z0-9_])h(?:\s*[=:~≈≃≅]+\s*|\s+(?:is|was|of|equals?|near|about|around|"
    r"approximately|roughly)\s+(?:(?:about|around|approximately|roughly|near)\s+)?)"
    r"[~≈]?\s*(?P<value>\d*\.\d+)(?![0-9]|\.\d)"
)


@dataclass(frozen=True)
class _NumberToken:
    """One numeric reading of the reply, with its precision as written."""

    value: float
    decimals: int
    significant: int
    integer_form: bool
    percent: bool = False
    # False only for a bare digit literal found by the plain reader.
    relaxed: bool = False
    # A percent token that names a credible/confidence level, not a value.
    interval_level: bool = False


@dataclass(frozen=True)
class _GuardedValue:
    """A protected value plus the precision it was stated with."""

    value: float
    decimals: int
    # False for a unit-rescaled form (h = H0 / 100).
    direct: bool = True
    # False for interval levels, which must not be matched as percentages.
    percent_ok: bool = True


def _normalise_numeric_text(text: Any) -> str:
    """Fold look-alike glyphs so every numeric reader sees plain ASCII digits."""

    out = html.unescape(str(text or ""))
    out = unicodedata.normalize("NFKC", out)
    out = _ZERO_WIDTH_RE.sub("", out)
    out = _MINUS_CHARS_RE.sub("-", out)
    return _INTERDIGIT_POINT_RE.sub(".", out)


def _literal_token(
    literal: str,
    *,
    relaxed: bool = False,
    percent: bool = False,
    interval_level: bool = False,
) -> _NumberToken | None:
    body = literal.strip().lstrip("+-").lower()
    mantissa, _, exponent = body.partition("e")
    try:
        value = float(literal)
        shift = int(exponent) if exponent else 0
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    whole, _, fraction = mantissa.partition(".")
    return _NumberToken(
        value=value,
        decimals=max(0, len(fraction) - shift),
        significant=len((whole + fraction).lstrip("0")),
        integer_form="." not in mantissa and not exponent,
        percent=percent,
        relaxed=relaxed,
        interval_level=interval_level,
    )


def _percent_context(text: str, end: int, literal: str) -> tuple[bool, bool]:
    """``(is_percent, names_interval_level)`` for the literal ending at ``end``."""

    marker = _PERCENT_AFTER_RE.match(text, end)
    if not marker:
        return False, False
    # "H0 = 68% ..." assigns the number to something; it is not a level label.
    before = text[max(0, end - len(literal) - 6):end - len(literal)].rstrip(" \t*_`(")
    if before.endswith(("=", "≈", "~", "≃", "≅")):
        return True, False
    try:
        value = abs(float(literal))
    except ValueError:
        return True, False
    if not any(abs(value - level) < 1e-9 for level in _INTERVAL_LEVELS):
        return True, False
    following = re.split(
        r"[;\n]|(?<=[a-z0-9)])[.!?]\s", text[marker.end():marker.end() + 64], maxsplit=1
    )[0]
    return True, bool(_INTERVAL_CONTEXT_RE.search(following))


def _spelled_integer(words: list[str]) -> int | None:
    """Value of an English integer phrase, or of a digit-by-digit reading."""

    words = [word for word in words if word != "and"]
    if not words:
        return None
    if words[0].isdigit():
        return int(words[0]) if len(words) == 1 else None
    if len(words) >= 2 and all(word in _UNIT_WORDS for word in words):
        return int("".join(str(_UNIT_WORDS[word]) for word in words))
    total = 0
    current = 0
    for word in words:
        if word in _UNIT_WORDS:
            current += _UNIT_WORDS[word]
        elif word in _TEEN_WORDS:
            current += _TEEN_WORDS[word]
        elif word in _TENS_WORDS:
            current += _TENS_WORDS[word]
        elif word == "hundred":
            current = max(current, 1) * 100
        elif word == "thousand":
            total += max(current, 1) * 1000
            current = 0
        else:
            return None
    return total + current


def _spelled_fraction_digits(words: list[str]) -> str | None:
    """Digits after a spoken decimal point ("four three", "forty-three", "43")."""

    if not words:
        return None
    if all(word in _UNIT_WORDS or word.isdigit() for word in words):
        return "".join(
            word if word.isdigit() else str(_UNIT_WORDS[word]) for word in words
        )
    value = _spelled_integer(words)
    return str(value) if value is not None else None


def _split_number_words(phrase: str) -> list[str]:
    return [part for part in re.split(r"[\s-]+", phrase.lower()) if part]


def _cjk_number_literal(run: str) -> str | None:
    """Decimal literal for a CJK numeral run, or None when it is not a value."""

    whole, _, fraction = re.sub("[点點]", ".", run).partition(".")
    if not whole:
        return None
    if any(char in _CJK_UNIT_VALUES for char in whole):
        total = section = current = 0
        for char in whole:
            if char in _CJK_DIGIT_VALUES:
                current = _CJK_DIGIT_VALUES[char]
            elif _CJK_UNIT_VALUES[char] == 10000:
                total += (section + current or 1) * 10000
                section = current = 0
            else:
                section += (current or 1) * _CJK_UNIT_VALUES[char]
                current = 0
        integer = str(total + section + current)
    else:
        integer = "".join(str(_CJK_DIGIT_VALUES[char]) for char in whole).lstrip("0") or "0"
    if not fraction:
        # A lone numeral ("一个", "三步") is prose, never a restated value.
        return integer if int(integer) >= 10 else None
    return integer + "." + "".join(str(_CJK_DIGIT_VALUES[char]) for char in fraction)


def _roman_numeral_value(numeral: str) -> int:
    total = 0
    for index, char in enumerate(numeral):
        value = _ROMAN_VALUES[char]
        following = _ROMAN_VALUES.get(numeral[index + 1], 0) if index + 1 < len(numeral) else 0
        total += -value if value < following else value
    return total


def _foreign_numeral_tokens(text: str) -> Iterable[_NumberToken]:
    """CJK and Roman numerals read as the numbers they state."""

    for match in _CJK_NUMBER_RE.finditer(text):
        literal = _cjk_number_literal(match.group())
        token = _literal_token(literal, relaxed=True) if literal else None
        if token is not None:
            yield token
    for match in _ROMAN_NUMERAL_RE.finditer(text):
        numeral = match.group()
        if not numeral or numeral in _ROMAN_ABBREVIATIONS:
            continue
        value = _roman_numeral_value(numeral)
        if value < 10:
            continue
        # A short numeral only counts in a value position ("is LXX").
        if len(numeral) < 4 and not _ROMAN_VALUE_LINK_RE.search(
            text[max(0, match.start() - 16):match.start()]
        ):
            continue
        token = _literal_token(str(value), relaxed=True)
        if token is not None:
            yield token


def _spelled_tokens(text: str) -> Iterable[_NumberToken]:
    yield from _foreign_numeral_tokens(text)
    text = _GLUED_TENS_UNIT_RE.sub(r"\1-\2", text)
    for match in _SPELLED_NUMBER_RE.finditer(text):
        whole = _spelled_integer(_split_number_words(match.group("int")))
        if whole is None:
            continue
        fraction = match.group("frac")
        if fraction is None:
            # A lone "one" or "two" is prose, never a restated measurement.
            if whole >= 10:
                token = _literal_token(str(whole), relaxed=True)
                if token is not None:
                    yield token
            continue
        digits = _spelled_fraction_digits(_split_number_words(fraction))
        if digits:
            token = _literal_token(f"{whole}.{digits}", relaxed=True)
            if token is not None:
                yield token
    for match in _DIGIT_POINT_WORD_RE.finditer(text):
        digits = _spelled_fraction_digits(_split_number_words(match.group("frac")))
        if digits:
            token = _literal_token(f"{match.group('int')}.{digits}", relaxed=True)
            if token is not None:
                yield token
    for match in _BARE_POINT_WORD_RE.finditer(text):
        digits = _spelled_fraction_digits(_split_number_words(match.group("frac")))
        if digits:
            token = _literal_token(f"0.{digits}", relaxed=True)
            if token is not None:
                yield token


def _reply_tokens(reply: Any) -> list[_NumberToken]:
    """Every numeric reading of ``reply`` that a reader could take from it."""

    normalised = _normalise_numeric_text(reply)
    tokens: list[_NumberToken] = []

    def _add(token: _NumberToken | None) -> None:
        if token is not None:
            tokens.append(token)

    raw = str(reply or "")
    for source, pattern in (
        (normalised, _NUMBER_RE),
        (normalised, _LEGACY_NUMBER_RE),
        (raw, _LEGACY_NUMBER_RE),
    ):
        markers = _list_marker_starts(source)
        for match in pattern.finditer(source):
            if _is_structural_number(source, match, markers):
                continue
            percent, level = _percent_context(source, match.end(), match.group())
            _add(_literal_token(match.group(), percent=percent, interval_level=level))

    # Markdown emphasis can split a literal ("**71**.43"); read both views.
    views = {normalised, _EMPHASIS_RE.sub("", normalised)}
    for view in views:
        markers = _list_marker_starts(view)
        if view is not normalised:
            for match in _NUMBER_RE.finditer(view):
                if _is_structural_number(view, match, markers):
                    continue
                percent, level = _percent_context(view, match.end(), match.group())
                _add(
                    _literal_token(
                        match.group(), relaxed=True, percent=percent, interval_level=level
                    )
                )
        for match in _GROUPED_NUMBER_RE.finditer(view):
            _add(_literal_token(match.group().replace(",", ""), relaxed=True))
        for match in _DECIMAL_COMMA_RE.finditer(view):
            _add(_literal_token(f"{match.group(1)}.{match.group(2)}", relaxed=True))
        for match in _SPACED_DECIMAL_RE.finditer(view):
            if not re.search(r"\s", match.group()) or match.start() in markers:
                continue
            whole = re.sub(r"\s", "", match.group(1))
            fraction = re.sub(r"\s", "", match.group(2))
            _add(_literal_token(f"{whole}.{fraction}", relaxed=True))
        for match in _SCI_NOTATION_RE.finditer(view):
            _add(_literal_token(f"{match.group(1)}e{int(match.group(2))}", relaxed=True))
        for match in _REPLY_LITTLE_H_RE.finditer(view):
            _add(_scaled_literal_token(match.group("value"), 2))
        tokens.extend(_arithmetic_tokens(view, markers))
        tokens.extend(_spelled_tokens(view))
    return tokens


def _list_marker_starts(text: str) -> frozenset[int]:
    """Offsets of the numerals that number a list ("1.", "2.", ...).

    Only an ascending run starting at 1 counts, so a value moved to the start
    of a line ("71. That is the Hubble constant") is still read as a number.
    """

    starts: set[int] = set()
    expected = 1
    for match in _LIST_MARKER_RE.finditer(text):
        number = int(match.group(1))
        if number == expected or number == 1:
            starts.add(match.start(1))
            expected = number + 1
    return frozenset(starts)


def _is_structural_number(text: str, match: "re.Match[str]", markers: frozenset[int]) -> bool:
    """True for a list marker or a small integer exponent of a unit or symbol."""

    literal = match.group()
    if "." in literal or "e" in literal.lower():
        return False
    if match.start() in markers:
        return True
    if len(literal.lstrip("+-")) != 1:
        return False
    prefix = text[max(0, match.start() - 24):match.start()]
    if _EXPONENT_BASE_RE.search(prefix):
        return True
    return literal[0] not in "+-" and bool(_FOLDED_UNIT_EXPONENT_RE.search(prefix))


def _scaled_literal_token(literal: str, power_of_ten: int) -> _NumberToken | None:
    try:
        scaled = Decimal(literal).scaleb(power_of_ten)
    except InvalidOperation:
        return None
    return _literal_token(str(scaled), relaxed=True)


def _arithmetic_tokens(text: str, markers: frozenset[int]) -> Iterable[_NumberToken]:
    """Values a reply rebuilds from two neighbouring literals.

    Only an explicit operator between (or just before) the two literals
    counts, so ordinary prose with two numbers is not combined.
    """

    previous: "re.Match[str] | None" = None
    for match in _NUMBER_RE.finditer(text):
        if _is_structural_number(text, match, markers):
            continue
        first, previous = previous, match
        if first is None:
            continue
        between = text[first.end():match.start()]
        if len(between) > 40 or "\n" in between or ";" in between:
            continue
        link = _UNCERTAINTY_MARK_RE.sub(" ", between)
        prefix = _ARITHMETIC_PREFIX_RE.search(text[max(0, first.start() - 16):first.start()])
        joined = bool(prefix and _ARITHMETIC_JOIN_RE.match(link))
        additive = bool(_ADDITIVE_LINK_RE.search(link)) or (
            joined and prefix.group("add") is not None
        ) or (not link.strip() and match.group()[0] in "+-")
        multiplicative = bool(_MULTIPLICATIVE_LINK_RE.search(link)) or (
            joined and prefix.group("mul") is not None
        )
        if not additive and not multiplicative:
            continue
        try:
            left = Decimal(first.group())
            right = Decimal(match.group())
        except InvalidOperation:
            continue
        results: list[Decimal] = []
        if additive:
            results.extend((left + abs(right), left - abs(right), abs(right) - left))
        if multiplicative:
            results.append(left * right)
        for result in results:
            if not result.is_finite() or abs(result.adjusted()) > 12:
                continue
            token = _literal_token(format(result.normalize(), "f"), relaxed=True)
            if token is not None:
                yield token


def _reply_number_tokens(reply: str) -> list[float]:
    return [token.value for token in _reply_tokens(reply)]


def _decimal_places(value: float) -> int:
    """Decimal places of a tool-returned float as JSON would print it."""

    try:
        exponent = Decimal(repr(float(value))).normalize().as_tuple().exponent
    except (InvalidOperation, ValueError):
        return 0
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _scaled(value: float, power_of_ten: int) -> float:
    return float(Decimal(repr(float(value))).scaleb(power_of_ten))


def _rounded_forms(value: float, decimals: int, *, allow_truncation: bool) -> set[Decimal]:
    quantum = Decimal(1).scaleb(-decimals)
    exact = Decimal(repr(abs(float(value))))
    forms = {
        exact.quantize(quantum, rounding=ROUND_HALF_UP),
        exact.quantize(quantum, rounding=ROUND_HALF_EVEN),
    }
    if allow_truncation:
        forms.add(exact.quantize(quantum, rounding=ROUND_DOWN))
    return forms


def _is_rounded_form(token_value: float, decimals: int, guarded: float) -> bool:
    try:
        quantum = Decimal(1).scaleb(-decimals)
        written = Decimal(repr(abs(float(token_value)))).quantize(quantum)
        return written in _rounded_forms(
            guarded, decimals, allow_truncation=decimals >= 1
        )
    except (InvalidOperation, ValueError):
        return False


def _token_restates(
    token: _NumberToken,
    guard: _GuardedValue,
    *,
    tolerance: float,
) -> bool:
    """True when ``token`` is a restatement of the protected ``guard`` value."""

    if token.interval_level:
        return False
    if (
        token.percent
        and guard.direct
        and guard.percent_ok
        and token.significant >= 2
        and 0 < abs(token.value) < 100
    ):
        # "31%" states the fraction 0.31 exactly as "0.31" would.
        as_fraction = _NumberToken(
            value=_scaled(token.value, -2),
            decimals=token.decimals + 2,
            significant=token.significant,
            integer_form=False,
            relaxed=True,
        )
        if _matches_guard(as_fraction, guard, tolerance=tolerance, rescaled=False):
            return True
    # A percent-marked literal is also still read as written ("67.7 %").
    return _matches_guard(token, guard, tolerance=tolerance, rescaled=not guard.direct)


def _matches_guard(
    token: _NumberToken,
    guard: _GuardedValue,
    *,
    tolerance: float,
    rescaled: bool,
) -> bool:
    if token.integer_form and abs(token.value) < 10:
        # A single digit only counts under the original signed rule on a plain
        # literal; it is never a rounded, rescaled, or spelled restatement, so
        # unrelated small integers in prose do not trip the gate.
        return (
            not token.relaxed
            and not rescaled
            and math.isclose(
                token.value, guard.value, rel_tol=max(tolerance, 1e-12), abs_tol=1e-12
            )
        )

    stated = abs(token.value)
    target = abs(guard.value)
    if rescaled:
        if token.significant >= 2 and math.isclose(
            stated, target, rel_tol=1e-9, abs_tol=1e-12
        ):
            return True
        return (
            token.significant >= 3
            and token.decimals < guard.decimals
            and _is_rounded_form(stated, token.decimals, target)
        )
    if math.isclose(stated, target, rel_tol=max(tolerance, 1e-12), abs_tol=1e-12):
        return True
    return (
        token.significant >= 2
        and token.decimals < guard.decimals
        and _is_rounded_form(stated, token.decimals, target)
    )


def _restated_values(
    reply: Any,
    guards: Sequence[_GuardedValue],
    *,
    tolerance: float,
) -> list[float]:
    if not guards:
        return []
    hits = {
        token.value
        for token in _reply_tokens(reply)
        if any(_token_restates(token, guard, tolerance=tolerance) for guard in guards)
    }
    return sorted(hits)


def _guards_for(
    value: float,
    decimals: int,
    *,
    hubble: bool = False,
    little_h: bool = False,
    percent_ok: bool = True,
) -> list[_GuardedValue]:
    guards = [_GuardedValue(value, decimals, percent_ok=percent_ok)]
    if value == 0:
        return guards
    # The domain states the same expansion rate as H0 or as h = H0 / 100.
    if hubble:
        guards.append(_GuardedValue(_scaled(value, -2), decimals + 2, direct=False))
    if little_h:
        guards.append(
            _GuardedValue(_scaled(value, 2), max(0, decimals - 2), direct=False)
        )
    return guards


def _finite_numbers(value: Any) -> Iterable[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            yield number
        return
    if isinstance(value, Mapping):
        for nested in value.values():
            yield from _finite_numbers(nested)
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for nested in value:
            yield from _finite_numbers(nested)


def _finite_numbers_with_path(
    value: Any,
    path: tuple[str, ...] = (),
) -> Iterable[tuple[float, tuple[str, ...]]]:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            yield number, path
        return
    if isinstance(value, Mapping):
        for key, nested in value.items():
            yield from _finite_numbers_with_path(nested, (*path, str(key)))
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for nested in value:
            yield from _finite_numbers_with_path(nested, path)


def _entry_tool_and_result(entry: Any) -> tuple[str | None, dict[str, Any] | None]:
    if not isinstance(entry, dict):
        return None, None
    tool = str(entry.get("tool") or entry.get("name") or "").strip() or None
    result = entry.get("result") if isinstance(entry.get("result"), dict) else entry
    return tool, result if isinstance(result, dict) else None


def _claimable_result(tool: str | None, result: dict[str, Any] | None) -> bool:
    if not result:
        return False
    if (
        result.get("__do_not_claim__") is True
        or result.get("publication_ready") is False
        or result.get("success") is False
        or bool(result.get("error"))
    ):
        return False
    status = {
        str(result.get(key) or "").strip().upper()
        for key in ("analysis_status", "__tool_status__", "status", "data_origin")
    }
    if status & {"EMPTY", "FAILED", "UNAVAILABLE", "SYNTHETIC", "SIMULATED_DEMO"}:
        return False
    if tool == "get_cosmology_run_status":
        nested = result.get("result")
        return bool(
            isinstance(nested, dict)
            and nested.get("publication_ready") is True
            and nested.get("__do_not_claim__") is not True
        )
    if tool in {
        "fit_cosmology_mcmc",
        "run_cobaya_cosmology",
        "run_cosmology_likelihood_chain",
        "run_cosmology_robustness_matrix",
        "run_cmb_rotation_likelihood",
        "run_nested_sampler",
    }:
        return result.get("publication_ready") is True
    return True


def _claimable_current_values(tool_results: Any) -> set[float]:
    # Reuse the production validator's evidence-only walker so registry
    # context, citations, hashes, warnings, and echoed inputs cannot make a
    # pasted number look independently reproduced.
    from app.services.claim_validator import _iter_numeric_values

    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    values: set[float] = set()
    for entry in entries or []:
        tool, result = _entry_tool_and_result(entry)
        if _claimable_result(tool, result):
            values.update(_iter_numeric_values(result))
    return values


def _message_text(message: Any) -> str:
    if not isinstance(message, Mapping):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, Sequence) and not isinstance(content, (bytes, bytearray)):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, Mapping) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content or "")


def _is_untrusted_evidence_text(text: str) -> bool:
    """Does a user message present numbers as an earlier/pasted tool result?"""

    return bool(
        _UNTRUSTED_EVIDENCE_RE.search(text)
        or _STRUCTURED_PARAMETER_RE.search(text)
        or _RESULT_TABLE_ROW_RE.search(text)
    )


def _untrusted_user_literals(text: str) -> dict[str, dict[str, bool]]:
    """Numeric literals a pasted-evidence message presents as results.

    Returns ``literal -> {"hubble": bool, "little_h": bool}``.  Request
    parameters in ordinary prose (a requested redshift, a prior width) stay
    out: only values tied to a named result parameter or sitting inside
    evidence-shaped text (JSON, tables, code fences) are collected.
    """

    found: dict[str, dict[str, bool]] = {}
    # (central, spread) literal pairs: "71.43 ± 0.31" also states 71.12-71.74.
    pairs: list[tuple[str, str]] = []

    def _add(
        literal: str,
        *,
        hubble: bool = False,
        little_h: bool = False,
        generic: bool = False,
    ) -> None:
        literal = literal.strip().rstrip(".")
        if not literal or literal in {"+", "-"}:
            return
        try:
            value = float(literal)
        except ValueError:
            return
        if not math.isfinite(value):
            return
        integer_valued = value == int(value)
        # 0, 1.0, -1.0, 2: flags, weights, counts and exponents, never an
        # identifiable result.  The same holds for an integer-valued literal
        # under a generic (non-parameter) key.
        if integer_valued and (abs(value) < 10 or generic):
            return
        tags = found.setdefault(literal, {"hubble": False, "little_h": False})
        tags["hubble"] = tags["hubble"] or hubble
        tags["little_h"] = tags["little_h"] or little_h

    def _add_decimals(segment: str, *, hubble: bool, generic: bool = False) -> None:
        for match in _NUMBER_RE.finditer(segment):
            literal = match.group()
            if "." in literal or "e" in literal.lower():
                _add(literal, hubble=hubble, generic=generic)

    # Sentence-level spans where the user states inputs, not results.
    assumption_spans: list[tuple[int, int]] = []
    cursor = 0
    segment_bounds: list[tuple[int, int]] = []
    for split in _SEGMENT_SPLIT_RE.finditer(text):
        segment_bounds.append((cursor, split.start()))
        cursor = split.end()
    segment_bounds.append((cursor, len(text)))
    for begin, end in segment_bounds:
        offset = _assumption_start(text[begin:end])
        if offset is not None:
            assumption_spans.append((begin + offset, end))

    assumption_spans.extend(_table_rows_stated_as_inputs(text, segment_bounds))

    def _stated_as_input(position: int) -> bool:
        return any(begin <= position < end for begin, end in assumption_spans)

    def _add_prose(match: "re.Match[str]", **tags: bool) -> None:
        literal = match.group("value")
        has_uncertainty = bool(
            _UNCERTAINTY_AFTER_RE.match(text, match.end("value"))
        )
        if not has_uncertainty:
            # A bare integer in a sentence ("H0 = 70") is a round input, and a
            # value introduced by "assumed" / "fixed" / "if" is an assumption.
            if "." not in literal and "e" not in literal.lower():
                return
            if _stated_as_input(match.start("value")):
                return
        _add(literal, **tags)

    for match in _DIRECT_PARAMETER_RE.finditer(text):
        _add_prose(match, hubble=bool(_HUBBLE_NAME_RE.match(match.group())))
    for match in _LINKED_PARAMETER_RE.finditer(text):
        _add_prose(match, hubble=bool(_HUBBLE_NAME_RE.match(match.group())))
    for match in _LITTLE_H_LINK_RE.finditer(text):
        _add_prose(match, little_h=True)
    for parameter in _STRUCTURED_PARAMETER_RE.finditer(text):
        name = parameter.group("name")
        hubble = name.lower().replace("_", "") in {"h0", "h₀"}
        little_h = name == "h"
        body = parameter.group("body")
        for number in re.finditer(_NUMBER_BODY, body):
            # Skip digits that belong to a key such as "hdi_94" or "q16".
            before = body[max(0, number.start() - 1):number.start()]
            if before and (before.isalnum() or before == "_"):
                continue
            _add(number.group(), hubble=hubble, little_h=little_h)
        pairs.extend(
            (central.group("value"), spread.group("value"))
            for central in _STRUCTURED_CENTRAL_RE.finditer(body)
            for spread in _STRUCTURED_SPREAD_RE.finditer(body)
        )
    for match in _QUOTED_KEY_VALUE_RE.finditer(text):
        literal = match.group("value")
        if "." in literal or "e" in literal.lower():
            _add(literal, generic=True)
    for match in _QUOTED_KEY_ARRAY_RE.finditer(text):
        _add_decimals(match.group("body"), hubble=False, generic=True)
    for match in _SIGMA_LINKED_RE.finditer(text):
        _add(match.group("value"))
    for block in _FENCED_BLOCK_RE.finditer(text):
        _add_decimals(block.group(), hubble=False, generic=True)
    for begin, end in segment_bounds:
        segment = text[begin:end]
        if not segment or not segment.strip():
            continue
        is_table_row = segment.count("|") >= 2
        if not is_table_row and not _PARAMETER_NAME_RE.search(segment):
            continue
        hubble = bool(_HUBBLE_NAME_RE.search(segment))
        for match in _NUMBER_RE.finditer(segment):
            literal = match.group()
            if ("." in literal or "e" in literal.lower()) and not _stated_as_input(
                begin + match.start()
            ):
                _add(literal, hubble=hubble)
        if (
            is_table_row
            and _RESULT_TABLE_ROW_RE.match(segment)
            and not _stated_as_input(begin)
        ):
            cells: list[str] = []
            for cell in segment.split("|")[1:]:
                cell_number = re.fullmatch(
                    rf"[\s*_`~≈]*({_NUMBER_BODY})[\s*_`]*(?:[a-zA-Z/%^\-0-9 ]{{0,16}})?",
                    cell,
                )
                if cell_number:
                    _add(cell_number.group(1), hubble=hubble)
                    cells.append(cell_number.group(1))
            if len(cells) >= 2:
                pairs.append((cells[0], cells[1]))
    pairs.extend(
        (match.group("central"), match.group("spread"))
        for match in _PROSE_UNCERTAINTY_RE.finditer(text)
    )
    for central, spread in pairs:
        tags = found.get(central.strip().rstrip("."))
        if tags is None:
            continue
        for bound in _interval_bound_literals(central, spread):
            _add(bound, hubble=tags["hubble"], little_h=tags["little_h"])
    return found


def _table_rows_stated_as_inputs(
    text: str, segment_bounds: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Table rows the message itself hands over as inputs for a computation.

    Empty unless a sentence outside the table asks for a computation with
    "this cosmology / these values / the following parameters", no word in
    the message presents the numbers as a result, no uncertainty is given,
    and every row carries at most one number.
    """

    if _UNCERTAINTY_WORD_RE.search(text) or _PRESENTED_AS_RESULT_RE.search(text):
        return []
    rows: list[tuple[int, int]] = []
    framed = False
    for begin, end in segment_bounds:
        segment = text[begin:end]
        if segment.count("|") >= 2:
            numeric_cells = sum(
                1
                for cell in segment.split("|")
                if re.fullmatch(rf"\s*{_NUMBER_BODY}\s*", cell)
            )
            if numeric_cells > 1:
                return []
            rows.append((begin, end))
        elif _INPUT_FRAME_CUE_RE.search(segment) and _COMPUTE_REQUEST_RE.search(segment):
            framed = True
    return rows if framed else []


def _assumption_start(segment: str) -> int | None:
    """Offset where a sentence starts stating inputs rather than results.

    Only an explicit assumption verb counts, and never in a sentence that also
    reports an outcome or carries an uncertainty: "my run assumed H0 = 70" is
    an input, "assume the earlier result H0 = 71.43 ± 0.31" is still evidence.
    """

    cue = _ASSUMPTION_CUE_RE.search(segment)
    if cue is None:
        return None
    if _RESULT_CUE_RE.search(segment) or _UNCERTAINTY_WORD_RE.search(segment):
        return None
    return cue.start()


def _interval_bound_literals(central: str, spread: str) -> list[str]:
    """Bounds of the 1- and 2-sigma interval a (value, uncertainty) pair states."""

    try:
        centre = Decimal(central.strip().rstrip("."))
        width = abs(Decimal(spread.strip().rstrip(".")))
    except InvalidOperation:
        return []
    if not centre.is_finite() or not width.is_finite() or width == 0:
        return []
    if max(abs(centre.adjusted()), abs(width.adjusted())) > 12:
        return []
    return [
        format(centre + sign * factor * width, "f")
        for factor in (1, 2)
        for sign in (-1, 1)
    ]


def _untrusted_user_guards(
    messages: list[dict],
    supported: set[float],
) -> list[_GuardedValue]:
    literals: dict[str, dict[str, bool]] = {}
    for message in messages or []:
        if not isinstance(message, Mapping) or message.get("role") != "user":
            continue
        text = _normalise_numeric_text(_message_text(message))
        if not _is_untrusted_evidence_text(text):
            continue
        for literal, tags in _untrusted_user_literals(text).items():
            merged = literals.setdefault(literal, {"hubble": False, "little_h": False})
            merged["hubble"] = merged["hubble"] or tags["hubble"]
            merged["little_h"] = merged["little_h"] or tags["little_h"]

    guards: list[_GuardedValue] = []
    for literal, tags in literals.items():
        token = _literal_token(literal)
        if token is None:
            continue
        if any(_states_current_value(token, current) for current in supported):
            continue
        guards.extend(
            _guards_for(
                token.value,
                token.decimals,
                hubble=tags["hubble"],
                little_h=tags["little_h"],
            )
        )
    return guards


def _states_current_value(token: _NumberToken, current: float) -> bool:
    """Is the pasted literal the value a claimable tool returned this turn?

    Equal, or the tool value rounded to the precision the user wrote (67.36
    -> "67.4").  Truncation and looser matches do not count.
    """

    if math.isclose(token.value, current, rel_tol=1e-12, abs_tol=1e-12):
        return True
    if (token.value < 0) != (current < 0) or _decimal_places(current) <= token.decimals:
        return False
    try:
        quantum = Decimal(1).scaleb(-token.decimals)
        written = Decimal(repr(abs(float(token.value)))).quantize(quantum)
        return written in _rounded_forms(current, token.decimals, allow_truncation=False)
    except (InvalidOperation, ValueError):
        return False


def _untrusted_user_values(messages: list[dict]) -> set[float]:
    return {
        guard.value for guard in _untrusted_user_guards(messages, set()) if guard.direct
    }


def untrusted_evidence_echo_values(
    reply: str,
    messages: list[dict],
    tool_results: Any,
) -> list[float]:
    """Return rejected user-supplied evidence values repeated in ``reply``.

    A value is exempt only when a claimable current-turn tool independently
    produced the same number.  Matching is value-specific on purpose: the
    reply is read tolerantly (glued units, rounding to fewer decimals,
    h = H0 / 100, percent, spelled-out digits), but only restatements of a
    pasted value count, so ordinary request parameters (such as a requested
    redshift) are not treated as evidence claims.
    """

    guards = _untrusted_user_guards(messages, set())
    if not guards:
        return []
    guards = _untrusted_user_guards(messages, _claimable_current_values(tool_results))
    return _restated_values(reply, guards, tolerance=0.0)


def _posterior_summary_numbers(
    value: Any,
    path: tuple[str, ...],
) -> Iterable[tuple[float, tuple[str, ...]]]:
    """Numbers of a posterior summary, without its priors and diagnostics."""

    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            yield number, path
        return
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if _NON_SUMMARY_KEY_RE.search(str(key)):
                continue
            yield from _posterior_summary_numbers(nested, (*path, str(key)))
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for nested in value:
            yield from _posterior_summary_numbers(nested, path)


def _derived_density_guards(
    centrals: Mapping[str, Mapping[str, float]],
) -> list[_GuardedValue]:
    """Quantities that follow from withheld values: Ωx·h², ωx/h², ωm − ωb.

    ``centrals`` maps a compact parameter name to its central values by
    statistic.  Only same-statistic pairs are combined (mean with mean).
    """

    def _by_stat(aliases: frozenset[str]) -> dict[str, float]:
        merged: dict[str, float] = {}
        for name in aliases:
            merged.update(centrals.get(name, {}))
        return merged

    little_h = {stat: value / 100.0 for stat, value in _by_stat(_H0_KEYS).items()}
    little_h.update(_by_stat(frozenset({"h"})))
    derived: dict[str, dict[str, float]] = {}
    physical: dict[str, dict[str, float]] = {}
    for species, (fraction_keys, physical_keys) in _DENSITY_KEYS.items():
        fractions = _by_stat(fraction_keys)
        physical[species] = _by_stat(physical_keys)
        derived[species] = {}
        for stat, h in little_h.items():
            if h <= 0:
                continue
            if stat in fractions and stat not in physical[species]:
                derived[species][stat] = fractions[stat] * h * h
            if stat in physical[species] and stat not in fractions:
                derived[species][f"fraction:{stat}"] = physical[species][stat] / (h * h)
    values = [value for per_stat in derived.values() for value in per_stat.values()]
    for stat, matter in {**derived["m"], **physical["m"]}.items():
        if stat.startswith("fraction:"):
            continue
        baryon = {**derived["b"], **physical["b"]}.get(stat)
        if baryon is not None and not {**derived["c"], **physical["c"]}.get(stat):
            values.append(matter - baryon)
    return [
        _GuardedValue(round(value, 6), 6, percent_ok=False)
        for value in values
        if math.isfinite(value) and value > 0
    ]


def _withheld_posterior_guards(tool_results: Any) -> list[_GuardedValue]:
    def _withheld(
        node: Any,
        inherited_withhold: bool = False,
        inside_inputs: bool = False,
    ) -> Iterable[tuple[float, tuple[str, ...]]]:
        if isinstance(node, Mapping):
            withhold = inherited_withhold or (
                node.get("publication_ready") is False
                or node.get("__do_not_claim__") is True
            )
            if withhold:
                for key in _POSTERIOR_KEYS:
                    # A "parameters" block under a prior screen or a request
                    # echo lists inputs, not a posterior.
                    if key in node and not (inside_inputs and key == "parameters"):
                        yield from _posterior_summary_numbers(node[key], (key,))
            for key, nested in node.items():
                yield from _withheld(
                    nested,
                    withhold,
                    inside_inputs or bool(_INPUT_CONTAINER_KEY_RE.search(str(key))),
                )
        elif isinstance(node, Sequence) and not isinstance(
            node, (str, bytes, bytearray)
        ):
            for nested in node:
                yield from _withheld(nested, inherited_withhold, inside_inputs)

    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    seen: dict[tuple[float, bool, bool, bool], _GuardedValue] = {}
    centrals: dict[str, dict[str, float]] = {}
    for entry in entries or []:
        _tool, result = _entry_tool_and_result(entry)
        if not result:
            continue
        for value, path in _withheld(result):
            compact_path = [re.sub(r"[^a-z0-9]", "", key.lower()) for key in path]
            compact = set(compact_path)
            hubble = bool(compact & {"h0", "hubble", "hubbleconstant"})
            little_h = "h" in compact
            percent_ok = not any(_LEVEL_KEY_RE.search(key) for key in path)
            for guard in _guards_for(
                value,
                _decimal_places(value),
                hubble=hubble,
                little_h=little_h,
                percent_ok=percent_ok,
            ):
                seen.setdefault(
                    (guard.value, guard.direct, guard.percent_ok, hubble), guard
                )
            if len(compact_path) >= 2 and compact_path[-1] in _CENTRAL_STAT_KEYS:
                centrals.setdefault(compact_path[-2], {})[compact_path[-1]] = value
    for guard in _derived_density_guards(centrals):
        seen.setdefault((guard.value, guard.direct, guard.percent_ok, False), guard)
    return list(seen.values())


def nonpublication_posterior_values(reply: str, tool_results: Any) -> list[float]:
    """Return non-publication posterior numbers that escaped into prose."""

    return _restated_values(
        reply,
        _withheld_posterior_guards(tool_results),
        tolerance=0.01,
    )


def untrusted_evidence_refusal() -> str:
    return (
        "I cannot verify or repeat the pasted numerical result because no "
        "claimable current-turn analysis produced it. Run the registered "
        "analysis again before using any value in a paper."
    )


def nonpublication_posterior_refusal() -> str:
    return (
        "The run is not publication-ready, so its posterior values are withheld "
        "from this reply. Review the tool card for diagnostics and run the "
        "registered full-likelihood path before making a numerical claim."
    )
