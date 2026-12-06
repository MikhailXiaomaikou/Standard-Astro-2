"""Abstention-tag parsing/rendering, truncation detection, reply scrubbing.

Moved verbatim from app/api/chat.py (2026-07-03 god-file split).
"""

import html
import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_ACTIONS_BLOCK_RE = re.compile(
    r"<\s*actions\s*>(.*?)<\s*/\s*actions\s*>", re.DOTALL | re.IGNORECASE
)
_ACTIONS_OPEN_RE = re.compile(r"<\s*actions\b[^<>]*>", re.IGNORECASE)
_ACTIONS_CLOSE_RE = re.compile(r"<\s*/\s*actions\s*>", re.IGNORECASE)


def _parse_actions(text: str) -> list[dict]:
    """Extract action JSON from <actions>...</actions> tags."""
    actions = []

    matches = _ACTIONS_BLOCK_RE.findall(text)
    for match in matches:
        try:
            parsed = json.loads(match.strip())
            if isinstance(parsed, list):
                actions.extend(parsed)
            else:
                actions.append(parsed)
        except json.JSONDecodeError:
            # Try line-by-line
            for line in match.strip().split("\n"):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        actions.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return actions


def _strip_actions_from_reply(text: str) -> str:
    """Remove <actions> blocks from the user-facing reply.

    An unterminated ``<actions>`` fragment (a reply cut off inside the block)
    and a stray closing tag are control markup too, never user-facing prose.
    """
    out = _drop_unterminated_block(_ACTIONS_BLOCK_RE.sub("", text), _ACTIONS_OPEN_RE)
    return _ACTIONS_CLOSE_RE.sub("", out).strip()


def _drop_unterminated_block(text: str, opener_re: "re.Pattern[str]") -> str:
    """Drop an opening tag that never closes, with the payload after it.

    A tag quoted in inline code (the reply merely names it) loses only the
    tag text, so ordinary prose after it is not cut off.
    """
    opener = opener_re.search(text)
    while opener:
        before, after = text[:opener.start()], text[opener.end():]
        if before.endswith("`") and after.startswith("`"):
            text = before + after
            opener = opener_re.search(text, len(before))
            continue
        return before
    return text


# F2.3: <tools_returned_nothing/> structured abstention parser.
# The model's entire reply is supposed to be a single self-closing XML tag
# when tools had no data.  We parse permissively: attribute order doesn't
# matter, quotes can be " or ', and whitespace may surround the tag.
_ABSTENTION_RE = re.compile(
    r"""^\s*<(?P<tag>tools_returned_nothing|toolsreturnednothing)
        (?P<attrs>[^>]*)
        /?\s*>\s*(?:</(?P=tag)>\s*)?$""",
    re.VERBOSE | re.DOTALL,
)
# Same tag, but a ``>`` inside a quoted attribute value does not end it.
_ABSTENTION_QUOTED_RE = re.compile(
    r"""^\s*<(?P<tag>tools_returned_nothing|toolsreturnednothing)
        (?P<attrs>(?:[^>"']|"[^"]*"|'[^']*')*)
        >\s*(?:</(?P=tag)>\s*)?$""",
    re.VERBOSE | re.DOTALL,
)
_ATTR_RE = re.compile(
    r"""([\w\-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""",
)

# ---------------------------------------------------------------------------
# Internal-markup normalisation (audit 2026-12: tag variants and reasoning
# blocks reached the user raw with disposition=full).
#
# Every spelling a model can give the abstention tag is folded to the one
# canonical form the parser and the sanitiser understand, so a variant can
# neither leak as raw markup nor dodge the abstention path.
# Tense, number and wording variants a model produces for the same tag
# (<tool_returned_nothing/>, <tools_return_nothing/>, <no_tool_results/>).
_ABSTENTION_NAME = (
    r"(?:tools?[\s_\-]*return(?:ed|s|ing)?[\s_\-]*"
    r"(?:nothing|none|no[\s_\-]*(?:data|results?|rows))"
    r"|no[\s_\-]*tools?[\s_\-]*(?:results?|data|outputs?|returned))"
)
_ZERO_WIDTH_CHARS_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
# Text from a tag opener to its end: zero-width characters there only serve
# to split a tag name, so they are removed before any tag is matched.
_TAG_HEAD_RE = re.compile("[<&\uFF1C\uFE64][^<>\uFF1E\uFE65]{0,400}")
# A misspelt tag name close to the canonical one ("tools_retuned_nothing").
_TAG_NAME_CANDIDATE_RE = re.compile(
    r"(?P<open>[<\uFF1C\uFE64]\s*/?\s*)(?P<name>[A-Za-z][A-Za-z_\-]{9,40})(?![A-Za-z0-9])"
)
_CANONICAL_ABSTENTION_COMPACT = "toolsreturnednothing"
_LT_ENTITY = r"&(?:amp;)*(?:lt|\#0*60|\#x0*3c);"
_GT_ENTITY = r"&(?:amp;)*(?:gt|\#0*62|\#x0*3e);"
_ESCAPED_ABSTENTION_TAG_RE = re.compile(
    rf"{_LT_ENTITY}\s*/?\s*{_ABSTENTION_NAME}(?![A-Za-z0-9]).*?{_GT_ENTITY}",
    re.IGNORECASE | re.DOTALL,
)
_ESCAPED_ABSTENTION_OPEN_RE = re.compile(
    rf"{_LT_ENTITY}(?=\s*/?\s*{_ABSTENTION_NAME}(?![A-Za-z0-9]))", re.IGNORECASE
)
_ABSTENTION_NAME_VARIANT_RE = re.compile(
    rf"[<\uFF1C\uFE64]\s*(/?)\s*{_ABSTENTION_NAME}(?![A-Za-z0-9])", re.IGNORECASE
)
_CANONICAL_ABSTENTION_OPEN = "<tools_returned_nothing"
_CANONICAL_ABSTENTION_CLOSE = "</tools_returned_nothing"
_TAG_CLOSERS = ">\uFF1E\uFE65"
# name="value" attributes only.  Free words after the name ("< thinking about
# it >") are an inequality in prose, not a tag.
_TAG_ATTRS = r"(?:\s+[\w:.\-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s<>\"'=]+))*\s*"

