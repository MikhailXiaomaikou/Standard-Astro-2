# Standard Astro 2.0 implementation record

> Historical milestones below retain the evidence and limits of their own versions. The latest delivery is Alpha 2; see the final section, `docs/V2_COMPLETION_ACCEPTANCE_2026-09-10.md` and `docs/V2_COMPLETION_COMPUTER_USE_2026-09-10.md`. Earlier references to unavailable Redis, model evaluation or task adapters describe Alpha 1, not the current runtime.

## Goal and authorization

The user requested an independent Standard Astro 2.0 implementing the architecture plan discussed in this task. The authorized destination is this new local project. Implementation, isolated environments, necessary local fixes, tests, builds, services and checkpoint commits are in scope. No remote repository, push, old-project modification, merge, paid provisioning or deployment has been requested.

The original project and its user data must remain intact. This is a standalone repository, not a Git worktree of the old project. Research remains observational cosmology; evidence standards, scientific thresholds and protected tests are preserved.

## Source and isolation

- New directory: `/Users/chenkexuan/Documents/ChatGPT/STANDARD ASTRA/standard-astro-2`.
- Branch: `codex/standard-astro-2`.
- Source baseline: `f1479346a1baf7a10ed7b69e68c95b8c7980681e` from Standard-Astro main, verified remotely on 2026-09-10.
- Initialized a new `.git`, fetched this source object/history from the local source repository, and checked out the pinned baseline. No remotes configured. No Git alternates/shared worktree state intended.
- No old `.env`, credentials, database, runtime output, virtual environment or node_modules copied.
- Independent Python 3.11 environment with 196 hash-locked dependencies installed in `backend/venv`; independent frontend `npm ci` completed (571 packages).
- Reserved local defaults: API 8020, frontend 5220, optional dedicated Redis 6392, runtime state under `.local/runtime`.

## Completion criteria

1. Independent launch, application identity, configuration, database, runtime files and service ownership; simultaneous old/new operation is safe.
2. Shared runtime dependencies/reply validation and evidence-preserving chat recovery migrated onto the pinned source.
3. Persistent owner-scoped task/plan/step/event records and real supported tool execution, with cancellation/retry/restart rules and no invented scientific support.
4. Task UI shares server state, shows progress, evidence and limitations, and survives reload.
5. Meaningful focused tests, required full backend/frontend checks, source contracts, independent adversarial review and real local end-to-end checks on the actual new project.
6. Reproducible setup/start/status/stop, user instructions, versioned provenance and honest acceptance record. External-dependent checks remain explicitly unverified if unavailable.

## Completed work ownership

- Root: project bootstrap, dependencies, v2 task frontend, app integration, source/branding/documentation, full tests and delivery.
- `verify_runtime_shape`: completed full backend regression, combined coverage, runtime isolation and science audits.
- `design_science_migration_review`: completed runtime/chat port, chat task bridge, independent scientific review, setup and documentation.
- `v2_task_core`: completed task backend, PostgreSQL tests, live API/restart verification and final task frontend state fixes with regression tests.

## Baseline investigation

Latest source Daily run 34394213470 has two distinct failures. B3 echoes an unsupported number in refusal prose; the strict forbidden-string case still fails and must not be weakened. F1 receives an empty DeepSeek completion after extracting real rows but before fitting; no fit result exists. Raw provider response was not saved, so root cause beyond empty completion is unknown. Integration, Cobaya parity and evidence publication passed in that run. These are source baseline facts, not new-project test results.

The independent project can establish its own candidate baseline without modifying the old remote. Never describe old remote CI as green or use its results as validation of new code.

## Current milestone (2026-09-10)

