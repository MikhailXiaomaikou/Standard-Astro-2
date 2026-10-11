# Standard Astro 2.1.1

Version: `2.1.1`. Prepared on 2026-10-11 (Europe/London).

This patch improves Chinese interface copy and fixes two missing translations
in the homepage evidence-chain explorer. It retains the 2.1 scientific workflows
and their original evidence requirements.

## Changes

- Rephrased over 500 Chinese strings across the homepage, research tasks, AI
  assistant, account settings, help, glossary and privacy notice.
- Standardized terminology such as “结论核查”, “模型服务” and “固定模型重算”.
- Restored `home.chain.claim` and `home.chain.claim_body`, which previously
  appeared as raw keys. Existing English, French and Spanish values elsewhere
  are unchanged; the restored entries reuse their historical translations.
- Kept uncertainty and verification boundaries explicit: arithmetic verification
  does not verify a cited source, flagged content remains unverified, and a
  completed task does not establish a scientific conclusion.
- Synchronized package, API health, local launcher and sidebar patch versions.
  The application name continues to identify the Standard Astro 2.1 series.

## Compatibility and research scope

Existing accounts, tasks, stored files and local ports remain compatible. No
database migration or new model training is required. When updating a running
local installation, stop this project's services with `Stop.command`, update
the checkout, and start it again with `Start.command`.

Newton–SFR still replays the original saved SDSS sample and frozen model weights.
It does not accept a new catalogue, establish improved SFR prediction, or imply
that the requested 0.0001% real-galaxy prediction error has been achieved.
Scientific inputs, numerical thresholds and publication restrictions are unchanged.
The historical [2.1 release note](V2_1_RELEASE.md) and frozen study artifacts are
retained as originally recorded.

## Delivery

This is a GitHub source release. It does not deploy a hosted website or publish a
new Worker image. Verification results and the exact source commit are recorded
in the GitHub release and PR #5. Historical scientific suite results are not
presented as reruns of this patch.
