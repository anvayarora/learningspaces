# LearnSpaces

AI-native, domain-agnostic teaching platform. P0 is the backend foundation for
authentication, multi-tenancy, live classrooms, canvases, notebook submissions,
knowledge bases, lesson planning, assessments, teacher approvals and learning
telemetry.

## Status

Batch A (P0 scaffold) is implemented, with the corrections from the independent
Codex review. Database-independent unit tests pass locally. PostgreSQL API checks
run in CI on every push and pull request against an isolated PostgreSQL 18
service; the updated workflow is pending its next GitHub run.
See `docs/P0_PROGRESS.md` and `docs/BATCH_A_FIX_REPORT.md` for exact status.

## Quick start (local unit checks)

```bash
brew install python@3.12
python3.12 -m venv .venv
./.venv/bin/pip install -r backend/requirements-dev.txt
cd backend
../.venv/bin/ruff check .
../.venv/bin/pytest -q
```

## Local application stack

Docker is required for PostgreSQL and Redis. It is not installed on the current
Mac, so this step runs on a machine with Docker:

```bash
docker compose -f compose.dev.yaml up -d
cp .env.example backend/.env   # edit values
cd backend
../.venv/bin/alembic upgrade head
../.venv/bin/uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for Swagger.

## Documentation

- `AGENTS.md` — source of truth for coding agents.
- `docs/P0_REQUIREMENTS.md` — the 12 P0 requirements.
- `docs/ARCHITECTURE.md` — architecture and decisions.
- `docs/INFRASTRUCTURE.md` — existing Azure environment.
- `docs/API_CONTRACTS.md` — endpoints, errors, WebSocket events.
- `docs/DEPLOYMENT.md` — deployment, migrations, rollback.
- `docs/P0_PROGRESS.md` — implemented, tested, scaffolded, pending.
- `docs/BATCH_A_FIX_REPORT.md` — Codex findings, fixes, tests and deployment commands.
- `docs/VIDEO_TESTING.md` — LiveKit setup, `/test/classroom` usage, two-device test steps.
- `docs/CODEX_P0_REVIEW.md` — the independent review that drove this batch.

## Tests

```bash
# database-independent (local)
cd backend && ../.venv/bin/pytest -q

# PostgreSQL integration (isolated test database; never production)
export TEST_DATABASE_URL='postgresql+asyncpg://learnspaces_test_app:.../learnspaces_test'
export TEST_DATABASE_SSL_MODE=verify-full
export TEST_DATABASE_CA_CERT_PATH=/path/to/ca.pem
pytest -m integration
```