- Independent launcher start/status/stop/restart verified: API 8020 and frontend 5220 currently running. Private runtime secrets and SQLite KV fallback; no Redis installed, so legacy Celery-dependent jobs remain unavailable. New database tasks work. No old process stopped. Nine launcher tests and eight setup tests passed; offline setup check passed.
- Runtime/chat refactor port: 225 focused backend tests initially passed; evidence/truncation recovery preserved. Chat task bridge completed and tested without injecting historical results as new-turn evidence.
- Task core: 38 focused SQLite cases, 36 PostgreSQL cases and 84 original research-program cases passed. Real six-step DESI DR2 BAO study uses the original planner, computation, evidence, fact-check and report tools. Frozen schema 0a20b4c5d6e7. Isolated PostgreSQL cluster 55492 stopped after verification.
- Live API harness passed seven acceptance checks, including cross-account isolation, version conflicts, real reports, cancellation/retry and an actual service restart. Pending work resumed with six accepted attempts for six steps, without repeating completed steps. Evidence: .local/task-api-qa/report.json.
- Frontend workbench and chat bridge completed and frozen. Final verification: 312 tests in 35 files, lint, the documented production build and five Playwright checks passed. State regressions now cover failed result revalidation, revoked permissions, sidebar pagination, stale versions and late responses after account switches. Source/log hashes are recorded in .local/qa/frontend-acceptance.json. Build requires the documented VITE_API_URL; Playwright used its supported system-Chrome option because the standalone Chromium download was absent.
- Scientific audits: 23 benchmark pass/0fail/2skip, registry34clean/citation34clean; full data loader/hash audits clean. Real DESI DR2 remains EXPLORATORY; independent Union3 profile agrees, still WITHHELD. See docs/V2_SCIENCE_ASSET_NOTES.md.
- Final backend verification passed: 4419 passed, 8 skipped, zero failures/errors, combined coverage 68.8535% against the unchanged 55% floor, and CI Ruff passed. All 4427 selected cases were reconciled individually; only two import-time randomized UUID parameter IDs required explicitly recorded normalization. All 638 backend source/test file hashes and the file set remained unchanged. Evidence: .local/qa/accepted-backend-20260910/verification-summary.json. Earlier missing-pip, extra QA-role and old-origin premise failures were fixed without weakening scientific or authorization checks. The default runtime path was corrected to the project root with a fresh-interpreter regression. SQLite migration upgrade/downgrade/upgrade, schema drift and foreign-key checks passed.
- Final launcher isolation includes project-owned Astropy/Lightkurve/Astroquery XDG subdirectories, Dustmaps configuration, Matplotlib configuration and disabled implicit netrc credentials. Eighteen script tests and real-library/no-network positive-control checks passed while retaining HOME. The final services were restarted; health reports 2.0.0-alpha.1, own-origin CORS is allowed, the old origin is rejected and an unauthenticated task read returns 401.
- Real browser checks completed account creation, two versions of the DESI task, reload, historical result reading, chat context and a 390px mobile viewport. The final six-step report was read and verified. An H0 anchor comparison was also created and executed from the real UI, returning the registered values with appropriate limits. Download bytes are covered by Playwright; the browser-plugin download event timed out and is not counted passing. The QA browser was logged out and returned to the home page for delivery.
- Compatible dependency patches removed three high-severity npm audit records. Four records remain in two advisory chains (MapLibre through Plotly, and the Vitest mocker). Major-version remedies require separate compatibility work; details are preserved in .local/qa/full-backend-20260910/npm-audit-assessment.md.
- Original source main f1479346 remains pinned. The delivery is recorded on the independent local branch; no remote is configured and no paid model/API call was made for this build.

## Delivery status

Local Alpha 1 implementation and required local acceptance are complete. The source, scripts and documentation are recorded together on codex/standard-astro-2; resolve the delivery revision with git log. No remote delivery was authorized. The live application remains at http://127.0.0.1:5220; Start.command and Stop.command manage only its owned services. All QA processes have ended.

docs/V2_ACCEPTANCE.md records exact results, skipped checks and known limits. All old-tool task adapters, arbitrary automatic research plans, formal Union3 Worker/CMB execution, real model evaluation and the two unresolved dependency-advisory chains remain outside this completed Alpha 1 acceptance. No publication qualification or model-capability improvement is claimed. The original project's pre-existing dirty-file set and HEAD 4e0f86e40a7e47211ae68fe1aece8a3ff852a996 remain unchanged by this work.

This record supersedes the earlier design document's "proposal only" status for this new project. The old plan remains a design source; no automatic continuation mechanism has been created.

## Computer Use follow-up (2026-09-10)