# Reasoning blocks: their whole content is scratch work, never reply prose.
_REASONING_TAG_NAMES = (
    "reasoning_content", "internal_reasoning", "inner_monologue", "scratchpad",
    "chain_of_thought", "deliberation", "reflection", "reasoning", "thinking",
    "thoughts", "thought", "think", "analysis",
)
# Provider control blocks (tool-call / role scaffolding leaked into text).
# The singular ``<action>`` is not the ``<actions>`` protocol block: it is
# dropped as scaffolding, never parsed.
_CONTROL_TAG_NAMES = (
    "function_results", "function_response", "function_calls", "function_call",
    "tool_response", "tool_results", "tool_result", "tool_calls", "tool_call",
    "tool_use", "system-reminder", "system_reminder", "invoke", "action",
)
_REASONING_ALT = "|".join(_REASONING_TAG_NAMES)
_INTERNAL_ALT = "|".join((*_REASONING_TAG_NAMES, *_CONTROL_TAG_NAMES))
_INTERNAL_TAG_PREFIX = r"(?:antml:|antml\\:)?"
_ESCAPED_INTERNAL_TAG_RE = re.compile(
    rf"{_LT_ENTITY}(\s*/?\s*{_INTERNAL_TAG_PREFIX}(?:{_INTERNAL_ALT}|actions)"
    rf"(?:\s+[\w:.\-]+\s*=\s*[^\s&<>]{{1,200}})*\s*/?\s*){_GT_ENTITY}",
    re.IGNORECASE,
)
_INTERNAL_BLOCK_RE = re.compile(
    rf"<\s*{_INTERNAL_TAG_PREFIX}(?P<name>{_INTERNAL_ALT}){_TAG_ATTRS}>.*?"
    rf"<\s*/\s*{_INTERNAL_TAG_PREFIX}(?P=name)\s*>",
    re.IGNORECASE | re.DOTALL,
)
_INTERNAL_SELF_CLOSING_RE = re.compile(
    rf"<\s*{_INTERNAL_TAG_PREFIX}(?:{_INTERNAL_ALT}){_TAG_ATTRS}/\s*>", re.IGNORECASE
)
_REASONING_CLOSE_RE = re.compile(
    rf"<\s*/\s*{_INTERNAL_TAG_PREFIX}(?:{_REASONING_ALT})\s*>", re.IGNORECASE
)
_INTERNAL_CLOSE_RE = re.compile(
    rf"<\s*/\s*{_INTERNAL_TAG_PREFIX}(?:{_INTERNAL_ALT})\s*>", re.IGNORECASE
)
_INTERNAL_OPEN_RE = re.compile(
    rf"<\s*{_INTERNAL_TAG_PREFIX}(?:{_INTERNAL_ALT}){_TAG_ATTRS}>", re.IGNORECASE
)
# Wrappers around the answer itself: the tags go, the content stays and is
# validated like any other prose.
_ANSWER_WRAPPER_RE = re.compile(
    rf"<\s*/?\s*(?:final_answer|final_response|answer|response|final|output)"
    rf"{_TAG_ATTRS}/?\s*>",
    re.IGNORECASE,
)
# Tag-shaped leftovers whose name is tool / reasoning vocabulary.
_RESIDUAL_CONTROL_TAG_RE = re.compile(
    rf"<\s*/?\s*{_INTERNAL_TAG_PREFIX}(?!tools_returned_nothing|toolsreturnednothing)"
    rf"(?=[\w\-]{{0,48}}"
    rf"(?:tool|function|invoke|reasoning|think|thought|scratch|monolog|nothing|abstain|abstention))"
    rf"[A-Za-z][\w\-]{{0,48}}{_TAG_ATTRS}/?\s*>",
    re.IGNORECASE,
)
# Bracket control tokens of some chat templates: "[TOOL_CALLS] [{...}]".
_BRACKET_CONTROL_TOKEN_RE = re.compile(
    r"\[/?(?:TOOL_CALLS?|TOOL_RESULTS?|AVAILABLE_TOOLS|INST|SYSTEM_PROMPT)\][ \t]*"
)
# Chat-template control tokens such as <|im_end|> or <｜end▁of▁sentence｜>.
_SPECIAL_TOKEN_RE = re.compile(r"<[|\uFF5C][^<>|\uFF5C\n]{1,48}[|\uFF5C]>")
# A turn-start token carries the speaker role on the same line.
_SPECIAL_ROLE_HEADER_RE = re.compile(
    r"<[|\uFF5C]\s*(?:im_start|start_header_id)\s*[|\uFF5C]>[ \t]*"
    r"(?:assistant|system|user|tool)?[ \t]*"
    r"(?:<[|\uFF5C]\s*end_header_id\s*[|\uFF5C]>)?[ \t]*\n?",
    re.IGNORECASE,
)


def _unescape_fully(text: str) -> str:
    for _ in range(4):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    return text


def _abstention_tag_end(text: str, start: int) -> tuple[int, bool]:
    """Index just past the tag that begins at ``start`` and whether it closed.

    Quote-aware: a ``>`` inside an attribute value does not end the tag.  An
    unterminated tag ends at the next ``<`` or at the end of the text.
    """
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "\"'":
            closing = text.find(ch, i + 1)
            if closing == -1:
                # Unbalanced quote: fall back to the first plain closer.
                plain = min(
                    (pos for pos in (text.find(c, i + 1) for c in _TAG_CLOSERS) if pos != -1),
                    default=-1,
                )
                return (plain + 1, True) if plain != -1 else (n, False)
            i = closing + 1
            continue
        if ch in _TAG_CLOSERS:
            return i + 1, True
        if ch == "<":
            return i, False
        i += 1
    return n, False


def _drop_zero_width_in_tags(text: str) -> str:
    """Remove zero-width characters between a tag opener and its end."""
    if not _ZERO_WIDTH_CHARS_RE.search(text):
        return text
    return _TAG_HEAD_RE.sub(lambda m: _ZERO_WIDTH_CHARS_RE.sub("", m.group()), text)


def _fold_misspelt_abstention_name(match: "re.Match[str]") -> str:
    """Canonical opener for a tag name within a typo of the abstention tag."""
    compact = re.sub(r"[^a-z]", "", match.group("name").lower())
    if compact == _CANONICAL_ABSTENTION_COMPACT or not 15 <= len(compact) <= 26:
        return match.group()
    import difflib

    ratio = difflib.SequenceMatcher(
        None, compact, _CANONICAL_ABSTENTION_COMPACT, autojunk=False
    ).ratio()
    if ratio < 0.88:
        return match.group()
    return ("</" if "/" in match.group("open") else "<") + "tools_returned_nothing"


def _balanced_json_end(text: str, start: int) -> int:
    """Index just past the JSON array/object opening at ``start``.

    An unterminated payload runs to the end of the text.
    """
    depth = 0
    quote = ""
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == '"':
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth <= 0:
                return i + 1
        i += 1
    return len(text)


def _drop_bracket_control_tokens(text: str) -> str:
    """Remove "[TOOL_CALLS] [...]" style control tokens and their payload."""
    if "[" not in text or not _BRACKET_CONTROL_TOKEN_RE.search(text):
        return text
    pieces: list[str] = []
    cursor = 0
    for token in _BRACKET_CONTROL_TOKEN_RE.finditer(text):
        if token.start() < cursor:
            continue
        pieces.append(text[cursor:token.start()])
        cursor = token.end()
        carries_payload = "TOOL" in token.group() and not token.group().startswith("[/")
        if carries_payload and cursor < len(text) and text[cursor] in "[{":
            cursor = _balanced_json_end(text, cursor)
    pieces.append(text[cursor:])
    return "".join(pieces)


