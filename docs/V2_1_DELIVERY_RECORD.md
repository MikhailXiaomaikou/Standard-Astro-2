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
