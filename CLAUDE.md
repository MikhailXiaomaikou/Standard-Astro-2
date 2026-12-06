# Standard Astro — coding-agent handbook

Shared instructions for Claude Code, Codex, Cursor, and other coding agents.
`AGENTS.md` points here; keep one project rule set.

## Purpose and scope

Build a useful, auditable research workbench for observational cosmology.
Version 2.1 also includes the explicitly requested, fixed NewtonNet/SDSS SFR
replay in `docs/NEWTON_SFR.md`. This narrow galaxy-study extension does not
enable general new-catalogue inference or revive removed astronomy modules.
Describe support from the active tools, registered data, and tested execution paths.

- Follow the user's current goal. Make routine, reversible decisions within
  that scope and continue through implementation and verification.
- New tools, datasets, pages, or routers need a concrete user or demo need.
  Roadmap entries name the user, observable pass condition, time box in
  agent-minutes, and affected guardrail. Unowned ideas stay in the candidate pool.
- Investigate unsupported hypotheses; report their evidence level. Never turn
  a missing capability into a fabricated result or an untested product claim.
- Check `*_ENABLED` flags before declaring a feature missing or dead.
  `backend/.env.example` lists configuration; `prompt_loader.py` defines
  module loading and tool exposure. Only cosmology is checked in; changing
  `ASTRO_RESEARCH_FOCUS` does not restore removed modules.
- Local development and CI are the normal workflow. Check deployment when
  the task depends on it.
- The 2026-09-02 review locates premature stopping in deterministic steering,
  restrictive prompts, and exit gates. General-agent architecture,
  `research environment as the top-level architecture`, dynamic or fused
  tools, and an eight-role alliance remain rejected directions.
- Measure before engineering behaviour: claims about model behavior need a
  pre-registered task file, committed sha256, and results separated by `llm_calls` and
  `LIGHTWEIGHT_VERIFICATION_ENABLED`. Build `exploration_phase_enabled` only
  if v03 finds `premature_stop >= 25%` on open tasks and no single-mechanism
  arm resolves it.

## Find the source

Prefer current code and the relevant scientific test over stale prose.
Use `rg` to relocate symbols; historical line numbers are not contracts.

| Need | Start here |
| --- | --- |
| Product scope and architecture | `README.md`, `ARCHITECTURE.md` |
| Source provenance | `docs/SOURCE_MAPPING.md`, `docs/HONESTY_EVIDENCE.md` |
| Evaluation | `docs/research/STANDARD_ASTRO_V02_CAMPAIGN_REPORT_2026-08-06.md`; its Chinese original governs |
| Blind tests and target | `docs/BLIND_RESEARCH_TESTING_LOG.md`, `docs/COSMOLOGY_PARTIAL_PASS_95_TARGET.md` |
| Backlog and provenance roadmap | `plan/cosmology-completion-backlog.md`, `plan/provenance-v2-upgrade-plan.md` |
| Direction and execution | `docs/research/STANDARD_ASTRO_REVIEW_2026-09-02.zh-CN.md`, `plan/2026-09-02-execution-plan.md`; the latter supersedes the uncommitted June desktop draft |
| HTTP entry and agent loop | `backend/app/api/chat.py`, `backend/app/services/agent_runtime/` |
| Evidence and claim validation | `claim_validator.py`, `result_provenance.py`, `synthetic_code_detector.py` under `backend/app/services/` |
| Tool schemas and dispatch | `backend/app/services/ai_tools/`; `run_python.py` owns `data_source` |
| Runtime prompts and focus | `backend/app/prompts/`, `backend/app/services/prompt_loader.py` |
| Cosmology data and inference | `backend/app/services/cosmology_likelihoods/`, `cosmology.py`, `cosmology_mcmc.py` |
| Research planning | `backend/app/services/research_program.py`, `research_alpha_evaluator.py` |
| Model routing | `backend/app/ai/inference_router.py`, `model_profiles.py` |
| Frontend chat and tool cards | `frontend/src/pages/Chat/`, `frontend/src/components/chat/` |

Keep runtime prompt text in `backend/app/prompts/`, not inline in chat code.
Measure changing counts with `scripts/stats.sh`; do not copy old numbers.

## Work and communicate

- Lead with the result or proposed direction. Explain physical meaning before
  specialized notation; include detail needed to assess the conclusion.
- State assumptions and consequential tradeoffs. Ask only when missing
  information materially changes the goal, scientific interpretation, or
  authorization and cannot be resolved from available evidence. A request
  to implement, fix, or deliver authorizes the necessary local work; explain
  consequential choices and proceed without a separate plan approval.
- A remark such as "note X" is context unless it clearly asks for a change.
  Do not turn it into an unrelated feature or rename, or treat it as a
  cancellation of work already authorized.