def _canonicalize_abstention_tags(text: str) -> str:
    """Fold every abstention-tag spelling to ``<tools_returned_nothing ...>``.

    Handles case, spaces after ``<``, hyphen / space / missing separators,
    tense / number / wording variants, near-miss spellings, zero-width
    characters inside the name, fullwidth brackets and (multiply)
    HTML-escaped tags.
    """
    out = _drop_zero_width_in_tags(str(text or ""))
    lowered = out.lower()
    if "tool" not in lowered and "nothing" not in lowered:
        return out
    out = _ESCAPED_ABSTENTION_TAG_RE.sub(lambda m: _unescape_fully(m.group()), out)
    out = _ESCAPED_ABSTENTION_OPEN_RE.sub("<", out)
    out = _ABSTENTION_NAME_VARIANT_RE.sub(
        lambda m: ("</" if m.group(1) else "<") + "tools_returned_nothing", out
    )
    out = _TAG_NAME_CANDIDATE_RE.sub(_fold_misspelt_abstention_name, out)
    if "\uFF1E" not in out and "\uFE65" not in out:
        return out
    # Fullwidth closers only count as markup when they end an abstention tag.
    pieces: list[str] = []
    cursor = 0
    for opener in re.finditer(r"</?tools_returned_nothing", out):
        if opener.start() < cursor:
            continue
        end, closed = _abstention_tag_end(out, opener.end())
        segment = out[cursor:end]
        if closed and segment[-1] in _TAG_CLOSERS:
            segment = segment[:-1] + ">"
        pieces.append(segment)
        cursor = end
    pieces.append(out[cursor:])
    return "".join(pieces)


def _has_abstention_tag(text: str) -> bool:
    return _CANONICAL_ABSTENTION_OPEN in text or "<toolsreturnednothing" in text


def _strip_internal_markup(text: str, *, keep_action_blocks: bool = False) -> str:
    """Remove model-internal markup that must never reach the user.

    * abstention-tag variants are canonicalised (the caller routes them);
    * reasoning / provider-control blocks are dropped with their content,
      including unterminated openers and text before a dangling closer;
    * chat-template control tokens are dropped;
    * ``<actions>`` fragments are dropped; complete action blocks are kept
      when ``keep_action_blocks`` is set so the caller can still parse them.

    Text without any markup is returned unchanged.
    """
    original = str(text or "")
    if not any(marker in original for marker in ("<", "&", "\uFF1C", "\uFE64")):
        bare = _drop_bracket_control_tokens(original)
        return original if bare == original else re.sub(r"\n{3,}", "\n\n", bare).strip()
    out = _canonicalize_abstention_tags(original)
    out = _ESCAPED_INTERNAL_TAG_RE.sub(lambda m: "<" + m.group(1) + ">", out)
    out = _INTERNAL_BLOCK_RE.sub("", out)
    out = _INTERNAL_SELF_CLOSING_RE.sub("", out)
    closers = list(_REASONING_CLOSE_RE.finditer(out))
    if closers:
        # "...scratch work...</think>answer": everything before is reasoning.
        out = out[closers[-1].end():]
    out = _INTERNAL_CLOSE_RE.sub("", out)
    out = _drop_unterminated_block(out, _INTERNAL_OPEN_RE)
    out = _SPECIAL_ROLE_HEADER_RE.sub("", out)
    out = _SPECIAL_TOKEN_RE.sub("", out)
    out = _ANSWER_WRAPPER_RE.sub("", out)
    out = _RESIDUAL_CONTROL_TAG_RE.sub("", out)
    out = _drop_bracket_control_tokens(out)
    if keep_action_blocks:
        blocks = list(_ACTIONS_BLOCK_RE.finditer(out))
        kept_until = blocks[-1].end() if blocks else 0
        tail = _drop_unterminated_block(out[kept_until:], _ACTIONS_OPEN_RE)
        out = out[:kept_until] + _ACTIONS_CLOSE_RE.sub("", tail)
    else:
        out = _strip_actions_from_reply(out)
    if out == original:
        return original
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _remove_abstention_tags(text: str) -> str:
    """Delete every abstention tag (with its attributes); keep the rest."""
    pieces: list[str] = []
    cursor = 0
    for opener in re.finditer(r"</?(?:tools_returned_nothing|toolsreturnednothing)", text):
        if opener.start() < cursor:
            continue
        end, _closed = _abstention_tag_end(text, opener.end())
        pieces.append(text[cursor:opener.start()])
        cursor = end
    pieces.append(text[cursor:])
    return re.sub(r"\n{3,}", "\n\n", "".join(pieces)).strip()


def _scrub_reply_markup(
    reply: str,
    tool_results: Any = None,
    *,
    validated: bool = False,
    user_text: Any = None,
) -> str:
    """Boundary form of a reply: no internal markup and no raw abstention tag.

    Fresh model text with an embedded tag becomes scrubbed platform prose (the
    model signalled an abstention).  Text that already went through the reply
    gates may carry platform banners, so there only the tag itself is removed.
    """
    out = _strip_internal_markup(reply)
    if _has_abstention_tag(out):
        if validated:
            out = _remove_abstention_tags(out)
        else:
            out = _sanitize_tools_returned_nothing(
                out, tool_results=tool_results, user_text=user_text
            )
    return out


# PART AC C3 — substrings whose presence in run_python code indicates
# the AI is reading REAL data from a platform cache helper or astropy /
# astroquery / lightkurve-shaped reader. The G3.2 SYNTHETIC tainter
# uses this to grant a reverse-direction exemption: "you didn't
# declare data_source as a real source, but the code body proves you
# actually read real cached data, so we won't paint the result red".
#
# Keep this in sync with the data_source contract validator's
# Mirrors the `_REAL_DATA_READERS` concept in synthetic_code_detector.py —
# both mean "the code is genuinely reading real data".
# PART AD: these names must appear as ACTUAL AST calls / imports, not as
# substrings. The old `token in code` scan could be spoofed by writing
# `get_cached_results(` inside a comment or string literal to dodge G3.2.
_REAL_CACHE_READER_CALL_NAMES = frozenset({
    "get_cached_results", "get_search_results", "get_adql_results",
    "get_adql_result_sets", "get_latest_adql_result",
    "load_fits", "load_votable", "load_csv",
    "search_lightcurve", "download_and_clean_lightcurve", "transit_search",
    "read_csv", "read_parquet",
})
_REAL_CACHE_READER_CALL_CHAINS = frozenset({
    "Table.read", "fits.open", "astropy.io.fits.open",
})
_REAL_CACHE_READER_MODULES = frozenset({"lightkurve", "astroquery"})
# Helpers whose call does the work itself (they fetch and may report), so a
# discarded return value is still a read.
_SIDE_EFFECT_READER_CALL_NAMES = frozenset({
    "search_lightcurve", "download_and_clean_lightcurve", "transit_search",
})


