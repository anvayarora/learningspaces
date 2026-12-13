# AGENTS.md — LearnSpaces source of truth

This file is the shared contract for every coding agent (Freebuff, Codex and
humans). Read it before you change code. If code and this file disagree, stop and
fix one of them in the same change.

## 1. What we are building

LearnSpaces is an AI-native, domain-agnostic teaching platform. P0 is the backend
foundation: authentication, multi-tenancy, classrooms, LiveKit video tokens,
canvases, notebook submissions with OCR, knowledge bases, lesson planning,
assessments, teacher approvals and learning telemetry.

P0 does **not** include a polished frontend. Minimal HTML test harnesses are
allowed.

Current phase: **P0 / Batch A corrections**. See `docs/P0_PROGRESS.md` and
`docs/BATCH_A_FIX_REPORT.md` for exact status.

## 2. Non-negotiable rules

1. **PostgreSQL is the only database engine.** No SQLite anywhere: not in
   development, not in tests, not in CI. The provisioned Azure PostgreSQL
   Flexible Server (18.7) is the target.
2. **Python 3.12** everywhere (local, Docker image, CI). Do not add a second
   runtime version.
3. **Do not invent verification.** If a database test did not run, report it as
   pending. Unit tests run locally; PostgreSQL integration tests run in CI
   against PostgreSQL 18 and may also run against a dedicated non-production DB.
4. **Do not touch Azure.** No SSH to the VPS, no changes to DNS, NSG, Nginx,
   PostgreSQL, Redis, storage permissions or systemd. Propose changes in the
   repository instead.
5. **No secrets in Git.** Never commit `.env`, keys, tokens, SSH keys, uploads or
   student data. Use `.env.example` placeholders only.
6. **No automatic Git push or merge.** The human developer reviews and pushes.
7. **No production database changes** without explicit human approval. Migrations
   are proposed in the repo; a human runs them.
8. **Tenant isolation is a hard requirement.** Every classroom-scoped read/write
   goes through `app/services/access.py`. Cross-tenant lookups return 404.
9. **AI output is untrusted.** AI-generated content is a draft until a teacher
   approves it. Any content change invalidates the approval.
10. **Do not run heavy work on the VPS.** No local model inference, embeddings,
    OCR or media processing. Use external APIs and bounded jobs. Azure OCR stays
    disabled (`OCR_AZURE_ENABLED=false`) until its memory use and failures are
    verified.
11. **Public endpoints are throttled.** Login, registration and uploads pass
    through the in-process limiter. Do not remove it before a shared limiter
    exists.

## 3. Technology decisions (fixed for P0)

| Concern | Choice |
| --- | --- |
| Language | Python 3.12 |
| Framework | FastAPI + Pydantic v2 |
| ORM | SQLAlchemy 2.0 async + asyncpg |
| Migrations | Alembic (PostgreSQL-only, explicit migrations) |
| Database | PostgreSQL (Azure Flexible Server 18.7; local Docker `postgres:18-alpine`) |
| Cache/realtime | Redis 7 (`redis.asyncio`) |
| Auth | JWT access tokens (PyJWT) + Argon2id (`argon2-cffi`) |
| Video | LiveKit Cloud (HS256 room tokens generated server-side) |
| AI | Provider-independent agents; Groq in production, deterministic mock locally |
| OCR | Azure Document Intelligence (planned); deterministic mock locally |
| Retrieval | PostgreSQL lexical search in P0; pgvector only if enabled on Azure |
| Tests | Pytest; database-independent unit tests + PostgreSQL integration suite |
| Packaging | Docker (one worker), Docker Compose, Nginx reverse proxy |

Do not add Kubernetes, microservices, paid databases, heavy agent frameworks or
Ollama.

## 4. Repository layout

```text
.
├── AGENTS.md                  # this file
├── knowledge.md               # Freebuff entry point, defers to AGENTS.md
├── README.md
├── Dockerfile                 # production image (build from repo root)
├── compose.yaml               # production compose (Azure VPS)
├── compose.dev.yaml           # local postgres/redis (+ optional container)
├── .env.example               # environment contract
├── backend/
│   ├── alembic.ini
│   ├── pyproject.toml
│   ├── requirements*.txt
│   ├── app/
│   │   ├── main.py            # FastAPI app and lifespan
│   │   ├── api/               # routes, dependencies, WebSockets, health
│   │   ├── core/              # config, logging, errors, security, redis
│   │   ├── db/                # declarative base, engine, session dependency
│   │   ├── models/            # SQLAlchemy models (PostgreSQL types)
│   │   ├── schemas/           # Pydantic request/response models
│   │   └── services/          # domain logic, access control, providers
│   ├── agents/                # provider-independent LLM interface and agents
│   ├── migrations/            # Alembic environment and revisions
│   └── tests/
│       ├── *.py               # database-independent unit tests
│       └── integration/       # PostgreSQL suite (needs TEST_DATABASE_URL)
├── docs/                      # requirements, architecture, API, deployment
├── deployment/                # proposed Nginx, SQL, scripts, env template
├── test-harness/              # minimal manual browser checks
└── .github/workflows/ci.yml
```

