# Standard Astro 2.1 delivery record

## Request and boundaries

On 2026-10-07 the user requested integrating the new astrophysics network into
SA2.0, uploading the result to GitHub, and updating the application to 2.1.
Continue the existing local integration on `codex/newton-sfr-integration` from
`0769d95`; target `MikhailXiaomaikou/Standard-Astro-2`. This authorizes the scoped
implementation, dependencies, checks, feature-branch push and release PR.
No paid provisioning, force push, unrelated PR changes or website deployment.

Preserve the original experiment and frozen bundle, other local worktrees, and
historical 2.0 acceptance records. Software version 2.1 does not establish a
new astrophysical result or alter the scientific acceptance threshold.

## Initial evidence

- Working tree was clean at entry; original integration is local commit `0769d95`.
- Remote main is `94cffbb`; the existing galaxy semester PR is unrelated.
- Latest three Daily and Weekly queries both returned no runs. Repository
  Actions permissions report `enabled=false`; no Actions secrets or variables
  are configured. These are unavailable checks, not green suites.
- Existing replay works through a separately installed `backend/newton-venv`,
  but default setup did not create it and main CI could skip its scientific
  engine tests without Torch. These are being fixed for remote usability.

## Ownership and progress

- Root: version labels, release documentation, integration, full backend and
  live application checks, GitHub delivery.
- Portability reviewer: default setup, setup regression checks, non-skipping CI
  replay gate and runtime guide.
- Scientific reviewer: bundle/source consistency, fresh physics/prediction
  replay, scientific status gates and precise model-prior wording.
- Frontend reviewer: full frontend checks and version consistency.

## Completed checks on the 2.1 working tree

- Complete backend suite: **4,586 passed, 7 skipped, 59 deselected**, coverage
  **69.11%** against the unchanged 55% gate, in 22 minutes. These totals describe
  the default suite's configured marker exclusions, not an all-marker run.
- Frontend lint, 425 tests across 39 files, and nine existing browser tests
  passed. These browser tests use API fixtures and installed Google Chrome;
  they are distinct from the live Newton–SFR check below. The final production
  build passed after the last three branding-only edits. Source and output
  searches found no remaining 2.0 product label in the current UI.
- All 38 installer/launcher script tests passed, including 18 setup safety
  checks. Setup's read-only preflight verified both current environments.
- A genuinely empty diagnostic science environment installed and completed
  replay through the same helper used by Setup and the new mandatory CI job.
  All CI replay assertions passed locally. Linux CPU wheels were resolved,
  but Linux execution has not been performed in this turn.
- Focused backend checks: 59 tests passed. Independent scientific review
  confirmed all 67 bundled files and 52 original frozen references; the
  original study inputs and weights are unchanged. An independently computed
  component bootstrap agrees with the replay. The review found no blocking
  issue in the final release diff.
- The live 2.1 API reports version 2.1.0. A fresh local test account created
  and ran the Newton–SFR plan through the Chinese task UI. It completed with
  six model rows and 292 test galaxies; a full page reload restored the saved
  result. Exploratory status, no predictive improvement, unperformed formal
  review and publication readiness false remain visible.
- Google Chrome downloaded CSV, Chinese Markdown and complete JSON. The JSON
  equals the persisted API result; CSV and Markdown match its contents exactly
  and contain all 292 test predictions. The in-app browser did not yield saved
  downloads in this session, so download acceptance is explicitly Chrome-only.

Local logs, hashes and screenshots are under `.local/qa/v2.1/` and are not
committed. Credentials and local account data are excluded from delivery.

## Delivery checkpoint and remaining gates

The implementation is ready for a feature-branch push and release PR. Source
delivery is distinct from a main-branch merge, release tag or hosted deployment.
The initial release commit records the completed local acceptance above; the PR
will record the resulting commit identity and remote delivery state.

Before a behavior merge, `CLAUDE.md:185–189` requires green Daily and Weekly
suites plus a natural-language rerun baseline for the final HEAD. Neither
scheduled suite currently has a run history because repository Actions is
disabled. No check has been waived and no remote green status is claimed.
The exact-HEAD natural-language baseline can run through the existing logged-in
local Codex CLI; its model calls must not fall back to a paid API. That baseline
is separate from the deterministic and frozen-science checks above and is
recorded under `.local/standard-astro-v02-natural/` when performed.

## Follow-up: hosted acceptance and the Daily execution window

At source revision `1d113da`, Linux replay passed and the exact-revision natural
baseline completed all 24 registered samples. Weekly passed 990 core tests and
37 released-likelihood parity tests, both with zero skips; its separate benchmark
run passed 23 executed cases and explicitly skipped two feature-gated cases.
These results remain scoped to that revision; the PR records final acceptance.

Daily run `37641883613` failed two Gaia queries before its integration job hit
the 20-minute execution limit. A partial retry failed during GitHub startup,
before allocating a runner. Fresh run `37644574039` passed both Gaia queries and
all first 17 tests, with no reported assertion failures, but also reached the
20-minute job limit before the other 27 tests and citation audit completed.
Its Gaia search occupied about 651 seconds; after the last completed test,
another 434 seconds elapsed before cancellation. The next test in collection
order was BLS transit search; that ordering alone is not a remote stack trace.
Weekly had independently passed the same BLS function and grid with a larger
input in 338.685 seconds, so a multi-minute compute interval is plausible.

The minimal orchestration repair raises only the integration job's bounded
execution window from 20 to 40 minutes and adds slow-test durations and a stack
dump after 600 seconds within one test. Test selection, assertions, scientific
workload, connector timeouts and citation audit remain unchanged. A longer
window is not a passing result: final-head CI, Daily, Weekly and the registered
natural baseline must still be verified before merging the 2.1 behavior change.

With the longer window, run `37647770669` completed all 44 tests in 616.02 seconds:
39 passed and five session/collaboration tests failed with SQLite's
`unable to open database file`. Gaia and BLS passed. The clean runner lacked
the current default `.local/runtime` database directory; the older shared test
bootstrap still created only `data/`. The workflow now prepares a separate
SQLite database under `RUNNER_TEMP`, exports that exact URL to subsequent steps,
and runs the production Alembic upgrade and drift check before pytest. This
isolates test data and preserves every existing test assertion. Final-revision
hosted acceptance and the natural baseline are required after this repair too.
