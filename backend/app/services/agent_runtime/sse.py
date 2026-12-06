"""SSE wire-payload shaping: tool-result slimming that preserves provenance.

Moved verbatim from app/api/chat.py (2026-07-03 god-file split).
"""

import json
from typing import Any


_SSE_FIELD_BIBCODES_PER_COLUMN = 50
_SSE_INPUTS_NOT_RUN_MAX_ITEMS = 50
_SSE_SHORT_TEXT_MAX_CHARS = 500

# Frozen Newton/SFR replay (docs/NEWTON_SFR.md).  The result is ~200 KB, almost
# all of it the per-object prediction CSV; the card needs only the study block
# below and the Markdown report.  Each piece is sent whole or not at all: a
# truncated report or table could cut off the limitations it must carry.
_SSE_NEWTON_SFR_STUDY_KEYS = (
    "study_id", "counts", "model_rows", "comparisons", "primary_success",
    "primary_comparison", "primary_threshold_mae_dex",
    "mlp_individual_seed_C1_minus_C2_mae_dex", "tidal_feature_redundancy",
    "verification", "limitations", "source",
)
# Per-model / per-parameter detail the card does not render.
_SSE_NEWTON_SFR_NESTED_OMIT = {
    "verification": ("prediction_errors_by_model_dex",),
    "source": ("gravity_metadata",),
}
_SSE_NEWTON_SFR_SCOPE_KEYS = (
    "publication_ready", "claim_scope", "publication_gate_reasons", "source_urls",
)
# Sizes are of the JSON-escaped wire form (Chinese text costs 6 bytes a character).
_SSE_NEWTON_SFR_STUDY_MAX_BYTES = 32_000
_SSE_NEWTON_SFR_SCOPE_MAX_BYTES = 4_000
_SSE_NEWTON_SFR_MARKDOWN_MAX_BYTES = 48_000
_SSE_NEWTON_SFR_INLINE_CSV_MAX_CHARS = 2_000


def _bounded_scalar_for_sse(value: Any) -> Any:
    if isinstance(value, str):
        return value[:_SSE_SHORT_TEXT_MAX_CHARS]
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)[:_SSE_SHORT_TEXT_MAX_CHARS]


def _bounded_inputs_not_run(value: list[Any]) -> tuple[list[Any], int]:
    """Bound the list of requested inputs that were not executed.

    Each entry is a small ``{kind, key, reason}`` record.  Returns the wire
    copy and the number of entries cut from it, so a dropped dataset is never
    silent.
    """
    items: list[Any] = []
    for item in value[:_SSE_INPUTS_NOT_RUN_MAX_ITEMS]:
        if isinstance(item, dict):
            items.append({
                str(key)[:80]: (
                    [_bounded_scalar_for_sse(entry) for entry in field[:12]]
                    if isinstance(field, (list, tuple)) else _bounded_scalar_for_sse(field)
                )
                for key, field in list(item.items())[:12]
            })
        else:
            items.append(_bounded_scalar_for_sse(item))
    return items, max(0, len(value) - _SSE_INPUTS_NOT_RUN_MAX_ITEMS)


