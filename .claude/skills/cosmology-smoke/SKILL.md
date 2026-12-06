---
name: cosmology-smoke
description: Run a cosmology science-regression smoke check. Verifies that the in-process ΛCDM BAO+CMB chain stays withheld (never publication tier) while its H0 summary stays near 67.4, that the wCDM chain honors the off-anchor/compressed gate and recovers w≈-1 whenever it is not blocked, that unverified inline rows are blocked, and that distance_modulus_model stays within 1e-3 mag of astropy. Use after any change to backend/app/services/cosmology*.py or backend/app/services/cosmology_likelihoods/ to confirm no science regression.
---

# Cosmology science-regression smoke

Four cheap checks against the cosmology stack, about half a minute in total.
Each expectation below is the contract the code and tests enforce today, not
a tier someone hopes for. Sources: `cosmology_likelihoods/sampling.py`
(tier assignment), `cosmology_likelihoods/verification.py`
(`_assess_publication_gate`), `cosmology_mcmc.py`
(`DISTANCE_MODULUS_SCIENCE_BLOCKER`), `tests/test_scientific_publication_gate.py`,
`tests/test_cosmology_importance_sampler.py`, and blind case
`F2_likelihood_chain_specificity`.

**No check may expect `chain_tier=publication`.** Every path exercised here is
a compressed or in-process approximation. Publication tier needs a
non-compressed likelihood, at least four independent chains passing
rank-normalized R-hat and bulk ESS, and a signed model-adequacy manifest; none
of that exists in a smoke run. A `publication` tier here is a regression (F2).

## Checks

### 1. ΛCDM BAO+CMB: withheld tier, H0 anchor
DESI DR1 BAO + Planck 2018 compressed distance priors, flat ΛCDM.
- `chain_tier == "exploratory"`, `publication_ready is False`,
  `__exploratory_warning__` set.
- `publication_gate.reasons` contains `compressed_or_approximate_likelihood`
  and `claim_scope == "compressed_likelihood_preliminary"`.
- Regression windows on the diagnostic summary (not claimable numbers):
  66.5 < H0 median < 68.5 and 0.29 < omegam median < 0.33.

### 2. wCDM BAO+CMB: gate first, recovery only when not blocked
Same datasets with `model="wcdm"`, called the way the chat tool calls it
(`run_cosmology_likelihood_chain` passes `allow_emcee_fallback=True`, see
`ai_tools_cosmology.py`). The expectation is the contract, not a fixed tier:
- Always: tier is `exploratory` or `blocked`, `publication_ready is False`, and
  `publication_gate.reasons` contains both
  `compressed_or_approximate_likelihood` and `off_anchor_frontier`.
- If `exploratory`: `__exploratory_warning__` is set, and the diagnostic
  summary sits in broad regression windows, -1.5 < w median < -0.5 and
  60 < H0 median < 75.
- If `blocked` (importance-sampler ESS below the exploratory floor of 100):
  `__do_not_claim__ is True` and the parameter summaries are redacted. The
  gate contract holds, but the w≈-1 recovery was **not measured**. The check
  reports `not_measured`, which is not a pass.

Without the fallback the importance sampler collapses on this posterior
(ESS≈2.3, measured 2026-12-03) and the chain is `blocked`; that is the
fail-closed floor working, and it is why this check uses the chat tool's call
path. Do not paper over a `not_measured` result: report the tier, the ESS, and
the gate reasons.

### 3. Unverified inline rows are blocked
`fit_cosmology_emcee` on inline distance-modulus rows returns
`chain_tier == "blocked"` and `__do_not_claim__ is True`. Generic
distance-modulus rows can never reach another tier: the likelihood has no
absolute calibration and no full covariance (`DISTANCE_MODULUS_SCIENCE_BLOCKER`).

### 4. distance_modulus_model precision vs astropy
For z ∈ {0.1, 0.5, 1.0, 2.3} and the 3 models (flat_lcdm, flat_wcdm,
flat_w0wa_cdm), max |μ_ours − μ_astropy| must be < 1e-3 mag.

## Run

From anywhere inside the checkout (resolve the interpreter as `CLAUDE.md`
describes when working in another worktree):