The user requested direct Computer Use testing of the delivered Alpha 1. Tested source: 58b69d1ce26fc31125e757d7fac93379d34ecf1e, branch codex/standard-astro-2. All UI operations used node_repl with @oai/sky in Chrome; no DOM, Playwright or direct API calls substituted for the GUI. Source was inspected read-only to explain findings. No application source changes, real provider keys, paid model calls or old-project changes were made.

Sixteen grouped checks produced eleven passes and five confirmed issue groups. Actual BAO and H0 tasks completed; reload, historical versions, cancellation before execution followed by retry, GUI downloads and logout guards passed. At that test-only milestone, issues remained open: no-key Enter bypasses the disabled send button; key-storage/HTTPS copy is inaccurate; multi-task mobile layout clips scientific limitation text; the frontend seed maximum disagrees with the backend contract; Chinese mode leaves substantial English/internal event names. The mobile finding supersedes any broader inference from the earlier 390px smoke check: no page-level overflow does not prove text is fully visible.

Detailed reproduction steps and coverage limits are in docs/V2_COMPUTER_USE_TEST_2026-09-10.md. Private evidence is under .local/qa/computer-use-20260910/. Two CU-labelled QA research records remain for reproduction. The QA account was logged out; device emulation and DevTools were closed. Services remain running as before. No remaining test jobs or automatic continuation are active. Next implementation work should address the P2 findings and reproduce the same GUI checks; this follow-up delivered a test report without changing application behavior.

## Completed repair of Computer Use findings (2026-09-10)

The user authorized fixing all five reported issue groups. Work starts from 58b69d1 on codex/standard-astro-2; preserve the preceding test report and record edits. Scope: frontend readiness behavior, accurate key copy, mobile task layout, seed-range alignment and Chinese localization of the observed account/chat/task surfaces. No changes to scientific computation, evidence rules, backend contracts, real keys, old project or remote delivery are needed.

Ownership: v2_task_core handles task layout/seed and their regressions; verify_runtime_shape handles chat guard/localization and regressions; design_science_migration_review handles account/settings copy/localization and regressions. Root integrates translations, corrects onboarding/event copy, reviews changes, runs required frontend checks, repeats Computer Use scenarios and records delivery. Completion requires all CU-01 through CU-05 addressed, appropriate regression tests and frontend lint/build passing, GUI rechecks with preserved scientific limits, and a local checkpoint commit. Current blockers: none. This independent repository has no remote or its own scheduled CI; previous-project CI is not acceptance evidence for this repair.

All five findings are now resolved. The common chat send guard retains the draft and history when the service is not ready; interrupted-reply retries update their old marker only after the guard succeeds, retaining evidence. IME composition Enter is excluded. Key copy accurately distinguishes encrypted account storage from deployment-dependent transport. The mobile grid and sidebar can shrink while their task list remains scrollable. The seed input now accepts the existing backend maximum of 4294967295. Observed account/chat/task labels and failure explanations have Chinese translations, without rewriting historical provider messages.

Final verification: 337 frontend tests in 37 files passed, lint passed, and the documented production build passed. The initial build caught a stale test-component argument; it was fixed before the final unit suite and build. All eight Playwright tests passed with one worker and the process exited 0. An earlier two-worker attempt passed its assertions but exited 1 because worker shutdown timed out; preserve that unsuccessful run separately. No assertion or test configuration was weakened. Logs: .local/qa/cu-fixes-20260910/. Backend, scientific computation and contracts were unchanged, so the backend suite was not rerun for this frontend-only repair.

Root completed eight targeted Computer Use groups in Chrome using @oai/sky, including 390px and 360px layouts with four real tasks, a fresh onboarding window, account language switching, missing-service Enter and button behavior, readable retry events, and the maximum-seed BAO task. The real BAO v3 completed all six steps at 14:17:11 with seed 4294967295 preserved in its input record. Scientific limitations remain exploratory and explicitly exclude an independent H0 measurement or publication qualification. Evidence: .local/qa/computer-use-20260910-fix/. Independent review confirmed the shared guard, preservation of prior retry evidence, localization keys and unchanged default English scientific failure explanations.

Delivery: all five repair criteria are satisfied; this record and docs/V2_COMPUTER_USE_TEST_2026-09-10.md accompany the local checkpoint on codex/standard-astro-2. No remaining test jobs, repair blockers, remote changes or automatic continuation are active. API 8020 and frontend 5220 remain running. The QA account was logged out and temporary GUI test state was closed. Real provider calls, real key lifecycle, whole-application translation and additional-browser compatibility remain outside this verified repair. No next action remains within CU-01 through CU-05.