def _slim_newton_sfr_for_sse(src: dict[str, Any], slim: dict[str, Any]) -> None:
    """Keep what the frozen-replay card renders; mark what the stream omits."""
    study = src["newton_sfr"]
    subset: dict[str, Any] = {}
    omitted: list[str] = []
    for key, value in study.items():
        if key not in _SSE_NEWTON_SFR_STUDY_KEYS:
            omitted.append(str(key))
            continue
        nested_omit = _SSE_NEWTON_SFR_NESTED_OMIT.get(key, ())
        if nested_omit and isinstance(value, dict):
            omitted.extend(f"{key}.{name}" for name in nested_omit if name in value)
            value = {name: item for name, item in value.items() if name not in nested_omit}
        subset[key] = value
    if omitted:
        subset["__stream_omitted__"] = sorted(omitted)
    if len(json.dumps(subset, default=str)) <= _SSE_NEWTON_SFR_STUDY_MAX_BYTES:
        slim["newton_sfr"] = subset
    else:
        # Fail closed: without the study block the card reports "not verified".
        slim["newton_sfr__preview__"] = {"n_keys": len(study), "truncated": True}

    for key in _SSE_NEWTON_SFR_SCOPE_KEYS:
        if key in src and len(json.dumps(src[key], default=str)) <= _SSE_NEWTON_SFR_SCOPE_MAX_BYTES:
            slim[key] = src[key]

    report = src.get("markdown")
    if isinstance(report, str):
        if len(json.dumps(report)) <= _SSE_NEWTON_SFR_MARKDOWN_MAX_BYTES:
            slim["markdown"] = report
        else:
            slim["markdown__preview__"] = {"n_chars": len(report), "truncated": True}

    predictions = src.get("predictions_csv")
    if isinstance(predictions, str):
        if len(predictions) <= _SSE_NEWTON_SFR_INLINE_CSV_MAX_CHARS:
            slim["predictions_csv"] = predictions
        else:
            # Never a partial table: a truncated CSV would download as if complete.
            slim["predictions_csv__preview__"] = {
                "n_chars": len(predictions),
                "n_rows": max(0, len(predictions.splitlines()) - 1),
                "truncated": True,
            }


def _bounded_provenance_for_sse(provenance: Any) -> Any:
    """Bound the provenance block for the SSE wire WITHOUT dropping lineage.

    Audit 2026-07-03: slimming used to drop the entire provenance block
    (datasets, field bibcodes, reproducibility envelope) from any tool result
    over the SSE size cap — exactly the large archive queries a cosmologist
    needs lineage for, and the loss was persisted via /sessions/save.  The
    only piece that scales with row count is `field_bibcodes.columns` (one
    entry per row), so dedupe each column's list (order-preserving) and cap
    it; everything else (datasets are already deduped, the reproducibility
    envelope and coverage are small fixed dicts) passes through unchanged.
    Never mutates the input — the same dict is shared with the actions list
    and session persistence.
    """
    if not isinstance(provenance, dict):
        return provenance
    slim_prov = dict(provenance)
    fb = slim_prov.get("field_bibcodes")
    if isinstance(fb, dict) and isinstance(fb.get("columns"), dict):
        fb = dict(fb)
        bounded_columns: dict[str, Any] = {}
        truncated: dict[str, int] = {}
        for column, values in fb["columns"].items():
            if not isinstance(values, list):
                bounded_columns[column] = values
                continue
            deduped = list(dict.fromkeys(str(v) for v in values))
            if len(deduped) > _SSE_FIELD_BIBCODES_PER_COLUMN:
                truncated[str(column)] = (
                    len(deduped) - _SSE_FIELD_BIBCODES_PER_COLUMN
                )
                deduped = deduped[:_SSE_FIELD_BIBCODES_PER_COLUMN]
            bounded_columns[column] = deduped
        fb["columns"] = bounded_columns
        if truncated:
            # Honest marker: N distinct bibcodes were cut from the wire copy
            # (the full list stays in the server-side tool result).
            fb["columns_truncated_for_stream"] = truncated
        slim_prov["field_bibcodes"] = fb
    return slim_prov


