# Standard Astro

Cosmology research platform. Never weaken scientific gates, provenance checks, or test assertions to make checks pass.

Verification:
- `backend/`: `./venv/bin/ruff check app/ --select E,W,F --ignore E501`, `./venv/bin/python scripts/audit_registry.py`, `./venv/bin/python scripts/audit_citation_pool.py`, `./venv/bin/python -m pytest tests/<test>.py -q --no-cov` (full `pytest tests -q` before final commit)
- `frontend/`: `npx tsc -b --noEmit && npm run lint && npx vitest run && npm run build`
