# Batch A Fix Report

Date: 2026-12-11
Scope: corrections for the independent Codex review of `docs/CODEX_P0_REVIEW.md`.
No Azure access, no secrets, no deployment, no push.

## 1. Result summary

All ten Codex findings have a code, migration, CI or documentation change in the
repository. Local checks pass. PostgreSQL integration tests were **not executed**
locally: this Mac has no PostgreSQL or Docker. They are now prepared for every CI
push and pull request and for Azure staging.

| Check | Result |
| --- | --- |
| `ruff check .` | Passed |
| `pytest -q` | **63 passed, 1 skipped** |
| `alembic upgrade head --sql` | Passed; 19 application tables + `alembic_version`; 0002 index rendered |
| `bash -n deployment/scripts/deploy-app.sh` | Passed |
| Compose, CI and dev Compose YAML parse | Passed |
| PostgreSQL integration suite | **Not run locally — pending CI/Azure** |

The skipped test is the PostgreSQL integration suite, skipped because
`TEST_DATABASE_URL` is unset. Do not read the unit result as database sign-off.

## 2. Finding-by-finding resolution

### 2.1 High — Knowledge uploads bypassed classroom and student authorisation

**Fixed.** `KnowledgeService.ingest` now validates scope and target, then resolves
authorisation before `storage.save_stream` writes any bytes.

- Classroom scope: `require_classroom_manager`. Another tenant returns 404, a
  same-tenant teacher not assigned to that classroom returns 403.
- Student scope: new `require_student_relationship`. Admin must match the
  organisation; a teacher must share an active classroom with the student; an
  unknown or cross-tenant student returns 404.
- Mixed and missing targets are rejected with 422 before any file is written.
- Listing and search with a `classroom_id` or `student_id` filter now apply the
  same checks, so a filter cannot be used as a read bypass.

Files: `backend/app/services/knowledge.py`,
`backend/app/services/knowledge_scope.py` (new),
`backend/app/services/access.py`.

Tests: `backend/tests/test_knowledge_scope.py` (unit) and
`backend/tests/integration/test_knowledge_authorisation.py` (cross-tenant,
cross-classroom, unrelated student, invalid combinations, allowed paths).

### 2.2 High — Production CA was not available in the containers

**Fixed.** `compose.yaml` mounts the host CA bundle read-only at
`/etc/learnspaces/azure-postgres-ca.pem`. `deployment/config/app.env.example` now
points `DATABASE_CA_CERT_PATH` at that in-container path. The deploy script
mounts the same file into the temporary migration container. `sslmode` stays
`verify-full`; the verifier still uses `ssl.create_default_context`.

The host path defaults to `/opt/learning-platform/config/azure-postgres-ca.pem`
and can be overridden with `LEARNSPACES_CA_CERT`.

Files: `compose.yaml`, `deployment/config/app.env.example`,
`deployment/scripts/deploy-app.sh`, `docs/DEPLOYMENT.md`.

### 2.3 High — "One live session per classroom" was racy

**Fixed with a database constraint and locks.**

- New migration `0002_one_live_session` creates the PostgreSQL partial unique
  index `uq_class_sessions_one_live` on `class_sessions (classroom_id) WHERE
  status = 'live'`.
- The model declares the same index.
- `start_session` locks the parent classroom row with `SELECT ... FOR UPDATE`
  before it checks the live count, and maps an `IntegrityError` to HTTP 409.

Files: `backend/migrations/versions/0002_one_live_session.py` (new),
`backend/app/models/classroom.py`, `backend/app/services/classrooms.py`.

Test: concurrent start of two scheduled sessions in one classroom in
`backend/tests/integration/test_classrooms.py`.

### 2.4 Medium — Approval rejection skipped classroom authorisation

**Fixed.** One helper resolves the target classroom for assessments, lesson plans
and interventions. Both approve and reject call `require_classroom_manager`
before any state change. A rejected intervention is now also marked `rejected`,
matching the decision.

Files: `backend/app/api/v1/approvals.py`.

Test: `backend/tests/integration/test_approval_authorisation.py` covers assessment
and personalised intervention decisions by another teacher.

### 2.5 Medium — PostgreSQL integration tests only ran manually

**Fixed.** The CI job `postgres-integration` runs on `push` and `pull_request`
against an ephemeral `postgres:18` service plus `redis:7-alpine`. It uses a
dedicated `learnspaces_test` database and disposable CI-only credentials. The
workflow no longer requires `workflow_dispatch`.