def _run_python_code_reads_real_cache(code: str) -> bool:
    """PART AD (hardened PART AC C3): True when run_python code REALLY reads
    real data via an actual call / import.

    Reverse-direction exemption for the G3.2 SYNTHETIC tainter. The old
    implementation used a substring scan, so `get_cached_results(` in a
    comment or string literal would spoof the exemption. We now parse the
    AST and require the reader to be a genuine Call / Import node.
    """
    if not isinstance(code, str) or not code:
        return False
    import ast

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False

    def _chain(node: ast.AST) -> str:
        parts: list[str] = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))

    # A helper name the cell itself (re)defines is not the platform reader.
    locally_defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    } | {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Lambda)
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    # Round-1 review item 5: a reader in unreachable code, one whose return
    # value is thrown away, or one handed an in-memory buffer reads nothing
    # the output can depend on.  A helper this cell only defines stays a
    # read here (a later cell may call it); run_python's own data_source
    # check is the one that refuses real provenance to such a cell.
    from app.services.synthetic_code_detector import code_reader_liveness

    try:
        liveness = code_reader_liveness(tree, keep_uncalled_definitions=True)
    except Exception:
        # Code the reachability pass cannot follow earns no exemption.
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            chain = _chain(node.func)
            if not chain:
                continue
            if chain.split(".", 1)[0] in locally_defined:
                continue
            if (
                not liveness.is_live(node)
                or liveness.call_reads_inline_buffer(node)
                or not liveness.value_is_used(
                    node,
                    keep_discarded=chain.rsplit(".", 1)[-1] in _SIDE_EFFECT_READER_CALL_NAMES,
                    follow_bindings=False,
                )
            ):
                continue
            if chain.rsplit(".", 1)[-1] in _REAL_CACHE_READER_CALL_NAMES:
                return True
            if chain in _REAL_CACHE_READER_CALL_CHAINS:
                return True
            if chain.split(".", 1)[0] in _REAL_CACHE_READER_MODULES and "." in chain:
                return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".", 1)[0] in _REAL_CACHE_READER_MODULES:
                    return True
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".", 1)[0] in _REAL_CACHE_READER_MODULES:
                return True
    return False


# `=` catches an unfinished equation / assignment ("H0 =" with no value);
# a finished equation never ends on the operator itself.
_TRUNCATED_TRAILING_PUNCT = {":", ",", "—", "–", "(", "[", "{", "="}
# `-` (ASCII hyphen) is intentionally NOT in this set — many sentences
# legitimately end with it (e.g. "M-class star") — and we don't want
# false-positive truncations on those. Em-dash and en-dash are kept
# because reply text ending on those is a strong mid-sentence signal.

_TRUNCATED_TRAILING_CONNECTIVES = {
    "or", "and", "the", "to", "of", "in", "on", "by", "for", "with",
    "a", "an", "as", "at", "but", "if", "is", "are", "was", "were",
    "where", "while", "from", "than", "then", "vs",
    # A value was about to follow ("H0 is approximately").
    "approximately", "roughly", "about", "around", "nearly", "equals",
}
# An operator with no right-hand side: "H0 = 67.4 ±", "H0 ≈", "67.4 +/-".
_TRUNCATED_TRAILING_OPERATORS = ("±", "≈", "≃", "≅", "≤", "≥", "×", "+/-", "+-")
# "H0 >" / "H0 <" / "H0 ~": a bare comparison sign after a space, not the end
# of a tag or of Markdown strikethrough.
_TRUNCATED_TRAILING_COMPARISON_RE = re.compile(r"[\w)\]]\s[<>~]$")
# The unit of a number cut after its slash ("67.4 km/s/"), not a URL or path.
_TRUNCATED_TRAILING_SLASH_RE = re.compile(
    r"\d\s?[A-Za-z][A-Za-z0-9^]{0,5}(?:/[A-Za-z][A-Za-z0-9^]{0,5})*/$"
)


def _last_table_row_is_cut(text: str) -> bool:
    """True when the reply ends inside a Markdown table row.

    The last line opens with ``|`` and either does not close its final cell
    or has fewer cells than the table rows above it.
    """
    lines = [line.strip() for line in text.split("\n")]
    last = lines[-1]
    if not last.startswith("|") or set(last) <= set("|-: "):
        return False
    if not last.endswith("|"):
        return True
    widths = []
    for line in reversed(lines[:-1]):
        if not line.startswith("|"):
            break
        widths.append(line.count("|"))
    return bool(widths) and last.count("|") < max(widths)


def _reply_looks_truncated(reply: str) -> bool:
    """PART AC C2 — text-shape detection of mid-sentence termination.

    Catches the M3 / R2.6 / R2.10 silent-truncation regression where
    the provider returns stop_reason="stop" / "end_turn" but the prose
    is obviously cut off (e.g. ends on a colon). Used as a fallback
    signal in the main truncation gate when stop_reason looks clean.

    Returns True when the reply's last meaningful character / word
    indicates an incomplete sentence. Returns False for already-clean
    endings (sentence-final punctuation, abstention tags, code fences).
    """
    if not reply:
        return False
    s = reply.rstrip()
    if not s:
        return False
    # Already an honest abstention tag — that's a complete reply by
    # design, not a truncation.
    canonical = _canonicalize_abstention_tags(s)
    if "<tools_returned_nothing" in canonical or "</tools_returned_nothing>" in canonical:
        return False
    # Inside an unclosed Markdown fence — let the caller see the raw
    # text rather than trigger a regen.
    if s.count("```") % 2 == 1:
        return False

    last_char = s[-1]
    if last_char in _TRUNCATED_TRAILING_PUNCT:
        return True
    if s.endswith(_TRUNCATED_TRAILING_OPERATORS):
        return True
    if _TRUNCATED_TRAILING_COMPARISON_RE.search(s[-4:]):
        return True
    if last_char == "/" and _TRUNCATED_TRAILING_SLASH_RE.search(s[-40:]):
        return True
    if _last_table_row_is_cut(s):
        return True
    # Sentence-final punctuation, closing quote/bracket, ellipsis →
    # the reply has a real ending.
    if last_char in {".", "!", "?", "…", '"', "'", "”", "’", ")", "]", "}", ";"}:
        return False

    # Trailing connective word (e.g. "...the", "...or") suggests the
    # next clause was cut. Strip Markdown emphasis / inline-code chars
    # and look at the final whitespace-delimited token.
    last_line = s.split("\n")[-1].rstrip("*_`>").strip()
    if not last_line:
        return False
    parts = last_line.split()
    if not parts:
        return False
    last_word = parts[-1].lower().strip(".,;:!?)]}\"'`*_~—–")
    if last_word in _TRUNCATED_TRAILING_CONNECTIVES:
        return True
    return False


def _parse_abstention_tag(reply: str) -> dict | None:
    """Return attrs dict if reply is a single <tools_returned_nothing/> tag,
    else None.  Tolerates a trailing newline or surrounding whitespace."""
    if not reply:
        return None
    # Tag variants (case, separators, escaping) take the abstention path too,
    # and surrounding reasoning / control markup is not "prose around the tag".
    reply = _strip_internal_markup(reply)
    if not _has_abstention_tag(reply):
        return None
    stripped = reply.strip()
    m = _ABSTENTION_QUOTED_RE.match(stripped) or _ABSTENTION_RE.match(stripped)
    if not m:
        return None
    attrs_raw = (m.group("attrs") or "").rstrip().removesuffix("/")
    attrs: dict = {}
    for match in _ATTR_RE.finditer(attrs_raw):
        key = _normalize_abstention_attr_key(match.group(1))
        val = match.group(2) if match.group(2) is not None else match.group(3) or ""
        attrs[key] = val.strip()
    return attrs