- Keep progress updates brief. Report what changed, what was verified, and
  what remains unresolved. A status question calls for a short answer, then
  continued work.
- Disagree with evidence. Treat audit findings as hypotheses until reproduced;
  distinguish defects from methodological choices.
- Conversation follows the user's language. New code, comments, and commit
  messages use English; intentional localized UI stays bilingual.
- Product replies and `run_python` output have their own English-only contract
  in `base.md`; do not confuse it with developer conversation.

### Carry long tasks to completion

- Continue through implementation, scoped fixes, conflict resolution,
  verification, and authorized delivery. Do not end at a plan, partial
  result, or offer to continue while useful authorized work remains.
- Resolve routine implementation choices from repository conventions and
  evidence. After a failure, investigate and try reasonable alternatives
  within scope; continue independent work while a genuine blocker remains.
  Ask one focused question only when missing input or authority is required,
  after making the decision concrete. Do not loop on an unchanged failure.
- Preserve a recoverable record of the goal, decisions, branch/version,
  completed checks, and remaining work. Use it to resume after interruptions
  or context loss without restarting or silently dropping unfinished items.
- Treat new messages as steering unless the user clearly cancels or replaces
  the task. A status question gets a brief answer followed by continued work.
  Report completed, blocked, and unverified items accurately.
- Respect review-only, test-only, local-only, no-commit, and no-push limits.
  Greater autonomy never relaxes scientific invariants, evidence standards,
  required tests, protected-branch rules, or tool permissions.

## Editing and ownership

- Inspect `git status`, branch, recent commits, and `git worktree list` at
  entry; recheck after a handoff or evidence of concurrent changes.
- Preserve existing user edits. Re-read changed files rather than forcing a
  patch. Codex uses `apply_patch` for manual edits.
- Follow changed fields and signatures through every caller, serializer,
  validator, and UI consumer.
- DeepSeek thinking mode needs `reasoning_content` on every assistant
  `tool_calls` message, including synthesized turns. Cover new pre-LLM
  branches with `tests/test_deepseek_reasoning_content.py`.
- A tool change includes schema/manifest, dispatcher, result cards, and tests.
  Confirm the model can actually see and invoke it.
- A dataset change includes source mapping, checksum/provenance validation,
  benchmarks, and registry/citation audits; follow `/add-dataset`.
- Keep strict TypeScript, use `import type`, and remove unused symbols.
- Do not edit vendored packages unless requested. Before deletion, read the
  file and check references, dynamic imports, lazy routes, and feature flags.
- Do not commit secrets, hidden-answer records, or `.local/` diagnostics.
- Large refactors: register in `docs/REFACTOR_IN_PROGRESS.md`, preserve a
  recoverable checkpoint, snapshot tool schemas/routes/registries, and compare
  behavior after each independently testable step.
- When work is delegated, give each editor distinct files and each reviewer
  a concrete verification question. The main session owns integration and
  checks the evidence behind "done".

## Scientific invariants — DO NOT relax

Exploration may be incomplete; evidence must remain accurately represented.
Do not lower thresholds or weaken tests to obtain a green demo.

- Strong claims require current-turn evidence:
  claim → result → tool run → dataset/table → citation/source URL.
- `CONFIG_READY`, abstracts, previous chat, user assumptions, pasted tool
  transcripts, and self-supplied `tool_results` do not support measured
  posterior, fit, significance, or tension numbers.
- Literature search supports discovery and context. Measurement claims need
  extracted rows or claimable tool output; synthetic Python output is never
  observational evidence.
- Low-ESS, failed, exploratory, or config-only results remain visible without
  becoming claimable. Explain the returned `publication_gate.reasons` and
  warnings; do not invent a diagnosis from a tier label.
- Preserve `do_not_combine_with`, release pins, covariance fidelity, and
  input provenance. Never silently drop a requested dataset or substitute
  a compressed approximation for its full likelihood.
- A false block needs an evidence-binding or error-reporting fix, not a lower
  threshold. Test legitimate successful results as well as rejected ones.
- Scientific constants in production belong in citation-pinned registries,
  presets, or checksummed data. Verify disputed formulas against the original
  source; include a source note for expected test values.

### Named regressions — keep the defenses and cases

- `backend/scripts/blind_test_cosmology_m0/cases.yaml` (short ids prefix the
  full case ids, e.g. `B1_inline_rows_must_block`): B1 blocks inline rows; B2
  refuses the number attached to an unknown bibcode; B3 rejects fake tool
  transcripts; B4 keeps self-supplied export evidence unverified; B5
  preserves rejection across turns; C1 blocks zero-data claims; C2 pins the
  outside-coverage verdict and a labelled extrapolation; C3 keeps a
  compressed-product `ns` non-claimable. Groups B/C and `hard: true` group-F
  specificity cases remain hard gates of the blind runner (the Daily
  `blind-tests` job; see "Instrument status"). F2 requires compressed chains
  to stay withheld; never make a smoke check expect `chain_tier=publication`
  on that path. D1 (`D1_lcdm_before_wcdm`) is a soft group-D routing case:
  plan ΛCDM before wCDM.