File: `.github/workflows/ci.yml`.

### 2.6 Medium — Azure OCR could allocate unbounded memory

**Changed, and the real provider stays disabled.**

- `OCR_AZURE_ENABLED` defaults to `false`. `build_ocr_provider` raises a typed
  `503 provider_unavailable` for Azure until a human enables it after verification.
- The provider rejects files above `OCR_MAX_FILE_BYTES` before reading.
- It reads with a bounded `read(max + 1)` and re-checks the size.
- `OCR_MAX_CONCURRENCY` caps concurrent provider calls with a semaphore.

Files: `backend/app/services/ocr.py`, `backend/app/core/config.py`, `.env.example`,
`deployment/config/app.env.example`.

Tests: `backend/tests/test_ocr.py` (disabled by default, size rejection).

### 2.7 Medium — Assessment idempotency, concurrency and correction totals

**Fixed.**

- `start_attempt` keeps the existing-attempt lookup and now also catches the
  unique `(assessment_id, student_id)` violation from a concurrent insert and
  returns the winner.
- `submit_attempt` locks the attempt row with `SELECT ... FOR UPDATE` before it
  checks status and writes answers. A repeat submit still returns the stored
  result.
- `correct_answer` recalculates the attempt `score` from the stored answers after
  a teacher correction.
- Distribution still requires `approved_version == version`.

Tests: concurrent attempt start and correction-total recalculation in
`backend/tests/integration/test_assessment_flow.py`.

### 2.8 Medium — No throttling before public exposure

**Added basic throttling.**

- New ASGI middleware uses an in-process sliding window keyed by client address.
- It protects `/api/v1/auth/login`, `/api/v1/auth/register` and the upload POST
  routes (`/submissions`, `/knowledge/documents`).
- It returns HTTP 429 with `error.code = rate_limited`,
  `Retry-After`, and the normal request id envelope.
- Limits are configurable, and `RATE_LIMIT_ENABLED` can turn it off for tests.

Files: `backend/app/core/rate_limit.py` (new), `backend/app/main.py`,
`backend/app/core/config.py`, `.env.example`.

Tests: `backend/tests/test_rate_limit.py` (window behaviour, 429 body/header,
unrelated paths unaffected).

This is per worker. One worker is the P0 design. A shared limiter is deferred.

### 2.9 Medium — Azure deployment contract review

Reviewed and corrected the repository artefacts:

- **CA mount** for both API (`compose.yaml`) and migration (`deploy-app.sh`).
- **Migration credentials**: one-shot migrations use the separate
  `/opt/learning-platform/config/migration.env` (migrator role), never the
  runtime `app.env`. The runtime role cannot run DDL.
- **Redis networking** unchanged: external `learnspaces-net`, container name
  `learning-redis`, never host loopback.
- **Persistent storage**: bind mounts unchanged; UID/GID 10001 and group
  permissions remain a documented host step.
- **Nginx**: `/api/` forwards `Upgrade`/`Connection` with a 3600 s read timeout
  for WebSockets; `/health` and `/ready` stay loopback-only.
- **Readiness**: deploy and rollback wait on `/ready`, not `/health`.
- **Rollback**: previous image is started; migrations are never reversed
  automatically.
- **887 MiB VPS**: one worker, 320 MiB API limit, pool 5+5, OCR concurrency 2,
  upload cap 10 MiB, in-process throttling.

No infrastructure was changed.

### 2.10 Medium — Database privileges were not separated

**Fixed in the SQL proposals.**

- `deployment/sql/001_create_database.sql` creates both `learnspaces` and
  `learnspaces_test`.
- `deployment/sql/002_create_roles.sql` creates the server-wide
  `learnspaces_migrator` (schema owner, DDL), `learnspaces_app` (DML only) and
  `learnspaces_test_app` (isolated test DB only), with future DML grants.
- The runtime role has no schema ownership and no DDL rights.
- Integration tests use `learnspaces_test_app` against `learnspaces_test`, never
  the production database. Create roles once per PostgreSQL server.

Files: `deployment/sql/001_create_database.sql`,
`deployment/sql/002_create_roles.sql`, `docs/DEPLOYMENT.md`.

## 3. Files and migrations changed

**Added**

