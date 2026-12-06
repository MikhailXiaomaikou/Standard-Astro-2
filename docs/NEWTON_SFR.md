# NewtonNet / SFR frozen replay in Standard Astro 2.1

This local exploratory workflow replays the completed SDSS study from fixed
data and frozen model weights. It does not train models or accept a new catalogue.
The original experiments are preserved; the minimal bundled inputs are attributed
and checksummed under `backend/data/newton_sfr/`.

## Use in SA2

Open **Research tasks** (研究任务), create a task, and select **Newton–SFR · frozen
experiment replay** (Chinese: **引力与恒星形成率 · 固定模型重算**).
Run the task. Its result compares ordinary predictors, analytic Newtonian tidal
proxies and learned-gravity tidal proxies for both ridge and neural predictors,
together with the two control models described under "Model labels" below.
Download the recalculated prediction CSV, Chinese Markdown report or full JSON.
The report remains exploratory even when all reproduction checks pass.
The task's formal reproduction-review flag is separate from these numerical
checks: this workflow does not perform the ClaimAudit reviewer/finalizer process.

The chat assistant can run the same replay through the `replay_newton_sfr` tool.
The live chat stream carries a bounded copy of the result: the verification
summary, the six-row table, all paired comparisons and the complete Markdown
report. The 292-row prediction CSV (about 170 KB) and per-seed detail are not
sent to the chat card, which says so instead of offering a download. Use a
research task for the CSV and the full JSON.

The replay uses 2,003 selected targets, including 292 objects in the original
grouped test split. This is an internal exploratory test of an already studied
catalogue, not a new external validation sample. The learned gravity component is
the compact power-law network. The earlier flexible force/inertia MLP already
enforced central-force direction, exchange symmetry and pairwise superposition;
the compact version retains those structures and adds a stronger, 14-parameter
power-law-family prior. Stellar masses and projected separations define a proxy,
not the true total gravitational field.

### Model labels

The names below are the ones used by the bundle (`coupling/models/FROZEN.json`),
the result JSON and the report. `C0` extends `B`, `C1` extends `C0`, and `C2`
and `C3` each extend `C1`.

| Group | Inputs | Result JSON | Card label |
| --- | --- | --- | --- |
| `B` | `Mr` only (ridge only) | `metrics.ridge_B` | not shown in the table |
| `C0` | 5 target controls: `Mr`, stellar mass, redshift, half-light radius, fibre coverage | `metrics.ridge_C0`, `metrics.mlp_C0` | not shown in the table |
| `C1` | `C0` + 6 ordinary neighbour statistics (11 inputs) | `model_rows[].variant = "baseline"` | Baseline · ordinary inputs |
| `C2` | `C1` + `log_tide_analytic` (12 inputs) | `variant = "analytic"` | Added analytic gravity indicator |
| `C3` | `C1` + `log_tide_newtonnet` (12 inputs) | `variant = "neural"` | Added neural gravity indicator |

"Baseline" therefore means `C1`, which already contains neighbour counts,
separations, mass ratios and directions; it is not the target-only control `C0`.
`ridge` is the primary quadratic ridge regression and `mlp` the three-seed
ensemble of the secondary neural predictor. The Markdown report lists `B` and
`C0` next to `C1`–`C3`; the card table shows `C1`–`C3` only.

## Local scientific environment

The default **Setup.command** prepares two separate project environments:
`backend/venv` (Python 3.11 and the hash-locked core dependencies) and
`backend/newton-venv` (Python 3.12 and the pinned scientific dependencies).
PyTorch and the scientific pins are installed only in the latter. A complete,
matching scientific environment is checked and reused without reinstalling it.
Missing packages are installed there; failed imports or wrong direct dependency
versions cause setup to fail explicitly instead of reporting a completed install.

On a clean machine, provide Node.js 22.12+ (22.x) or 24+ and `uv` (validated with 0.11.7).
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
python3 scripts/dev-v2.py start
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

### Paired comparisons

`newton_sfr.comparisons` holds the nine paired comparisons that the frozen
protocol fixed before any test score was computed, keyed
`<family>_<first>_minus_<second>`. Each value is the first group's test error
minus the second's, so a positive difference means the second group predicts
better and a negative one means it predicts worse. Except in the `C2`/`C3`
equivalence check, the second group is the one with more inputs.
Intervals are 95% percentile intervals from 1,000 paired whole-component
bootstrap resamples (seed 20261005). The study is post-primary and exploratory;
"pre-specified" here does not mean a prospective pre-registration.

| Key | Role in the frozen protocol |
| --- | --- |
| `ridge_C1_minus_C2` | Primary: tidal feature beyond ordinary neighbour statistics |
| `mlp_C1_minus_C2` | Robustness check of the same direction |
| `ridge_C0_minus_C1`, `mlp_C0_minus_C1` | Secondary: ordinary neighbour information |
| `ridge_C0_minus_C3`, `mlp_C0_minus_C3` | Secondary: full path against the target-only control |
| `ridge_C2_minus_C3`, `mlp_C2_minus_C3` | Equivalence of the analytic and learned gravity paths |
| `ridge_B_minus_C0` | Gain from target properties; unrelated to neighbours or tides |