# Fields of a cosmology chain / matrix result that decide what a reader may
# conclude from it. The browser card renders the tier, the gate reasons and the
# disclosures from these, so they must survive slimming; they are listed in the
# order in which they are kept when the stream budget runs out.
_SSE_CHAIN_FIELDS = (
    "chain_tier", "publication_ready", "publication_gate", "claim_scope",
    "__exploratory_warning__", "preliminary_ready", "preliminary_reasons",
    "compressed_likelihood_preliminary", "compressed_rotation_preliminary",
    "off_anchor_review_required", "overlapping_pairs", "datasets_not_run",
    "warnings", "sound_horizon_treatment", "plan_candidates_not_run",
    "normalized_inputs", "dataset_keys", "model", "model_label", "sampler",
    "n_samples", "random_seed", "runner_hash", "data_hash",
    "acceptance_fraction", "chain_diagnostics", "parameters", "derived_params",
    "fit_statistics", "prior_dominance_screen", "pairwise_tensions", "priors",
    "chain_downloads",
)
_SSE_CHAIN_FIELD_MAX_BYTES = 6_000
_SSE_CHAIN_TOTAL_MAX_BYTES = 24_000
_SSE_DATASET_SUMMARY_KEYS = (
    "key", "display_name", "version", "probe", "status", "execution_mode",
    "likelihood_family", "source_url",
)


def _keep_chain_fields_for_sse(src: dict[str, Any], slim: dict[str, Any]) -> None:
    """Carry a chain result's tier, gate and disclosure fields onto the wire.

    Each field is kept whole or replaced by a preview marker, never cut in the
    middle, and every field left out is named in ``__stream_omitted__`` so the
    card can say that the stream copy is incomplete.
    """
    budget = _SSE_CHAIN_TOTAL_MAX_BYTES
    omitted: list[str] = []
    for key in _SSE_CHAIN_FIELDS:
        if key not in src or key in slim:
            continue
        try:
            size = len(json.dumps(src[key], default=str))
        except (TypeError, ValueError):
            omitted.append(key)
            continue
        if size > _SSE_CHAIN_FIELD_MAX_BYTES or size > budget:
            omitted.append(key)
            slim[f"{key}__preview__"] = {"n_bytes": size, "truncated": True}
            continue
        slim[key] = src[key]
        budget -= size
    datasets = src.get("datasets_used")
    if isinstance(datasets, list):
        # The full registry entries are large; the card needs which releases
        # were fit, not their product manifests.
        slim["datasets_used"] = [
            {
                name: _bounded_scalar_for_sse(entry.get(name))
                for name in _SSE_DATASET_SUMMARY_KEYS
                if name in entry
            }
            for entry in datasets[:32]
            if isinstance(entry, dict)
        ]
        if len(datasets) > 32:
            slim["datasets_used__preview__"] = {"n_items": len(datasets), "truncated": True}
    if omitted:
        slim["__stream_omitted__"] = sorted(set(slim.get("__stream_omitted__") or []) | set(omitted))


def _event_with_displayable_tool_name(evt: dict) -> dict:
    """Thinking-stream event with a tool name that is safe to render.

    ``tool_call`` and ``tool_result`` events carry the name the model chose.
    A name that matches no registered tool is free text, so it is replaced by
    the fixed label and, having no schema, its input is not forwarded either.
    Events for registered tools are returned unchanged (same object).
    """
    if evt.get("type") not in {"tool_call", "tool_result"} or "tool" not in evt:
        return evt
    from app.services.ai_tools import UNREGISTERED_TOOL_LABEL, display_tool_name

    shown = display_tool_name(evt.get("tool"))
    if shown == evt.get("tool"):
        return evt
    cleaned = dict(evt)
    cleaned["tool"] = shown
    if shown == UNREGISTERED_TOOL_LABEL and "input" in cleaned:
        cleaned["input"] = {}
    return cleaned


