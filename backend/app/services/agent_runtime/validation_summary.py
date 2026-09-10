"""Public validation-summary construction for existing reply paths."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.agent_runtime.evidence_receipts import (
    _full_research_missing_dependencies,
    build_evidence_receipts,
)
from app.services.agent_runtime.summaries import _successful_research_report_export


@dataclass
class MergedGateState:
    numeric_gate: str = "not_run"
    citation_gate: str = "not_run"
    blocked: bool = False
    limited: bool = False
    reason: str | None = None
    interventions: list[dict] = field(default_factory=list)


_NUMERIC_GATE_FAMILY = frozenset({
    "numeric_claims", "zero_data", "cjk_filter", "fact_verification",
    "empty_reply_fallback", "dataset_identity", "report_export",
    "untrusted_evidence_echo", "nonpublication_posterior", "dataset_coverage",
})
# Gates whose interventions concern citations / literature narrative.
_CITATION_GATE_FAMILY = frozenset({
    "citation_methodology", "literature_prior", "unclassified_literature",
    "unsupported_narrative", "cosmology_anchor", "fact_verification",
    "report_export",
})
_BLOCKING_GATE_ACTIONS = frozenset({"blocked"})
_LIMITING_GATE_ACTIONS = frozenset({"annotated_limited"})
_VALIDATION_SUMMARY_MAX_INTERVENTIONS = 10


def _derive_validation_summary(
    *,
    claim_gate_ran: bool,
    gate_skip_reason: str | None,
    fabrication_stats: dict,
    interventions: list[dict],
    tool_results: list[dict],
    routing_decision: dict[str, Any] | None = None,
    user_prompt: str = "",
    evidence_receipts_enabled: bool = False,
) -> dict:
    """Compact, honest per-reply summary of what the gate stack did.

    Per-gate vocabulary:
      passed           gate ran, no intervention
      regenerated      gate intervened; the shipped reply was rewritten or
                       downgraded to a tool-grounded form that then passed
      limited          answer remains visible, with specific claims annotated
      blocked          gate withheld or replaced the unsafe reply
      skipped_no_data  gate ran but the turn produced no claimable tool
                       data — "passed" would overstate what was checked
      skipped          gate stack intentionally skipped (see ``reason``)

    HONESTY RULE: this must never claim more than the gates actually
    verified.  "passed" means "validated against this turn's tool data",
    NOT "guaranteed true".
    """

    def _family_state(family: frozenset) -> str:
        acts = [i for i in interventions if i.get("gate") in family]
        if any(i.get("action") in _BLOCKING_GATE_ACTIONS for i in acts):
            return "blocked"
        if any(i.get("action") in _LIMITING_GATE_ACTIONS for i in acts):
            return "limited"
        if acts:
            return "regenerated"
        if not claim_gate_ran:
            return "skipped"
        return "passed"

    numeric_state = _family_state(_NUMERIC_GATE_FAMILY)
    citation_state = _family_state(_CITATION_GATE_FAMILY)
    if numeric_state == "passed":
        try:
            from app.services.claim_validator import is_empty_turn

            if is_empty_turn(tool_results):
                numeric_state = "skipped_no_data"
        except Exception:
            pass
    scalar_receipt = next(
        (
            item.get("result")
            for item in reversed(tool_results)
            if item.get("tool") == "verify_scalar_derivation"
            and isinstance(item.get("result"), dict)
        ),
        None,
    )
    explicit_refusal = any(
        item.get("gate") == "untrusted_evidence_echo"
        and item.get("reason") == "user_supplied_number_repeated"
        for item in interventions
    ) or "untrusted_evidence_request" in set(
        (routing_decision or {}).get("matched_signals") or []
    )
    routing_missing = list((routing_decision or {}).get("missing_inputs") or [])
    incomplete_scalar_route = (
        (routing_decision or {}).get("task_kind") == "deterministic_source_check"
        and bool(routing_missing)
        and not isinstance(scalar_receipt, dict)
    )
    task_kind = str((routing_decision or {}).get("task_kind") or "general")
    full_research_limited = task_kind == "full_research" and any(
        item.get("gate") == "nonpublication_posterior"
        or item.get("action") == "annotated_limited"
        for item in interventions
    )
    if explicit_refusal:
        response_disposition = "refusal"
    elif bool(fabrication_stats.get("blocked", False)):
        response_disposition = "hard_block"
    elif isinstance(scalar_receipt, dict) and bool(
        fabrication_stats.get("limited", False)
    ):
        response_disposition = "limited"
    elif isinstance(scalar_receipt, dict):
        response_disposition = str(
            scalar_receipt.get("response_disposition") or "limited"
        )
    elif incomplete_scalar_route:
        response_disposition = "abstention"
    elif bool(fabrication_stats.get("limited", False)) or full_research_limited:
        response_disposition = "limited"
    else:
        response_disposition = "full"
    limiting_intervention = next(
        (
            item
            for item in interventions
            if item.get("action") in _BLOCKING_GATE_ACTIONS | _LIMITING_GATE_ACTIONS
        ),
        None,
    )
    earliest_limiting_stage = (
        scalar_receipt.get("earliest_limiting_stage")
        if isinstance(scalar_receipt, dict)
        else (
            "routing_input"
            if incomplete_scalar_route
            else (limiting_intervention or {}).get("gate")
        )
    )
    missing_dependencies = (
        list(scalar_receipt.get("missing_dependencies") or [])
        if isinstance(scalar_receipt, dict)
        else (
            routing_missing
            if incomplete_scalar_route
            else (
                _full_research_missing_dependencies(user_prompt)
                if full_research_limited
                else []
            )
        )
    )
    safe_fallback = (
        scalar_receipt.get("safe_fallback")
        if isinstance(scalar_receipt, dict)
        else (
            "Supply the missing deterministic inputs; do not start a research matrix."
            if incomplete_scalar_route
            else (
                "Enable the listed registered research dependencies and rerun "
                "the full-research path."
                if full_research_limited
                else None
            )
        )
    )
    summary: dict[str, Any] = {
        "schema_version": 2,
        "numeric_gate": numeric_state,
        "citation_gate": citation_state,
        "regen_count": int(fabrication_stats.get("regenerations", 0) or 0),
        "blocked": bool(fabrication_stats.get("blocked", False)),
        "limited": bool(fabrication_stats.get("limited", False))
        or full_research_limited,
        "response_disposition": response_disposition,
        "task_kind": task_kind,
        "earliest_limiting_stage": earliest_limiting_stage,
        "missing_dependencies": missing_dependencies,
        "safe_fallback": safe_fallback,
        "interventions": [
            {
                "gate": str(i.get("gate", "")),
                "action": str(i.get("action", "")),
                "reason": str(i.get("reason", "")),
            }
            for i in interventions[:_VALIDATION_SUMMARY_MAX_INTERVENTIONS]
        ],
    }
    if not claim_gate_ran and gate_skip_reason:
        summary["reason"] = str(gate_skip_reason)
    if evidence_receipts_enabled:
        receipts = build_evidence_receipts(
            task_kind=task_kind,
            response_disposition=response_disposition,
            user_prompt=user_prompt,
            tool_results=tool_results,
            interventions=interventions,
            matched_signals=list(
                (routing_decision or {}).get("matched_signals") or []
            ),
            missing_dependencies=missing_dependencies,
        )
        if receipts:
            summary["evidence_receipts"] = receipts
            limiting_receipt = next(
                (
                    receipt
                    for receipt in receipts
                    if receipt.get("response_disposition") == "limited"
                ),
                None,
            )
            if limiting_receipt is not None and response_disposition != "hard_block":
                summary["limited"] = True
                summary["response_disposition"] = "limited"
                summary["earliest_limiting_stage"] = (
                    summary.get("earliest_limiting_stage")
                    or str(
                        limiting_receipt.get("receipt_kind")
                        or "evidence_receipt"
                    )
                )
                receipt_missing = list(
                    limiting_receipt.get("missing_dependencies") or []
                )
                if receipt_missing:
                    summary["missing_dependencies"] = receipt_missing
                    summary["safe_fallback"] = (
                        "Enable the listed registered dependencies and rerun "
                        "the requested path."
                    )
    return summary


def _not_run_validation_summary(
    reason: str,
    routing_decision: dict[str, Any] | None = None,
    user_prompt: str = "",
) -> dict:
    """Summary for early-return paths where the gate stack never ran.

    Distinct from "passed" by construction — the UI must render these as
    "not validated (<reason>)", never as a pass.
    """
    task_kind = str((routing_decision or {}).get("task_kind") or "general")
    full_research_gap = task_kind == "full_research"
    return {
        "schema_version": 2,
        "numeric_gate": "not_run",
        "citation_gate": "not_run",
        "regen_count": 0,
        "blocked": False,
        "limited": full_research_gap,
        "response_disposition": "limited" if full_research_gap else "abstention",
        "task_kind": task_kind,
        "earliest_limiting_stage": str(reason),
        "missing_dependencies": (
            _full_research_missing_dependencies(user_prompt)
            if full_research_gap
            else [str(reason)]
        ),
        "safe_fallback": (
            "Enable the listed registered research dependencies and rerun the "
            "full-research path."
            if full_research_gap
            else "Retry the task so the validation stack can complete."
        ),
        "reason": str(reason),
        "interventions": [],
    }


def build_merged_validation_summary(
    *,
    state: MergedGateState,
    merged_tool_results: list[dict],
    _member_summaries: list[dict],
    _merged_task_kind: str,
    _member_missing_dependencies: list[str],
    _member_safe_fallbacks: list[str],
    _member_limiting_stages: list[str],
    _member_summary_limited: bool,
    _member_evidence_receipts: list[dict],
    identity_intervention: dict | None = None,
) -> dict:
    # Assemble the merged validation summary.  Top-level states describe the
    # SHIPPED merged prose (validated above against the union of tool
    # results); per-agent interventions are folded in so a member reply
    # that was regenerated/blocked upstream stays visible.  A "passed"
    # state is upgraded to "regenerated" when any member intervention
    # touched that gate family — understate rather than overstate.
    _member_interventions: list[dict] = list(state.interventions)
    for s in _member_summaries:
        for item in s.get("interventions") or []:
            if isinstance(item, dict):
                _member_interventions.append(item)
    if identity_intervention is not None:
        _member_interventions.append(identity_intervention)
    unrecovered_member_report_failure = (
        not _successful_research_report_export(merged_tool_results)
        and any(
            item.get("gate") == "report_export"
            and item.get("action") in _BLOCKING_GATE_ACTIONS
            for item in _member_interventions
        )
    )
    if unrecovered_member_report_failure:
        state.numeric_gate = "blocked"
        state.citation_gate = "blocked"
        state.blocked = True
        if not state.reason:
            state.reason = "member_report_export_failed"
    if state.numeric_gate == "passed" and any(
        i.get("gate") in _NUMERIC_GATE_FAMILY for i in _member_interventions
    ):
        state.numeric_gate = "regenerated"
    if state.citation_gate == "passed":
        citation_interventions = [
            i for i in _member_interventions
            if i.get("gate") in _CITATION_GATE_FAMILY
        ]
        if any(i.get("action") in _LIMITING_GATE_ACTIONS for i in citation_interventions):
            state.citation_gate = "limited"
            state.limited = True
        elif citation_interventions:
            state.citation_gate = "regenerated"
    merged_limited = (
        state.limited
        or _member_summary_limited
        or bool(_member_missing_dependencies)
    )
    merged_limiting_intervention = next(
        (
            item
            for item in _member_interventions
            if item.get("action")
            in _BLOCKING_GATE_ACTIONS | _LIMITING_GATE_ACTIONS
        ),
        None,
    )
    # Codex review P2 (PR #46, round 67): a merged reply whose every
    # specialist refused or abstained is not a "limited" answer — there is
    # no partial answer to limit, and the carried evidence receipts still
    # say refusal. Propagate the strongest declined disposition so the
    # badge matches the receipts; mixed merges (some member answered)
    # stay "limited" — understate rather than overstate.
    _member_dispositions = [
        str(s.get("response_disposition") or "full")
        for s in _member_summaries
    ]
    _all_members_declined = bool(_member_dispositions) and all(
        d in ("refusal", "abstention") for d in _member_dispositions
    )
    merged_validation_summary: dict = {
        "schema_version": 2,
        "numeric_gate": state.numeric_gate,
        "citation_gate": state.citation_gate,
        "regen_count": sum(
            int(s.get("regen_count", 0) or 0) for s in _member_summaries
        ),
        "blocked": state.blocked,
        "limited": merged_limited,
        "response_disposition": (
            "hard_block"
            if state.blocked
            else "refusal"
            if _all_members_declined and "refusal" in _member_dispositions
            else "abstention"
            if _all_members_declined
            else "limited"
            if merged_limited
            else "full"
        ),
        "task_kind": _merged_task_kind,
        "earliest_limiting_stage": (
            state.reason
            or str((merged_limiting_intervention or {}).get("gate") or "")
            or (_member_limiting_stages[0] if _member_limiting_stages else None)
        ),
        "missing_dependencies": _member_missing_dependencies,
        "safe_fallback": (
            "Review the merged gate interventions and rerun the failed "
            "validation path before relying on the result."
            if state.blocked
            else (
                _member_safe_fallbacks[0]
                if _member_safe_fallbacks
                else None
            )
        ),
        "interventions": _member_interventions[:_VALIDATION_SUMMARY_MAX_INTERVENTIONS],
    }
    if _member_evidence_receipts:
        merged_validation_summary["evidence_receipts"] = (
            _member_evidence_receipts
        )
    if state.reason:
        merged_validation_summary["reason"] = state.reason


    return merged_validation_summary