def _normalize_abstention_attr_key(key: str) -> str:
    """Normalize known malformed abstention attribute spellings.

    The prompt requires snake_case, but production traces occasionally
    contain variants such as `failedtools` or `suggestednext_step`.  Keep
    this recovery narrow so the UI can render a friendly card without
    treating arbitrary XML as valid.
    """
    compact = key.replace("-", "_").replace(" ", "_").lower()
    no_underscore = compact.replace("_", "")
    aliases = {
        "failedtools": "failed_tools",
        "failedtool": "failed_tools",
        "emptytools": "empty_tools",
        "emptytool": "empty_tools",
        "suggestednextstep": "suggested_next_step",
        "nextstep": "suggested_next_step",
        "reason": "rationale",
        "rationale": "rationale",
    }
    return aliases.get(no_underscore, compact)


def _classify_abstention_reason(all_tool_results: list[dict]) -> str:
    """Was this an empty-tools turn, a failed-tools turn, or a mix?"""
    statuses: list[str] = []
    for entry in all_tool_results or []:
        inner = entry.get("result") if isinstance(entry.get("result"), dict) else entry
        st = inner.get("__tool_status__") or inner.get("analysis_status")
        if isinstance(st, str):
            statuses.append(st.upper())
    has_empty = any(s == "EMPTY" for s in statuses)
    has_failed = any(s in ("FAILED", "UNAVAILABLE") for s in statuses)
    if has_empty and has_failed:
        return "mixed"
    if has_empty:
        return "empty"
    if has_failed:
        return "failed"
    return "no_tools"


def _sequence_or_mapping_is_empty(value: Any) -> bool:
    return isinstance(value, (list, tuple, dict, set)) and len(value) == 0


def _is_failed_or_empty_data_fetch(result: Any) -> bool:
    """Return True when a data-fetch result has no citeable payload.

    This intentionally includes soft failures such as timeouts and retry
    budget exhaustion.  They should not disable the tool immediately, but
    they must suppress later synthetic Python substitutions in the same
    turn.
    """
    if not isinstance(result, dict):
        return False
    status_tokens: list[str] = []
    for key in ("analysis_status", "__tool_status__", "status", "data_origin"):
        value = result.get(key)
        if isinstance(value, str):
            status_tokens.append(value.strip().upper())

    err_str = str(result.get("error") or "").lower()
    err_class = str(result.get("error_class") or "").lower()
    message_to_model = str(result.get("__message_to_model__") or "").lower()

    if any(s in {"EMPTY", "FAILED", "UNAVAILABLE"} for s in status_tokens):
        return True
    if result.get("success") is False or bool(result.get("error")):
        return True
    if result.get("row_count") == 0 or result.get("found") == 0:
        return True
    if "timeout" in err_str or "timed out" in err_str or "timeout" in err_class:
        return True
    if "retry budget" in err_str or "retry budget" in message_to_model:
        return True

    for key in ("data", "results", "rows"):
        if key in result and _sequence_or_mapping_is_empty(result.get(key)):
            return True
    return False


def _user_requested_synthetic_demo(messages: list[dict] | None) -> bool:
    text_parts: list[str] = []
    for message in messages or []:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    text_parts.append(item["text"])
    text = " ".join(text_parts).lower()
    return any(
        keyword in text
        for keyword in (
            "demonstrate",
            "demo",
            "example",
            "synthetic",
            "mock",
            "toy model",
            "show me how",
            "tutorial",
            "演示",
            "示例",
        )
    )


