# Standard Astro 2.1

A standalone research workbench for observational cosmology and a narrow,
fixed set of galaxy experiments. You save a research task from the chat or the
Research page, then follow its plan, computation progress, raw evidence, and
report. Switching pages or reopening the app shows the same task.

The current release is **2.1 (`2.1.0`)**. It keeps the persistent research-task
architecture of 2.0 and adds **Astrophysics: a frozen NewtonNet → SDSS
star-formation-rate (SFR) replay**. The replay genuinely recomputes the learned
gravity, tidal indicators, predictions, and error intervals, and exports a
report and a prediction table. It does not retrain, and it never presents the
original sample's results as new observations. Upgrading keeps this project's
existing accounts and tasks. See the [2.1 release notes](docs/V2_1_RELEASE.md).

The trusted-image success path for the formal Union3 workflow still depends on
environment conditions; what has actually been verified is that a refusal is
recorded faithfully. The historical passes and limits of 2.0 are in the
[final acceptance report](docs/V2_COMPLETION_ACCEPTANCE_2026-09-10.md) and the
[hands-on UI test](docs/V2_COMPLETION_COMPUTER_USE_2026-09-10.md). Those records
do not mean 2.1 has re-passed the same checks.

Repository: [MikhailXiaomaikou/Standard-Astro-2](https://github.com/MikhailXiaomaikou/Standard-Astro-2)
(private). It holds the source and version history. Branch layout and sync
steps between local and remote are in the [GitHub sync notes](docs/V2_GITHUB_SYNC.md).

## Contents

- [Features](#features)
- [Capability limits](#capability-limits)
- [Quick start](#quick-start)
- [Project structure](#project-structure)
- [Configuration](#configuration)
- [Scripts](#scripts)
- [Deployment](#deployment)
- [Architecture](#architecture)
- [Contributing](#contributing)
- [License and provenance](#license-and-provenance)
- [Further reading](#further-reading)

## Features

### Research tasks

Four task adapters are available:

- **Published H₀ anchor comparison.** Compares two published results from the
  registry and keeps their sources and method limitations. This is not a new
  H₀ measurement.
- **DESI DR2 BAO · ΛCDM.** Uses the bundled, SHA-256-verified measurement
  vector and full covariance. The task generates a bounded research plan,
  prepares the likelihood, runs a one-cell research matrix (DR2 BAO × ΛCDM),
  collects evidence, checks the written statements, and produces a report. The
  matrix uses the original scientific executor; the dataset, model, and sample
  count are fixed, and the random seed is saved with the plan.
- **Union3 registered-source workflow.** Picks a source already saved in the
  research workspace, extracts claims, and selects a compatible workflow, then
  hands it to the original research Worker. The existing claim audit,
  independent verification, human review, and evidence-pack mechanisms still
  apply. This adapter is **off by default**; see
  [Capability limits](#capability-limits).
- **Gravity and star-formation rate · frozen replay.** Recomputes tides for
  2,224 directed neighbour records from the original frozen weights, and
  recomputes predictions for 292 held-out galaxies, comparing plain inputs,
  analytic gravity, and NewtonNet gravity. The page shows numerical checks,
  per-group error intervals, and scientific limits, and exports a Markdown
  report, CSV, and full JSON. See the [Newton–SFR guide](docs/NEWTON_SFR.md).

### How tasks behave

- A task stores plan versions, events, and execution records. Whether it can be
  started, cancelled, or retried is decided by the server's current state.
  Cancellation requests and confirmed stops are shown separately.
- Computation attempts, independent-verification attempts, and review/packaging
  attempts are counted separately. Retrying does not reset cumulative limits.
- After a restart, the coordinator resumes steps that can continue. Executions
  that cannot resume keep a failed or interrupted record; nothing pretends a
  computation finished.
- To create a task from chat, type a research question and choose
  **Create task in chat**, check the goal, workflow, and parameters, and save.
  The app saves this account's conversation first, then links the task. The
  chat card and the Research page can start, cancel, and retry the same task,
  and a saved conversation still finds its linked task. None of these task
  entry points require sending a chat message to a model first.
- Plans come from the parameters you confirm, the existing rule-based planner,
  and registered tools. The model cannot freely write or alter an arbitrary
  research pipeline. Ordinary AI chat keeps its original streaming tool
  channel; supported research tasks show their saved progress through the
  shared task channel, and report text and downloads are released only after
  server-side verification.
- Workspaces, computation jobs, attempts, claim audits, and evidence packs keep
  their own records. A task links to them for real; it does not reconstruct old
  plans from chat text or take over old computations. Historical results are
  for review only and never automatically count as evidence for numbers in the
  current chat turn.
- New DESI tasks show the actual matrix and each computation cell's status.
  Expanding a cell shows the original diagnostics, a parameter summary, and
  limitations. The matrix summary and inline results are not independently
  signed scientific evidence and do not mean the result is publishable. Older
  plans' direct-chain results keep displaying as originally recorded.

## Capability limits

- **Ordinary AI chat needs a model service.** Configure your own key on the
  **Account** page, or use a backend model or supported local CLI that is
  already configured. The installer does not buy a service or copy keys from
  the original project. The anchor comparison and the fixed DESI task do not
  need paid model calls.
- **This project has its own Redis.** Redis 8.2.9 is built from pinned,
  checksum-verified source into `.local/bin/`, with its install receipt in the
  same directory. It is not a system service. The launcher uses dedicated port
  6392 and this project's runtime directory, never the original project's
  Redis. A fresh install without Redis still runs lightweight database tasks,
  but background tasks that need Redis/Celery are unavailable; see
  [Scripts](#scripts) for installation.
- **A finished computation is not a publishable result.** The DESI DR2 flow
  stays exploratory. BAO alone cannot determine H₀ independently. The existing
  gates on independent chains, convergence, effective sample size, priors,
  systematics, and model adequacy are not lowered. Passing a fact check does
  not promote an exploratory computation to a formal conclusion.
- **Newton–SFR only replays a frozen study.** It fixes 2,003 targets and replays
  the original group tests; it does not accept arbitrary new galaxy catalogues.
  The compact gravity network learned from idealized position trajectories,
  while SFR values are inferred from the real SDSS catalogue; the two kinds of
  error must not be mixed. The original experiment did not show that adding
  tides improves SFR prediction, and a passing numerical recomputation is not a
  formal replication review or a publication qualification.
- **Formal Union3 is off by default.** Installing does not turn on
  `RESEARCH_TASKS_UNION3_ENABLED`. Enabling it still requires the original
  source hashes, a registered workflow, the queue, Worker identity with a
  trusted runtime image, scientific dependencies, and the related feature
  flags. Installing Redis or saving a task does not substitute for any of
  these. Once enabled, the matching entry in the research workspace saves the
  same research task first, and the user then starts planning.
- **Restricted results are shown honestly.** A real Union3 acceptance run
  reached the refusal loop and kept a `WITHHELD` result because environment
  conditions were not met. That shows limits are recorded and enforced; it
  does not mean a trusted research release, a passed human review, or a
  qualified evidence pack. The server allowing a restricted report to be read
  does not endorse its scientific claims or publication eligibility. Evidence
  is in the completion records.
- Turning every chat tool into a task, automatic research plans from arbitrary
  natural language, and unconfigured CMB or other external scientific
  environments are outside what the four current task adapters promise.

## Quick start

### Requirements

- macOS for the double-click launchers (the terminal commands below are
  equivalent).
- Network access for the first install.
- Node.js 20.19+, 22.12+, or 24+, with npm.
- Python: either [`uv`](https://docs.astral.sh/uv/), or standalone Python 3.11
  (main backend) and Python 3.12 (Newton–SFR environment).

### Run the app

1. On first install, or after dependencies change, double-click
   **Setup.command**. The installer prepares separate in-project environments
   for the main backend and for Newton–SFR, which runs the frozen replay on CPU.
2. Double-click **Start.command**. When the startup checks finish, your browser
   opens **http://127.0.0.1:5220**.
3. Register a new local account in the app, then open **Research tasks**.
   Accounts, chats, and keys from the original project are not imported.
4. When you are done, double-click **Stop.command**. It stops only services
   verified as belonging to this project. Closing the browser or the launcher
   window does not stop the services.

If this directory already has its environments, you can go straight to
Start.command. Failure reasons stay in the terminal window. If a port is
already in use, the launcher does not kill the other program. Run
Stop.command before reinstalling dependencies.

### Terminal equivalent

```bash
python3 scripts/setup-v2.py --check  # offline pre-check; installs nothing, changes no settings
python3 scripts/setup-v2.py          # install locked dependencies
backend/venv/bin/python scripts/dev-v2.py start
backend/venv/bin/python scripts/dev-v2.py status
backend/venv/bin/python scripts/dev-v2.py stop
```

## Project structure

| Path | Contents |
| --- | --- |
| `backend/` | FastAPI app (`app/`), Alembic migrations, Celery worker, tests, frozen data |
| `frontend/` | Vite + React + TypeScript single-page app |
| `scripts/` | Setup, launcher, Redis, migration, and verification scripts |
| `docs/` | Release notes, architecture, science and evidence records |
| `plan/` | Backlog and execution plans |
| `deploy/` | Signed local Worker compose file and start script |
| `keys/` | Public evidence keyring |
| `Setup.command`, `Start.command`, `Stop.command` | macOS double-click launchers |

Local environments and runtime data stay inside the project:

| Contents | Location |
| --- | --- |
| Backend environment | `backend/venv/` |
| Newton–SFR CPU environment | `backend/newton-venv/` |
| Frozen galaxy inputs, weights, and checksum manifest | `backend/data/newton_sfr/` |
| Frontend dependencies | `frontend/node_modules/` |
| Database, artifacts, logs, and persistent secrets | `.local/runtime/` |
| Local feature flags | `.local/runtime/settings.env` |
| Install cache | `.local/setup/` |
| Project Redis executable and install receipt | `.local/bin/` |
| Pinned Redis source and build record | `.local/vendor/` |

## Configuration

### Ports

The launcher binds to `127.0.0.1` only:

| Service | Port |
| --- | --- |
| Frontend | 5220 |
| API | 8020 |
| Redis (optional) | 6392 |

### Feature flags

Local flags live in `.local/runtime/settings.env` as `KEY=value` lines. Only
explicit `*_ENABLED` flags are accepted there.

- On first run, Setup.command adds only `RESEARCH_TASKS_ENABLED=true`. Any
  existing value, including an explicit `false`, is kept.
- Other scientific feature flags keep their current values.
  `RESEARCH_TASKS_UNION3_ENABLED` stays off unless you set it and meet the
  conditions in [Capability limits](#capability-limits).
- Restart the app after changing a flag.

The launcher does not read the original project's `.env`. Secrets are generated
once on first start and reused afterwards.

### Backups

Back up `.local/runtime/secrets.json` together with the database, and keep it
safe. Do not copy only the database and regenerate the secrets. Environments
must not borrow another project's dependencies or runtime directory through
symlinks or hard links.

## Scripts

| Script | Purpose |
| --- | --- |
| `scripts/setup-v2.py` | Install locked dependencies; `--check` runs an offline pre-check |
| `scripts/dev-v2.py` | `start`, `status`, or `stop` this project's local services |
| `scripts/setup-redis-v2.py` | Build this project's dedicated Redis |
| `scripts/migrate-v2-tasks.py` | Inspect rollback readiness or append proven historical task links (read-only by default) |
| `scripts/verify-v2-tasks.py` | Exercise the running local task API with real scientific tools |
| `scripts/verify-v2-union3-worker.py` | Run a real task → Redis → Worker → verification-refusal loop locally |
| `scripts/drill-v2-task-rollback.py` | Rehearse additive migration and rollback in a fresh QA database |
| `scripts/snapshot-v2-contracts.py` | Freeze committed public source contracts |
| `scripts/verify_evidence_pack.py` | Standalone offline verifier for Evidence Pack v2 archives |
| `scripts/stats.sh` | Compute current project counts so docs do not drift |

### Installing Redis

To use background queues on a new install, stop the app, then run:

```bash
python3 scripts/setup-redis-v2.py
```

The script needs network access plus `curl`, `make`, and a C compiler. It
downloads a pinned version, verifies its SHA-256, and builds it inside this
directory. If a matching install already exists, it only verifies it. It never
changes system services. Afterwards, start the app with Start.command as usual.
Installing the queue does not turn on formal research features.

### Upgrades and migration

For upgrades, linking historical records, and rolling back, follow the
[migration notes](docs/V2_TASK_MIGRATION_NOTES.md). Keep both old and new
records and their matching executors, and never overwrite newer research data
with an old backup.

## Deployment

Standard Astro 2.1 runs locally only. The launchers bind to `127.0.0.1`, and
this release has not been deployed to the public internet.

For a development build of the frontend, run from `frontend/`:

```bash
VITE_API_URL=http://127.0.0.1:8020 npm run build
```

[`DEPLOYMENT.md`](DEPLOYMENT.md), `render.yaml`, and `docker-compose.yml` are
inherited from the original project and describe its target Render topology.
They are not the deployment state of 2.1.

## Architecture

```mermaid
flowchart TD
    UI[Chat task card / Research tasks page / enabled source entries] --> API[FastAPI: auth and endpoints]
    API --> CHAT[Chat runtime: explicit dependencies and shared reply verification]
    API --> TASK[Research coordinator: plans, steps, events, retries]
    CHAT --> TOOLS[Existing research tools and model adapters]
    TASK --> TOOLS
    TASK --> DB[(Project database)]
    TOOLS --> EVIDENCE[Sources, hashes, signatures, scientific gates]
    EVIDENCE --> REPORT[Result review after server-side verification]
    DB --> REPORT
    TOOLS -. configured standard background jobs .-> WORKER[Dedicated Redis / Celery / science Worker]
```

The backend is modular and keeps the existing research tools; it is not split
into remote microservices. The task coordinator manages plans, progress,
retries, and links; the original research modules manage computation and
judgement. Execution state, scientific verdicts, review state, and publication
eligibility are recorded separately, and the UI cannot mark a result as passed
on its own. See [ARCHITECTURE.md](ARCHITECTURE.md) and
[docs/V2_ARCHITECTURE.md](docs/V2_ARCHITECTURE.md) for details.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Coding
agents follow [CLAUDE.md](CLAUDE.md), which also lists the scientific
invariants that must not be relaxed. Report vulnerabilities as described in
[SECURITY.md](SECURITY.md).

## License and provenance

The source baseline is pinned at `f1479346a1baf7a10ed7b69e68c95b8c7980681e`.
Version 2 uses its own Git repository, environments, ports, and runtime data;
the original project is unchanged. The original [Apache 2.0 license](LICENSE)
is kept as is, and dependencies and data follow their own licenses (see
[docs/DATA_LICENSES.md](docs/DATA_LICENSES.md)). Citation metadata is in
[CITATION.cff](CITATION.cff); privacy behaviour is in [PRIVACY.md](PRIVACY.md).

## Further reading

- [Current architecture and adapter scope](docs/V2_ARCHITECTURE.md)
- [2.1 changes and acceptance record](docs/V2_1_RELEASE.md)
- [Newton–SFR guide and scientific limits](docs/NEWTON_SFR.md)
- [Final acceptance and capability boundaries for the full design](docs/V2_COMPLETION_ACCEPTANCE_2026-09-10.md)
- [Hands-on Computer Use test](docs/V2_COMPLETION_COMPUTER_USE_2026-09-10.md)
- [Implementation and recovery record](docs/V2_COMPLETION_RECORD.md)
- [Historical Alpha 1 acceptance](docs/V2_ACCEPTANCE.md)
- [Dependency security notes](docs/V2_DEPENDENCY_NOTES.md)
- [Original design proposal archive](docs/DESIGN_SOURCE_2026-09-10.md)
- [Runtime and chat boundary notes](docs/V2_RUNTIME_PORT_NOTES.md)
- [Task coordinator implementation notes](docs/V2_TASK_CORE_NOTES.md)
- [Scientific data and verification boundaries](docs/V2_SCIENCE_ASSET_NOTES.md)
- [Original README of the baseline](docs/SOURCE_README.md): for background on
  inherited modules only. Its deployment instructions and historical capability
  claims do not describe the current acceptance state of 2.1.
