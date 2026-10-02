# Bot local CLI selection

## Goal and authorization

Allow the independent Standard Astro 2.0 Bot conversation to use either the
installed Codex CLI or Claude Code CLI, selected explicitly by the operator.
The user authorized local implementation, actual connection tests, and prior
GitHub synchronization to `origin/codex/standard-astro-2`. Do not merge main,
deploy, provision paid APIs, or connect the old project's data or jobs.
Baseline: `34ecd5841a66c1c2482715e491aea6af48c7ce03`.

## Decisions and acceptance

- Reuse the existing local subscription CLI bridges and authenticated loopback
  boundary; never fall back to another provider or grant CLI tools.
- Provider availability is independent of weekly research configuration.
- Offer Codex and Claude Code with safe installation/login/connection errors.
- Keep conversations separate when switching provider and label CLI defaults
  honestly when the exact model is not returned by the bridge.
- Verify provider selection, no fallback, error redaction, production hiding,
  origin/auth checks, and existing research behavior.
- Run the complete default backend suite with its unchanged 55% coverage floor,
  frontend tests/lint/build, launcher checks, and actual browser conversations.

## Progress

- Current branch and clean baseline verified. Both CLIs are installed and their
  read-only login checks report authenticated subscription accounts.
- Actual Claude completion contradicts the nominal login status: OAuth is
  expired and automatic refresh fails. The user has been asked to run
  `claude auth login`. Do not claim Claude completion success from status alone.
- Launcher now resolves installed CLI commands without inherited command
  overrides, including desktop-bundled Codex when Finder's PATH omits it.
  Two regression cases failed first; all 16 launcher checks now pass.
- Both CLI switches are enabled explicitly in this installation's private
  `.local/runtime/settings.env`; no provider API keys are inherited.
- Backend and frontend implementation delegated with distinct file ownership.
- Root owns launcher integration, real runtime/browser verification and delivery.
- The independent GitHub repository has no Daily or Weekly validation runs;
  inherited workflows remain disabled. Local checks do not claim cloud CI.
- Backend Bot focused checks: 81 passed, including explicit selection, no
  fallback, safe metadata/errors, bounded probes, and auth/origin/production
  boundaries. Shared CLI/module-loading/red-team checks: 156 passed.
- Complete frontend: 409 passed in 38 files, lint and production build passed.
  One existing ChatPage test waited for locally rendered content before checking
  asynchronously restored tool evidence; its tool-output assertion now waits
  for that actual evidence. Assertions and product behavior are unchanged.
- Final browser cleanup exposed retained connection metadata after logout.
  Bot now mounts by authenticated account ID, clears private state on logout
  or account change, and cannot show a previous account's late response.
  Three regressions failed first and then passed; actual logout cleared the
  draft and console immediately. The browser was restored to signed-out `/bot`.
- Actual API checks passed: both local 5220 origins can list providers; old 5173
  and public origins are refused, missing authentication returns 401, unknown
  provider returns 422, and missing weekly research remains independent.
- Actual Codex bridge and browser calls both returned their requested test
  messages. Browser switching preserved Codex history and showed a separate
  empty Claude conversation with a sign-in requirement. Screenshots are in
  `.local/qa/bot-cli-20261002/`.
- Independent reviews found and closed two issues: Claude must specifically
  report subscription authentication, and UI login metadata must not be labeled
  as verified completion readiness. Final scoped reviews had no findings.
- Full default backend passed: 4,555 passed, 8 skipped, zero failures/errors,
  with 4,563 selected cases in 285 files reconciled individually. Combined
  coverage is 69.20%, above the unchanged 55% floor. All 653 backend source/test
  hashes remained unchanged during the run; Ruff passed. The original 59
  slow/integration exclusions and protected scientific contracts are unchanged.
  Evidence: `.local/qa/bot-cli-backend-20261002/verification-summary.json`.

## Limits and next step

The weekly research runner remains unconfigured. This work connects Bot chat;
it does not make a completion-only CLI run research jobs or generate evidence.
Verified source is ready for the feature-branch commit and sync. Claude completion and
Claude-backed B/C + F1 checks require renewed login; no passing result is claimed
for these unavailable model checks. Private evidence belongs under `.local/qa/`.

Delivery revision and remote equality will be recorded privately in
`.local/qa/bot-cli-20261002/delivery.json`. No merge or deployment is part of
this change. All five independent local services remain running.

## Local operation

1. Log in to the local application and open `/bot`.
2. Choose **Codex** or **Claude Code** under **Conversation provider**.
3. Use **Refresh model connection** after installing or signing in to a CLI.
   Codex uses `codex login`; Claude Code uses `claude auth login`.
4. Send a message. Switching provider keeps its own conversation in the current
   page session; only the provider preference survives a page reload.

On a fresh installation, add `OPENAI_CLI_ENABLED=1` and
`CLAUDE_CLI_ENABLED=1` to the existing private `.local/runtime/settings.env`,
then restart using `Stop.command` and `Start.command`. Keep existing flags.
The launcher discovers installed executables; it does not import another
project's environment. The CLI's existing subscription login is intentionally
used, and provider API keys are excluded from child processes.

Availability means the installed CLI's read-only login check succeeded; an
expired session can still fail on its next request. That response must invalidate
the displayed readiness and tell the operator to sign in again. The bridge uses
the CLI default model unless configured explicitly, so the UI does not invent
an exact model version. Neither a successful reply nor a passing test is a
scientific result.