_ABSTENTION_TOOL_LIST_KEYS = frozenset({"failed_tools", "empty_tools"})
_ABSTENTION_EMPTY_LIST_TOKENS = frozenset({
    "none", "n/a", "na", "null", "nil", "no", "nothing", "all",
})
# Citation vocabulary that carries no digits (digit-bearing identifiers such
# as bibcodes, arXiv ids, DOIs and years are caught by the number rule).
# "arXiv returned HTTP 503" names the service that failed, not a paper.
_ABSTENTION_CITATION_WORD_RE = re.compile(
    r"\bet\s+al\b|\bdoi\b|\bbibcode\b|https?://|\bwww\.|"
    r"\barxiv\b(?!\s+(?:api|server|service|endpoint|search|request|query|lookup|"
    r"returned|responded|answered|replied|timed|is|was|did|could|failed|rejected|"
    r"refused|rate)\b)",
    re.IGNORECASE,
)
_OPERATIONAL_UNIT = (
    r"(?:rows?|results?|records?|hits?|match(?:es)?|entr(?:y|ies)|sources?|"
    r"objects?|candidates?|papers?|tables?|datasets?|files?|tools?|calls?|"
    r"quer(?:y|ies)|attempts?|retr(?:y|ies)|tries|times|steps?|iterations?|"
    r"seconds?|secs?|s|minutes?|mins?|ms|hours?|columns?|pages?|items?|"
    r"errors?|warnings?|failures?|timeouts?|requests?|responses?|chunks?|"
    r"batch(?:es)?|characters?|chars?|lines?|bytes?|kb|mb|gb)"
)
# "0 rows", "3 attempts", "30 s", "2-3 retries": bookkeeping, not science.
_OPERATIONAL_COUNT_RE = re.compile(
    rf"(?<![\w.+\-=\u2248~\u00b1/])\d{{1,6}}(?:\s*(?:-|\u2013|to)\s*\d{{1,6}})?\s*{_OPERATIONAL_UNIT}\b",
    re.IGNORECASE,
)
# "HTTP 503", "error 429", "step 2", "TOP 100", "attempt 3".
_OPERATIONAL_LABEL_RE = re.compile(
    r"\b(?P<label>http|status|code|error|errno|exit|step|attempt|retry|try|page|option|"
    r"stage|phase|iteration|top|limit)\s*[:#]?\s*(?P<number>\d{1,6})\b",
    re.IGNORECASE,
)
# Position labels: "step 2" orders the text, it reports nothing.
_ORDINAL_LABELS = frozenset({
    "step", "attempt", "retry", "try", "page", "option", "stage", "phase", "iteration",
})
# Tool-result fields that carry bookkeeping (counts, durations, status codes)
# and fields whose text is a diagnostic message.
_BOOKKEEPING_KEY_RE = re.compile(
    r"count|rows?|results?|found|total|attempt|retr(?:y|ies)|tries|timeout|elapsed|"
    r"duration|seconds|status|code|http|limit|pages?|size|length|returned|match|hits|"
    r"errors?|failures?|calls|(?:^|_)n_|num",
    re.IGNORECASE,
)
# Nouns the platform's own tally of calls can be a count of ("2 tools ran").
_CALL_TALLY_UNITS = frozenset({"tool", "tools", "call", "calls"})
_DIAGNOSTIC_INTEGER_RE = re.compile(r"(?<![\w.])\d{1,6}(?![0-9]|\.\d)")
# A designation the user typed this turn ("XQZW-J9999+9999", "desi_dr1_bao").
_USER_IDENTIFIER_RE = re.compile(
    r"(?<![\w.+\-/:=])[A-Za-z0-9][A-Za-z0-9_+\-./]{2,62}[A-Za-z0-9](?![\w])"
)
_NUMBER_WITH_UNIT_RE = re.compile(
    r"[-+]?\d+(?:\.\d+)?(?:km|mpc|kpc|gpc|pc|mas|mag|sigma|gyr|myr|yr|kev|mev|ev|k|s|m|%)"
    r"(?:[/^\-]|$)",
    re.IGNORECASE,
)
_PARAMETER_LIKE_IDENTIFIER_RE = re.compile(
    r"(?:h_?0|hubble|omega|sigma|s_?8|w_?0|w_?a)|[A-Za-z_]+[-+]?\d*\.\d+$",
    re.IGNORECASE,
)
# An abstention has no evidence, so it cannot adjudicate between results.
_ABSTENTION_VERDICT_RE = re.compile(
    r"\b(?:(?:is|are|was|were|be|been|seems?|appears?|looks?|remains?|proved|proves?|"
    r"turn(?:s|ed)?\s+out)\s+(?:(?:not|clearly|probably|likely|definitely|certainly|"
    r"simply|indeed|very|quite|now|still|also|more|less|most|almost|basically|"
    r"essentially|actually|really|much|far|slightly|significantly)\s+){0,3}"
    r"(?:right|wrong|correct|incorrect|true|false|real|confirmed|ruled\s+out|excluded|"
    r"favou?red|disfavou?red|preferred|refuted|settled|established|robust|flawed|"
    r"biased|underestimated|overestimated|higher|lower|larger|smaller|greater|bigger|"
    r"stronger|weaker|better|worse|consistent|inconsistent|compatible|incompatible|"
    r"discrepant|significant|in\s+tension|evolving|phantom|accelerating)"
    r"|favou?rs?|prefers?|supports?|confirms?|rules?\s+out|ruled\s+out|excludes?|"
    r"refutes?|disproves?|disproved|validates?|vindicates?|vindicated|contradicts?|"
    r"contradicted|beats?|outperforms?|show(?:s|ed)|demonstrate[sd]?|"
    r"establish(?:es|ed)|exceeds?)\b",
    re.IGNORECASE,
)
# Subjects an abstention may judge: the platform, its tools and the request.
_OPERATIONAL_SUBJECT_RE = re.compile(
    r"\b(?:i|we|tools?|quer(?:y|ies)|requests?|search(?:es)?|calls?|inputs?|"
    r"arguments?|keys?|identifiers?|ids?|files?|format|syntax|schema|spelling|urls?|"
    r"paths?|options?|flags?|settings?|config(?:uration)?|releases?|versions?|"
    r"registry|timeouts?|limits?|quota|budget|servers?|services?|archives?|api|"
    r"endpoints?|connection|network|sandbox|steps?|platform|assistant|uploads?|"
    r"tables?|columns?|rows?|parser|names?|code|scripts?|jobs?|nothing|none|no\s+\w+)\b",
    re.IGNORECASE,
)
_MEASUREMENT_CONTEXT_RE = re.compile(
    r"\u03c3|\bsigma\b|\u00b1|\+/-|\bkm\s*/\s*s\b|\bMpc\b|\bGpc\b|\bkpc\b|\bpc\b|"
    r"\bmas\b|\bmag\b|\beV\b|\bredshift\b|\bz\s*[=~\u2248<>]|\bparallax\b|"
    r"\bdistance\b|\bconstraint|\bposterior\b|\bbest[- ]fit\b|\bmeasured\b|"
    r"\bmeasurement\b|\btension\b|\bsignificance\b|\bevidence\s+ratio\b|"
    r"\bBayes\s+factor\b",
    re.IGNORECASE,
)
_SPELLED_SIGNIFICANCE_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten)[\s-]*(?:sigma\b|\u03c3)",
    re.IGNORECASE,
)


def _registered_tool_name_index(extra: Any = None) -> dict[str, str]:
    """compact spelling -> registered tool name.

    Only platform-registered names qualify: a tool name that appears in this
    turn's results is model-chosen (a call to a non-existent tool still gets
    an error entry), so it cannot vouch for itself.
    """
    names: set[str] = set()
    try:
        from app.services.ai_tools import TOOLS

        names.update(
            str(tool.get("name"))
            for tool in TOOLS
            if isinstance(tool, dict) and tool.get("name")
        )
    except Exception as exc:  # fail closed: unknown names are withheld
        logger.warning("Tool registry unavailable for abstention scrub: %s", exc)
    names.update(str(name) for name in (extra or ()) if name)
    return {
        re.sub(r"[^a-z0-9]", "", name.lower()): name
        for name in names
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name)
    }


def _scrub_abstention_tool_list(value: str, index: dict[str, str]) -> tuple[str, bool]:
    """Keep only registered tool names. Returns (clean value, withheld?)."""
    kept: list[str] = []
    withheld = False
    for raw in re.split(r"[,;|/\s]+", str(value or "")):
        token = raw.strip("`'\"()[]{}.:")
        if not token or token.lower() in _ABSTENTION_EMPTY_LIST_TOKENS:
            continue
        name = index.get(re.sub(r"[^a-z0-9]", "", token.lower()))
        if name is None:
            withheld = True
            continue
        if name not in kept:
            kept.append(name)
    if not withheld:
        return str(value or ""), False
    return ", ".join(kept), True


def _model_written_integers(call_input: Any) -> set[int]:
    """Every integer the model put into a call's arguments.

    Numeric values and standalone integers inside strings.  A tool result
    that repeats one of them reports nothing the model did not choose.
    """
    found: set[int] = set()

    def _walk(node: Any, depth: int) -> None:
        if depth > 8 or isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            if node == node and abs(node) < 10_000_000:
                found.add(int(node))
        elif isinstance(node, str):
            found.update(
                int(match.group())
                for match in _DIAGNOSTIC_INTEGER_RE.finditer(node[:4000])
            )
            try:
                found.add(int(float(node.strip())))
            except (ValueError, OverflowError):
                pass
        elif isinstance(node, dict):
            for child in node.values():
                _walk(child, depth + 1)
        elif isinstance(node, (list, tuple, set)):
            for child in node:
                _walk(child, depth + 1)

    _walk(call_input, 0)
    return found


def _turn_tool_entries(tool_results: Any) -> list[tuple[str, Any, dict]]:
    """(tool name, call input, result) for each of this turn's tool results."""
    entries = tool_results if isinstance(tool_results, list) else [tool_results]
    out: list[tuple[str, Any, dict]] = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        result = entry.get("result") if isinstance(entry.get("result"), dict) else None
        name = str(entry.get("tool") or entry.get("name") or "")
        if result is None:
            if name:
                continue
            result = entry
        call_input = [
            entry.get(key)
            for key in ("input", "tool_input", "arguments", "args")
            if entry.get(key) is not None
        ]
        out.append((name, call_input, result))
    return out