def _slim_tool_result_for_sse(result: Any, *, max_bytes: int = 8000) -> Any:
    """Shrink large tool results before putting them on the live SSE wire.

    The backend already gives the model a bounded tool-result block.  The
    browser stream has a different constraint: it only needs enough structure
    to render cards/panels and diagnostics.  Sending full rows/figures/stdout
    after final text can keep the response open for minutes, leaving the Chat
    UI stuck in "Stop" state even though the answer is visible.
    """
    try:
        raw = json.dumps(result, default=str)
    except (TypeError, ValueError):
        return result
    if len(raw) <= max_bytes or not isinstance(result, dict):
        return result

    src = dict(result)
    keep = {
        "success", "error", "error_class",
        "stderr", "stderr_note", "traceback",
        "exit_code", "backend", "duration_ms",
        "mode", "auto_escalated_mode", "note",
        "analysis_status", "data_origin",
        "__tool_status__", "__do_not_claim__",
        "__message_to_model__",
        "row_count", "columns", "meta",
        # Audit 2026-07-03: the reproducibility envelope (run_id / query_hash
        # / archive_version / seed) is small and load-bearing for the
        # provenance UI — it must survive slimming.
        "reproducibility",
    }
    slim = {k: src[k] for k in keep if k in src}
    # Audit 2026-07-03: preserve the data-lineage block (datasets, field
    # bibcodes, reproducibility, coverage); only its per-row bibcode lists
    # are bounded.  Dropping it blanked the Data Sources panel for exactly
    # the >8 KB archive results that most need lineage.
    if isinstance(src.get("provenance"), dict):
        slim["provenance"] = _bounded_provenance_for_sse(src["provenance"])
    status = str(src.get("analysis_status") or "")

    # Requested inputs that did not run (research plan / matrix) must stay
    # visible in the browser even when the matrix itself is compacted or absent.
    if isinstance(src.get("inputs_not_run"), list):
        slim["inputs_not_run"], cut = _bounded_inputs_not_run(src["inputs_not_run"])
        if cut:
            slim["inputs_not_run__preview__"] = {
                "n_items": len(src["inputs_not_run"]), "truncated": True,
            }

    if isinstance(src.get("newton_sfr"), dict):
        _slim_newton_sfr_for_sse(src, slim)

    if "chain_tier" in src or isinstance(src.get("publication_gate"), dict):
        _keep_chain_fields_for_sse(src, slim)
    else:
        # Research plan / matrix results carry the same disclosures top-level.
        for key in ("plan_candidates_not_run", "normalized_inputs", "warnings"):
            if key not in src:
                continue
            try:
                size = len(json.dumps(src[key], default=str))
            except (TypeError, ValueError):
                continue
            if size <= _SSE_CHAIN_FIELD_MAX_BYTES:
                slim[key] = src[key]
            else:
                slim[f"{key}__preview__"] = {"n_bytes": size, "truncated": True}

    if status == "RESEARCH_PLAN_READY" and isinstance(src.get("research_plan"), dict):
        slim["research_plan"] = src["research_plan"]
        for key in ("plan_id", "dataset_count", "matrix_size", "publication_ready"):
            if key in src:
                slim[key] = src[key]

    if status.startswith("RESEARCH_MATRIX") and isinstance(src.get("matrix"), list):
        compact_cells: list[dict[str, Any]] = []
        for cell in src.get("matrix", [])[:10]:
            if not isinstance(cell, dict):
                continue
            result_obj = cell.get("result") if isinstance(cell.get("result"), dict) else {}
            params = (
                result_obj.get("parameters")
                if isinstance(result_obj, dict) and isinstance(result_obj.get("parameters"), dict)
                else {}
            )
            diagnostics = (
                result_obj.get("chain_diagnostics")
                if isinstance(result_obj, dict) and isinstance(result_obj.get("chain_diagnostics"), dict)
                else {}
            )
            compact_cells.append({
                "label": cell.get("label"),
                "model": cell.get("model"),
                "dataset_keys": cell.get("dataset_keys"),
                "publication_ready": cell.get("publication_ready"),
                "runnable": cell.get("runnable"),
                "execution_level": cell.get("execution_level"),
                "warnings": cell.get("warnings"),
                "result": {
                    "publication_ready": result_obj.get("publication_ready") if isinstance(result_obj, dict) else None,
                    "chain_tier": result_obj.get("chain_tier") if isinstance(result_obj, dict) else None,
                    "publication_gate_reasons": (
                        [
                            _bounded_scalar_for_sse(reason)
                            for reason in (result_obj.get("publication_gate") or {}).get("reasons", [])[:12]
                        ]
                        if isinstance(result_obj, dict) and isinstance(result_obj.get("publication_gate"), dict)
                        and isinstance(result_obj["publication_gate"].get("reasons"), list)
                        else None
                    ),
                    "parameters": {
                        name: params.get(name)
                        for name in ("H0", "omegam", "sigma8", "S8", "rd", "H0_rd")
                        if isinstance(params, dict) and name in params
                    },
                    "chain_diagnostics": diagnostics,
                    "datasets_not_run": (
                        result_obj.get("datasets_not_run")
                        if isinstance(result_obj, dict)
                        else None
                    ),
                },
            })
        slim["matrix"] = compact_cells
        for key in ("matrix_size", "ready_cells", "publication_ready", "claim_scope"):
            if key in src:
                slim[key] = src[key]

    if status == "EVIDENCE_GRAPH_READY" and isinstance(src.get("evidence_graph"), dict):
        graph = src["evidence_graph"]
        slim["evidence_graph"] = {
            "claimable_parameters": graph.get("claimable_parameters"),
            "supported_claims": graph.get("supported_claims"),
            "unsupported_claims": graph.get("unsupported_claims"),
        }
        if "claimable_parameters" in src:
            slim["claimable_parameters"] = src["claimable_parameters"]

    for big_key in ("rows", "data", "figures", "variables", "variable_types", "stdout"):
        if big_key not in src:
            continue
        try:
            value = src[big_key]
            if isinstance(value, (list, tuple)):
                slim[f"{big_key}__preview__"] = {"n_items": len(value), "truncated": True}
            elif isinstance(value, dict):
                slim[f"{big_key}__preview__"] = {"n_keys": len(value), "truncated": True}
            elif isinstance(value, str) and len(value) > 2000:
                slim[big_key] = value[:2000] + "…[truncated]"
            else:
                slim[big_key] = value
        except Exception:
            pass

    slim["__preview__"] = True
    slim["__original_size__"] = len(raw)
    return slim