The original primary criterion remains a `ridge_C1_minus_C2` MAE gain of at least
0.01 dex with a positive lower confidence bound, plus a positive `mlp_C1_minus_C2`
difference with at least two of three seeds agreeing. The saved experiment did not
meet this criterion; SA2 must report the recalculated result, including an
absence of improvement.

Values recomputed by the replay (MAE difference in dex, 95% interval; the saved
references are in `coupling/results/coupling_evaluation.json`):

- `ridge_C1_minus_C2`: −0.000270 [−0.000936, +0.000364]. No improvement shown.
- `mlp_C1_minus_C2`: −0.001281 [−0.003223, +0.000659]; one of three seeds positive.
- `mlp_C0_minus_C3`: −0.004046 [−0.008064, −0.000259]. The interval excludes zero
  in the unfavourable direction: with the neural predictor the full path (`C3`)
  has a larger test error than the target-only control (`C0`). The RMSE interval
  for the same comparison includes zero.
- `ridge_C0_minus_C3`: −0.005151 [−0.011209, +0.002121], interval includes zero.
- `ridge_B_minus_C0`: +0.012373 [+0.001439, +0.023019]. Target properties beyond
  `Mr` reduce the error; this says nothing about neighbours or tides.

The Markdown report lists all nine comparisons with both metrics and states the
direction of each one, including the unfavourable result. The card's
paired-difference table shows only the comparisons among `C1`–`C3`. The nine
comparisons carry no multiple-comparison correction. None of them is a causal
or publication-grade statement.

Failures and timeouts withhold scientific results. Cancelled tasks do not release
their output. A completed task and a reproducible calculation are distinct from a
supported astrophysical claim; publication readiness remains false.

## Known limitations

**The primary comparison has almost no statistical power.** On the 292 held-out
test targets the analytic tidal feature is nearly a linear function of the 11
`C1` inputs (in-sample least-squares R² = 0.9968). For the 257 targets with a
single neighbour the proxy reduces to `sqrt(6) · (M_neighbour/M_target) ·
(R50/r_p)³`, so its logarithm equals
`log10(sqrt(6)) + log_sum_massratio + 3·log_radius − 3·log_min_rp` exactly
(maximum deviation 1.8e-15 dex). Adding it to `C1` can therefore change the
prediction very little. The missing improvement in `C1 − C2` is expected under
this redundancy and is evidence neither for nor against a tidal dependence of
SFR. The replay measures these numbers on every run from the recomputed feature
(`newton_sfr.tidal_feature_redundancy`) and repeats them in the report and in
`limitations`; the values quoted here were measured on the pinned bundle on
2026-12-03. This is a property of the frozen study design. The bundle is not
changed to work around it.

**Checkpoint loading.** The frozen source `physicsnet/compact_model.py` calls
`torch.load(..., weights_only=False)`. That file is hash-pinned and is not
edited. The replay verifies the bundle manifest, the bridge source, the model
source and the checkpoint hash before anything is loaded, and it forces
PyTorch's restricted unpickler (`weights_only=True`) around the frozen loader.
The pinned checkpoints contain only tensors and plain Python containers and
load unchanged in that mode.

**Developer path inside the weights.** The metadata of
`physicsnet/experiments/compact/compact.pt` includes a `training_file` string
that records an absolute path under the original author's home directory. It is
never opened by the replay. Removing it would change the pinned checkpoint
hash, so it stays until the bundle is reissued.

**Scientific requirements are not hash-locked.**
`backend/requirements-newton-sfr.txt` pins five direct dependencies by version
only; transitive packages and wheel hashes are not pinned, unlike
`backend/requirements.lock` for the core service. A hashed, transitive lock can
be produced the same way as the core lock (`uv pip compile --universal
--generate-hashes` for Python 3.12) and installed with `--require-hashes`. It
has to include the wheels from the PyTorch CPU index that Linux uses as well as
the PyPI wheels, and `scripts/setup-v2.py` has to install from it. This has not
been done. Until then, numerical agreement with the frozen predictions is the
check on the installed environment.

**Operating-system metadata in the bundle folder.** The integrity check rejects
any file that the manifest does not list. The only exceptions are regular files
named exactly `.DS_Store`, `Thumbs.db` or `desktop.ini`, and macOS AppleDouble
companions (`._name` next to an existing `name`, with the AppleDouble header).
They are never read, and they are listed in
`verification.ignored_os_metadata_files`. Any other extra file, including
`.gitkeep`, editor backups, bytecode and symlinks, still fails the replay.

**Process isolation.** The replay runs in a separate interpreter with a minimal
environment: `PATH`, `HOME`, `LANG`, `LANGUAGE`, `LC_*`, `TMPDIR` and `TZ` from
the service, plus fixed single-thread and UTF-8 settings. API keys, database
URLs and Python path overrides are not passed to it. This is not a sandbox: the
process has the service account's file permissions.