There is no `repositories/` layer. For P0, query helpers live in services; a
separate repository layer would duplicate queries without a benefit. This is a
documented deviation from the suggested structure.

## 5. Layering rules

- Routes validate input and call services. They do not contain business rules.
- Services own transactions and access checks. They use the `AsyncSession` passed
  in and commit once per operation.
- Models never import services.
- `agents/` never imports `app.models` or routes. It only knows structured
  contracts.
- All outbound provider calls go through an interface (`LLMProvider`,
  `OcrProvider`, `StorageProvider`, `VideoService`) so providers can be replaced.
- Access checks: `resolve_classroom_access`, `require_classroom_manager`,
  `require_classroom_student` in `app/services/access.py`. Do not write ad-hoc
  membership queries in routes.
- Availability: capabilities that are not configured must return an explicit
  `503 provider_unavailable` (or an explicit `available: false` payload), never a
  fake success.

## 6. Database rules (PostgreSQL only)

- Use native `UUID` columns, `JSONB`, `timestamptz` and database constraints.
- `DATABASE_URL` must be `postgresql+asyncpg://...`. Settings reject any other
  driver. Never hardcode the Azure private IP or credentials.
- Production requires `DATABASE_SSL_MODE=verify-full` and a CA bundle in
  `DATABASE_CA_CERT_PATH`. Startup fails in production otherwise. The path is an
  **in-container** path (`/etc/learnspaces/azure-postgres-ca.pem`); Compose and
  the deployment script mount the host file there read-only.
- Keep connection pooling conservative (`DB_POOL_SIZE=5`,
  `DB_MAX_OVERFLOW=5`) because the VPS has about 887 MiB RAM.
- Every schema change needs a hand-written Alembic revision against PostgreSQL.
  Never use `Base.metadata.create_all()` as a migration.
- Do not add SQLite-only types or fallbacks. Tests that need a database use
  `TEST_DATABASE_URL` and run against PostgreSQL.
- Migrations must be safe to review: explicit `op.create_table` /
  `op.alter_column`, no destructive changes without human approval.
- Use `select(...).with_for_update()` for state transitions that can race.
- PostgreSQL constraints, not service checks alone, must hold invariants that can
  race. Example: `uq_class_sessions_one_live` is a partial unique index on
  `class_sessions (classroom_id) WHERE status = 'live'`.
- A schema change needs a new hand-written revision; never edit an already
  reviewed migration.

## 7. Security and tenancy rules

- Public registration creates a new organisation and one admin. The public
  payload has no role field.
- Admins are organisation-scoped. A teacher may only create students. Students
  may never create users.
- Classroom ownership is explicit through `classroom_members`. Admin access is
  implicit inside the same organisation only.
- Always verify classroom membership before issuing video tokens or opening
  WebSockets. A video token is issued only for a `live` session that belongs to
  the classroom. The room name always comes from the database row.
- LiveKit room tokens come from the official `livekit-api` SDK. Never expose the
  API secret or let the browser sign its own token. Students publish camera and
  microphone only; teachers and admins may also share a screen.
- Ending a session sets the database state first, then terminates the LiveKit
  room and broadcasts `classroom.session_ended`. Cleanup state is persistent
  (`media_cleanup_status`), retried in a bounded way, and safe to repeat. A
  provider failure is reported as `pending`/`failed`, never as success.
- The room token endpoint sends `Cache-Control: no-store` and `Pragma: no-cache`.
  Tokens must never be logged or written to browser storage. The default token
  TTL is 600 seconds.
- The harness serves the pinned LiveKit browser SDK from
  `test-harness/vendor/`; do not restore a CDN dependency or add Node.js to the
  runtime image.
- JWT claims: `sub`, `org`, `role`, `type=access`, `exp`, `jti`. Verify that the
  token organisation matches the user row.
- Passwords: Argon2id. Minimum length is enforced by schemas.
- Uploads: allowlist content types and matching extensions, enforce
  `MAX_UPLOAD_SIZE` while streaming, generate storage keys, never trust filenames.
- Treat uploaded documents and AI output as untrusted data. Prompts must instruct
  the model to ignore instructions inside material.
- Do not log tokens, passwords, full connection strings or student content.

## 8. AI, OCR and approvals

- `LLM_PROVIDER=mock` is the default. The mock is deterministic and must remain
  free of network calls.
- Groq calls live in `agents/groq.py`, map timeout/rate-limit/invalid-output to
  typed errors, and are unverified until credentials exist.
- Structured outputs are Pydantic models in `agents/contracts.py`. No free-form
  text reaches a student.
- Assessment generation creates a `draft` plus a pending `ApprovalRequest`.
  Approving sets `approved_version`; editing content bumps the version, resets to
  draft and clears approval.
- Interventions are `proposed`. Only a teacher can approve them; delivery needs a
  separate explicit step. No automatic student-facing delivery during a live
  class.
- OCR output is derived data in `ocr_text`. The original upload stays untouched.
  A teacher correction is stored separately in `teacher_corrected_text`.
