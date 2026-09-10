# Standard Astro 2.0 local scientific assets

Verified on 2026-09-10 in the independent `standard-astro-2` checkout based on
`f1479346a1baf7a10ed7b69e68c95b8c7980681e`. This note records local numerical
and provenance checks, not approval of a scientific claim.

## Isolation and acquisition

Scientific inputs already tracked by the source revision remain regular files in
the new repository. No database, account, credential, worker identity, prior
scientific result, or signed evidence was imported from the old application.

Two extra public inputs required by `.github/workflows/ci.yml` were hydrated.
Existing local public copies were read only after their bytes matched the
repository's expected SHA256. The new destinations were written independently
and checked again: neither file is a symlink or hardlink. No source checkout or
old runtime directory is needed to use these copies.

| New project relative destination | Bytes | Verified SHA256 |
| --- | ---: | --- |
| `backend/packages/data/sn_data/PantheonPlus/Pantheon+SH0ES.dat` | 579283 | `1cb0fc379ef066afdc2ffd1857681cc478024570d8a3eba284fb645775198cf8` |
| `.local/w0wa-strict-a-readiness/pantheonplus-data-release/Pantheon+_Data/4_DISTANCES_AND_COVAR/Pantheon+SH0ES_STATONLY.cov` | 31827416 | `9f177129a332735d3637affd20054080d5260815f3ca0809120c05b2c902297f` |

The official pinned sources are
[CobayaSampler/sn_data at 61d9643](https://github.com/CobayaSampler/sn_data/blob/61d96434cafc2770928322c38e5a750e686368ae/PantheonPlus/Pantheon%2BSH0ES.dat)
and
[PantheonPlusSH0ES/DataRelease at c447f0f](https://github.com/PantheonPlusSH0ES/DataRelease/blob/c447f0fea703fcd0fff57de5000947b5ca81286b/Pantheon%2B_Data/4_DISTANCES_AND_COVAR/Pantheon%2BSH0ES_STATONLY.cov).
The same pins are in `backend/scripts/cobaya/w0wa_exact_data_manifest.json`.
These additional assets are ignored runtime/test inputs; an ordinary source-only
copy must hydrate them again using the pinned CI procedure.

## Data verification

The actual likelihood loaders, including their unchanged registry checksum
checks, returned `hash_verified=true` and `cov_fidelity=full` for all six products:

| Product | Verified covariance shape | Additional result |
| --- | --- | --- |
| DESI DR1 BAO | 12 × 12 | Mean and covariance hashes verified |
| DESI DR2 BAO | 13 × 13 | Mean and covariance hashes verified |
| Pantheon+SH0ES | 1701 × 1701 | 1657 selected rows, 77 calibrator rows; likelihood input ready |
| DES-SN5YR | 1829 × 1829 | Bundled input hash verified |
| Union3 | 22 × 22 | Measurement and covariance hashes verified |
| Pantheon 2018 | 1048 × 1048 | Released vector and covariance verified |

The vendored Planck high-ell TTTEEE lite, low-ell TT, low-ell EE, and lensing
products also passed the runner's file/directory digest checks with no mismatches.
`COBAYA_PACKAGES_PATH` was explicitly the new project's
`backend/data/cobaya_packages`; no global Cobaya configuration was changed.
Cobaya and CAMB resolve inside the new Python 3.11 environment. CLASS (`classy`)
is not installed. No external Cobaya sampling run was attempted here.

## Executed checks

The original asset and numerical audit artifacts are in
`.local/qa/science-assets-20260910/`:

| Check | Result | Artifact |
| --- | --- | --- |
| Cosmology benchmark suite | 23 passed, 0 failed, 2 skipped | `benchmarks.json` |
| Registry audit | 34 entries clean, 0 issues | `registry.json` |
| Citation propagation audit | 34 entries, all declared identifiers reachable: 2 bibcodes, 67 arXiv IDs, 19 DOIs | `citations.json` |
| Actual data loaders | 6 verified products | `loader-verification.json` |
| Native Planck package hashes | 4 products verified | `cmb-package-verification.json` |
| DESI DR2 BAO local fit | Computed; `EXPLORATORY`, `publication_ready=false` | `desi-dr2-bao-local.json` |
| Union3 primary computation | Primary gates passed; `WITHHELD` | `union3-primary.json` |
| Union3 independent numerical computation | Computed; publication approval remains false | `union3-independent.json` |
| Union3 local comparison | Endpoint maximum difference 0.00000002; serialized profile maximum difference 0 | `union3-local-comparison.json` |

The first benchmark attempt used `ENV=test`, which this application's startup
validator treats as non-development and therefore requires explicit tombstone
secrets. It produced 13 configuration errors. Its report is preserved as
`benchmarks.initial-configuration-error.json`. The corrected run used `ENV=dev`
with fresh per-check secrets and passed as recorded above. No scientific code,
registry pin, threshold, or scientific feature flag was changed to obtain this
result.

The final benchmark, registry, and citation audits were rerun in
`.local/qa/science-assets-isolated-20260910/`: all three commands exited zero,
with the same 23 passed / 2 skipped benchmarks, 34 clean registry entries, and
complete identifier propagation. This final run matches CI's unset `ENV` and
uses fresh secrets, explicit project Cobaya assets, and precreated package
directories beneath its own XDG cache/config paths. The real user `HOME` remains
unchanged. The actual-library check in
`.local/qa/runtime-path-verification-20260910/` separately confirms the final
launcher's Astropy, Lightkurve, Dustmaps, and Matplotlib paths, and confirms that
Requests does not inherit account credentials from a user netrc file.

Audit processes used separate SQLite/artifact/cache/tmp paths beneath the QA
directory, an empty dedicated settings-file path, and explicit new-project
Cobaya assets. They did not use the application's live database. The two skipped
benchmarks require `PANTHEON_PLUS_FULL_CHI2_ENABLED`, which retains its default
off value: `pantheon_full_cov_fidelity` and `w0wa_full_sn_w0_tight`.
The benchmark report records zero scientific-publication passes; fifteen gate
checks correctly withhold scientific approval. Citation propagation checks that
identifiers reach serialized tool output; it does not verify their live web
availability. Registry audits do not certify every possible external dataset.

## Local workflow boundary

The DESI DR2 calculation actually ran with the released full BAO covariance and
the existing importance sampler. It remains exploratory because importance
samples do not provide four independent chains, rank-normalized R-hat, bulk ESS,
or a signed model-adequacy assessment. BAO alone does not independently determine
the absolute Hubble scale without a sound-horizon calibration or relevant prior.

The Union3 primary calculation reproduced the released 22-node flat-LambdaCDM
profile: Omega_m = 0.35592440, interval [0.32948065, 0.38352307], minimum chi-square
23.95789014 for 20 degrees of freedom. The separate scalar-quadrature
implementation agreed numerically. This does not rerun 2087 supernova light
curves and does not measure the absolute Hubble scale.

These direct local calculations do not establish the registered end-to-end
research workflow: no new signed worker attempt, immutable source/audit binding,
artifact-verification receipt, or independent human review was created by this
check. Union3 therefore remains `WITHHELD`. Full registered worker execution,
external CMB chains, the two disabled full-SN benchmarks, and live acquisition
of the pinned Union3 paper/source are unverified in this asset-preparation run.