## Complete original architecture: Alpha 2 (2026-09-10)

The user requested completing the full design and testing it. Work resumed from the clean independent `55001ac` baseline, with scope and model acceptance inputs preregistered in local checkpoint `758d6bb`. The original design remains archived in `docs/DESIGN_SOURCE_2026-09-10.md`; its exclusions were preserved.

Alpha 2 implements shared task identity across chat, research and the enabled registered-source entry; versioned plans, events, original-record links, owner checks and cumulative budgets; the formal Union3 adapter with original Worker ownership, bounded control retries, receipt recovery and unchanged review/publication gates; and the original single-cell DESI research matrix. Old plans and records remain readable. The task layer projects evidence without promoting historical or nested diagnostic results to new scientific claims. SQLite startup/Alembic checks, actual PostgreSQL transaction ordering, independent Redis setup and lifecycle scripts were completed and verified.

Final backend acceptance: 4,495 passed, eight skipped, zero failures/errors, 4,503 selected cases exactly reconciled, 69.2118898% combined coverage above the unchanged 55% floor, Ruff passed, all 653 backend application/test files unchanged during the run. Real PostgreSQL: 142 passed plus actual migration/no-drift checks. Frontend: 355 tests in 38 files, lint/build and nine serial Playwright fixture cases passed with 142 unchanged frontend files. Original scientific instruments: 23 benchmark passes, two flag-gated skips, registry and citation audits each 34 clean. Final evidence locations and exclusions are listed in the acceptance report.

Actual existing-subscription CLI checks ran the original eleven B/C/hard-F cases with 26 model calls and no transport failure; all hard cases passed. Six separate architecture samples used seven calls and were independently compared with the six-call baseline. These fixed checks are not a full unseen evaluation or proof of better scientific reasoning. Inherited qualitative inaccuracies and an old false withholding condition remain explicitly recorded. No paid resource was provisioned, old key copied, prompt changed or scientific threshold weakened.

The real Reader/new Task/API/Redis/Celery/Worker path produced signed artifacts, then correctly retained original `WITHHELD` because the host has no trusted OCI image identity. Positive formal release through trusted verification, human approval and evidence-pack qualification remains unverified in this environment; formal task admission is disabled by default. This limitation is not a fabricated successful scientific run.

Computer Use separately exercised the live application through Chrome and `@oai/sky`: old history, no-key draft retention, shared H0 task creation/start/refresh, plan revision and draft cancellation/retry, legal and invalid seed boundaries, actual final six-step matrix execution, report reading, real JSON/Markdown downloads, 360/390px checks, logout guard and restored login. Final matrix downloads exactly match the API record. The empty-seed NaN warning discovered during testing was fixed and retested without defaulting an invalid input to zero.

Live updates preserved all previous tasks, versions and secret hashes. Final isolated restart recovery accepted one queued H0 execution without a notification or repeat submission. Actual application SQL statements rose from 20 to 21 for the same H0 case, with four commits in both; the one additional INSERT stores the record association. Local list and restart timings are observations, not an improvement or scale claim.

The local deliverable is complete on `codex/standard-astro-2`; resolve its commit through `git log`. The application remains running at 5220/8020 with its own Redis 6392, worker and beat. Temporary QA services, including PostgreSQL 55494, were stopped. GUI device emulation and DevTools are closed; the local QA account remains on its final matrix result for inspection. Existing research data, old project and remote history remain unchanged. No push, merge, deployment or automatic continuation is active. The private release-source manifest binds the final commit to the tested source hashes.

Final staging removed exactly one extra terminal LF from each of `claim_audit_lifecycle.py` and `Union3SourcePicker.tsx`. No other byte changed in either file; Python AST and task runtime bindings are unaffected. The original full-suite/model/Worker evidence is preserved with its original hashes, and the two formatting-only differences are explicitly mapped in `final-format-cleanup/verification.json` and the release manifest. Focused cancellation regressions, Ruff and frontend checks were repeated for this cleanup; the final acceptance report distinguishes their evidence from the earlier full runs.