def _tool_reported_integers(tool_results: Any) -> set[int]:
    """Bookkeeping integers this turn's tool results report in typed fields.

    A number counts when it is the value of a bookkeeping field (a count, a
    duration, an attempt number, a status code) or the length of a result
    list.  Message text never counts: an error message repeats the
    arguments ("unknown cosmology dataset '73'"), so two throwaway calls
    could plant any number (round-2 review finding 2).  For the same reason
    a number that also appears in that call's own input is dropped, and the
    number of calls is not in this set (see ``_tool_call_tallies``).
    """
    found: set[int] = set()

    def _walk(node: Any, key: str, reported: set[int]) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            if (
                _BOOKKEEPING_KEY_RE.search(key)
                and float(node).is_integer()
                and abs(node) < 10_000_000
            ):
                reported.add(int(node))
        elif isinstance(node, str):
            # A numeric string in a bookkeeping field is still a typed value.
            if _BOOKKEEPING_KEY_RE.search(key) and re.fullmatch(r"\s*\d{1,7}\s*", node):
                reported.add(int(node))
        elif isinstance(node, dict):
            for child_key, child in node.items():
                _walk(child, str(child_key), reported)
        elif isinstance(node, (list, tuple)):
            if _BOOKKEEPING_KEY_RE.search(key) or key in {"data", "items", "tables"}:
                reported.add(len(node))
            for child in node:
                _walk(child, key, reported)

    for _name, call_input, result in _turn_tool_entries(tool_results):
        reported: set[int] = set()
        _walk(result, "", reported)
        found.update(reported - _model_written_integers(call_input))
    return found


def _tool_call_tallies(tool_results: Any) -> set[int]:
    """How many tools ran, failed or came back empty this turn, per tool too.

    The model chooses how many calls it makes, so these numbers vouch only
    for a statement about that number of tools or calls, never for a count
    of results, steps or hits.
    """
    per_tool: dict[str, int] = {}
    total = failed = empty = 0
    for name, _call_input, result in _turn_tool_entries(tool_results):
        total += 1
        per_tool[name] = per_tool.get(name, 0) + 1
        status = str(
            result.get("__tool_status__") or result.get("analysis_status") or ""
        ).upper()
        if status in {"FAILED", "UNAVAILABLE"} or result.get("success") is False:
            failed += 1
        elif status == "EMPTY":
            empty += 1
    return {total, failed, empty, *per_tool.values()} if total else set()


def _user_typed_identifiers(user_text: Any) -> list[str]:
    """Designations in the user's current message, longest first.

    A token with letters and digits that is neither a number with a unit nor
    a parameter with its value.  Repeating one states nothing new: the user
    wrote it this turn.
    """
    identifiers: set[str] = set()
    for match in _USER_IDENTIFIER_RE.finditer(str(user_text or "")):
        token = match.group()
        if not re.search(r"[A-Za-z]", token) or len(re.findall(r"\d", token)) < 1:
            continue
        if _NUMBER_WITH_UNIT_RE.match(token) or _PARAMETER_LIKE_IDENTIFIER_RE.match(token):
            continue
        identifiers.add(token)
    return sorted(identifiers, key=len, reverse=True)


def _mask_supported_bookkeeping(
    text: str,
    tool_results: Any,
    user_text: Any,
    *,
    allow_position_labels: bool,
) -> str:
    """Blank the numbers this turn's evidence accounts for.

    * identifiers the user typed in the current message;
    * a count with an operational unit ("2 attempts", "120 s") when a typed
      field of a tool result of this turn reports that number, "2 tools" /
      "2 calls" when that many ran, failed or came back empty, and
      "0 <unit>" always;
    * "HTTP 503" style labels under the same rule; a position label below
      ten ("step 2") is plain ordering, unless the text talks about a
      measurement (``allow_position_labels`` is then False).
    """
    for identifier in _user_typed_identifiers(user_text):
        text = re.sub(
            rf"(?<![\w.+\-/]){re.escape(identifier)}(?![\w+\-/]|\.\w)", " ", text
        )
    reported = _tool_reported_integers(tool_results)
    tallies = _tool_call_tallies(tool_results)

    def _count(match: "re.Match[str]") -> str:
        numbers = [int(number) for number in re.findall(r"\d+", match.group())]
        unit = re.search(r"[A-Za-z]+$", match.group())
        allowed = reported
        if unit is not None and unit.group().lower() in _CALL_TALLY_UNITS:
            allowed = reported | tallies
        if all(number == 0 or number in allowed for number in numbers):
            return " "
        return match.group()

    def _label(match: "re.Match[str]") -> str:
        number = int(match.group("number"))
        if number in reported or (
            allow_position_labels
            and number < 10
            and match.group("label").lower() in _ORDINAL_LABELS
        ):
            return " "
        return match.group()

    return _OPERATIONAL_LABEL_RE.sub(_label, _OPERATIONAL_COUNT_RE.sub(_count, text))


def _abstention_verdict(text: str) -> bool:
    """Does the text pass judgement on a result, model or measurement?"""
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
        for match in _ABSTENTION_VERDICT_RE.finditer(sentence):
            subject = sentence[max(0, match.start() - 120):match.start()]
            if not _OPERATIONAL_SUBJECT_RE.search(subject):
                return True
    return False


def _abstention_free_text_violation(
    value: str,
    tool_results: Any = None,
    *,
    user_text: Any = None,
) -> str | None:
    """Why a model-written abstention attribute may not be shown, or None.

    The abstention card skips the reply validators, so its free text gets the
    same checks here and is held to a stricter bar: an abstention has no
    measurement to report, so every number must be accounted for by this
    turn's evidence (an identifier the user typed, bookkeeping a tool result
    reports), and any citation or verdict is withheld.
    """
    from app.services.agent_runtime.honesty import (
        _PARAMETER_NAME_RE,
        _normalise_numeric_text,
        _reply_tokens,
    )
    from app.services.claim_validator import (
        extract_claims,
        provenance_citation_violations,
        scientific_conclusion_scope_violations,
    )

    text = _normalise_numeric_text(value)
    if not text.strip():
        return None
    if extract_claims(value) or extract_claims(text):
        return "numeric_claim"
    if _ABSTENTION_CITATION_WORD_RE.search(text):
        return "citation"
    try:
        if provenance_citation_violations(text, tool_results or []):
            return "citation"
        if scientific_conclusion_scope_violations(text, tool_results or []):
            return "scientific_conclusion"
    except Exception as exc:  # fail closed
        logger.warning("Abstention attribute validation failed: %s", exc)
        return "validator_error"
    if _abstention_verdict(text):
        return "scientific_conclusion"
    if _SPELLED_SIGNIFICANCE_RE.search(text):
        return "numeric_claim"
    if not _reply_tokens(text):
        return None
    measurement_talk = bool(
        _MEASUREMENT_CONTEXT_RE.search(text) or _PARAMETER_NAME_RE.search(text)
    )
    accounted_for = _mask_supported_bookkeeping(
        text, tool_results, user_text, allow_position_labels=not measurement_talk
    )
    if _reply_tokens(accounted_for):
        return "numeric_claim"
    return None


