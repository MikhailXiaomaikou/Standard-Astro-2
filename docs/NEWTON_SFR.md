# NewtonNet / SFR frozen replay

This local exploratory workflow replays the completed SDSS study from fixed
data and frozen model weights. It does not train models or accept a new catalogue.
The original experiments are preserved; the minimal bundled inputs are attributed
and checksummed under `backend/data/newton_sfr/`.

## Use in SA2

Open the task center, create a task, and select **Newton–SFR · frozen experiment
replay** (Chinese: **引力与恒星形成率 · 冻结实验复现**).
Run the task. Its result compares ordinary predictors, analytic Newtonian tidal
proxies and learned-gravity tidal proxies for both ridge and neural predictors.
Download the recalculated prediction CSV, Chinese Markdown report or full JSON.
The report remains exploratory even when all reproduction checks pass.
The task's formal reproduction-review flag is separate from these numerical
checks: this workflow does not perform the ClaimAudit reviewer/finalizer process.

The replay uses 2,003 selected targets, including 292 objects in the original
grouped test split. This is an internal exploratory test of an already studied
catalogue, not a new external validation sample. The learned gravity component is
the compact power-law network, not the original unrestricted MLP. Stellar masses
and projected separations define a proxy, not the true total gravitational field.

## Local scientific environment

The normal SA backend environment is unchanged. From the repository root, create
the optional CPU environment using an available Python 3.12 installation:

```sh
uv venv --python 3.12 backend/newton-venv
uv pip install --python backend/newton-venv/bin/python -r backend/requirements-newton-sfr.txt
python3 scripts/dev-v2.py start
```

The tool automatically selects this project-local environment. Outside the local
launcher, an administrator can set `NEWTON_SFR_PYTHON` to another prepared Python
executable. User task inputs cannot change the interpreter, weights or file paths.
No model API, external archive query or paid computation is needed for replay.

Direct reproduction, without starting the app:

```sh
backend/newton-venv/bin/python -B backend/app/services/newton_sfr/runner.py > /tmp/sa2-newton-sfr-result.json
```

The runner reads the bundle and writes JSON only to standard output. It recomputes
the original model forward pass and spatial derivative, sums each target's tidal
tensors before taking their norm, regenerates predictions, and evaluates fixed
paired component bootstrap intervals. Frozen reference predictions are used to
check reproduction, never substituted for current calculations.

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