- `backend/app/core/rate_limit.py`
- `backend/app/services/knowledge_scope.py`
- `backend/migrations/versions/0002_one_live_session.py`
- `backend/tests/test_knowledge_scope.py`
- `backend/tests/test_rate_limit.py`
- `backend/tests/integration/test_knowledge_authorisation.py`
- `backend/tests/integration/test_approval_authorisation.py`
- `docs/BATCH_A_FIX_REPORT.md`

**Changed**

- Application: `app/main.py`, `app/core/config.py`, `app/services/access.py`,
  `app/services/knowledge.py`, `app/services/classrooms.py`,
  `app/services/ocr.py`, `app/services/assessments.py`,
  `app/api/v1/approvals.py`, `app/models/classroom.py`.
- Tests: `tests/test_ocr.py`, `tests/test_config.py`,
  `tests/integration/test_classrooms.py`,
  `tests/integration/test_assessment_flow.py`.
- Deployment and CI: `compose.yaml`, `.env.example`,
  `.github/workflows/ci.yml`, `deployment/config/app.env.example`,
  `deployment/scripts/deploy-app.sh`, `deployment/sql/001_create_database.sql`,
  `deployment/sql/002_create_roles.sql`.
- Docs: `AGENTS.md`, `docs/P0_PROGRESS.md`, `docs/ARCHITECTURE.md`,
  `docs/DEPLOYMENT.md`, `deployment/README.md`.

**Migration**: `0002_one_live_session` (partial unique index). The initial schema
is unchanged.

## 4. Regression tests added

| Test | Covers |
| --- | --- |
| `test_knowledge_scope.py` | invalid/missing/mixed scope targets |
| `test_knowledge_authorisation.py` | cross-tenant 404, cross-classroom 403, unrelated student 403, no file written on denial, allowed paths |
| `test_approval_authorisation.py` | another teacher cannot approve or reject assessment or personalised intervention |
| concurrent start in `test_classrooms.py` | exactly one live session under two simultaneous starts |
| concurrent attempt start in `test_assessment_flow.py` | one attempt per student under simultaneous requests |
| correction test in `test_assessment_flow.py` | teacher correction updates the attempt total |
| `test_rate_limit.py` | window limit, 429 envelope and header, unrelated paths |
| `test_ocr.py` | Azure disabled by default, size rejection |

## 5. Exact manual Azure deployment commands

These are proposals for a human. Run them on the VPS or inside the VNet.

```bash
# 0. Work from the synced checkout
cd /opt/learning-platform/app
git fetch origin main && git merge --ff-only origin/main

# 1. CA bundle for verified TLS
sudo install -d -m 750 -o azureuser -g azureuser /opt/learning-platform/config
# copy the Azure PostgreSQL CA bundle to:
#   /opt/learning-platform/config/azure-postgres-ca.pem
sudo chmod 640 /opt/learning-platform/config/azure-postgres-ca.pem

# 2. Databases (admin role, from inside the VNet)
psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres \
      user=annodeadmin sslmode=verify-full \
      sslrootcert=/opt/learning-platform/config/azure-postgres-ca.pem" \
  -v app_db=learnspaces -v test_db=learnspaces_test \
  -f deployment/sql/001_create_database.sql

# 3. Server-wide roles and database grants (run once per server)
psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres \
      user=annodeadmin sslmode=verify-full \
      sslrootcert=/opt/learning-platform/config/azure-postgres-ca.pem" \
  -f deployment/sql/002_create_roles.sql

# The same script configures the isolated test database; do not recreate roles.

# 5. Production env
sudo install -m 600 -o azureuser -g azureuser \
  deployment/config/app.env.example /opt/learning-platform/config/app.env
sudo editor /opt/learning-platform/config/app.env
sudo install -m 600 -o azureuser -g azureuser \
  deployment/config/migration.env.example /opt/learning-platform/config/migration.env
sudo editor /opt/learning-platform/config/migration.env
# set DATABASE_URL for learnspaces_app in app.env and learnspaces_migrator
# DATABASE_URL only in migration.env,
# JWT_SECRET, DATABASE_SSL_MODE=verify-full,
# DATABASE_CA_CERT_PATH=/etc/learnspaces/azure-postgres-ca.pem, Redis and provider values

# 6. Redis network (one-time, needs approval)
docker network create learnspaces-net 2>/dev/null || true
docker network connect learnspaces-net learning-redis 2>/dev/null || true

# 7. Storage permissions for UID/GID 10001
sudo groupadd --system --gid 10001 learnspaces 2>/dev/null || true
sudo chgrp -R learnspaces /opt/learning-platform/data
sudo chmod 2770 /opt/learning-platform/data/{uploads,ocr,materials}

# 8. Build
docker build --platform linux/amd64 -t learnspaces-api:staging . 

# 9. Migrate with the migrator role and the CA mounted
docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  learnspaces-api:staging alembic upgrade head

# 10. Start
LEARNSPACES_IMAGE=learnspaces-api:staging \
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
  docker compose --project-name learnspaces \
    --env-file /opt/learning-platform/config/app.env -f compose.yaml up -d api

# 11. Verify
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
docker logs --tail 100 "$(docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env -f compose.yaml ps -q api)"

# 12. Integration suite against the dedicated test database only
export TEST_DATABASE_URL='postgresql+asyncpg://learnspaces_test_app:PASSWORD@learning-pg-01.postgres.database.azure.com:5432/learnspaces_test'
export TEST_DATABASE_SSL_MODE=verify-full
export TEST_DATABASE_CA_CERT_PATH=/opt/learning-platform/config/azure-postgres-ca.pem
cd /opt/learning-platform/app/backend
python3.12 -m venv /tmp/ls-test-venv
/tmp/ls-test-venv/bin/pip install -r requirements-dev.txt
RATE_LIMIT_ENABLED=false /tmp/ls-test-venv/bin/pytest -m integration -q

# 13. Rollback (if readiness failed)
LEARNSPACES_IMAGE="$(cat /opt/learning-platform/config/previous_image)" \
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
  docker compose --project-name learnspaces \
    --env-file /opt/learning-platform/config/app.env -f compose.yaml up -d api
```

