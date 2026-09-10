# Standard Astro 2.0 runtime boundary port

Date: 2026-09-10. Base: `f1479346a1baf7a10ed7b69e68c95b8c7980681e`.
Status: port applied and focused checks passed; no commit or remote operation.

## Scope and source

This independent project ports the existing chat-boundary work from commits
`f6478f5`, `c55f63e`, `bbff6b3`, `1d1f559`, and `6cc481c`. The source project
was read only. The port applies their net scoped working-tree patch, without
cherry-picking or overwriting the repository index used by other implementation
work.

The affected runtime and chat files had no intervening changes between the
source branch's starting revision and the 2.0 base. All 23 ported implementation
and regression files initially matched `6cc481c` byte for byte. The frontend
API type patch additionally preserves 2.0's separately configured local API URL.
Current-main files outside this port, including `ChatMessageList.tsx`, remain
in place.

## Boundaries

- `RuntimeDependencies` provides the model caller, tool executor, tool filter,
  and research focus per invocation. The core loop no longer imports the chat
  API. The API retains its public wrapper and existing patchable collaborators.
- `reply_validation.py` and `validation_summary.py` share the existing checks
  and summaries. Single-agent rewrites, merged responses, and timeout exits
  preserve their check order, retry policy, evidence inputs, and failure rules.
- `chatMessages.ts` owns persisted-message conversion. Local history, pending
  reply recovery, snapshots, imported sessions, paper saves, and shared replay
  retain validation, truncation, and tool-result metadata. Filtering malformed
  legacy tool cards also remaps their action-result indexes.
- Scientific prompts, tool schemas and visibility, likelihoods, scientific
  thresholds, B3 forbid strings, and F1 routing/provider behavior are unchanged.
  This port does not claim improved model or scientific performance.

## Verification evidence

Run from this independent project's directories, using its own environment:

- Frontend focused Vitest: 65 tests passed across `ChatPage`,
  `SharedSessionPage`, `chatStorage`, and `chatEvidencePersistence`.
- Frontend `npm run lint`: passed.
- Frontend `VITE_API_URL=http://127.0.0.1:8020 npm run build`: passed. The
  existing production-build guard correctly rejected an omitted API URL on
  the first invocation. Existing bundle-size/chunk warnings remain.
- Runtime Ruff (`app/api/chat.py app/services/agent_runtime`, E/W/F excluding
  E501): passed. Ruff was installed only into this project's virtual environment.
- `git diff --check`: passed at the port checkpoint.
- Backend focused checks: **225 passed**, in three completed runs:
  - `test_chat_boundary_baseline.py`: 13 passed, exercising real HTTP/SSE,
    tool dispatch/provenance, rewrites, specialist merge, truncation, iteration
    exhaustion, and fake-evidence refusal with scripted model completions.
  - `test_agent_runtime_dependencies.py`, `test_reply_validation.py`,
    `test_agent_loop_hard_reject_disable.py`,
    `test_deepseek_reasoning_content.py`,
    `test_validation_summary_surfacing.py`, `test_daily_honesty_contracts.py`,
    `test_blind_runner_eval.py`, `test_line_lfr.py`: 99 passed.
  - `test_chat_boundary_failures.py`, `test_h_regression.py`: 113 passed;
    one existing Astropy small-sample periodogram warning.
- The initial combined backend run was interrupted after five passing
  dependency tests when an HTTP fixture stalled in a cold native `dbm.ndbm`
  import reached through Celery beat. A bounded diagnostic rerun confirmed
  that import location and then completed. The five earlier results are not
  added again to the completed-run total above.

All focused backend commands used `--no-cov`; bounded reruns used per-test
timeouts. Full-suite coverage must still be measured by the integration owner.

The focused checks do not replace the full backend coverage gate, remaining
scientific/adversarial checks, real-provider evaluation, or final integrated UI
validation. The parent implementation owns those final project-wide checks.

## Follow-on chat/task bridge

`ChatTaskContext.tsx` reads an optional `?task=` from the chat route, then lazily
loads the authenticated task endpoint. The displayed task is keyed by account
and task ID. Logout, account changes, late responses and unavailable records
cannot keep the previous task visible. Refreshes are serialized; unmount clears
the timer, and denied/missing task responses stop polling and remove content.
The banner explicitly treats its content as historical context, not evidence
for numerical claims in the new chat turn.

The chat page can prefill `/tasks?goal=...` from its current account's latest
user message. A message-scope tag prevents using the previous account's goal
while local history is changing. Goals longer than the task contract's 4,000
characters are visibly marked as shortened. The user reviews the goal and
selected workflow before creating or executing a plan. No synthetic messages,
tool results, or model calls are added by this bridge.

After the bridge, `ChatTaskContext` and `ChatPage` passed **61 focused tests**,
including account switches, late responses, logout, denied/deleted records,
polling cleanup and goal navigation. Scoped ESLint, TypeScript build checks,
and the scoped whitespace check also passed.

## Independent task science review

The bundled DESI DR2 mean and full 13-by-13 covariance matched their registry
SHA-256 pins. A direct existing likelihood run completed locally in 4.13 seconds
and remained `EXPLORATORY`, with publication readiness false. No calibration,
independent-chain, prior/model-adequacy or other scientific gates were changed.
The narrow adapter uses the existing likelihood builder and runner, followed
by evidence, fact checking and report export. The broader robustness matrix
would automatically add SN/CMB cells and was unsuitable for a BAO-only slice.

Independent task tests passed **24 cases** before the final history correction,
including lease-expiry refusal, deleted-owner refusal, legacy job lifecycle
isolation, predecessor tampering and the real five-step DESI workflow.
Review then reproduced two defects: historical report verification depended on
the current report-scope text, and evidence records omitted tool inputs. The
task owner froze report inputs in the immutable plan and included signed job
inputs in predecessor records. The **three affected targeted checks passed**
after those corrections: historical readability after scope changes, verified
multi-step retry, and the real DESI workflow. These overlap the earlier count.

The task's fact checker can report that a scope statement passed while the
likelihood remains exploratory. This does not authorize publication: the final
report and task retain publication readiness false and historical task results
retain `new_turn_claim_trust=false`.

The parent implementation owns final whole-project coverage, scientific
regression, integrated UI verification and delivery. These focused checkpoints
are not a claim that the entire redesign or a publication-ready study is done.
