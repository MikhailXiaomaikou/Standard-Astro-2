# NewtonNet / SFR integration record

## Goal and authorization

The user accepted the proposed first local integration on 2026-10-05 (Europe/London): replay the existing frozen NewtonNet-to-SFR experiment inside SA2, display baseline / analytic-gravity / learned-gravity comparisons, and export a Chinese research report. Local implementation, dependencies, verification, and a checkpoint commit are authorized. No push, merge, deployment, paid compute, retraining, or new-catalog inference is in scope.

## Baseline and preservation

- Repository: `standard-astro-2`; baseline `0acf251`; task branch `codex/newton-sfr-integration`.
- The separate `pr1-local` worktree contains unrelated uncommitted galaxy-report repairs and is left intact.
- Original `newton-sfr-coupling` and `newtonnet-review/physicsnet-training` projects remain read-only. Bundle exact minimal frozen artifacts with checksums; never write replay output into the originals.
- This explicitly requested exploratory galaxy workflow extends the handbook's historical cosmology-only scope narrowly. Existing cosmology, evidence gates and publication restrictions remain unchanged.

## Completion criteria

1. A registered task and callable tool execute the frozen experiment, recomputing physics and predictions rather than returning stored scores.
2. Fixed server-owned input/model manifests reject altered or missing files, enforce physical units/domain and grouped test identity, and preserve the original scientific acceptance threshold.
3. The task UI displays the six baseline/analytic/neural model comparisons, replay checks, and exploratory limitations; exports contain fresh predictions and a Chinese report.
4. Actual local task execution, frontend interactions, focused and required wider checks are recorded. No unrun or unavailable check is described as passed.
5. The original baseline and unrelated work remain intact; delivery includes local use instructions and an honest checkpoint.

## Ownership

- Root: tool/config/workflow integration, task evidence projection, integration tests, local runtime, documentation and final verification.
- `newton_engine`: frozen bundle, scientific replay implementation and scientific unit tests.
- `newton_ui`: frontend workflow forms, result display and frontend tests.
- `inspect_sa2`: independent scientific/integrity review.

## Current state

- Branch created from clean `0acf251`; implementation, independent scientific/code review, actual UI execution and required local verification are complete. The delivery checkpoint is on `codex/newton-sfr-integration` and remains local.
- Registered tool `replay_newton_sfr` and workflow `newton_sfr_replay` accept only `sdss_newton_sfr_20261004`. The bundle contains 67 checksummed artifacts; its manifest is pinned to `60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71`.
- The isolated, ignored `backend/newton-venv` uses Python 3.12.13 and the versions pinned in `backend/requirements-newton-sfr.txt`. The existing core backend Python 3.11 environment is unchanged.
- Local launcher services are running at API port 8020 and frontend port 5220, with their own Redis/worker. No external model call or training is required.
- Daily and Weekly workflow queries returned no run entries for this independent repository; scheduled validation is unavailable, not green. No merge is requested.

## Verification completed

- Genuine CPU execution regenerates 292 test-galaxy predictions and all frozen bootstrap comparisons. Maximum differences versus the original saved references: predictions `1.665e-16 dex`, tide `8.882e-16 dex`, bootstrap `5.421e-17 dex`.
- Independent reviewer reimplemented the primary MAE comparison and 1,000 whole-component bootstrap draws without the production helpers. The result agrees within `1e-12`: difference `-0.00027039759994115786 dex`, 95% interval `[-0.0009359368522833631, +0.00036389697084718563]`. The primary success criterion is false; no SFR improvement is established.
- Independent review verified all 66 imported original-file hashes and rejection of modified input, modified manifest, unexpected files, and symlinks. The extra derived bundle artifact is also pinned. No unresolved code/science blocker remained after the provenance classification, Chinese test-split wording, and bounded failure-diagnostic fixes.
- Focused backend/provenance checks: 72 passed. Application and new-test Ruff checks passed.
- Full backend pre-commit gate: `venv/bin/python -m pytest tests -q` passed with **4,585 passed, 7 skipped, 59 deselected, 13 warnings**, in 1,502.82 seconds. Coverage **69.10%** exceeds the unchanged 55% floor. This is the repository's default marker selection, not a claim that excluded external/slow tests or unavailable scheduled CI ran.
- Final frontend: 39 Vitest files / 425 tests passed, lint passed, production build passed with `VITE_API_URL=http://127.0.0.1:8020`. A regression test first reproduced the misleading header and now confirms formal review can remain unperformed while the numerical checks pass. Tiny nonzero comparison values use scientific notation; raw exports are unchanged.
- Cosmology benchmarks: 23 executed / 23 passed, 2 feature-gated skips. Registry audit: 34 clean entries, 0 issues. Citation audit: 0 unreachable sources. Four cosmology smoke checks passed using the current wCDM API's explicit `allow_emcee_fallback=True`; the older checklist snippet failed without that existing required argument. Only the temporary QA script was adapted; no thresholds or production cosmology code changed.
- Real browser task `513962b8-1910-4f40-9def-798115dcde84` completed through the owned local worker and survived page reload. Its six-row comparison, 292 test objects, three passed replay checks and exploratory status were inspected. The CSV and Chinese Markdown were downloaded through the UI and exactly matched the persisted JSON result. The envelope remains `read_only=true`, `text_release=released`, `new_turn_claim_trust=false`, with `publication_ready=false`.
- The in-app browser's download-event wait timed out although the CSV had downloaded successfully. File inspection and subsequent direct button clicks confirmed all three exports; this was not treated as a failed computation or a reason to rerun it.
- Final browser reload confirmed the corrected formal-review label, three verified numerical checks, compact uncertainty intervals, intact Chinese translations and saved results. `page-final-full.png` and `page-final-result.png` were saved; the latter was visually inspected and shows the six-model comparison.
- The AI assistant's task link also displays this same released historical result and preserves its scientific limits; no LLM message was sent. The unrelated personal-tools shelf showed `Failed to fetch` and was left outside this task's scope.

## Local evidence and delivery

Ignored diagnostics and exports are under `.local/qa/newton-sfr/`, including `backend-full.log`, `newton-focused.log`, registry/citation/benchmark JSON, browser screenshots, the exported full result, the regenerated CSV and Chinese report. They contain QA records and are not committed.

All completion criteria are met for this fixed local replay. The final staged diff passed `git diff --check`; its inventory excludes local environments, credentials and QA exports. The local checkpoint message is `feat(research): integrate frozen NewtonNet SFR replay`. No remote delivery is in scope.

The owned local launcher services remain running so the completed task can be opened at `http://127.0.0.1:5220/tasks/513962b8-1910-4f40-9def-798115dcde84`. To reproduce under another local account, create a research task and select **引力与恒星形成率 · 固定模型重算** (the interface called it **引力与恒星形成率 · 冻结实验复现** when this record was written). Downloaded artifacts are linked in the delivery reply and remain in the ignored QA folder.