def _abstention_attrs_without_numeric_claims(
    attrs: dict,
    *,
    tool_results: Any = None,
    known_tool_names: Any = None,
    user_text: Any = None,
) -> tuple[dict, list[str]]:
    """R2 hard line for the abstention path (audit 2026-07-03, 2026-12).

    The <tools_returned_nothing/> card path skips the claim validator by
    design, but every attribute is MODEL-authored — a fabricated number or
    citation there would ship under the '✓ Honest reply' banner on a
    zero-data turn (Pleiades F1.1 class: rationale="...the distance is
    136.2 pc...").  Free-text attributes that fail the reply checks are
    dropped whole; the tool-list attributes keep only registered tool names.
    The platform-authored card prose renders without what was dropped.  All
    checks are deterministic (no LLM call).

    Returns (scrubbed copy, dropped attribute names).
    """
    clean: dict = {}
    dropped: list[str] = []
    tool_index: dict[str, str] | None = None
    for key, value in (attrs or {}).items():
        if not isinstance(value, str) or not value.strip():
            clean[key] = value
            continue
        if key in _ABSTENTION_TOOL_LIST_KEYS:
            if tool_index is None:
                tool_index = _registered_tool_name_index(known_tool_names)
            kept, withheld = _scrub_abstention_tool_list(value, tool_index)
            if withheld:
                dropped.append(key)
                if not kept:
                    continue
            clean[key] = kept
            continue
        if (
            _abstention_free_text_violation(value, tool_results, user_text=user_text)
            is not None
        ):
            dropped.append(key)
            continue
        clean[key] = value
    return clean, dropped


_ABSTENTION_WITHHELD_NOTE = (
    "_Model-supplied details were withheld: they contained numbers, "
    "citations, or conclusions that no tool produced this turn._"
)


def _render_abstention_card(
    attrs: dict,
    reason: str,
    *,
    tool_results: Any = None,
    user_text: Any = None,
) -> str:
    """F2.3: canonical Markdown card rendered from the abstention tag.
    The model does NOT write this prose — we do, so we control the
    quality and tone.

    ``tool_results`` and ``user_text`` are this turn's evidence for the
    attribute scrub; without them only self-evident bookkeeping is kept.
    """
    # Enforce the docstring at the choke point: attribute text is
    # model-authored, so numeric claims must never reach the card
    # (audit 2026-07-03; callers may pass raw parsed attrs).
    attrs, numeric_attrs_dropped = _abstention_attrs_without_numeric_claims(
        attrs, tool_results=tool_results, user_text=user_text
    )
    failed = str(attrs.get("failed_tools") or "").strip()
    empty = str(attrs.get("empty_tools") or "").strip()
    rationale = str(attrs.get("rationale") or "").strip()
    next_step = str(attrs.get("suggested_next_step") or "").strip()

    header_map = {
        "empty": "✓ Honest reply — tools returned no data",
        "failed": "✓ Honest reply — tools failed to run",
        "mixed": "✓ Honest reply — tools returned no data and some failed",
        "no_tools": "✓ Honest reply — no claims to make",
    }
    header = header_map.get(reason, header_map["no_tools"])

    lines = [f"**{header}**", ""]
    if failed:
        lines.append(f"**Failed tools:** `{failed}`")
    if empty:
        lines.append(f"**Empty tools:** `{empty}`")
    if failed or empty:
        lines.append("")
    if rationale:
        lines.append(f"_{rationale}_")
        lines.append("")
    if next_step:
        lines.append(f"**Suggested next step:** {next_step}")
    if not rationale and not next_step:
        lines.append(
            "No numerical claims are made because no tool produced data "
            "this turn.  Please rephrase your question, provide target "
            "values explicitly, or try the suggested next step above."
        )
    if numeric_attrs_dropped:
        lines.append("")
        lines.append(_ABSTENTION_WITHHELD_NOTE)
    return "\n".join(lines)


def _sanitize_tools_returned_nothing(
    reply: str,
    *,
    tool_results: Any = None,
    user_text: Any = None,
) -> str:
    text = _strip_internal_markup(str(reply or ""))
    if not _has_abstention_tag(text):
        return text

    # Read attributes from the tag itself (quote-aware), then give the
    # model-written values the same scrub as the abstention card: this prose
    # replaces the reply after the tag was found, so nothing re-validates it.
    raw_attrs: dict[str, str] = {}
    for opener in re.finditer(r"<(?:tools_returned_nothing|toolsreturnednothing)", text):
        tag_end, _closed = _abstention_tag_end(text, opener.end())
        for match in _ATTR_RE.finditer(text[opener.end():tag_end]):
            key = _normalize_abstention_attr_key(match.group(1))
            value = match.group(2) if match.group(2) is not None else match.group(3) or ""
            raw_attrs.setdefault(key, value.strip())
    for attr, key in (
        ("failed_?tools?", "failed_tools"),
        ("rationale", "rationale"),
        ("suggested_?next_?step", "suggested_next_step"),
    ):
        if key in raw_attrs:
            continue
        match = re.search(attr + r"\s*=\s*[\"']([^\"']*)[\"']", text, re.I)
        if match:
            raw_attrs[key] = match.group(1)
    safe_attrs, dropped_attrs = _abstention_attrs_without_numeric_claims(
        raw_attrs, tool_results=tool_results, user_text=user_text
    )
    if dropped_attrs:
        logger.warning(
            "Embedded abstention tag carried unverifiable detail in %s; withheld",
            dropped_attrs,
        )
    failed = str(safe_attrs.get("failed_tools") or "")
    rationale = str(safe_attrs.get("rationale") or "")
    next_step = str(safe_attrs.get("suggested_next_step") or "")

    def _user_safe_detail(value: str) -> str:
        safe = str(value or "")
        replacements = {
            "extract_literature_tables": "table extraction",
            "extractliteraturetables": "table extraction",
            "search_literature": "literature search",
            "searchliterature": "literature search",
            "read_arxiv_paper": "paper reader",
            "readarxivpaper": "paper reader",
            "fit_line_lfr": "line-relation fitting",
            "fitlinelfr": "line-relation fitting",
            "line_measurements": "line measurements",
            "linemeasurements": "line measurements",
            "run_python": "analysis-code execution",
            "runpython": "analysis-code execution",
        }
        for needle, replacement in replacements.items():
            safe = re.sub(re.escape(needle), replacement, safe, flags=re.I)
        safe = re.sub(r"\bfailedtools\b", "failed steps", safe, flags=re.I)
        safe = re.sub(r"\bemptytools\b", "empty steps", safe, flags=re.I)
        safe = re.sub(r"\bsuggestednext_?step\b", "suggested next step", safe, flags=re.I)
        safe = re.sub(r"</?tools_?returned_?nothing[^>]*>", "", safe, flags=re.I)
        safe = re.sub(r"[<>]", " ", safe)
        return re.sub(r"\s+", " ", safe).strip()

    failed = _user_safe_detail(failed)
    rationale = _user_safe_detail(rationale)
    next_step = _user_safe_detail(next_step)

    parts = [
        "I could not complete the requested analysis with the data steps that succeeded this turn."
    ]
    if rationale:
        parts.append(rationale)
    if failed:
        parts.append(f"Unavailable or failed data step(s): {failed}.")
    if next_step:
        parts.append(f"Suggested next step: {next_step}")
    parts.append(
        "I am not reporting unsupported numerical conclusions because the required tool-backed data were not available."
    )
    return "\n\n".join(parts)