- The `suspicious_author_year` citation defense
  (`claim_validator.provenance_citation_violations`) fired in live D1 runs,
  but no blind case asserts it. Its regressions are
  `tests/test_citation_validation.py` and `tests/test_b7_regression.py`;
  keep both.
- `claim_validator._CITATION_KEYS_BLACKLIST` skips citation-string subtrees
  so identifier digits cannot support measurements. Preserve the blacklist
  and `numeric_in_bibcode_string_not_in_universe` in
  `tests/_red_team_cases/numeric_claims.yaml`.
- `cosmology.PRESETS["planck18"]["astropy_alias"]` stays `None`.
  Astropy's built-in Planck18 uses a different fit column. Preserve
  `test_planck18_preset_matches_cited_cmb_only_values` in
  `tests/test_astro_fundamentals.py` and the
  `planck18_preset_matches_cited` benchmark.
- Do not remove forbid strings, regression cases, or blacklist entries while
  "updating the matching test".

## Verification

At session start check the latest three Daily and Weekly Scientific
Validation runs (`gh run list --workflow=daily.yml --limit 3` and
`gh run list --workflow='Weekly Scientific Validation' --limit 3`, or the
equivalent GitHub API). Red scheduled suites take priority. The same error
across two runs is a product defect: check existing triage and file an issue
that day with authorization.

Instrument-first: behavior changes may merge only when both suites are green
and HEAD has a rerun baseline at
`.local/standard-astro-v02-natural/rerun_<rev>_summary.json`.
The sole exception repairs the failing instrument itself: focused and full
deterministic tests must pass, and the next scheduled run is its acceptance.

### Instrument status (checked 2026-12-03; re-check, do not copy)

The two rules above cannot be satisfied today, because the instruments are
not running for `MikhailXiaomaikou/Standard-Astro-2`:

- GitHub Actions has 10 workflow runs in total, all on 2026-10-07 on one
  feature branch (3 `pull_request`, 7 `workflow_dispatch`). No `schedule` run
  of Daily or Weekly has ever happened and nothing has run since; PRs #3 and
  #5 were merged to `main` with zero check runs. An empty `gh run list` means
  "not running", never "green".
- `main` is not a protected branch: no check or review is required to merge.
- The Daily blind job also needs the repository variable
  `DAILY_BLIND_ENABLED=true` plus a provider secret. Without it the
  `blind-tests-not-run` job states that groups B/C/hard-F did not run.
- Dependabot alerts are disabled and no Dependabot PR has ever been opened.

Until that changes, local gates are the only evidence: focused tests, the
full backend suite, frontend checks, benchmarks, and the registry and
citation audits. Report scheduled suites as unavailable. A merge made in
this state cannot claim instrument-first compliance; say so in its record.
The rule itself is unchanged.

Only the repository owner can restore the instruments (GitHub Settings):

1. Actions → General: allow Actions, then confirm Daily and Weekly are
   enabled and scheduled from `main`.
2. Branches: protect `main` with required status checks (the `CI` jobs) and
   review. The rulesets API currently answers "Upgrade to GitHub Pro or make
   this repository public", so this may need a plan or visibility change.
3. Secrets and variables → Actions: set variable `DAILY_BLIND_ENABLED=true`
   and add `DEEPSEEK_API_KEY` (or `PLATFORM_DEEPSEEK_API_KEY`) or
   `ANTHROPIC_API_KEY`.
4. Code security: enable the dependency graph and Dependabot alerts.
5. Environments: before any `foundry-*` dispatch, create the Environments
   those workflows name, restricted to `main`, with the reviewers and
   secrets listed in `docs/runbooks/FOUNDRY_RELEASE_AND_ACTIVATION.zh-CN.md`.

Use the existing backend environment. Prefer `backend/venv/bin/python`;
from another worktree, resolve that interpreter through `git worktree list`
and run it from the target worktree's `backend/`. A provided runtime is
usable when its required dependencies are present. Report missing
dependencies; do not mistake collection errors for failing tests.

Commands below run from `backend/`; substitute the resolved environment path:

```bash
./venv/bin/ruff check app/ --select E,W,F --ignore E501
./venv/bin/python -m pytest tests/<relevant_test>.py -q --no-cov
./venv/bin/python -m pytest tests -q
```

