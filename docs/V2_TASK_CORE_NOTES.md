# Standard Astro 2 task coordinator implementation record

## Authorization and isolation

The user requested an independent Standard Astro 2.0 project. This implementation
is in the new `standard-astro-2` repository. It does not modify or depend on the
old project's database, credentials, artifact directory, or running processes.
Scientific executors were retained from the baseline and are called through the
existing `execute_tool` entry point. No model call or paid service is required for
either implemented workflow.

## Implemented task paths

1. `h0_anchor_comparison`: one real `compare_luminosity_distances` call in
   `h0_anchors` mode. Inputs select two different curated cosmology presets.
   It compares published anchors, not a galaxy sample or a new measurement.
2. `desi_dr2_bao_lcdm`: six persisted steps: `plan_research_program`, `build_cosmology_likelihood`,
   `run_cosmology_likelihood_chain`, `build_evidence_graph`,
   `verify_research_facts`, `export_research_report`. Dataset is fixed to
   `desi_dr2_bao`, model to `lcdm`, display samples to 4000. The random seed
   is explicit and bounded. The original released mean-vector and full
   covariance verification, priors, source provenance, numerical diagnostics,
   publication gate, and report sanitization remain authoritative. The real
   planner's output is checked against the fixed dataset/model scope and becomes
   the report's authoritative plan. Successful configuration is not presented
   as a failed attempt when the same task plan records its matching non-blocked
   numerical execution; unmatched, failed, or blocked runs remain visible.

The coordinator does not support arbitrary tools, code, datasets, priors, or
client-authored evidence. The generic research matrix was deliberately not used:
existing matrix defaults may add scientific combinations outside BAO-only scope.

## Data and commands

Five new tables store owner-scoped tasks, immutable plan versions, step state,
append-only execution identities, and sequenced events. Existing `ResearchJob`
records retain every actual attempt and its existing server result attestation.

`/api/research/tasks` supports create, list, detail, start, cancel, retry,
new plan version, events after a sequence cursor, and historical results.
Writes require an active owner. Idempotency keys are owner-scoped; replaying the
same key with different canonical inputs returns 409. Lifecycle commands require
the current optimistic state version. Events and associated state mutations are
committed together. The feature is hidden when `research_tasks_enabled` is false.

Plan versions freeze all inputs, step definitions, dependencies, relevant
scientific source file hashes, actual vendored data hashes, and numerical
dependency versions. A changed runtime requires a new plan version; the old
signed results remain readable. The existing result HMAC additionally binds task
ID, plan version, plan hash, step key, and runtime manifest hash through the
server-owned execution arguments. Rewriting a plan hash cannot rebind an old
signed result to another plan.

Each evidence/report input is reconstructed exclusively from independently
verified predecessor jobs of the same task plan. Missing/tampered predecessor
records or files withhold execution. Historical output is returned with
`read_only=true` and `new_turn_claim_trust=false`; opening an old task is not
authority to use its results as a new chat turn's evidence.

## Execution, recovery, and cancellation

The database is the pending queue. The coordinator scans it on startup and every
second, claiming one next step per task with an atomic state-version update.
Multiple coordinators cannot claim the same task version. Steps have a bounded
240-second tool deadline and a 300-second acceptance lease. Completion checks the
lease deadline and token in the acceptance UPDATE, independently of the recovery
scanner. A cancelled or expired execution cannot overwrite a newer attempt.

Queued work resumes after a restart. An expired running attempt is recorded as
interrupted and requires explicit retry; this is a whole-step retry, not sampler
checkpoint continuation. Completed same-plan predecessor results are verified
and reused. Failed attempt rows are retained. Plan replacement is prohibited
while a task is queued, running, or awaiting cancellation.

Cancellation of queued work prevents execution. Cancellation of a running tool
revokes result acceptance and remains `cancel_requested` until the tool returns
or recovery observes an expired lease. A returned tool confirms physical stop;
deadline expiry or an interrupted process does not. These distinctions are
available as `stop_confirmed`. The legacy job API rejects cancellation/retry of
task-owned inline jobs, requiring the versioned task commands instead.

Task creation/commands, dispatch, and result persistence lock the active owner
and check the existing external deletion tombstone. The existing account-erasure
FK traversal and reverse table ordering automatically cover all five tables;
tests confirm deletion of one owner's tasks/jobs while another owner's task
survives. A late callback cannot resurrect a deleted or inactive owner.

## Scientific status

`task.status=completed` means the required operations finished. The task aggregate
never asserts publication readiness. The anchor path is partial, and the real
DR2 chain in validation remained exploratory. Its original missing-chain,
R-hat/ESS, importance-sampling, and model-adequacy limitations were preserved.
The fact-check tool can pass a limited scope statement; that result never
upgrades the chain or task to publication-ready.

The final result includes the exact final tool output and ordered `step_results`.
The report's existing `markdown`, `paper_draft_markdown`, `bibtex`, and
`report_package` fields can be downloaded by the user interface. Original
numerical diagnostics remain in the `run_likelihood` step result.

## Verification checkpoint

- 38 focused task, report-integration and legacy-job tests passed on SQLite,
  including the actual original anchor tool and full six-step real DESI DR2
  workflow (no science-tool mock, real artifact ownership storage in the test DB).
- 36 task/report tests passed on a disposable PostgreSQL 16 instance, including
  concurrent duplicate create/claim tests, lease fencing, owner deletion,
  retry history, and tamper rejection.
- All 84 existing `test_research_program.py` regressions passed after the scoped
  preparation/report classification change. Production scientific thresholds
  and non-run/blocking records remained intact.
- `scripts/verify-v2-tasks.py` provides repeatable live API verification against
  port 8020 after checking the exact 2.0 application identity. It creates only
  synthetic local QA accounts and records no credentials. Its optional
  `--restart` mode restarts only this checkout's services to validate pending
  work recovery. The result is written to `.local/task-api-qa/report.json`.
- The live six-step API check with `--restart` passed at
  `2026-09-10T03:50:00Z`: real BAO computation/report, versioned history,
  idempotency/conflicts, event sequencing, owner isolation, cancellation/retry,
  and pending-work recovery after actual service stop/start. The restarted task
  completed all six steps with exactly six execution attempts. The prior
  five-step API record is preserved as `report-five-step.json` beside it.
- Additional final checks and the repository-wide coverage/build/migration
  results are maintained in the parent `V2_BUILD_RECORD.md`.

## Remaining boundaries

This is a bounded task system supporting the two workflow definitions above.
It does not claim to migrate every old scientific workflow. In particular,
formal Union3 Worker execution still belongs to the existing signed registry,
Worker enrollment, Claim Audit, and publication protocols; this coordinator
does not manufacture a Worker receipt or promote inline runs into formal audits.
The existing chat runtime remains available separately, and historical task
links do not implicitly provide new-turn scientific evidence. Long scientific
jobs beyond the bounded inline paths need an adapter to the existing Worker
protocol before they can use task recovery guarantees.
