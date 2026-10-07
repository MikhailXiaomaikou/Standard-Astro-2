# Standard Astro 2.1

A local research workbench for observational cosmology, plus one fixed galaxy
study. You save a research task from chat or from the **Research tasks** page,
then follow its plan, progress, original evidence and report. The task stays the
same when you switch pages or reopen the app.

**Version 2.1 (`2.1.0`)** builds on the 2.0 persistent-task architecture. It adds
a frozen replay of the **NewtonNet → SDSS star-formation-rate (SFR)** experiment.
The replay recomputes the learned gravity, tidal indicators, predictions and
uncertainty intervals from the saved inputs and weights. It does not retrain any
model, and it does not present the old sample as a new observation. Upgrading
keeps your existing accounts and tasks. See the [2.1 release notes](docs/V2_1_RELEASE.md).

- **Runs locally only.** 2.1 is a source release
  ([v2.1.0](https://github.com/MikhailXiaomaikou/Standard-Astro-2/releases/tag/v2.1.0)).
  No hosted deployment is part of it.
- **Repository:** [MikhailXiaomaikou/Standard-Astro-2](https://github.com/MikhailXiaomaikou/Standard-Astro-2)
  holds the source and history. It was private as of 7 October 2026.

## Contents

- [Research task workflows](#research-task-workflows)
- [Requirements](#requirements)
- [Install and run](#install-and-run)
- [Use research tasks](#use-research-tasks)
- [Connect a model (optional)](#connect-a-model-optional)
- [Configuration and local data](#configuration-and-local-data)
- [Optional features](#optional-features)
- [Scientific scope and limits](#scientific-scope-and-limits)
- [Architecture](#architecture)
- [Upgrade from 2.0](#upgrade-from-20)
- [Development](#development)
- [Release status, provenance and licence](#release-status-provenance-and-licence)
- [Further reading](#further-reading)

## Research task workflows

The app offers four task workflows. Choose one under **Research workflow** when
you create a task.

| Workflow (UI label) | What it does | Scope |
| --- | --- | --- |
| **Registered H₀ anchor comparison** | Compares two published H₀ results from the registry and keeps their sources and method limits. | This is not a new H₀ measurement. |
| **DESI DR2 BAO · ΛCDM study** | Uses the bundled, SHA-256-verified DESI DR2 BAO mean vector and full covariance. Steps: build the research plan, build the likelihood, run a single-cell research matrix (DR2 BAO × ΛCDM), collect evidence, check the report's claims, generate the report. The matrix uses the original research executor. Dataset, model and sample count (4,000) are fixed, and the random seed is saved with the plan. | Exploratory. See [limits](#scientific-scope-and-limits). |
| **Union3 · registered source workflow** | Takes a registered source, an extracted claim and a compatible workflow from a research workspace. It hands them to the original science Worker and keeps the original claim audit, independent verification, human review and evidence pack. | Off by default. See [Union3](#union3-registered-source-workflow). |
| **Newton–SFR · frozen experiment replay** (2.1) | Recomputes the tides for 2,224 directed target–neighbour pairs from the frozen weights and re-predicts the 292 held-out galaxies. Compares ordinary inputs, analytic gravity and NewtonNet gravity. Shows numerical checks, grouped uncertainty intervals and scientific limits. Exports a Markdown report (in Chinese), a prediction CSV and the full JSON. | Fixed study only. See the [Newton–SFR guide](docs/NEWTON_SFR.md). |

The H₀, DESI and Newton–SFR tasks make no model calls and need no API key or
paid computation.

## Requirements

| Item | Requirement |
| --- | --- |
| Operating system | macOS: double-click the `.command` launchers. Linux: run the same scripts from a terminal (see [Terminal commands](#terminal-commands)) and open the address yourself. Native Windows is not supported, because the launchers rely on Unix-only facilities. |
| Node.js | 22.12 or later in the 22.x line, or 24 or later, with `npm` on `PATH`. (The installer also accepts 20.19+, matching the lockfile's engine range.) |
| Python | A `python3` to run the installer, plus **either** `uv` (it can download Python 3.11 and 3.12 into `.local/setup/python`) **or** system Python 3.11 and 3.12 on `PATH` as `python3.11` and `python3.12`. |
| Network | Needed to install dependencies. The Newton–SFR replay itself runs offline. |
| Hardware | A CPU is enough. The Newton–SFR replay uses CPU-only PyTorch. |
| Optional | `curl`, `make` and a C compiler, to build the project-local Redis (see [Background queue](#background-queue-redis)). |

## Install and run

1. **Install.** Double-click **Setup.command** the first time, and again after
   every dependency update. It creates two environments inside this checkout:
   - `backend/venv`: Python 3.11 with the hash-locked core dependencies.
   - `backend/newton-venv`: Python 3.12 with CPU-only PyTorch and the pinned Newton–SFR dependencies.

   It also installs `frontend/node_modules` with `npm ci`.
2. **Start.** Double-click **Start.command**. When the services pass their
   readiness checks, macOS opens **http://127.0.0.1:5220** in your browser. On
   other systems the address is printed for you to open.
3. **Sign in.** Choose **Create Account** to register a new local account, then
   open **Research tasks** (研究任务). Accounts, chats and keys from an older,
   separate Standard Astro installation are not imported.
4. **Stop.** When you are done, double-click **Stop.command**. It stops only the
   processes it can verify as this project's services. Closing the browser or the
   launcher window does not stop them.

If the environments are already set up, you can go straight to Start.command.

### Ports, logs and troubleshooting

| Service | Address | Started |
| --- | --- | --- |
| Web app (Vite dev server) | `http://127.0.0.1:5220` | Always |
| API (FastAPI) | `http://127.0.0.1:8020` | Always |
| Redis, Celery worker and Celery beat | `127.0.0.1:6392` (Redis) | Only when a Redis executable is found |

- Everything listens on `127.0.0.1` only.
- Startup checks that all three ports are free, including 6392 when Redis is not
  installed. If a port is in use, startup stops and leaves the other program
  running.
- Service logs are written to `.local/runtime/logs/<service>.log`. If a service
  exits or is not ready within 55 seconds, the launcher stops the services it
  just started and points you to the log.
- The launcher windows keep the failure reason on screen.
- Run Stop.command before you reinstall dependencies.

### Terminal commands

From the repository root, these commands run the same steps as the `.command`
files. They do not open a browser or wait for a key press before closing.

```bash
python3 scripts/setup-v2.py --check              # offline preflight; installs and changes nothing
python3 scripts/setup-v2.py                      # install the locked dependencies
backend/venv/bin/python scripts/dev-v2.py start
backend/venv/bin/python scripts/dev-v2.py status
backend/venv/bin/python scripts/dev-v2.py stop
```

## Use research tasks

The interface is available in English, Chinese, French and Spanish. It follows
your browser language until you choose another one. This README uses the
English labels.

### Create and run a task

- **From the Research tasks page:** choose **New research task**, pick a
  **Research workflow**, enter a **Task name**, then **Save research plan** and
  **Run this plan**.
- **From chat:** after you type a research question, use **Create a task here**
  (在聊天中创建任务) on the **Linked research task** card. Check the goal,
  workflow and parameters, then save. The app first saves this account's
  conversation and then links the task to it. Alternatively, **Create a research
  plan from your latest message** opens the Research tasks page with the goal
  filled in.
- You must be signed in. You do not need to send a chat message to a model
  before you create a task.
- The chat card and the Research tasks page start, stop and retry the same task.
  When you return to a saved conversation, its linked tasks are still there.

For the Newton–SFR workflow, choose **Newton–SFR · frozen experiment replay**
(引力与恒星形成率 · 冻结实验复现). Its plan is fixed and has no parameters to edit.

### How tasks behave

- **Records.** Each task keeps its plan versions, its **Task history** (events)
  and its **Execution records**.
- **Server-side control.** The server's current state decides whether a task
  can start, stop or be retried. A stop request (**Stopping**) and a confirmed
  stop (**The task has stopped.**) are shown separately. If a step is already
  running, the task shows **Stopping** until that step ends. Output from a
  cancelled step is never accepted as task evidence.
- **Cumulative limits.** Calculation attempts and elapsed time are counted for
  every task. Union3 tasks also count independent-verification attempts and
  review-and-packaging attempts against their own limits. Retries never reset
  these totals.
- **Restarts.** After a restart, the coordinator resumes steps that can
  continue. A step that was interrupted is recorded as failed or interrupted,
  never as completed. **Retry failed step** reruns the first incomplete step.
- **Pinned plans.** A saved plan records hashes of the relevant code and data
  files and the numerical library versions. If an update changes them, that
  plan will not start or retry. Save a new plan version with **Revise plan**, or
  create a new task for the fixed Newton–SFR plan. Earlier results stay
  readable.
- **Planning.** Plans come from the parameters you confirm, the existing
  rule-based planner and registered tools. A model cannot write or change a
  research workflow. Ordinary AI chat keeps its own streaming tool channel.
  Supported research tasks show saved progress through a shared task channel.
- **Release gate.** Report text and downloads appear only after the server
  verifies and releases the result.
- **History.** The original workspaces, compute jobs, attempts, claim audits and
  evidence packs keep their own records, and a task links to them. A task never
  rebuilds an old plan from chat text and never takes over an old computation.
  Past results are read-only. They never count as evidence for a numerical claim
  in a new chat turn.
- **DESI matrix view.** New DESI tasks show the actual matrix and the status of
  each calculation cell. Expand a cell to see its original diagnostics,
  parameter summaries and limits. Matrix summaries and embedded results are not
  independently signed scientific evidence, and they do not mean a result is
  publishable. Older plans that ran a chain directly still show their original
  records.

## Connect a model (optional)

Only ordinary AI chat and the **Research Bot** page need a model. The H₀, DESI
and Newton–SFR tasks do not.

- **Your own API key.** Open **Account** (账户) → **Settings & API Keys** and add
  an Anthropic, OpenAI or DeepSeek key. The key is sent to this app's backend
  and stored encrypted with your account. The browser only shows a masked value.
- **A local CLI (local use only).** Add `OPENAI_CLI_ENABLED=1` (Codex) and/or
  `CLAUDE_CLI_ENABLED=1` (Claude Code) to `.local/runtime/settings.env`, keeping
  the existing lines. Sign in with the CLI (`codex login` or `claude auth login`),
  then restart with Stop.command and Start.command. Then choose either:
  - **Local OpenAI CLI / server** as the chat provider in Account, or
  - **Codex** or **Claude Code** under **Conversation provider** on the
    **Research Bot** page (`/bot`). Use **Refresh model connection** after you
    install a CLI or sign in.

  See [Local operation](docs/V2_BOT_LOCAL_CLI_2026-10-02.md#local-operation)
  for details. A successful login check does not guarantee that the next request
  succeeds. The Research Bot's weekly research runner is not configured, so Bot
  chat does not run research jobs.

The installer does not buy a model service and does not copy keys from another
project. The launcher does not pass API keys from your shell to the app.

## Configuration and local data

### Settings file

Local feature switches live in `.local/runtime/settings.env`.

- Only lines of the form `NAME_ENABLED=<boolean>` are accepted. Any other line,
  such as an API key or a database URL, stops the launcher.
- The launcher builds the app's environment itself. It does not read `.env`
  files from this or another project, or settings from your shell.
- Restart the app after you edit the file.
- A full Setup run adds `RESEARCH_TASKS_ENABLED=true` only when that key is not
  set yet. An existing value, including an explicit `false`, is kept. Other
  scientific feature switches keep their values.

| Flag | Default | Effect |
| --- | --- | --- |
| `RESEARCH_TASKS_ENABLED` | `false` in code; Setup sets `true` | Shows **Research tasks** and runs the task coordinator. |
| `RESEARCH_TASKS_INTAKE_ENABLED` | `true` | Set to `false` to stop accepting new tasks while accepted tasks finish. |
| `RESEARCH_TASKS_UNION3_ENABLED` | `false` | Allows Union3 tasks to run, once its other prerequisites are met. |
| `OPENAI_CLI_ENABLED`, `CLAUDE_CLI_ENABLED` | off | Enables the local Codex or Claude Code bridge. |

### Where files live

| Content | Location in this checkout |
| --- | --- |
| Backend environment | `backend/venv/` |
| Newton–SFR CPU environment | `backend/newton-venv/` |
| Frozen galaxy inputs, weights and checksum manifest | `backend/data/newton_sfr/` |
| Frontend dependencies | `frontend/node_modules/` |
| Database, artifacts, logs and private keys | `.local/runtime/` |
| Local feature switches | `.local/runtime/settings.env` |
| Installer cache and any Python that `uv` downloads | `.local/setup/` |
| Project-local Redis executable and install receipt | `.local/bin/` |
| Pinned Redis source and build record | `.local/vendor/` |

`.local/` is created per machine and is not tracked by git. The database is
SQLite (`.local/runtime/astro2.db`). On first start the launcher generates
private keys in `.local/runtime/secrets.json` and reuses them afterwards.

- **Back up** `secrets.json` together with the database and keep it safe. Some
  stored fields are encrypted with these keys, so do not copy only the database
  and then generate new keys.
- **Keep environments separate.** Setup and the launcher refuse environments,
  executables or runtime directories that are symlinked or hard-linked from
  another project.
- **Keep `.local/setup/`** if `uv` downloaded Python there. The environments
  link to those interpreters.

## Optional features

### Background queue (Redis)

Redis is optional. It is not included in the repository, and Setup does not
install it.

- **Without Redis**, the API and web app run. Research tasks (H₀, DESI and
  Newton–SFR) still work: the coordinator runs inside the API process and uses
  the database as its queue. Features that need Celery are unavailable, for
  example large MCMC fits sent to the background, scheduled jobs and
  pipeline-progress updates.
- **With Redis**, the launcher also starts Redis on `127.0.0.1:6392` (data in
  `.local/runtime/redis`), one Celery worker and the Celery beat scheduler.

To build the project-local Redis, stop the app and run:

```bash
python3 scripts/setup-redis-v2.py
```

- The script downloads Redis 8.2.9, checks its pinned SHA-256 and builds it into
  `.local/bin/` with an install receipt. If a matching install exists, it only
  verifies it.
- It needs network access, `curl`, `make` and a C compiler. Its Python must
  support tar extraction filters (Python 3.12+, or 3.11.4+). You can run it
  with `backend/venv/bin/python` instead of `python3`.
- It does not install a system service.
- The launcher prefers `.local/bin/redis-server`. Otherwise it uses a
  `redis-server` found on `PATH`, still as a private instance on port 6392. It
  never connects to another project's Redis server.
- Installing Redis does not turn on Union3 or any other formal research feature.

### Union3 registered-source workflow

Union3 execution is off by default. `RESEARCH_TASKS_UNION3_ENABLED` stays `false`
after installation.

- You can still save a Union3 plan. It shows *"The plan is saved. Union3
  execution is currently disabled for this installation."* and cannot start.
- Before enabling it, the original requirements must all be met: source hashes,
  a registered workflow, the queue, a Worker identity with a trusted runtime
  image, the scientific dependencies and the related feature switches.
- The launcher does not start the trusted science Worker. Installing Redis or
  saving a task does not replace any of these requirements.
- When it is enabled, the matching entry in the research workspace first saves
  the research task. You then start its plan yourself.

## Scientific scope and limits

- **A finished calculation is not a publishable result.** The DESI DR2 workflow
  stays exploratory. BAO data alone cannot determine H₀. The original gates
  still apply in full, including independent chains, convergence, effective
  sample size, priors, systematics and model adequacy. A passing claim check
  does not turn an exploratory calculation into a formal conclusion.
- **Newton–SFR replays a frozen study only.**
  - It uses the fixed 2,003 targets, replays the original grouped test and
    accepts no new galaxy catalogue.
  - The compact gravity network was trained on ideal position trajectories.
    The SFR values are catalogue estimates from real SDSS data. The two kinds of
    error must not be mixed.
  - The original experiment did not show that the added tidal information
    improves SFR prediction.
  - Passing the numerical replay is not a formal reproduction review, and it
    does not make the result eligible for publication.
- **Withheld results are shown honestly.** In the 2.0 Alpha 2 acceptance run
  (10 September 2026), a real Union3 job finished its primary computation. The
  environment gate then rejected the untrusted Worker image and kept the result
  **Withheld**. This showed that the limits are recorded and enforced. It did
  not produce a trusted research release, a human review or a qualifying
  evidence pack. 2.1 did not repeat this run. The server can let you read a
  withheld report; that does not endorse its scientific claims or make it
  eligible for publication.
- **Statuses stay separate.** Execution status, scientific verdict, review
  status, reproduction readiness and publication readiness are separate fields.
  The server derives them from the original audit or the signed tool result.
  The browser cannot set or upgrade them.
- **Not offered:** turning every chat tool into a task, automatic research plans
  from arbitrary natural language, and CMB or other external science
  environments that are not configured. These are outside the four task
  workflows.

## Architecture

```mermaid
flowchart TD
    UI[Browser: chat task card, Research tasks page, enabled workspace entry] --> API
    subgraph APIPROC[API process on 127.0.0.1:8020]
        API[FastAPI: authentication and routes]
        CHAT[Chat runtime: declared dependencies and shared reply checks]
        COORD[Research-task coordinator: plans, steps, events and retries]
        API --> CHAT
        API --> COORD
    end
    CHAT --> MODELS[Model providers: your API key or a local CLI]
    CHAT --> TOOLS[Registered science tools]
    COORD --> TOOLS
    COORD --> DB[(Project database: SQLite)]
    TOOLS --> NEWTON[Newton–SFR CPU runtime in backend/newton-venv]
    TOOLS --> EVIDENCE[Sources, hashes, signatures and scientific gates]
    EVIDENCE --> RESULT[Results released by the server]
    DB --> RESULT
    TOOLS -. optional .-> QUEUE[Redis, Celery worker and beat]
    COORD -. Union3, off by default .-> WORKER[Claim audit and trusted science Worker]
```

The backend is modular and runs as one local application, not as separate
remote microservices. The task coordinator manages plans, progress, retries and
links between records. The original science modules perform the calculations
and make the scientific judgements. Research tasks call only fixed, registered
tools and make no model calls.

## Upgrade from 2.0

1. Stop the app with Stop.command.
2. Update the checkout, for example with `git pull --ff-only`.
3. Run Setup.command. It adds the Newton–SFR environment that 2.1 needs.
4. Start the app with Start.command.

Accounts, tasks, storage keys and local ports stay compatible with a 2.0
installation of this project. Keep `.local/runtime/secrets.json`.

- An unversioned 2.0 Alpha 1 SQLite database is upgraded automatically when the
  API starts. A backup named `<database>.before-task-v2-<hex>.bak` is written
  next to it first.
- A database managed by Alembic must be upgraded with `alembic upgrade head`
  before you start the app.
- To link historical records or roll back, follow the
  [migration notes](docs/V2_TASK_MIGRATION_NOTES.md) (Chinese). Keep both old
  and new records with their matching executors. Never overwrite newer research
  data with an older backup.

## Development

- **Coding agents** follow [CLAUDE.md](CLAUDE.md) ([AGENTS.md](AGENTS.md) points
  there). It also lists the verification required for each kind of change.
- **Contributors** should read [CONTRIBUTING.md](CONTRIBUTING.md). Commits are
  signed off under the [Developer Certificate of Origin](docs/DCO.md).

Common checks:

```bash
# From backend/
./venv/bin/python -m pytest tests/<test_file>.py -q --no-cov   # focused run
./venv/bin/python -m pytest tests -q                            # full suite with the coverage floor
ruff check app/ --select E,W,F --ignore E501                    # install ruff separately (CI uses 0.15.13)

# From frontend/
npm run lint
npm test
VITE_API_URL=http://127.0.0.1:8020 npm run build                # production build check

# From the repository root
python3 -m unittest discover -s scripts/tests -v                # installer and launcher tests
backend/newton-venv/bin/python -B backend/app/services/newton_sfr/runner.py > /tmp/newton-sfr.json
```

- **No build for local use.** The launcher serves the frontend with the Vite dev
  server. `npm run build` produces a production bundle in `frontend/dist/` and
  fails if `VITE_API_URL` is not set.
- **Direct replay.** The last command reruns the Newton–SFR replay without the
  app and writes the result JSON to standard output.
- **Inherited deployment files.** `DEPLOYMENT.md`, `render.yaml`,
  `docker-compose.yml`, `deploy/` and `desktop/` come from the baseline project.
  They have not been validated for 2.1 and do not include the Newton–SFR
  runtime.

## Release status, provenance and licence

- **Release record.** v2.1.0 was released on 7 October 2026 from merge commit
  `34e0989` through [PR #2](https://github.com/MikhailXiaomaikou/Standard-Astro-2/pull/2).
  The final CI, Daily and Weekly results for that source are recorded in the PR
  and the [release notes](https://github.com/MikhailXiaomaikou/Standard-Astro-2/releases/tag/v2.1.0).
  [docs/V2_1_DELIVERY_RECORD.md](docs/V2_1_DELIVERY_RECORD.md) is an earlier
  checkpoint.
- **2.0 records are history.** The [2.0 Alpha 2 acceptance report](docs/V2_COMPLETION_ACCEPTANCE_2026-09-10.md)
  and the [hands-on UI test](docs/V2_COMPLETION_COMPUTER_USE_2026-09-10.md)
  record what passed in 2.0 and its limits. They do not mean 2.1 passed the same
  checks again.
- **Source baseline.** The source baseline is commit
  `f1479346a1baf7a10ed7b69e68c95b8c7980681e` of the original Standard Astro
  project. Standard Astro 2.x is a separate repository that continues that
  history. It has its own environments, ports and runtime data, and it does not
  write to the original project.
- **Licence.** The original [Apache 2.0 licence](LICENSE) is kept unchanged.
  Dependencies and data follow their own licences. See
  [docs/DATA_LICENSES.md](docs/DATA_LICENSES.md) and the
  [Newton–SFR data attribution](backend/data/newton_sfr/ATTRIBUTION.md).
- **Policies.** Security reports: [SECURITY.md](SECURITY.md). Privacy:
  [PRIVACY.md](PRIVACY.md).

## Further reading

Documents written in Chinese are marked.

**Current (2.1)**

- [Newton–SFR guide: use, environment, direct replay and scientific limits](docs/NEWTON_SFR.md)
- [2.1 release notes](docs/V2_1_RELEASE.md)
- [2.1 delivery record (earlier checkpoint)](docs/V2_1_DELIVERY_RECORD.md)
- [Local Codex and Claude Code bridge](docs/V2_BOT_LOCAL_CLI_2026-10-02.md)
- [Task migration and rollback](docs/V2_TASK_MIGRATION_NOTES.md) (Chinese)
- [Task architecture](docs/V2_ARCHITECTURE.md) (Chinese; written for 2.0 and does not yet cover Newton–SFR)

**History (2.0 and the baseline project)**

- [2.0 Alpha 2 full-design acceptance and capability limits, 2026-09-10](docs/V2_COMPLETION_ACCEPTANCE_2026-09-10.md) (Chinese)
- [2.0 Alpha 2 hands-on UI acceptance, 2026-09-10](docs/V2_COMPLETION_COMPUTER_USE_2026-09-10.md) (Chinese)
- [2.0 implementation and recovery record](docs/V2_COMPLETION_RECORD.md)
- [2.0 Alpha 1 acceptance](docs/V2_ACCEPTANCE.md) (Chinese)
- [2.0 frontend dependency security notes, 2026-09-10](docs/V2_DEPENDENCY_NOTES.md) (Chinese)
- [Archived original design proposal](docs/DESIGN_SOURCE_2026-09-10.md) (Chinese)
- [2.0 runtime and chat boundary notes](docs/V2_RUNTIME_PORT_NOTES.md)
- [2.0 task coordinator implementation notes](docs/V2_TASK_CORE_NOTES.md)
- [2.0 cosmology data checks and validation boundaries](docs/V2_SCIENCE_ASSET_NOTES.md)
- [Newton–SFR integration record](docs/NEWTON_SFR_INTEGRATION_RECORD.md)
- [Initial GitHub setup, 2026-10-02](docs/V2_GITHUB_SYNC.md) (Chinese; its branch names and Actions status predate 2.1)
- [Baseline project README](docs/SOURCE_README.md): background on the inherited
  modules only. Its deployment instructions and capability statements do not
  describe 2.1.