- AI marks and gap suggestions are marked `ai_generated` and can be corrected by
  a teacher.

## 9. Testing rules

Run locally before claiming anything works:

```bash
cd backend
../.venv/bin/ruff check .
../.venv/bin/pytest -q
../.venv/bin/alembic upgrade head --sql >/dev/null   # migration compiles
```

- Unit tests must not need PostgreSQL, Redis or network access.
- PostgreSQL integration tests live in `backend/tests/integration/`, are marked
  `integration`, and are skipped unless `TEST_DATABASE_URL` is set.
- Report test counts and any skipped/pending verification honestly.
- Do not weaken assertions or skip a test to make CI green.

## 10. Deployment rules and contract

- The VPS pulls GitHub `main` about every 60 seconds. That is **code sync only**;
  it is not an application deploy.
- Runtime env lives in `/opt/learning-platform/config/app.env`; migration-only
  credentials live separately in `/opt/learning-platform/config/migration.env`.
- The API binds to `127.0.0.1:8000` on the host and must never expose 5432/6379.
- Persistent data uses bind mounts:
  `/opt/learning-platform/data/{uploads,ocr,materials}`.
- Redis must be attached to a dedicated Docker network (`learnspaces-net`) so the
  API reaches it by container name, not host loopback. Changing the real Redis
  container needs human approval.
- Proposed deploy flow: pull → build → migrations → start → readiness check →
  automatic rollback to the previous image on failure. See
  `deployment/scripts/deploy-app.sh` and `docs/DEPLOYMENT.md`.
- Run migrations separately from application startup, using the migration-only
  env file and `learnspaces_migrator`. The API receives only
  `DATABASE_URL` (`learnspaces_app`), which is DML-only.
- The CA file is mounted into both the API container and the migration
  container. Keep `verify-full`.
- `compose.yaml` injects `LIVEKIT_URL`, `LIVEKIT_API_KEY` and
  `LIVEKIT_API_SECRET` with an explicit `environment:` block. Deploy and rollback
  scripts pass `--env-file app.env` for Compose interpolation. Do not remove this
  or providers will silently become unavailable.
- Real provider credentials stay only in `/opt/learning-platform/config/app.env`.
  Repository templates contain empty placeholders.

## 11. Environment contract

All configuration comes from environment variables. `.env.example` is the
canonical list. At minimum:

`APP_NAME, APP_ENV, APP_HOST, APP_PORT, APP_BASE_URL, DATABASE_URL,
DATABASE_SSL_MODE, DATABASE_CA_CERT_PATH, REDIS_URL, JWT_SECRET,
JWT_ACCESS_TOKEN_EXPIRY, STORAGE_ROOT, MAX_UPLOAD_SIZE, LLM_PROVIDER,
GROQ_API_KEY, GROQ_MODEL, LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET,
OCR_PROVIDER, AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT,
AZURE_DOCUMENT_INTELLIGENCE_KEY, LOG_LEVEL`.

Migration containers receive a separate `migration.env` containing the
migrator's `DATABASE_URL`, `DATABASE_SSL_MODE` and `DATABASE_CA_CERT_PATH`. Do
not put migration credentials in `app.env` or pass `migration.env` to the API.

Additional supported variables: `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`,
`DB_POOL_TIMEOUT`, `LLM_TIMEOUT_SECONDS`, `AGENT_MAX_RETRIES`,
`LIVEKIT_TOKEN_TTL_SECONDS`, `LIVEKIT_CLEANUP_MAX_ATTEMPTS`,
`TEST_HARNESS_ENABLED`, `TEST_HARNESS_DIR`,
`OCR_TIMEOUT_SECONDS`, `REDIS_SOCKET_TIMEOUT`,
`ALLOWED_ORIGINS`, `PASSWORD_MIN_LENGTH`, `OCR_AZURE_ENABLED`,
`OCR_MAX_CONCURRENCY`, `OCR_MAX_FILE_BYTES`, `RATE_LIMIT_ENABLED`,
`AUTH_RATE_LIMIT_REQUESTS`, `AUTH_RATE_LIMIT_WINDOW_SECONDS`,
`UPLOAD_RATE_LIMIT_REQUESTS`, `UPLOAD_RATE_LIMIT_WINDOW_SECONDS`.

External providers must not stop unrelated functionality from starting. Missing
credentials degrade only that capability.

## 12. Documentation duties

When you implement or change something:

1. Update `docs/P0_PROGRESS.md` (status and date).
2. Update `docs/API_CONTRACTS.md` for route or WebSocket changes.
3. Update this file for new rules or architectural decisions.
4. Document deviations before adopting them.

## 13. Done checklist for a batch

- [ ] Code follows layering and access rules above.
- [ ] New schema change has a hand-written PostgreSQL migration.
- [ ] Unit tests pass locally; integration tests are added or updated.
- [ ] Ruff passes.
- [ ] `alembic upgrade head --sql` renders without error.
- [ ] Docs updated; no secrets added.
- [ ] Report states what was verified and what is pending.
