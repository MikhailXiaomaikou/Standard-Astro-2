# Standard Astro quick start

Start with a saved galaxy experiment or compare two published H₀ values. Both work with a local account and no AI key.

## Open the workbench

If someone hosts the app for you, open their address and sign in at `/auth`. Registration may require an invitation.

For local use, install Node.js with npm (20.19+ on 20.x, 22.12+ on 22.x, or 24+) and Python 3 with `uv`. Without `uv`, install both Python 3.11 and 3.12. Run these commands from the repository root on first use. Setup downloads dependencies.

```sh
python3 scripts/setup-v2.py
backend/venv/bin/python scripts/dev-v2.py start
```

Open `http://127.0.0.1:5220` and create a local account. On subsequent visits, run just the start command. On macOS, you can also use **Setup.command**, **Start.command** and **Stop.command**. See the [installation guide](../README.md) for optional Redis and background jobs.

## Plot a galaxy sample

1. Open **Galaxy research** (`/galaxy`) and select **Start with sample**. You can leave the project name blank. The app saves your first experiment.
2. In **Relation**, check that the default selection contains 1,416 galaxies. The plot shows how the logarithm of the star formation rate varies with r-band absolute magnitude. Brighter galaxies appear farther right, at smaller magnitudes. The fitted slope should be about −0.421 dex per magnitude.
3. Switch to **Residuals** to see which galaxies lie far from the fitted line. Choose **Compare** to split the sample at redshift 0.04 and inspect the two fits.
4. Select **Analysis ZIP** to keep the normalized table, results, report and replay script. See [Galaxy research](GALAXY_RESEARCH.md) for CSV input, offline replay and sample limitations.

These fits describe the selected sample. They cannot establish how the relationship evolves over time.

## Save and run a research plan

1. Open **Research tasks** (`/tasks`). Enter a task name and a research question, such as “How do the Planck and SH0ES H₀ values compare?”
2. Change **Research workflow** from **DESI DR2 BAO · ΛCDM study** to **Registered H₀ anchor comparison**. Keep **Planck 2018 · CMB** and **Riess 2022 · SH0ES** as the sources.
3. Choose **Save research plan**, review the inputs, then select **Run this plan**. Check the source records and **Scientific status**. The comparison uses published values and makes no new H₀ measurement.
4. Reopen the saved task from **Your research** to inspect its plan, progress and evidence.

You can also type a question in **AI Assistant** (`/chat`) and choose **Create a task here** before sending it to a model. Saving links the conversation to the same task you can reopen in **Research tasks**.

For a longer experiment, the DESI workflow runs an exploratory BAO-only calculation. BAO alone cannot determine H₀ independently. [Newton–SFR](NEWTON_SFR.md) recomputes predictions from frozen weights in a separate CPU environment. The formal Union3 workflow is disabled by default.

## Optional AI chat and exports

Sending a chat message requires a working model service. In **Account → Settings & API Keys** (`/account`), select a configured provider or add your own OpenAI or DeepSeek key. When you open the app on localhost or 127.0.0.1, you can also choose a configured local CLI or server.

Try “Which cosmology datasets are available for likelihood building?” Tool availability depends on the backend configuration. NASA ADS literature search requires a backend `ADS_API_KEY`. A literature citation alone cannot verify a numerical measurement.

- When a result includes provenance, inspect **Data Sources** and use **Copy Acknowledgement** where available.
- Scalar verification is optional and off by default. To try it locally, set `LIGHTWEIGHT_VERIFICATION_ENABLED=true` in `.local/runtime/settings.env` and restart. Check the receipt for both calculation and source status. Correct arithmetic alone cannot confirm the cited inputs.
- Use the chat header to export Markdown, HTML, a Jupyter notebook, LaTeX or BibTeX. Some result cards offer separate data downloads. Check the scientific limits before citing or sharing an export.

## Help and local shutdown

Press **Cmd/Ctrl + K** to open the command palette. The **?** button and `/help` provide tutorials, a glossary and FAQs.

If **Galaxy research** or **Research tasks** is missing locally, check `RESEARCH_TASKS_ENABLED` in `.local/runtime/settings.env`. Setup enables it unless already configured. This file accepts only boolean feature flags. Keep credentials out of it. Restart after changes.

From the repository root, check status or stop the app before rerunning setup after dependency changes. Closing the browser leaves the services running.

```sh
backend/venv/bin/python scripts/dev-v2.py status
backend/venv/bin/python scripts/dev-v2.py stop
```

For hosted installations, see the [deployment guide](../DEPLOYMENT.md). The backend serves interactive API documentation at `/docs` when enabled.