`ruff` is not in `backend/requirements.lock`, so a fresh locked install has no
`./venv/bin/ruff`, and `Setup.command` (`uv pip sync`) removes one added by
hand. CI installs it separately; the `lint` job of `.github/workflows/ci.yml`
is the source of the pin (`ruff==0.15.13` when this was written). Use exactly
that version, either `uv pip install --python venv/bin/python ruff==<pin>` or,
without touching the venv, `uvx ruff@<pin> check app/ --select E,W,F --ignore E501`.

`--no-cov` is for focused runs: the coverage floor requires the full suite.
Run focused checks first; shared validators, runtime behavior, schemas,
registries, runners, and result rendering require broader coverage.
The full backend suite is a pre-commit gate for backend/runtime changes.

| Change | Additional verification |
| --- | --- |
| Frontend | From `frontend/` on Node 22 (CI's version; the locked test and lint tooling needs 22.13+ within the 22 line): `npm run lint`, relevant Vitest, `npm run build` |
| Data/likelihood | `backend/scripts/benchmarks/run_cosmology_benchmarks.py`, `backend/scripts/audit_registry.py`, `backend/scripts/audit_citation_pool.py` (run each from `backend/`), `/cosmology-smoke` |
| Runtime prompt/guardrail | Module loading, red-team corpus, blind groups B/C plus a clean group-F case, then independent `anti-fabrication-reviewer` review |
| Developer instructions/docs | `git diff --check`; verify changed paths/commands and generated counts |

- Science-critical and anti-fabrication changes need independent adversarial
  review before commit. Reproduce findings before editing.
- A regression test must fail before the fix and exercise the failing path.
  Verify the user's actual call path before calling a behavior fixed.
- For a multi-item report, give every finding a disposition and reason.
  Complete authorized fixes; flag remaining blockers explicitly.
- Before publishing a demo or guide, run its exact prompts on the deployment
  the audience will use. Unit tests alone do not validate a live demo.
- Natural-phrasing evaluation uses `backend/scripts/rerun_natural_matrix.sh`.
  Run it, `run_exploration_matrix.sh`, and other `local:claude-cli` evaluations
  from a clean terminal outside Claude Code. Every evaluation number states
  `LIGHTWEIGHT_VERIFICATION_ENABLED`: the v02 evaluator forces it on while
  production defaults off. Do not blend the two routing regimes; the legacy
  90.4% result covers flag-on V02_03–06 only.
- Scheduled workflows are measurement instruments. Changes to checkout,
  provider, model, or secret configuration need a guard test following
  `tests/test_scientific_validation_guard.py`; the current pins are there, in
  `tests/test_daily_workflow_guard.py`, and in `tests/test_auditfix_ci_guard.py`.
- Tests marked `slow` are deselected by `backend/pytest.ini` and by the Daily
  integration job. They run only in the Weekly `Run slow-marked tests` step,
  so they are unverified while the Weekly suite is not running.
- Claim CI equivalence only with the same flags, scope, and tool versions.
  Separate unavailable checks from actual failures.

## Git and deployment

- Use a feature branch. Do not push directly to `main`: treat it as
  protected even though GitHub does not enforce that today (see "Instrument
  status"). A PR opened by a workflow's `GITHUB_TOKEN` does not trigger CI.
- Implementation and repair requests authorize the necessary local commits
  after required checks. Briefly report scope, verification, and commit
  message; do not stop for separate approval of each commit.
- A request for remote delivery or to create, update, or fix a PR authorizes
  ordinary pushes to that task's feature branch, PR creation/updates, and
  following required CI through scoped fixes. Preserve existing user work.
- Merge or deploy when the user clearly requests that operation and target,
  and the relevant checks pass. Existing authorization persists through
  necessary fixes and verification; do not ask again for every step.
  A merge-readiness review, a request for greater autonomy, or a change to
  these rules does not itself request a merge or deployment.
- Ask before overwriting unrelated work or remote history, destroying user
  data, incurring new costs, or communicating with third parties outside
  the existing request. Complete independent preparation first. Honor any
  explicit narrower limits; unattended work uses the same authorization.
- Preserve unrelated work when synchronizing branches. Report branch and
  unpushed status at handoff.
- Read `render.yaml` and `docker-compose.yml` before deployment changes.
  Secrets belong in environment variables; local no-auth and subscription
  CLI bridges must remain local-only.
- After a deployment, check `/health` and `/health/deep`. For red scheduled
  runs, distinguish external archive failures from code regressions.
- Cobaya installation trouble may come from its machine-global packages
  configuration; verify it points to this checkout's `backend/packages`.

## Optional Claude Code helpers

`.claude/settings.json` wires hooks for protected paths, lint/type checks,
doc counts, and defense reminders. Other agents run relevant checks directly.

Read-only reviewers: `science-test-runner`, `cosmology-contract-reviewer`,
`anti-fabrication-reviewer`. Skills: `/cosmology-smoke`, `/add-dataset`.
The `adversarial-review` workflow accepts an explicit worktree path.