def _trim_large_tool_results(messages: list[dict]) -> list[dict]:
    """G6.2: shrink oversized tool_result / assistant content so the full
    message array stays under Anthropic's ~200 KB prompt cap.

    Rule: any single content block whose JSON serialization exceeds 30 KB
    is replaced with a summary stub {shape, preview, note}.  Preserves the
    structural role/content shape so the downstream LLM still sees a valid
    tool_result — just much smaller.
    """
    import json as _json

    PER_BLOCK_MAX = 30_000

    def _shrink_string(s: str) -> str:
        if len(s) <= PER_BLOCK_MAX:
            return s
        return (
            s[:8000]
            + f"\n...[TRIMMED by pre-flight: {len(s) - 8000} chars dropped; "
            + f"original was {len(s)} chars. This tool_result was from a "
            + "previous turn. If you need to re-read it, ask the user to "
            + "re-run the tool or start a new chat.]"
        )

    out: list[dict] = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            out.append({**m, "content": _shrink_string(content)})
            continue
        if isinstance(content, list):
            new_blocks = []
            for block in content:
                if isinstance(block, dict):
                    if block.get("type") == "tool_result":
                        raw = block.get("content")
                        if isinstance(raw, str) and len(raw) > PER_BLOCK_MAX:
                            new_blocks.append({**block, "content": _shrink_string(raw)})
                            continue
                    block_str = _json.dumps(block, default=str)
                    if len(block_str) > PER_BLOCK_MAX:
                        new_blocks.append({
                            "type": block.get("type", "text"),
                            "text": (
                                f"[TRIMMED content block, original size "
                                f"{len(block_str)} bytes; see session history for full data]"
                            ),
                        })
                        continue
                new_blocks.append(block)
            out.append({**m, "content": new_blocks})
            continue
        out.append(m)
    return out
