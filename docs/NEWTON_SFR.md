# NewtonNet / SFR frozen replay in Standard Astro 2.1

This local exploratory workflow replays the completed SDSS study from fixed
data and frozen model weights. It does not train models or accept a new catalogue.
The original experiments are preserved; the minimal bundled inputs are attributed
and checksummed under `backend/data/newton_sfr/`.

## Use in SA2

Open the task center, create a task, and select **Newton–SFR · frozen experiment
replay** (Chinese: **引力与恒星形成率 · 固定模型重算**).
Run the task. Its result compares ordinary predictors, analytic Newtonian tidal
proxies and learned-gravity tidal proxies for both ridge and neural predictors.
Download the recalculated prediction CSV, Chinese Markdown report or full JSON.
The report remains exploratory even when all reproduction checks pass.
The task's formal reproduction-review flag is separate from these numerical
checks: this workflow does not perform the ClaimAudit reviewer/finalizer process.

The replay uses 2,003 selected targets, including 292 objects in the original
grouped test split. This is an internal exploratory test of an already studied
catalogue, not a new external validation sample. The learned gravity component is
the compact power-law network. The earlier flexible force/inertia MLP already
enforced central-force direction, exchange symmetry and pairwise superposition;
the compact version retains those structures and adds a stronger, 14-parameter
power-law-family prior. Stellar masses and projected separations define a proxy,
not the true total gravitational field.

## Local scientific environment

The default **Setup.command** prepares two separate project environments:
`backend/venv` (Python 3.11 and the hash-locked core dependencies) and
`backend/newton-venv` (Python 3.12 and the pinned scientific dependencies).
PyTorch and the scientific pins are installed only in the latter. A complete,
matching scientific environment is checked and reused without reinstalling it.
Missing packages are installed there; failed imports or wrong direct dependency
versions cause setup to fail explicitly instead of reporting a completed install.

On a clean machine, use Python 3 with `uv` and Node.js 24 with npm.
The installer also accepts Node.js 20.19+ on 20.x, 22.12+ on 22.x, and later releases from 24 onward.
`uv` can obtain Python 3.11 and 3.12 if they are absent. Without `uv`, both Python
versions must already be available. Installation needs internet access and uses
the CPU PyTorch package source on Linux; replay itself is local and offline.
No packages are added to a global Python or another project's environment.
The scientific file pins direct dependencies; it is not a full transitive,
hash-locked environment. Runtime versions and numerical agreement are recorded
with each replay.

To run the normal install from the repository root:

```sh
python3 scripts/setup-v2.py
backend/venv/bin/python scripts/dev-v2.py start
```

`python3 scripts/setup-v2.py --check` is a read-only preflight. If an environment
has not yet been created, it says it will be created during installation; that
message does not mean the scientific dependencies have already been installed.
If an existing scientific environment cannot import its pinned dependencies,
the preflight fails. Stop this checkout's running services before installation.

For administrators preparing only the dedicated scientific environment manually:

```sh
uv venv --python 3.12 backend/newton-venv
uv pip install --python backend/newton-venv/bin/python --torch-backend cpu -r backend/requirements-newton-sfr.txt
```

The CPU selection follows the [official uv PyTorch integration](https://docs.astral.sh/uv/guides/integration/pytorch/).

The tool automatically selects this project-local environment. Outside the local
launcher, an administrator can set `NEWTON_SFR_PYTHON` to another prepared Python
executable. User task inputs cannot change the interpreter, weights or file paths.
No model API, external archive query or paid computation is needed for replay.
The local launcher uses this checkout's interpreter and does not inherit an
external interpreter override. A missing scientific runtime fails the task;
it does not substitute saved predictions for a calculation.

Direct reproduction, without starting the app:

```sh
backend/newton-venv/bin/python -B backend/app/services/newton_sfr/runner.py > /tmp/sa2-newton-sfr-result.json
```

The runner reads the bundle and writes JSON only to standard output. It recomputes
the original model forward pass and spatial derivative, sums each target's tidal
tensors before taking their norm, regenerates predictions, and evaluates fixed
paired component bootstrap intervals. Frozen reference predictions are used to
check reproduction, never substituted for current calculations.

CI contains a separate `newton-sfr-replay` job that creates the scientific
environment through the same setup helper and runs this actual CLI. It requires
all input hashes, the original forward/gradient calculation, all 292 test
predictions, and fixed bootstrap comparisons to pass their existing tolerances.
This job cannot turn missing PyTorch into a skipped test. The complete existing
backend, frontend, migration, container and cosmology benchmark gates remain.

## Evidence and limits

The bundle manifest itself is pinned in code. Every input, model and reference
file is verified before scientific execution. Runtime identity, scientific package
versions, input/model hashes and current verification results accompany the output.
These checks establish reproducibility of the frozen local study; they do not
establish a fresh archive observation or publication eligibility.

Positive `C1_minus_C2` differences mean an improvement of the analytic tidal model
over the same ordinary inputs. The original primary criterion remains an MAE gain
of at least 0.01 dex with a positive lower confidence bound plus the original neural
predictor robustness checks. The saved experiment did not meet this criterion;
SA2 must report the recalculated result, including an absence of improvement.

Failures and timeouts withhold scientific results. Cancelled tasks do not release
their output. A completed task and a reproducible calculation are distinct from a
supported astrophysical claim; publication readiness remains false.