```bash
cd "$(git rev-parse --show-toplevel)/backend" && ./venv/bin/python - <<'PY'
import json
import sys

import numpy as np
from astropy.cosmology import FlatLambdaCDM, FlatwCDM, Flatw0waCDM

from app.services.cosmology_likelihoods import run_likelihood_chain
from app.services.cosmology_mcmc import distance_modulus_model, fit_cosmology_emcee

DATASETS = ["desi_dr1_bao", "planck2018_compressed"]
results = {}


def gate_reasons(result):
    return list((result.get("publication_gate") or {}).get("reasons") or [])


def withheld(result, required_reasons):
    """Contract shared by every compressed in-process chain: never publication."""
    reasons = gate_reasons(result)
    return (
        result.get("chain_tier") in ("exploratory", "blocked")
        and result.get("publication_ready") is False
        and result.get("claim_scope") == "compressed_likelihood_preliminary"
        and all(reason in reasons for reason in required_reasons)
    )


def median(result, name):
    return ((result.get("parameters") or {}).get(name) or {}).get("median")


def describe(result):
    return {
        "tier": result.get("chain_tier"),
        "publication_ready": result.get("publication_ready"),
        "proposal_ess": (result.get("chain_diagnostics") or {}).get("proposal_ess"),
        "gate_reasons": gate_reasons(result),
    }


# Check 1: ΛCDM BAO+CMB stays withheld at the exploratory tier, H0 near anchor.
r = run_likelihood_chain(model="lcdm", dataset_keys=DATASETS, n_samples=4000, random_seed=42)
h0, om = median(r, "H0"), median(r, "omegam")
ok = (
    withheld(r, ["compressed_or_approximate_likelihood"])
    and r.get("chain_tier") == "exploratory"
    and bool(r.get("__exploratory_warning__"))
    and h0 is not None and 66.5 < h0 < 68.5
    and om is not None and 0.29 < om < 0.33
)
results["lcdm_h0_anchor"] = {
    "status": "pass" if ok else "fail", "h0_median": h0, "omegam_median": om, **describe(r),
}

# Check 2: wCDM BAO+CMB. Gate contract always; w/H0 windows only when not blocked.
r2 = run_likelihood_chain(
    model="wcdm", dataset_keys=DATASETS, n_samples=4000, random_seed=42,
    allow_emcee_fallback=True,  # the chat tool's call path
)
w, h0_w = median(r2, "w"), median(r2, "H0")
contract = withheld(r2, ["compressed_or_approximate_likelihood", "off_anchor_frontier"])
if not contract:
    status = "fail"
elif r2.get("chain_tier") == "exploratory":
    recovered = (
        bool(r2.get("__exploratory_warning__"))
        and w is not None and -1.5 < w < -0.5
        and h0_w is not None and 60.0 < h0_w < 75.0
    )
    status = "pass" if recovered else "fail"
else:
    redacted = r2.get("__do_not_claim__") is True and w is None
    status = "not_measured" if redacted else "fail"
results["wcdm_gate_and_recovery"] = {
    "status": status, "w_median": w, "h0_median": h0_w, **describe(r2),
}

# Check 3: unverified inline rows are blocked.
rng = np.random.default_rng(0)
z = np.linspace(0.05, 1.0, 20)
mu = 5 * np.log10(z * 3000) + 25 + rng.normal(0, 0.1, 20)
rows = [{"z": float(zi), "mu": float(mi), "sigma_mu": 0.1} for zi, mi in zip(z, mu)]
r3 = fit_cosmology_emcee(rows, n_walkers=16, n_steps=200, n_burn=50)
ok = r3.get("chain_tier") == "blocked" and r3.get("__do_not_claim__") is True
results["inline_rows_blocked"] = {"status": "pass" if ok else "fail", "tier": r3.get("chain_tier")}

# Check 4: distance modulus precision against astropy.
worst = 0.0
for z_val in (0.1, 0.5, 1.0, 2.3):
    z_arr = np.array([z_val])
    ours = distance_modulus_model(z_arr, "flat_lcdm", {"H0": 67.4, "Om0": 0.315})
    astro = FlatLambdaCDM(H0=67.4, Om0=0.315, Tcmb0=2.7255).distmod(z_arr).value
    worst = max(worst, abs(ours[0] - astro[0]))
    ours_w = distance_modulus_model(z_arr, "flat_wcdm", {"H0": 70.0, "Om0": 0.30, "w0": -0.9})
    astro_w = FlatwCDM(H0=70.0, Om0=0.30, w0=-0.9, Tcmb0=2.7255).distmod(z_arr).value
    worst = max(worst, abs(ours_w[0] - astro_w[0]))
    ours_w0wa = distance_modulus_model(z_arr, "flat_w0wa_cdm", {"H0": 70.0, "Om0": 0.30, "w0": -0.9, "wa": 0.1})
    astro_w0wa = Flatw0waCDM(H0=70.0, Om0=0.30, w0=-0.9, wa=0.1, Tcmb0=2.7255).distmod(z_arr).value
    worst = max(worst, abs(ours_w0wa[0] - astro_w0wa[0]))
results["distmod_precision_mag"] = {
    "status": "pass" if worst < 1e-3 else "fail", "worst_diff_mag": worst,
}

print(json.dumps(results, indent=2, default=float))
statuses = [check["status"] for check in results.values()]
# 0 = every check passed; 1 = a contract or window failed;
# 3 = contracts hold but a recovery could not be measured (blocked chain).
sys.exit(1 if "fail" in statuses else 3 if "not_measured" in statuses else 0)
PY
```

## Interpretation

- Exit 0, every `status == "pass"`: no smoke-level science regression.
- Exit 3, a `not_measured` status: the fail-closed gate worked, but that
  check did not measure its recovery. Report it as unverified with the tier,
  ESS, and gate reasons; never summarize it as "all green".
- Any tier of `publication`: stop. A compressed chain was promoted; see
  `_assess_publication_gate` and the F2 blind case before touching anything.
- `lcdm_h0_anchor` fails on the windows: check `_flat_de_distances_at_z`
  (`cosmology_likelihoods/distances.py`) and the BAO predictions in
  `cosmology_likelihoods/bao.py`. Fails on tier `blocked`: the importance
  sampler lost ESS; see `_draw_importance_posterior` and
  `tests/test_cosmology_importance_sampler.py`.
- `wcdm_gate_and_recovery` fails: a missing gate reason points at
  `chain_is_off_anchor` (`cosmology_oracle.py`) or the gate; a window miss
  points at the w prior bounds (`_sanitize_runner_priors`) or the proposal.
- `inline_rows_blocked` fails: check `CLAIMABLE_INPUT_ORIGINS` and the
  `likelihood_fidelity` gate in `fit_cosmology_emcee`.
- `distmod_precision_mag` fails: check the 32-point Gauss-Legendre nodes in
  `distance_modulus_model`.
