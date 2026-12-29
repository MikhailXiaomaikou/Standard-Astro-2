# Contributing to Standard Astro

Standard Astro supports observational cosmology and selected galaxy studies.
Keep model suggestions distinct from backend-verified evidence. Submit original code and documentation under [MITNC-1.1-Modified](LICENSE)
and follow the [sign-off instructions](docs/DCO.md). Preserve the
[Apache-2.0](LICENSES/Apache-2.0.txt) terms for inherited code and the
applicable notices for third-party material.

## Before starting

- Read `AGENTS.md` and `README.md`.
- Search existing issues and pull requests before beginning a large change.
- For security vulnerabilities, follow `SECURITY.md` instead of opening a
  detailed public issue.
- Sign every commit with `git commit -s`. Only submit material you have the
  right to contribute.
- Treat scientific data separately from source code. Follow
  `docs/DATA_LICENSES.md` and the upstream provider's terms.

## Local setup

From the repository root on Linux or macOS, use Python 3 with `uv`, Node.js 24
and npm. Without `uv`, install Python 3.11 and 3.12 first. The installer also
accepts Node.js 20.19+ on 20.x, 22.12+ on 22.x and later versions from 24 onward.

```bash
python3 scripts/setup-v2.py --check
python3 scripts/setup-v2.py
backend/venv/bin/python scripts/dev-v2.py start
backend/venv/bin/python scripts/dev-v2.py status
```

The preflight runs offline. Setup installs the hash-locked Python 3.11 backend,
the separate Python 3.12 Newton–SFR CPU environment and the locked frontend.
See the [quick start](docs/QUICKSTART.md) for a sample experiment. The local
launcher uses ports 5220 (Vite), 8020 (FastAPI) and 6392 (optional Redis).
For frontend-only development see [frontend/README.md](frontend/README.md).

Run `backend/venv/bin/python scripts/dev-v2.py stop` before refreshing dependencies.
The `.local/runtime/` directory holds the local database, artifacts, settings
and private keys. Never commit these or copy credentials from another checkout.

## Scientific contract

Changes must not turn unavailable or config-only data into executable evidence,
weaken provenance freshness, accept fabricated tool transcripts, or report a
numerical/citation claim that is unsupported by a current backend result.

When adding a dataset, likelihood, connector, or scientific tool, include:

- source and release/version metadata;
- exact claim scope and known limitations;
- deterministic tests, including a fail-closed negative case;
- licensing/redistribution information for any data product;
- provenance and acknowledgement behavior where applicable.

Do not weaken a scientific gate merely to make a test or demonstration pass.
Document a real capability gap instead.

## Code and database changes

- Keep one logical change per pull request and avoid unrelated formatting.
- Add or update tests for every behavior change.
- Production schema changes require an Alembic revision. Application startup
  must not create or alter production tables directly.
- Preserve the configured research allowlist unless a separately reviewed
  repository-scope decision changes it.
- Treat client IPs, user prompts, API keys, audit trails, and unpublished
  research records as sensitive data.

## Validation

Run focused tests during development. Before review, run the following commands
from the repository root. Install Ruff separately after setup to match CI.

```bash
python3 -m unittest discover -s scripts/tests
cd backend
./venv/bin/python -m pip install ruff==0.15.13
./venv/bin/ruff check app/ --select E,W,F --ignore E501
./venv/bin/python scripts/audit_registry.py
./venv/bin/python scripts/audit_citation_pool.py
./venv/bin/python -m pytest tests -q

cd ../frontend
npx tsc -b --noEmit
npm run lint
npm test
VITE_API_URL=http://127.0.0.1:8020 npm run build
```

For a focused backend run, use
`./venv/bin/python -m pytest tests/test_galaxy_api.py -q --no-cov`.
The full suite includes tests that need extra Pantheon+ inputs. Follow the
pinned checkout and checksum steps in [CI](.github/workflows/ci.yml).
Run migration, container or scientific validation checks relevant to your
changes and record any checks you could not run.

## Pull-request notes

Explain the user/scientific problem, the chosen boundary, tests run, migration
or deployment impact, data/licensing impact, and any remaining risk. Screenshots
are useful for visible UI changes, but they do not replace tests.
