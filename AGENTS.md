# AGENTS.md

Standard Astro 2 covers observational cosmology and the bounded galaxy studies
described in [README.md](README.md). See [CONTRIBUTING.md](CONTRIBUTING.md)
for setup, validation and sign-off.

Under [LICENSE](LICENSE) Section 2(f), do not use Anthropic products or services,
including Claude Code, to access or process covered material in this repository.
This applies to independent users and third-party integrations.

## Scientific invariants

- Never weaken scientific gates, provenance checks or test assertions to make checks pass.
- Preserve pinned data, including `backend/data/pantheon_plus_2022/`,
  `backend/data/line_catalogs/` and the frozen Newton–SFR inputs.
- Do not hand-edit virtual environments, `frontend/node_modules/` or `frontend/dist/`.
  Keep local data, credentials and generated artifacts out of Git.

## Verification

- From the repository root, test the installer and launcher with
  `python3 -m unittest discover -s scripts/tests`.
- In `backend/`, run `./venv/bin/ruff check app/ --select E,W,F --ignore E501`,
  `./venv/bin/python scripts/audit_registry.py`,
  `./venv/bin/python scripts/audit_citation_pool.py` and focused tests with
  `./venv/bin/python -m pytest tests/<test>.py -q --no-cov`.
  Run `./venv/bin/python -m pytest tests -q` before a final commit.
- In `frontend/`, run `npx tsc -b --noEmit && npm run lint && npm test`,
  then `VITE_API_URL=http://127.0.0.1:8020 npm run build` for the local API.
