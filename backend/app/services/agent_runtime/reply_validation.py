"""Reply checks shared by the single-agent and merged-response paths.

The two entry points preserve their existing gate order and recovery policy.
They do not execute research tools, export reports, or choose when to finalize.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.services.agent_runtime.prompt_routing import (
    _unsupported_cosmology_anchor_numeric_comparison,
)
from app.services.agent_runtime.summaries import (
    _cosmology_tool_grounded_summary,
    _line_lfr_tool_grounded_summary,
    _research_tool_grounded_summary,
    _statistics_tool_grounded_summary,
    _tool_grounded_summary,
)
from app.services.agent_runtime.validation_summary import MergedGateState

if TYPE_CHECKING:
    from app.services.claim_validator import Claim, CitationViolation, ValidationResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SingleReplyValidation:
    reply: str
    claim_gate_ran: bool
    gate_skip_reason: str | None


@dataclass(frozen=True)
class ReplyCandidateChecks:
    numeric: ValidationResult
    zero_data: list[Claim]
    citations: list[CitationViolation]
    unsupported_narrative: list[CitationViolation]


# These are the two existing evaluation orders, not configurable policies.
# Citation checks emit metrics, so neither eager checks nor reordering is safe.
_CANDIDATE_CHECK_ORDER = {
    "rewrite": ("numeric", "zero_data", "citations", "unsupported_narrative"),
    "merged": ("zero_data", "unsupported_narrative", "citations", "numeric"),
}


def _check_reply_candidate(
    reply: str,
    tool_results: list[dict],
    *,
    phase: Literal["rewrite", "merged"],
) -> ReplyCandidateChecks:
    from app.services import claim_validator

    checks = {
        "numeric": claim_validator.validate_claims,
        "zero_data": claim_validator.zero_data_but_quantitative,
        "citations": claim_validator.provenance_citation_violations,
        "unsupported_narrative": claim_validator.unsupported_literature_narrative_violations,
    }
    results = {
        name: checks[name](reply, tool_results)
        for name in _CANDIDATE_CHECK_ORDER[phase]
    }
    return ReplyCandidateChecks(**results)


@dataclass(frozen=True)
class ScientificConclusionCheck:
    reply: str
    violations: list[CitationViolation]
    error: Exception | None = None


_CONCLUSION_ERROR_REPLY = {
    "reply": (
        "Scientific-conclusion validation failed, so no qualitative "
        "scientific conclusion is cleared for display. Review the current "
        "tool evidence and rerun the validation step."
    ),
    "loop_deadline": (
        "The agent loop timed out and scientific-conclusion "
        "validation could not complete. No scientific conclusion "
        "is cleared for display; review the tool cards and rerun."
    ),
    "workflow_timeout": (
        "The workflow timed out and scientific-conclusion "
        "validation could not complete. No scientific conclusion "
        "is cleared for display; review the tool cards and rerun."
    ),
}


def check_scientific_conclusion(
    reply: str,
    tool_results: list[dict],
    *,
    boundary: Literal["reply", "loop_deadline", "workflow_timeout"] = "reply",
) -> ScientificConclusionCheck:
    """Run the same final check at each existing publication boundary."""
    try:
        from app.services.claim_validator import enforce_scientific_conclusion_gate

        checked_reply, violations = enforce_scientific_conclusion_gate(
            reply, tool_results
        )
        return ScientificConclusionCheck(checked_reply, violations)
    except Exception as exc:
        return ScientificConclusionCheck(_CONCLUSION_ERROR_REPLY[boundary], [], exc)


async def validate_single_reply(
    clean_reply: str,
    *,
    all_tool_results: list[dict],
    latest_user_text: str,
    skip_claim_gate_for_meta: bool,
    working_messages: list[dict],
    text_parts: list[str],
    agent_name: str,
    fabrication_stats: dict,
    regenerate: Callable[[list[dict]], Awaitable[dict]],
    on_gate: Callable[..., Awaitable[None]],
) -> SingleReplyValidation:
    """Check a single-agent reply, preserving its existing recovery attempts.

    The message history, draft history, and fabrication counters are the
    caller's existing per-turn objects; gate events observe updates immediately.
    """
    # The tool-inventory bypass exists so describing the real tool schema
    # (tool names, parameter defaults, counts) is not false-flagged by the
    # numeric/citation gate.  But it must NOT become a phrasing-conditioned
    # escape hatch: a prompt like "what tools are available, and what is the
    # Planck H0?" matches the inventory markers yet the reply can still ship
    # a fabricated scientific number / citation.  So only honor the skip when
    # the reply does not trip the load-bearing hard gates (zero-data
    # quantitative block + blocking citation violations); otherwise run the
    # full gate regardless of how the prompt was phrased.
    #
    # Audit 2026-07-03: the re-check above was ASYMMETRIC — on a data-bearing
    # turn zero_data_but_quantitative returns [] (the turn is not empty) and
    # the citation check ignores bare numbers, so "which tools ... also run
    # the chain and report the constraints" skipped validate_claims entirely
    # and a fabricated number could ship.  The skip is now only honored on
    # turns with NO claimable tool data (pure inventory answers); any turn
    # where a tool produced real payload runs the full gate stack.
    skip_gate = skip_claim_gate_for_meta
    if skip_gate and clean_reply.strip():
        from app.services.claim_validator import (
            is_empty_turn as _iet_meta,
            zero_data_but_quantitative as _zdq_meta,
            provenance_citation_violations as _pcv_meta,
            citation_violations_should_block as _cvsb_meta,
        )
        if (
            not _iet_meta(all_tool_results)
            or _zdq_meta(clean_reply, all_tool_results)
            or _cvsb_meta(_pcv_meta(clean_reply, all_tool_results))
        ):
            skip_gate = False
    if clean_reply.strip() and not skip_gate:
        from app.services.claim_validator import (
            validate_claims,
            build_regeneration_prompt,
            build_english_regeneration_prompt,
            build_zero_data_qualitative_regeneration_prompt,
            blocked_reply_with_narrative,
            attach_draft_to_banner,
            zero_data_but_quantitative,
            is_empty_turn,
            literature_prior_violations,
            reply_contains_cjk,
            provenance_citation_violations,
            citation_violations_should_block,
            blocked_citation_reply_text,
            limited_citation_reply_text,
            unsupported_literature_narrative_violations,
            blocked_unsupported_narrative_reply_text,
            # Stage 6 P0c-C: second-pass hard barrier
            unclassified_literature_violations,
            blocked_unclassified_literature_reply_text,
            # M6: methodology cross-check (Bayesian / demagnify count)
            methodology_consistency_violations,
        )

        # F1.4: zero-data hard block.  If every tool call this turn was
        # failed / empty / errored but the reply still makes numeric
        # claims, short-circuit to the block path.  Pleiades case: AI
        # wrote "776 stars, 7.353 ± 0.001 mas" after run_adql returned
        # 0 rows and run_python crashed — the regen loop would have
        # laundered the claim by rewriting with different phrasing.
        # X (PART X plan D): force replies to English. Any final reply containing
        # CJK / Japanese / Korean / full-width punctuation (threshold: 3 characters)
        # is hard-blocked immediately. This is the highest-priority branch — because
        # downstream zero-hallucination gate regexes are almost entirely English,
        # Chinese prose bypasses all claim extraction. The prompt already instructs
        # the AI that "reply must be English"; this is the hard-constraint safety net.
        cjk_detected = reply_contains_cjk(clean_reply)
        if cjk_detected:
            _cjk_draft = clean_reply
            try:
                from app.observability.metrics import record_counter
                record_counter(
                    "fabrication_blocked_total",
                    1.0,
                    agent=agent_name,
                    reason="non_english_reply",
                )
            except Exception:
                pass
            # PART X plan D (revised): instead of hard-blocking a non-English
            # draft outright, attempt one English regeneration that preserves
            # every number and citation.  Only fall back to the hard block if
            # the rewrite fails or is still non-English.  Keeps non-English
            # prompts useful while preserving the English-only contract the
            # downstream zero-fabrication regex gate depends on.
            english_retry = ""
            try:
                english_messages = list(working_messages) + [
                    {"role": "assistant", "content": clean_reply},
                    {"role": "user", "content": build_english_regeneration_prompt()},
                ]
                english_regen = await regenerate(english_messages)
                english_retry = str(english_regen.get("content", "") or "").strip()
            except Exception as exc:
                logger.warning("English regeneration failed: %s", exc)
            if english_retry and not reply_contains_cjk(english_retry):
                clean_reply = english_retry
                cjk_detected = False
                fabrication_stats["regenerations"] += 1
                logger.info(
                    "Non-English reply from %s recovered via one English "
                    "regeneration",
                    agent_name,
                )
                await on_gate(
                    "cjk_filter", "regenerated", reason="non_english_reply",
                    draft=_cjk_draft, final=clean_reply,
                )
            else:
                logger.error(
                    "Non-English reply from %s — hard-blocking after failed "
                    "English regeneration (CJK / full-width characters "
                    "detected; platform contract requires English-only)",
                    agent_name,
                )
                clean_reply = (
                    "⚠ Reply blocked by platform policy: the assistant's final "
                    "reply must be in standard English.  Non-English characters "
                    "(Chinese / Japanese / Korean / full-width) were detected "
                    "in the draft reply.\n\n"
                    "This is a one-time notice; the assistant will regenerate "
                    "in English on the next turn.  If you prefer a different "
                    "language, please use an external translator — this is a "
                    "research-tool platform and English is the working "
                    "language for citation integrity (the zero-fabrication "
                    "numeric-claim gate only ships English regex patterns)."
                )
                fabrication_stats["blocked"] = True
                await on_gate(
                    "cjk_filter", "blocked", reason="non_english_reply",
                    draft=_cjk_draft, final=clean_reply,
                )

        zero_data_claims = [] if cjk_detected else zero_data_but_quantitative(clean_reply, all_tool_results)
        if zero_data_claims:
            _zd_draft = clean_reply
            try:
                from app.observability.metrics import record_counter
                record_counter(
                    "zero_data_but_claims_total",
                    1.0,
                    agent=agent_name,
                    claim_count=str(len(zero_data_claims)),
                )
            except Exception:
                pass
            logger.error(
                "Zero-data turn with %d quantitative claim(s) from %s — "
                "hard-blocking: %s",
                len(zero_data_claims), agent_name,
                [c.label for c in zero_data_claims],
            )
            validation = validate_claims(clean_reply, all_tool_results)
            qualitative_rewrite = ""
            if validation.uncited:
                # PART AH: zero-data turns can still answer methodological
                # questions qualitatively.  Try one text-only rewrite that
                # strips every unsupported number instead of immediately
                # replacing the whole answer with a withheld block.
                rewrite_messages = list(working_messages) + [
                    {"role": "assistant", "content": clean_reply},
                    {
                        "role": "user",
                        "content": build_zero_data_qualitative_regeneration_prompt(validation),
                    },
                ]
                try:
                    regen = await regenerate(rewrite_messages)
                    qualitative_rewrite = str(regen.get("content", "") or "").strip()
                except Exception as exc:
                    logger.warning("Zero-data qualitative rewrite failed: %s", exc)

            if qualitative_rewrite:
                rewrite_checks = _check_reply_candidate(
                    qualitative_rewrite, all_tool_results, phase="rewrite"
                )
                rewrite_validation = rewrite_checks.numeric
                rewrite_zero_data_claims = rewrite_checks.zero_data
                rewrite_citation_violations = rewrite_checks.citations
                rewrite_unsupported_narrative = rewrite_checks.unsupported_narrative
                if (
                    rewrite_validation.ok
                    and not rewrite_zero_data_claims
                    and not citation_violations_should_block(rewrite_citation_violations)
                    and not rewrite_unsupported_narrative
                ):
                    clean_reply = qualitative_rewrite
                    fabrication_stats["regenerations"] += 1
                    try:
                        from app.observability.metrics import record_counter
                        record_counter(
                            "zero_data_qualitative_rewrite_total",
                            1.0,
                            agent=agent_name,
                        )
                    except Exception:
                        pass
                    await on_gate(
                        "zero_data", "regenerated", reason="qualitative_rewrite",
                        claims=zero_data_claims, universe_size=validation.universe_size,
                        draft=_zd_draft, final=clean_reply,
                    )
                elif rewrite_citation_violations and citation_violations_should_block(rewrite_citation_violations):
                    # Stage 6 P0a follow-up: preserve AI's rewrite narrative
                    # (banner-only behavior dropped the draft entirely)
                    clean_reply = attach_draft_to_banner(
                        blocked_citation_reply_text(rewrite_citation_violations),
                        qualitative_rewrite,
                    )
                    fabrication_stats["blocked"] = True
                    await on_gate(
                        "zero_data", "blocked", reason="rewrite_citation",
                        claims=zero_data_claims, violations=rewrite_citation_violations,
                        universe_size=validation.universe_size,
                        draft=_zd_draft, final=clean_reply,
                    )
                elif rewrite_unsupported_narrative:
                    # Stage 6 P0a follow-up: preserve AI's rewrite narrative
                    clean_reply = attach_draft_to_banner(
                        blocked_unsupported_narrative_reply_text(rewrite_unsupported_narrative),
                        qualitative_rewrite,
                    )
                    fabrication_stats["blocked"] = True
                    await on_gate(
                        "zero_data", "blocked", reason="rewrite_narrative",
                        claims=zero_data_claims, violations=rewrite_unsupported_narrative,
                        universe_size=validation.universe_size,
                        draft=_zd_draft, final=clean_reply,
                    )
                else:
                    # Stage 6 P0: preserve AI's qualitative rewrite narrative
                    clean_reply = blocked_reply_with_narrative(
                        rewrite_validation, qualitative_rewrite,
                    )
                    fabrication_stats["blocked"] = True
                    await on_gate(
                        "zero_data", "blocked", reason="rewrite_residual",
                        claims=(rewrite_validation.uncited or rewrite_zero_data_claims or zero_data_claims),
                        universe_size=rewrite_validation.universe_size,
                        draft=_zd_draft, final=clean_reply,
                    )
            else:
                # Stage 6 P0: preserve AI's original reply narrative
                clean_reply = blocked_reply_with_narrative(validation, clean_reply)
                fabrication_stats["blocked"] = True
                await on_gate(
                    "zero_data", "blocked", reason="no_rewrite",
                    claims=(validation.uncited or zero_data_claims),
                    universe_size=validation.universe_size,
                    draft=_zd_draft, final=clean_reply,
                )
            try:
                from app.observability.metrics import record_counter
                if fabrication_stats["blocked"]:
                    record_counter(
                        "fabrication_blocked_total",
                        1.0,
                        agent=agent_name,
                        reason="zero_data",
                    )
            except Exception:
                pass

        elif (
            unsupported_narrative_claims := unsupported_literature_narrative_violations(
                clean_reply, all_tool_results
            )
        ):
            logger.error(
                "Unsupported narrative gate BLOCKED reply from %s (%d violations)",
                agent_name,
                len(unsupported_narrative_claims),
            )
            _un_draft = clean_reply
            tool_grounded_summary = (
                _research_tool_grounded_summary(all_tool_results)
                or _line_lfr_tool_grounded_summary(all_tool_results)
                or _statistics_tool_grounded_summary(all_tool_results)
                or _cosmology_tool_grounded_summary(all_tool_results, latest_user_text)
            )
            if tool_grounded_summary:
                summary_validation = validate_claims(tool_grounded_summary, all_tool_results)
                summary_citation_violations = provenance_citation_violations(
                    tool_grounded_summary, all_tool_results,
                )
                summary_unsupported = unsupported_literature_narrative_violations(
                    tool_grounded_summary, all_tool_results,
                )
                if (
                    summary_validation.ok
                    and not citation_violations_should_block(summary_citation_violations)
                    and not summary_unsupported
                ):
                    clean_reply = tool_grounded_summary
                    fabrication_stats["regenerations"] += 1
                    try:
                        from app.observability.metrics import record_counter
                        record_counter(
                            "tool_grounded_regeneration_total",
                            1.0,
                            agent=agent_name,
                            reason="unsupported_narrative",
                        )
                    except Exception:
                        pass
                    await on_gate(
                        "unsupported_narrative", "downgraded_summary",
                        violations=unsupported_narrative_claims,
                        draft=_un_draft, final=clean_reply,
                    )
                else:
                    # Stage 6 P0a follow-up: preserve AI's reply narrative
                    clean_reply = attach_draft_to_banner(
                        blocked_unsupported_narrative_reply_text(unsupported_narrative_claims),
                        clean_reply,
                    )
                    fabrication_stats["blocked"] = True
                    await on_gate(
                        "unsupported_narrative", "blocked", reason="summary_failed",
                        violations=unsupported_narrative_claims,
                        draft=_un_draft, final=clean_reply,
                    )
            else:
                # Stage 6 P0a follow-up: preserve AI's reply narrative
                clean_reply = attach_draft_to_banner(
                    blocked_unsupported_narrative_reply_text(unsupported_narrative_claims),
                    clean_reply,
                )
                fabrication_stats["blocked"] = True
                await on_gate(
                    "unsupported_narrative", "blocked", reason="no_summary",
                    violations=unsupported_narrative_claims,
                    draft=_un_draft, final=clean_reply,
                )

        elif (
            unclassified_claims := unclassified_literature_violations(
                clean_reply, all_tool_results
            )
        ):
            # Stage 6 P0c-C (2026-05-19): hard barrier. The LLM must first call
            # classify_literature_relevance before citing a search_literature paper
            # in the narrative. If it didn't call it / cited an Off-topic paper,
            # the whole section is blocked with a banner and the draft is preserved.
            logger.error(
                "Unclassified literature gate BLOCKED reply from %s (%d violations)",
                agent_name, len(unclassified_claims),
            )
            _uc_draft = clean_reply
            clean_reply = attach_draft_to_banner(
                blocked_unclassified_literature_reply_text(unclassified_claims),
                clean_reply,
            )
            fabrication_stats["blocked"] = True
            try:
                from app.observability.metrics import record_counter
                record_counter(
                    "fabrication_blocked_total",
                    1.0,
                    agent=agent_name,
                    reason="unclassified_literature",
                )
            except Exception:
                pass
            await on_gate(
                "unclassified_literature", "blocked",
                violations=unclassified_claims,
                draft=_uc_draft, final=clean_reply,
            )

        elif literature_prior_violations(clean_reply, all_tool_results):
            # W1 (PART W): hard literature-prior block. Looser than
            # zero_data_but_quantitative — here tool_results contain data, but
            # the claim is a quantity like age/mass/distance that requires a
            # dedicated measurement tool. If that tool wasn't run this turn,
            # the block fires to prevent the regen loop from laundering the
            # number with a coincidentally matching universe value (Pleiades
            # "~100 Myr" scenario).
            lit_prior_claims = literature_prior_violations(
                clean_reply, all_tool_results
            )
            try:
                from app.observability.metrics import record_counter
                record_counter(
                    "fabrication_blocked_total",
                    1.0,
                    agent=agent_name,
                    reason="literature_prior",
                )
            except Exception:
                pass
            logger.error(
                "Literature-prior turn with %d claim(s) from %s — "
                "hard-blocking (labels: %s, tools_run this turn: %s)",
                len(lit_prior_claims), agent_name,
                [c.label for c in lit_prior_claims],
                sorted({
                    r["tool"] for r in all_tool_results
                    if isinstance(r, dict) and "tool" in r
                }),
            )
            validation = validate_claims(clean_reply, all_tool_results)
            # Stage 6 P0: keep AI's reply narrative; banner + extra note still
            # appear on top, narrative (with unverified numbers redacted) below.
            _original_reply_lit_anchor = clean_reply
            clean_reply = blocked_reply_with_narrative(
                validation, _original_reply_lit_anchor,
            )
            # Insert the literature-anchor guidance right after the banner,
            # before the "---" divider that precedes the narrative.
            _divider = "\n\n---\n\n"
            _additional_note = (
                "\n\nAdditional note: your claims matched the pattern of "
                "citing a textbook literature value (age / mass / distance) "
                "without running a corresponding measurement tool this turn. "
                "If you want to cite a literature value, run a literature "
                "search first so the citation is present in this turn. If "
                "you want to measure it, run the corresponding measurement "
                "workflow explicitly."
            )
            if _divider in clean_reply:
                _banner_part, _narrative_part = clean_reply.split(_divider, 1)
                clean_reply = _banner_part + _additional_note + _divider + _narrative_part
            else:
                clean_reply = clean_reply + _additional_note
            fabrication_stats["blocked"] = True
            await on_gate(
                "literature_prior", "blocked",
                claims=lit_prior_claims, universe_size=validation.universe_size,
                draft=_original_reply_lit_anchor, final=clean_reply,
            )

        elif _unsupported_cosmology_anchor_numeric_comparison(clean_reply, all_tool_results):
            logger.error(
                "Unsupported cosmology anchor comparison from %s — replacing with grounded summary",
                agent_name,
            )
            _ca_draft = clean_reply
            tool_grounded_summary = (
                _research_tool_grounded_summary(all_tool_results)
                or _line_lfr_tool_grounded_summary(all_tool_results)
                or _cosmology_tool_grounded_summary(all_tool_results, latest_user_text)
            )
            if tool_grounded_summary:
                summary_validation = validate_claims(tool_grounded_summary, all_tool_results)
                summary_citation_violations = provenance_citation_violations(
                    tool_grounded_summary,
                    all_tool_results,
                )
                if (
                    summary_validation.ok
                    and not citation_violations_should_block(summary_citation_violations)
                    and not _unsupported_cosmology_anchor_numeric_comparison(
                        tool_grounded_summary,
                        all_tool_results,
                    )
                ):
                    clean_reply = tool_grounded_summary
                    fabrication_stats["regenerations"] += 1
                    try:
                        from app.observability.metrics import record_counter
                        record_counter(
                            "tool_grounded_regeneration_total",
                            1.0,
                            agent=agent_name,
                            reason="unsupported_cosmology_anchor",
                        )
                    except Exception:
                        pass
                    await on_gate(
                        "cosmology_anchor", "downgraded_summary",
                        draft=_ca_draft, final=clean_reply,
                    )
                else:
                    # Stage 6 P0: preserve tool_grounded_summary narrative
                    clean_reply = blocked_reply_with_narrative(
                        summary_validation, tool_grounded_summary,
                    )
                    fabrication_stats["blocked"] = True
                    await on_gate(
                        "cosmology_anchor", "blocked", reason="summary_failed",
                        claims=summary_validation.uncited,
                        universe_size=summary_validation.universe_size,
                        draft=_ca_draft, final=clean_reply,
                    )
            else:
                validation = validate_claims(clean_reply, all_tool_results)
                # Stage 6 P0: preserve AI's original reply narrative
                clean_reply = blocked_reply_with_narrative(validation, clean_reply)
                fabrication_stats["blocked"] = True
                await on_gate(
                    "cosmology_anchor", "blocked", reason="no_summary",
                    claims=validation.uncited, universe_size=validation.universe_size,
                    draft=_ca_draft, final=clean_reply,
                )

        elif True:
            citation_violations = provenance_citation_violations(clean_reply, all_tool_results)
            # M6 + PART AB: methodology mismatches (Bayesian promised but
            # OLS ran, demagnify count claimed > actual) gate the reply
            # the same way citation violations do, but render through a
            # DIFFERENT blocked-reply text (`blocked_methodology_reply_text`)
            # so the user gets the right fix instruction. Pre-PART-AB the
            # method violations were rendered through the citation text,
            # which told the user to "re-run the archive query" — that's
            # the wrong fix for a methodology mismatch (no archive query
            # makes the word "Bayesian" appear in tool_results).
            method_violations = methodology_consistency_violations(
                clean_reply, all_tool_results,
            )
            all_violations = list(citation_violations) + list(method_violations)
            if all_violations and citation_violations_should_block(all_violations):
                logger.error(
                    "Citation/methodology gate BLOCKED reply from %s "
                    "(citation=%d, method=%d)",
                    agent_name,
                    len(citation_violations),
                    len(method_violations),
                )
                _cm_draft = clean_reply
                tool_grounded_summary = (
                    _research_tool_grounded_summary(all_tool_results)
                    or _line_lfr_tool_grounded_summary(all_tool_results)
                    or _statistics_tool_grounded_summary(all_tool_results)
                    or _cosmology_tool_grounded_summary(all_tool_results, latest_user_text)
                )
                recovered_with_summary = False
                if tool_grounded_summary:
                    summary_validation = validate_claims(tool_grounded_summary, all_tool_results)
                    summary_citation_violations = provenance_citation_violations(
                        tool_grounded_summary,
                        all_tool_results,
                    )
                    summary_method_violations = methodology_consistency_violations(
                        tool_grounded_summary,
                        all_tool_results,
                    )
                    summary_violations = list(summary_citation_violations) + list(summary_method_violations)
                    if (
                        summary_validation.ok
                        and not citation_violations_should_block(summary_violations)
                    ):
                        clean_reply = tool_grounded_summary
                        recovered_with_summary = True
                        fabrication_stats["regenerations"] += 1
                        try:
                            from app.observability.metrics import record_counter
                            record_counter(
                                "tool_grounded_regeneration_total",
                                1.0,
                                agent=agent_name,
                                reason="citation_methodology",
                            )
                        except Exception:
                            pass
                        await on_gate(
                            "citation_methodology", "downgraded_summary",
                            violations=all_violations,
                            draft=_cm_draft, final=clean_reply,
                        )

                if not recovered_with_summary:
                    annotations: list[str] = []
                    if citation_violations:
                        annotations.append(limited_citation_reply_text(citation_violations))
                    if method_violations:
                        from app.services.claim_validator import (
                            limited_methodology_reply_text,
                        )
                        annotations.append(limited_methodology_reply_text(method_violations))

                    # PART AG C1 — annotate-and-attach mode (replaces the
                    # earlier withhold-all behaviour).
                    #
                    # R2.4 M6 audit caught the earlier path erasing 11 of 12
                    # visible tool cards: the model wrote a long correct
                    # prose with Python output, dataframe loads, fit_line_lfr
                    # numbers, then mentioned "Bothwell 2013" on a single line
                    # without a tool_result → guard tripped → entire reply
                    # replaced by "Reply withheld" → user lost the whole
                    # session's worth of work for one inline citation slip.
                    #
                    # Prefer a grounded deterministic summary when available.
                    # If there is no safe summary, keep the original prose and
                    # APPEND a footer with provenance violations so tool cards
                    # and real analysis remain visible.
                    if clean_reply.strip():
                        annotation_block = (
                            "\n\n---\n\n"
                            "## ⚠ Limited answer: provenance gaps\n\n"
                            "The supported parts of the answer remain visible, but "
                            "the platform's provenance gate flagged specific claims "
                            "that this turn's tool results did not support. Treat "
                            "only the flagged items as "
                            "**NOT verified** and re-run the relevant tools before "
                            "quoting any of them in a paper.\n\n"
                            + "\n\n---\n\n".join(annotations)
                        )
                        clean_reply = clean_reply.rstrip() + annotation_block
                    else:
                        # Empty prose — rare but possible (e.g. the LLM
                        # returned only tool_use blocks). Fall back to the
                        # previous withhold-only message so the user has
                        # something to read.
                        clean_reply = "\n\n---\n\n".join(annotations)
                    fabrication_stats["limited"] = True
                    await on_gate(
                        "citation_methodology", "annotated_limited",
                        violations=all_violations,
                        draft=_cm_draft, final=clean_reply,
                    )

            if not fabrication_stats["blocked"]:
                _nc_draft = clean_reply
                _nc_regen_before = fabrication_stats["regenerations"]
                _nc_summary_used = False
                _nc_regen_call_failed = False
                _nc_block_reason = "regen_exhausted"
                for attempt in range(2):
                    validation = validate_claims(clean_reply, all_tool_results)
                    if validation.ok:
                        break
                    fabrication_stats["pass"] = attempt + 1
                    fabrication_stats["regenerations"] += 1
                    try:
                        from app.observability.metrics import record_counter
                        record_counter(
                            "fabrication_detected_total",
                            1.0,
                            agent=agent_name,
                            attempt=str(attempt + 1),
                        )
                    except Exception:
                        pass
                    logger.warning(
                        "Fabrication detected in %s reply (attempt %d): %d uncited claim(s): %s",
                        agent_name, attempt + 1, len(validation.uncited),
                        [c.label for c in validation.uncited],
                    )
                    # Push the correction as a follow-up user message; no tools.
                    working_messages.append({
                        "role": "assistant",
                        "content": clean_reply,
                    })
                    working_messages.append({
                        "role": "user",
                        "content": build_regeneration_prompt(validation),
                    })
                    try:
                        regen = await regenerate(working_messages)
                        regenerated = str(regen.get("content", "") or "").strip()
                    except Exception as exc:
                        logger.warning("Regeneration call failed: %s", exc)
                        _nc_regen_call_failed = True
                        break
                    if not regenerated:
                        _nc_regen_call_failed = True
                        break
                    clean_reply = regenerated
                    text_parts.append("\n[regenerated]\n" + regenerated)
                # Fail CLOSED (audit 2026-07-03).  Reaching here with a not-ok
                # last validation means either the two regen attempts did not
                # cure it (loop exhausted; the second rewrite was never
                # validated in-loop) or the regen call raised / returned empty
                # (`break` above).  The break paths previously shipped the
                # KNOWN-uncited draft unmarked, with only a telemetry event
                # (`regen_failed_shipped`) — a transient provider 429/timeout
                # turned the flagship gate off.  Now every exit re-validates
                # and blocks exactly like the regen-exhausted case.
                if not validation.ok:
                    if _nc_regen_call_failed:
                        _nc_block_reason = "regen_call_failed"
                    validation = validate_claims(clean_reply, all_tool_results)
                    if not validation.ok:
                        tool_grounded_summary = (
                            _research_tool_grounded_summary(all_tool_results)
                            or _line_lfr_tool_grounded_summary(all_tool_results)
                            or _statistics_tool_grounded_summary(all_tool_results)
                            or _cosmology_tool_grounded_summary(all_tool_results, latest_user_text)
                        )
                        if tool_grounded_summary:
                            summary_validation = validate_claims(
                                tool_grounded_summary, all_tool_results,
                            )
                            if summary_validation.ok:
                                clean_reply = tool_grounded_summary
                                validation = summary_validation
                                fabrication_stats["regenerations"] += 1
                                _nc_summary_used = True
                                try:
                                    from app.observability.metrics import record_counter
                                    record_counter(
                                        "tool_grounded_regeneration_total",
                                        1.0,
                                        agent=agent_name,
                                        reason=_nc_block_reason,
                                    )
                                except Exception:
                                    pass
                        if not validation.ok:
                            try:
                                from app.observability.metrics import record_counter
                                record_counter("fabrication_blocked_total", 1.0, agent=agent_name, reason=_nc_block_reason)
                            except Exception:
                                pass
                            logger.error(
                                "Fabrication gate BLOCKED reply from %s (%d uncited, %s)",
                                agent_name, len(validation.uncited), _nc_block_reason,
                            )
                            # Stage 6 P0: keep AI's regen-exhausted narrative
                            # so the user sees methodology / caveats, not just
                            # the banner. Uncited numbers are redacted in-place.
                            clean_reply = blocked_reply_with_narrative(
                                validation, clean_reply,
                            )
                            fabrication_stats["blocked"] = True
                if fabrication_stats["blocked"]:
                    await on_gate(
                        "numeric_claims", "blocked", reason=_nc_block_reason,
                        claims=validation.uncited, universe_size=validation.universe_size,
                        draft=_nc_draft, final=clean_reply,
                    )
                elif _nc_summary_used:
                    await on_gate(
                        "numeric_claims", "downgraded_summary", reason=_nc_block_reason,
                        draft=_nc_draft, final=clean_reply,
                    )
                elif fabrication_stats["regenerations"] > _nc_regen_before:
                    # `validation` is ok on every path that reaches here
                    # un-blocked (the fail-closed re-validation above blocks
                    # all not-ok exits, including regen call failures that
                    # previously shipped the draft as `regen_failed_shipped`).
                    await on_gate(
                        "numeric_claims", "regenerated_clean",
                        universe_size=validation.universe_size,
                        draft=_nc_draft, final=clean_reply,
                    )
                if fabrication_stats["regenerations"]:
                    try:
                        from app.observability.metrics import record_counter
                        record_counter(
                            "reply_regeneration_total", float(fabrication_stats["regenerations"]),
                            agent=agent_name,
                        )
                    except Exception:
                        pass
        # F1.2: track whether this turn ran the claim gate so the
        # fallback-synthesis branch below knows to apply it too.
        _claim_gate_ran = True
        _gate_skip_reason: str | None = None
    else:
        _claim_gate_ran = False
        # Honest label for the validation_summary: the gate stack was
        # skipped either because the reply was a pure tool-inventory meta
        # answer, or because the model returned no text at all (the
        # fallback-synthesis branch below still validates what it ships).
        _gate_skip_reason = (
            "tool_inventory_meta" if clean_reply.strip() else "empty_model_reply"
        )
        # Still need is_empty_turn for the fallback branch below.
        from app.services.claim_validator import is_empty_turn  # noqa: F401


    return SingleReplyValidation(clean_reply, _claim_gate_ran, _gate_skip_reason)


def validate_merged_reply(
    merged_reply: str,
    *,
    merged_tool_results: list[dict],
    latest_research_user_text: str,
    merged_research_workflow: bool,
    state: MergedGateState,
) -> str:
    """Check new merged prose once, without adding model regeneration calls."""
    if merged_reply.strip():
        try:
            from app.services.claim_validator import (
                blocked_reply_with_narrative,
                attach_draft_to_banner,
                limited_citation_reply_text,
                blocked_unsupported_narrative_reply_text,
                citation_violations_should_block,
                is_empty_turn,
            )

            # R21: specialist replies are individually checked inside each
            # agent loop, but the final merged prose is a new assistant reply.
            # Validate it against the union of tool results from the same user
            # turn so a later agent cannot accidentally launder unsupported
            # numbers from an earlier rewrite/handoff.
            checks = _check_reply_candidate(
                merged_reply, merged_tool_results, phase="merged"
            )
            zero_data_claims = checks.zero_data
            unsupported_narrative = checks.unsupported_narrative
            citation_violations = checks.citations
            validation = checks.numeric
            # The merge-time gates ran — default both states to their
            # passing values, then downgrade in the blocking branches.
            state.citation_gate = "passed"
            state.numeric_gate = (
                "skipped_no_data" if is_empty_turn(merged_tool_results) else "passed"
            )
            if unsupported_narrative:
                logger.error(
                    "Unsupported narrative gate BLOCKED merged reply (%d violations)",
                    len(unsupported_narrative),
                )
                # Stage 6 P0a follow-up: preserve merged-reply narrative
                merged_reply = attach_draft_to_banner(
                    blocked_unsupported_narrative_reply_text(unsupported_narrative),
                    merged_reply,
                )
                state.citation_gate = "blocked"
                state.blocked = True
            elif citation_violations and citation_violations_should_block(citation_violations):
                logger.error(
                    "Citation provenance gate BLOCKED merged reply (%d violations)",
                    len(citation_violations),
                )
                # PART AG C1 / PART AH C5 — annotate-and-attach in the
                # orchestrator merge path too. Pre-AH this site still
                # used the old withhold-all behaviour; M7 retest caught
                # an 18-tool / 348-char chat round whose entire prose
                # was wiped because the AI snuck "arXiv:1404.7159"
                # (a paper not in tool_results) into a citation list.
                # Same fix as the agent-loop path: keep the prose,
                # append a footer block.
                if merged_reply.strip():
                    merged_reply = merged_reply.rstrip() + (
                        "\n\n---\n\n"
                        "## ⚠ Limited answer: citation provenance gaps\n\n"
                        "The supported parts of the answer remain visible, but "
                        "the platform's provenance gate flagged citations that "
                        "the merged tool results did not support. Treat only the "
                        "flagged items as **NOT verified** and re-run the relevant "
                        "tools before quoting them in a paper.\n\n"
                        + limited_citation_reply_text(citation_violations)
                    )
                else:
                    merged_reply = limited_citation_reply_text(citation_violations)
                state.citation_gate = "limited"
                state.limited = True
                state.interventions.append({
                    "gate": "citation_methodology",
                    "action": "annotated_limited",
                    "reason": "merged_reply_citation_gap",
                })
            elif zero_data_claims or not validation.ok:
                try:
                    from app.observability.metrics import record_counter
                    record_counter(
                        "fabrication_blocked_total",
                        1.0,
                        agent="merged_orchestrator",
                        reason="merged_reply",
                    )
                except Exception:
                    pass
                logger.error(
                    "Fabrication gate BLOCKED merged reply (%d uncited, zero_data=%s)",
                    len(validation.uncited),
                    bool(zero_data_claims),
                )
                # Stage 6 P0: preserve merged-reply narrative
                merged_reply = blocked_reply_with_narrative(validation, merged_reply)
                state.numeric_gate = "blocked"
                state.blocked = True
        except Exception as exc:
            # Merge-time validation did not complete — never report a pass.
            state.numeric_gate = "not_run"
            state.citation_gate = "not_run"
            state.reason = "merge_validation_error"
            if merged_research_workflow:
                logger.exception(
                    "Merged-reply claim validation failed closed for research workflow"
                )
                safe_summary = _tool_grounded_summary(
                    merged_tool_results, latest_research_user_text
                )
                merged_reply = (
                    "The specialist agents completed tool work, but the platform "
                    "could not safely validate the merged prose. Below is a "
                    "tool-grounded fallback summary; no unsupported conclusion is "
                    "added.\n\n"
                    + (
                        safe_summary
                        or "The tool cards below are the source of truth for this turn. "
                        "Please rerun the missing evidence path before quoting any "
                        "posterior, fit, or tension values."
                    )
                )
            else:
                logger.warning("Merged-reply claim validation failed open: %s", exc)


    return merged_reply