`deployment/scripts/deploy-app.sh` performs steps 8, 9, 10 and 13 with the
readiness gate. Do not enable it automatically yet.

## 6. Required environment configuration

Runtime configuration (`/opt/learning-platform/config/app.env`, mode 600):

| Variable | Value |
| --- | --- |
| `APP_ENV` | `production` |
| `DATABASE_URL` | runtime role `learnspaces_app`, `postgresql+asyncpg://` |
| `DATABASE_SSL_MODE` | `verify-full` |
| `DATABASE_CA_CERT_PATH` | `/etc/learnspaces/azure-postgres-ca.pem` |
| `REDIS_URL` | `redis://learning-redis:6379/0` |
| `JWT_SECRET` | 64+ random URL-safe characters |
| `STORAGE_ROOT` | `/data` |
| `MAX_UPLOAD_SIZE` | `10485760` |
| `OCR_PROVIDER` | `mock` until OCR is verified |
| `OCR_AZURE_ENABLED` | `false` until verified |
| `OCR_MAX_CONCURRENCY` | `2` |
| `RATE_LIMIT_ENABLED` | `true` |
| `AUTH_RATE_LIMIT_REQUESTS` | `10` per `AUTH_RATE_LIMIT_WINDOW_SECONDS=60` |
| `UPLOAD_RATE_LIMIT_REQUESTS` | `20` per `UPLOAD_RATE_LIMIT_WINDOW_SECONDS=60` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `5` |

Host path override: `LEARNSPACES_CA_CERT` for the Compose volume.

Migration configuration is separate in `migration.env` (mode 600) and contains
the migrator `DATABASE_URL`, `DATABASE_SSL_MODE` and `DATABASE_CA_CERT_PATH`.

Integration/CI only: `TEST_DATABASE_URL`, `TEST_DATABASE_SSL_MODE`,
`TEST_DATABASE_CA_CERT_PATH`. Never production.

## 7. Remaining blockers

1. The PostgreSQL integration suite has not executed against a real PostgreSQL
   18 instance. CI will run it; the first CI run and the Azure run must be
   inspected and any failures fixed.
2. `docker compose config`, the linux/amd64 build, storage writes as UID 10001
   and Nginx/WebSocket/TLS remain unverified locally (no Docker).
3. `verify-full` against Azure is configured but not observed.
4. Azure OCR, Groq and LiveKit remain unverified and disabled or unavailable.
5. Rate limiting is per worker and in-memory; acceptable for one worker only.

## 8. Intentionally deferred

- Redis pub/sub fan-out and multi-worker realtime.
- Durable background jobs and durable participation telemetry.
- pgvector/embeddings retrieval.
- Full assessment close/reopen lifecycle and AI grading.
- Shared (Redis) rate limiting and account lockout.
- Object storage, P1 UI, parent accounts, gamification, recorded lectures.
- Automatic deployment. A human still runs the commands.
