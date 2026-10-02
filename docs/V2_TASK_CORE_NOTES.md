# Standard Astro 2 task coordinator implementation record

## Authorization and isolation

The user requested an independent Standard Astro 2.0 project. This implementation
is in the new `standard-astro-2` repository. It does not modify or depend on the
old project's database, credentials, artifact directory, or running processes.
Scientific executors were retained from the baseline and are called through the
existing `execute_tool` entry point. No model call or paid service is required for
the bounded inline workflows.

## Implemented task paths

1. `h0_anchor_comparison`: one real `compare_luminosity_distances` call in
   `h0_anchors` mode. Inputs select two different curated cosmology presets.
   It compares published anchors, not a galaxy sample or a new measurement.
2. `desi_dr2_bao_lcdm`: six persisted steps: `plan_research_program`, `build_cosmology_likelihood`,
   `run_research_matrix`, `build_evidence_graph`,
   `verify_research_facts`, `export_research_report`. Dataset is fixed to
   `desi_dr2_bao`, model to `lcdm`, display samples to 4000. The random seed
   is explicit and bounded. The original released mean-vector and full
   covariance verification, priors, source provenance, numerical diagnostics,
   publication gate, and report sanitization remain authoritative. The real
   planner's output is checked against the fixed dataset/model/probe/question
   and exact single-cell matrix scope and becomes
   the report's authoritative plan. Successful configuration is not presented
   as a failed attempt when the same task plan records its matching non-blocked
   numerical execution; unmatched, failed, or blocked runs remain visible.
3. `union3_registered`: the original registered Audit, Worker, independent
   verification and review/pack stages, with actual record and attempt links.
4. `galaxy_absmag_sfr` (2026-10-02, undergraduate semester adapter): four
   persisted steps over an owner-uploaded catalog CSV: `analyze_galaxy_absmag_sfr`,
   `build_evidence_graph`, `verify_research_facts`, `export_research_report`.
   The analysis tool is dispatched only by the coordinator and is absent from
   every prompt manifest. Inputs are strict (upload path, column profile,
   bounded redshift cuts, sSFR split, bootstrap count, seed, row cap, source
   note); the result is always exploratory with `publication_ready=false`
   and explicit gate reasons (user-declared provenance, no K-correction,
   magnitude-limited sample). See `plan/galaxy-absmag-sfr-semester-adapter.md`.

The coordinator does not support arbitrary tools, code, datasets, priors, or
client-authored evidence. New DESI plans execute the original research matrix
from the exact signed planner predecessor, with one `desi_dr2_bao` / `lcdm`
cell. No matrix defaults, alternate-probe combinations, extended-model sampler
or duplicate direct-chain execution are added. The cell remains a diagnostic
inside the signed matrix container; it is not represented as an independently
signed scientific result. Earlier five- and six-step direct-chain histories
remain readable with their original bindings; an existing active definition is
never silently switched to the new matrix shape.

## Data and commands

Six new tables store owner-scoped tasks, immutable plan versions, step state,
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
FK traversal and reverse table ordering automatically cover these task tables;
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
numerical diagnostics remain inside the `run_matrix` step's original matrix
cell result; earlier histories retain their `run_likelihood` step result.

## Alpha 1 verification checkpoint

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

The full-design implementation adds `union3_registered` through the original
signed registry, Claim Audit, HTTPS Worker, independent verifier and Evidence
Pack services. It adds no primary numerical executor and changes no scientific
gate. Enabling that workflow requires its separate takeover flag and all
original source, registry, Worker and signing capabilities. A local fixture or
an untrusted Worker environment is not formal reproduction acceptance. Existing
history stays read-only and never grants new-turn scientific trust.

## Full-design task-core checkpoint (2026-09-10)

The schema migration is `0b21c5d6e7f8` over `0a20b4c5d6e7`. Executable new tasks
use `standard-astro-task/2`; older tasks remain readable, and unknown execution
protocols cannot be claimed, cancelled or controlled by this coordinator.
Record-only associations use real owner-validated jobs, audits, attempts and
packs, with no invented historical plans/events. The separate record,
execution, intake and per-workflow switches permit stopping new work while a
matching coordinator drains admitted work.

Task plans now bind owned workspace/chat context, registered source extraction,
registry/data/runtime identities and actual execution references. Retrying and
editing plans preserve cumulative budgets. The original Worker remains the
only primary-attempt allocator. Managed verification/finalization calls share
one database admission ledger across Celery, its reconciler, public services
and the task scanner: six calls maximum per control phase, the original
15/30/60/120/240-second retry backoff, and durable elapsed-time limits. Original
verification and finalization exception semantics are kept distinct. Waiting
for independent human review performs no numerical recalculation and spends
no control attempt. An explicit retry of withheld finalization reuses the
primary result and the remaining control allowance.

Original receipt/pack writes atomically record their admitted control binding.
After a lost control acknowledgement, recovery validates the original signed
receipt, source/artifacts and finalized pack before finishing that same attempt;
it neither recomputes nor charges twice. An expired uncompleted control lease
records an interrupted attempt and estimated elapsed time. Physical stopping
remains unconfirmed across later retries/cancellation when an earlier Worker
or inline/control execution has no stop acknowledgement. Lease identities and
private retry scheduling records never appear in public budget responses.

Final scoped command (SQLite):

```text
venv/bin/python -m pytest tests/test_research_tasks_control.py tests/test_research_tasks_formal.py tests/test_v2_task_adversarial.py tests/test_union3_research_loop.py tests/test_research_tasks.py tests/test_research_tasks_extended.py tests/test_v2_task_migration_drill.py -o addopts='' -q
```

Result: **94 passed in 18.68s**. Scoped Ruff over the task services, original
Union3/Worker adapters and new tests passed; `git diff --check` passed. These
tests include signed test-only protocol fixtures, not a claim of independent
human approval or production Worker trust. The parent owns final PostgreSQL,
whole-repository and real Worker acceptance records. App/test files were
released for those checks after this checkpoint; this agent made no commit.

## Matrix design completion checkpoint

The design's explicit matrix-execution acceptance is now implemented for new
DESI plans. The coordinator passes the actual same-plan, verified planner
result to `run_research_matrix`; it rejects another question, probe, dataset,
model, extra cell or comparison-anchor flag before dispatch. Both normal seed
20260910 and maximum accepted seed 4294967295 were executed through the real
six-step task path. Each used exactly one original likelihood-chain call with
`allow_emcee_fallback=False`. Original matrix/cell diagnostics, the task's
publication withholding, and the report's fact-check distinction were retained.

The original `execute_tool` normalizes the matrix's top-level analysis status
to `partial`; its `claim_scope=research_matrix_diagnostic`, `__do_not_claim__`
and publication limits remain intact. No executor/normalization or science gate
was changed. The report's existing task-specific configuration-classification
helper now also recognizes its matching, non-blocked matrix cell under the same
task/plan/runtime binding. Different bindings, changed result plans and blocked
cells retain their original failure/limitation descriptions.

Final task scope command adds `tests/test_research_tasks_matrix.py` to the
previous command: **111 passed in 26.79s**. The unchanged original 84-test
research-program suite passed after the report helper adjustment. Scoped Ruff
and `git diff --check` passed. New regressions also preserve the old five- and
six-step signed histories, reject hot replacement of queued definitions, and
prevent a signed matrix container from upgrading whole-task publication status.
The live API verifier script now requires the real matrix step. Final full
backend, PostgreSQL and GUI checks remain owned by the parent acceptance run.
