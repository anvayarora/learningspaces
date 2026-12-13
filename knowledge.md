# LearnSpaces knowledge for Freebuff

Read `AGENTS.md` first. It is the shared source of truth for all coding agents.
This file only adds Freebuff-specific working notes. If anything here conflicts
with `AGENTS.md`, `AGENTS.md` wins.

## Project facts

- Local folder: `~/Documents/learnspaces`, Git branch `main`.
- Remote: private GitHub repo `anvayarora/learnspaces`. The human pushes.
- Backend lives in `backend/`. Python 3.12 is required.
- PostgreSQL is the only database. Never add SQLite, not even for tests.
- Docker is not installed on the Mac. Docker exists on the Azure VPS only.
  Local checks are unit tests, lint, imports and offline Alembic SQL rendering.
- PostgreSQL integration tests need `TEST_DATABASE_URL`; CI runs them against
  PostgreSQL 18, and optional remote runs must use a dedicated test database.
- Existing infrastructure is documented in `docs/INFRASTRUCTURE.md`. Do not
  change it from a coding session.

## Commands that work on this machine

```bash
# one-time
brew install python@3.12
python3.12 -m venv .venv
./.venv/bin/pip install -r backend/requirements-dev.txt

# everyday checks (from backend/)
../.venv/bin/ruff check .
../.venv/bin/pytest -q
../.venv/bin/python -c "from app.main import app; print('ok')"
DATABASE_SSL_MODE=disable ../.venv/bin/alembic upgrade head --sql >/dev/null

# local run against Docker PostgreSQL/Redis (Docker needed)
docker compose -f compose.dev.yaml up -d
DATABASE_URL='postgresql+asyncpg://learnspaces_app:learnspaces_local@127.0.0.1:5432/learnspaces' \
  ../.venv/bin/alembic upgrade head
DATABASE_URL='postgresql+asyncpg://learnspaces_app:learnspaces_local@127.0.0.1:5432/learnspaces' \
  ../.venv/bin/uvicorn app.main:app --reload
```

## Working style for this repo

- Keep changes small and reviewable. Codex reviews the same repository.
- Do not silently invent providers, credentials or test results.
- Use the deterministic mock provider for AI and OCR. The mock is not a
  substitute for a real integration test.
- When a database check cannot run locally, add it to the integration suite and
  mark it pending in `docs/P0_PROGRESS.md`.
- Never edit `.env`, never commit keys, never SSH to Azure.
- Keep the VPS in mind: one worker, small pools, bounded uploads and no heavy
  local processing.
