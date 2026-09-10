# Standard Astro 2.0 — architecture completion record

## Goal and authorization

On 2026-09-10 the user requested completing the full design and then testing it. The source of scope is `DESIGN_SOURCE_2026-09-10.md`, applied to this independent project. Baseline: `55001ac`, branch `codex/standard-astro-2`, clean worktree at entry. Existing Alpha 1 and Computer Use acceptance remain historical evidence, not new test results.

Authorized: local implementation, declared local dependencies, migrations within this project, scoped fixes, automated and Computer Use tests, recoverable checkpoints and local commits. Preserve existing local research records. No old-project writes, old-account/data import, remote push/merge/deployment, external messages, purchases or new paid resources. The independent repository has no remote or scheduled CI; old-source CI failures cannot count as new-project acceptance.

## Design interpretation

Complete stages 0–6 of the original design: baseline and contracts; retained boundary refactor; unified records and legacy associations; a registered formal Union3 workflow adapter alongside the existing DESI sample; shared evidence projections; matching chat/research entry points and checked final output; compatibility, recovery and rollback drills.

The original plan explicitly excludes arbitrary scientific DAG editing, new model providers, arbitrary code execution, new scientific methods/datasets, changed tool visibility/prompts/stopping rules, microservice migration, novel cross-turn evidence rebinding and arbitrary sampler checkpoint recovery. These are not completion prerequisites. Supported workflows and their remaining legacy entry points must be inventoried explicitly; do not silently rename a missing formal workflow as an exploratory substitute.

## Completion matrix

| Stage | Required result | Current status |
| --- | --- | --- |
| 0 | Current contract/default/source snapshots, source-defect separation, acceptance inputs and environment inventory | In progress |
| 1 | Existing runtime dependencies, shared validation and message restoration retained under regression | Implemented in Alpha 1; revalidate affected paths |
| 2 | Task associations to existing workspaces/jobs/attempts/audits/evidence; repeatable owner-safe legacy projection | Gap investigation |
| 3 | Registered formal workflow uses original execution ownership, gates and durable records; budget survives retries | Gap investigation |
| 4 | One evidence projection across task, original audit/job and report, without duplicated scientific decisions | Gap investigation |
| 5 | Chat and research share task identity/status, event recovery and verified final-output rules | Gap investigation |
| 6 | Supported entry inventory, old-record compatibility, migration/rollback/recovery drills, required suites and actual GUI | Pending integration |

## Ownership and current work

- Root: scope integration, baseline/environment evidence, migration/runbook tooling, final full-suite/scientific/GUI acceptance and delivery.
- `v2_task_core`: investigate and then own task/backend contracts, execution adapters and associated tests; implementation boundaries to be fixed before editing.
- `verify_runtime_shape`: investigate and then own chat/frontend integration and related regressions; coordinate the backend contract first.
- `design_science_migration_review`: independent design-gap audit and formal science/environment review; later independent implementation area to be assigned.

Current work is read-only gap analysis and source freezing. All participants share this repository; no concurrent ownership of an edited file. Source services remain running at API 8020 and frontend 5220. Isolated QA PostgreSQL is available from the prior run but stopped. Redis and a Docker executable were not found on PATH during entry inspection. Real model availability is not yet verified. Do not print or copy credentials into evidence.

### Stage 0 checkpoint

The committed baseline's 141 contract source files were copied with original values and hashes to `.local/qa/completion-20260910/baseline/`; a complete committed-source archive is also preserved. The repeatable command is `python3 scripts/snapshot-v2-contracts.py --revision 55001ac --output <new-directory>`. Runtime secrets and ignored data are excluded.

Architecture-specific natural-language smoke cases are frozen in `research/V2_ARCHITECTURE_ACCEPTANCE_CASES_2026-09-10.json` before execution. They use the already installed subscription CLI, with actual model calls and both lightweight states reported separately. They do not replace the preregistered full v0.2 campaign and cannot demonstrate scientific/model improvement. Authentication status is available, but a successful real completion is not yet verified.

Implementation ownership is now fixed: the task owner edits task contracts/models/coordinator/adapter/migration and the smallest required Union3 transaction boundary; the frontend owner edits task/chat UI and the identified missing timeout-validation SSE field; the migration reviewer owns independent history/rollback tooling and tests. Root owns configuration/lifecycle integration and baseline/acceptance tools. Formal scientific verdicts must project the original audit; checked, restricted output may still be displayed without becoming publication-qualified.

## Verification and recovery

Use focused regressions before the full backend suite with its unchanged coverage floor, frontend unit/lint/build/Playwright checks, PostgreSQL concurrency tests, original scientific benchmark/registry/citation checks and independent adversarial review. Computer Use must exercise the actual final UI. Mocked provider/worker cases test contracts only; record real dependency checks separately.

Before changing live storage, make a consistent project-local backup. Rollback stops admission of new execution versions while preserving records and matching execution ownership until drained or explicitly cancelled. Never delete task tables or restore an old whole database over newer user data as routine rollback. Each milestone records current files, test outcomes, active jobs, blockers and next action here.
