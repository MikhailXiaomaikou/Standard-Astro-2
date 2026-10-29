# Galaxy absolute magnitude vs SFR — undergraduate semester adapter (2026-10-02)

Roadmap entry in the CLAUDE.md format: user, observable pass condition, time
box, affected guardrail. Implemented on `claude/serene-brown-l8qhg0`; the
2026-10-29 delivery integrates the reviewed repairs with the 2.1.1 main branch
while preserving the separate frozen Newton–SFR replay.

## User and need

- **User**: the repository owner, running a one-semester undergraduate research
  project on the correlation between galaxy r-band absolute magnitude and
  star-formation rate (SFR). Not a thesis-level programme.
- **Need**: run the project inside Standard Astro 2.0 so the plan, every
  analysis run, its inputs, its limits and the report stay together as a
  versioned research task, instead of loose notebooks.
- **Scope note**: the handbook keeps the chat tools cosmology-focused. This adapter
  adds no new scientific domain code paths beyond one bounded statistics tool
  over a user-uploaded catalog; galaxy evolution is treated here as a
  coursework application of the existing evidence and task rules, not as a new
  vertical. No prompt module, manifest or chat tool surface changed.

## What was built

| Piece | Location |
| --- | --- |
| Analysis tool `analyze_galaxy_absmag_sfr` (task-dispatched only) | `backend/app/services/ai_tools/galaxy_relations.py`; registered in `ai_tools/__init__.py` (schema, dispatch, `user_file` owner authorization), seed field and compute classification in `result_provenance.py` |
| Workflow `galaxy_absmag_sfr` (strict inputs, four fixed steps, runtime pins) | `backend/app/services/research_tasks/contracts.py`, `workflows.py`, `projection.py` |
| Task UI: workflow option, catalog upload picker, result view, bilingual copy | `frontend/src/pages/ResearchTasks/GalaxyCatalogPicker.tsx`, `TaskComposer.tsx`, `TaskInputsForm.tsx`, `TaskResultView.tsx`, `taskFormInputs.ts`, `frontend/src/i18n/taskChannel.ts` |
| Student guide (Chinese) | `docs/research/GALAXY_ABSMAG_SFR_SEMESTER_GUIDE.zh-CN.md` |
| Tests | `backend/tests/test_galaxy_absmag_sfr_tool.py`, `backend/tests/test_research_tasks_galaxy.py`, additions in `frontend/src/__tests__/ResearchTasksPage.test.tsx`, retained-set entry in `backend/tests/test_module_manifest.py` |

Steps of the fixed plan: `analyze_relation` (new tool) → `build_evidence_graph`
→ `verify_research_facts` (number-free scope statement) → `export_research_report`.
The planner `plan_research_program` is not used: it is a cosmology planner and
would invent irrelevant BAO/CMB checklists.

## Observable pass condition

1. A signed-in student uploads an SDSS SkyServer CSV (MPA-JHU columns),
   chooses the workflow, saves and runs the plan, and the task completes with
   `scientific_status = exploratory`, `publication_ready = false`,
   `text_release = released`, a Markdown report and downloadable JSON.
2. Another account cannot analyse the same uploaded file (task fails closed
   with the storage ownership error).
3. The chat model never sees the tool: `build_allowed_tools("cosmology")` and
   `build_allowed_tools("all")` exclude `analyze_galaxy_absmag_sfr`.
4. Backend: `tests/test_galaxy_absmag_sfr_tool.py` and
   `tests/test_research_tasks_galaxy.py` pass together with
   `test_module_manifest.py`, `test_manifest_dispatch_consistency.py`,
   `test_module_loading.py` and the existing task suites. Frontend: `tsc -b`,
   `eslint .`, Vitest `ResearchTasksPage.test.tsx`, production build.

## Time box

Roughly 240 agent-minutes for the adapter, tests and docs. Anything beyond the
list below is a separate entry.

## Affected guardrail

- No threshold, forbid string, regression case or blacklist entry changed.
- The new tool is always `publication_ready: false` with explicit
  `publication_gate.reasons`; results stay readable as exploratory records.
- Owner scoping reuses `_OWNED_STORAGE_TOOL_FIELDS` and `resolve_owned_storage_key`.
- Historical task results keep `read_only=true`, `new_turn_claim_trust=false`.
- Known open item from the 2026-10-02 review (F1): any completed `task_inline`
  job remains reachable through the pre-existing `get_async_job_status` chat
  tool; this adapter adds another producer of such rows and inherits that gap.

## Out of scope (deliberately)

- Live SDSS SkyServer queries from the task (the `sdss` service is not in the
  provenance registry; the student exports the CSV).
- K-corrections, evolution corrections, volume-limited or Vmax-weighted
  samples, AGN/BPT removal, aperture corrections: discussed in the guide as
  student-side extensions, not computed by the tool.
- Exposure of the tool to the chat model, new prompt text, new datasets or
  registry entries.
