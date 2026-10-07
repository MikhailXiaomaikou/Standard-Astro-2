# Standard Astro 2.1

Version: `2.1.0`. Prepared on 2026-10-07 (Europe/London).

## What changes

The task center includes the frozen NewtonNet-to-SDSS SFR study. Users can run
the saved experiment, compare ordinary predictors against analytic and learned
gravity, inspect grouped uncertainty intervals, and export fresh prediction CSV,
Chinese Markdown and complete JSON results. Source inputs and weights are pinned;
the workflow does not retrain or accept a new catalogue.

The release also carries the existing local Codex/Claude Bot selection commits
that precede the integration. CLI bridges remain local-only. Successful login or
provider selection does not claim an untested provider execution is ready.

The application title, package version, API metadata, health response and local
launcher identify 2.1. Existing accounts, tasks, storage keys, local ports and
repository name remain compatible with this project's 2.0 installation.

## Installation and use

Stop this project's services, run `Setup.command`, then run `Start.command`.
The installer prepares separate core and Newton–SFR Python environments. In
**研究任务**, select **引力与恒星形成率 · 冻结实验复现**, save the plan and start it.
No external model API or paid scientific computation is needed for this workflow.
See [the workflow guide](NEWTON_SFR.md) for runtime and provenance details.

## Scientific status

The original study contains 2,003 targets and 2,224 directed target-neighbour
pairs, with 292 held-out test galaxies in 223 components. The force/inertia MLP
already imposed central forces, exchange symmetry and pairwise superposition;
the compact gravity model adds a strong 14-parameter power-law family prior.
It learns from ideal position trajectories, then remains frozen during SFR work.

The original primary MAE difference is about -0.000270398 dex, with a 95%
component-bootstrap interval [-0.000935937, +0.000363897] dex. Thus the study did
not establish a predictive benefit from the added tidal proxy. Replay recomputes
these quantities and checks agreement; it does not turn catalogue labels into
independent physical truth. Numerical replay, formal reproduction review and
publication readiness retain separate statuses.

## Validation and remote delivery

Current-turn checks and GitHub delivery status are recorded in
[the 2.1 delivery record](V2_1_DELIVERY_RECORD.md). Previous 2.0/October 5 test
totals are historical evidence, not the current revision's acceptance.
GitHub source delivery does not deploy a hosted website or enable model services.
