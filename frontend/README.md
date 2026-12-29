# Standard Astro frontend

React 19, TypeScript and Vite power the research workbench. For the full local app, follow the [quick start](../docs/QUICKSTART.md). The repository launcher runs both Vite and FastAPI.

## Frontend development

Use Node.js with npm (20.19+ on 20.x, 22.12+ on 22.x, or 24+). Run the commands below from `frontend/`. For frontend-only development, stop any existing launcher instance before installing dependencies or starting a second Vite server.

```sh
npm ci
npm run dev
```

Vite listens on `127.0.0.1:5220` and exits if the port is busy. Development and tests default to the API at `http://127.0.0.1:8020`. The Vite command starts only the frontend. Sign-in, research tasks and saved experiments require a running backend. To use another development API, set `VITE_API_URL` before starting Vite and allow the frontend origin in the backend CORS settings.

## Checks and builds

```sh
npx tsc -b --noEmit
npm run lint
npm test
VITE_API_URL=http://127.0.0.1:8020 npm run build
```

`npm test` runs Vitest once. Use `npm run test:watch` during development. The build runs `tsc -b` and Vite, including asset and chunk resolution, and writes `dist/`. TypeScript enforces strict checks, unused locals and parameters, `verbatimModuleSyntax` and `erasableSyntaxOnly`. Use `import type` for type-only imports.

The example build targets the local API. **For deployment**, set `VITE_API_URL` to the intended backend's public HTTPS origin at build time. Builds fail if this value is missing. Set `VITE_GOOGLE_CLIENT_ID` only for a configured Google sign-in integration. Vite exposes `VITE_*` values to browsers, so keep provider keys and other secrets out of them. See [deployment](../DEPLOYMENT.md).

Playwright runs separately from Vitest and starts an isolated Vite server on port 15220 by default. Install Chromium once, then run the browser tests.

```sh
npx playwright install chromium
npm run test:e2e
```

With Google Chrome already installed, use `PLAYWRIGHT_USE_SYSTEM_CHROME=1 npm run test:e2e` instead. See [playwright.config.ts](playwright.config.ts) for browser and server options.

## Code map

- [App.tsx](src/App.tsx) declares routes. [routes.ts](src/routes.ts) controls navigation, the command palette and the tour. Both `/tasks` and `/galaxy` depend on the backend's `research_tasks_enabled` flag.
- [ResearchTasks](src/pages/ResearchTasks/) renders saved plans, execution status and evidence. [ChatTaskContext](src/pages/Chat/ChatTaskContext.tsx) links chat sessions to those tasks. [Galaxy](src/pages/Galaxy/) handles saved experiments, plots and downloads.
- [ChatPage](src/pages/Chat/ChatPage.tsx) handles streaming chat and actions. [Result cards](src/components/chat/) show source records, verification receipts and MCMC diagnostics. [useConversationProvenance](src/hooks/useConversationProvenance.ts) combines source records across turns for acknowledgements.
- [API client](src/api/client.ts) resolves the backend URL and handles HTTP and streaming requests. [Research tasks](src/api/researchTasks.ts) and [galaxy experiments](src/api/galaxy.ts) have dedicated API modules.
- [Shell](src/components/shell/), [theme tokens](src/index.css) and [styles](src/styles/) support both light and dark themes. Use semantic colors such as `--surface`, `--text` and `--accent`.

## Preserve evidence and status

Show source versions, identifiers and authority when provided. Keep connector maintenance (`UNAVAILABLE`) distinct from `EMPTY`, `FAILED` and `SYNTHETIC`. The SDSS sample in Galaxy research uses bundled data and can work independently of live archive access. Preserve the backend's scientific status when an execution completes or a user downloads a result.
