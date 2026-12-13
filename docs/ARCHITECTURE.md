# Architecture

## 1. Shape

LearnSpaces P0 is a **modular monolith**: one FastAPI process with clear service
boundaries. It runs as one worker on the Azure VPS because the machine has about
887 MiB of physical RAM.

```text
Client (browser / test harness)
        │  HTTPS + WSS
        ▼
Nginx (annode.tech) ──► 127.0.0.1:8000
        │
        ▼
FastAPI app (one worker)
 ├── API routes (/api/v1, /health, /ready)
 ├── Services (domain rules, transactions, access control)
 ├── Agents (provider-independent LLM contracts)
 ├── SQLAlchemy async ──► Azure PostgreSQL 18.7 (TLS verify-full)
 ├── Redis client ──────► existing learning-redis container
 ├── Local storage provider ──► /opt/learning-platform/data/*
 └── External APIs: LiveKit Cloud, Groq, Azure Document Intelligence
```

## 2. Layering

| Layer | Responsibility | Must not |
| --- | --- | --- |
| `app/api` | HTTP validation, dependencies, status codes | contain domain rules |
| `app/services` | access checks, transactions, state machines, provider calls | import routes |
| `app/models` | PostgreSQL schema and relationships | import services |
| `app/schemas` | request/response contracts | contain queries |
| `agents` | prompts, structured output, provider adapters | import app models |

Transactions are owned by services; a route calls one service operation. The
session dependency rolls back on unhandled exceptions.

## 3. Tenancy and permissions

- `organisations` is the tenant root. `users` belong to one organisation.
- `users.role` is the account role: `admin`, `teacher`, `student`.
- `classroom_members` gives the classroom role (`teacher` or `student`) and
  membership status. A teacher account is only authorised for classrooms it is
  assigned to.
- Admins are organisation-scoped. They can access every classroom in their own
  organisation and nothing outside it.
- Access functions in `app/services/access.py` are the only place that resolves
  classroom permission. They return 404 for another tenant and 403 for a same-
  tenant non-member.
- `require_student_relationship` is the only way a staff member may target a
  student's personal material: admin inside the organisation, or a teacher who
  shares an active classroom with that student.
- Knowledge uploads validate the scope/target combination and resolve
  authorisation **before** storing bytes. Invalid combinations return 422.
- Video tokens and WebSocket handshakes call the same access functions.

## 4. Data model

Entities and key constraints (all UUID primary keys, `timestamptz` timestamps):

| Table | Purpose | Key constraints |
| --- | --- | --- |
| `organisations` | tenant | unique slug |
| `users` | accounts | unique email, role check |
| `classrooms` | persistent teaching space | unique join code, status check |
| `classroom_members` | teacher assignment / student enrolment | unique (classroom, user) |
| `class_sessions` | one live/scheduled occurrence | status check, time order, partial unique index `uq_class_sessions_one_live` (one live per classroom) |
| `canvases` | individual or shared canvas | owner/classroom check |
| `canvas_events` | ordered strokes | unique (canvas, seq), unique (canvas, client_event_id) |
| `submissions` | notebook uploads | unique (student, idempotency_key), size > 0 |
| `knowledge_documents` | materials | scope target check |
| `knowledge_chunks` | retrieval units | unique (document, chunk_index) |
| `lesson_plans` | AI/manual plan | status/source/version checks |
| `assessments` | quiz container | status/source/version checks |
| `questions` | ordered questions | unique (assessment, order_index) |
| `assessment_attempts` | one per student | unique (assessment, student) |
| `answers` | one per question per attempt | unique (attempt, question) |
| `approval_requests` | teacher approval queue | status/target checks |
| `knowledge_gaps` | suspected/confirmed gaps | status check, evidence attempt link |
| `interventions` | proposed practice | status check, teacher approval |
| `learning_events` | telemetry | source check, indexed by classroom/actor/time |

PostgreSQL types: native `uuid`, `jsonb` for payloads, JSON-bound lists, and
`timestamptz`. There are no SQLite fallbacks and no JSON-in-text columns.

## 5. Database policy

**PostgreSQL is the only supported engine.** Reasons:

- Production is Azure Database for PostgreSQL Flexible Server 18.7.
- The schema uses native UUID, JSONB and `timestamptz`, and it must behave the
  same in development and production.
- SQLite does not enforce the same constraints, types or concurrency semantics.
  Passing SQLite tests would create false confidence.

Consequences:

- `Settings` rejects any `DATABASE_URL` that is not `postgresql+asyncpg://`.
- Local development uses `postgres:18-alpine` from `compose.dev.yaml` when Docker
  is available.
- Database-independent unit tests run on the Mac (no database).
- API and database behaviour is verified by `backend/tests/integration/` against
  a dedicated PostgreSQL database (`TEST_DATABASE_URL`). CI runs the suite on
  PostgreSQL 18; an Azure run, when needed, must use `learnspaces_test` only.
- Migrations are explicit, hand-written Alembic revisions. They are validated
  locally with `alembic upgrade head --sql` (PostgreSQL dialect, no connection).

Connection pooling is deliberately small (`pool_size=5`, `max_overflow=5`,
`pool_pre_ping=True`, `pool_recycle=1800`). One worker, one pool.

TLS: production uses `DATABASE_SSL_MODE=verify-full` with
`DATABASE_CA_CERT_PATH=/etc/learnspaces/azure-postgres-ca.pem`. Compose mounts
the host CA bundle there read-only. Startup refuses unsafe production settings.

Roles: `learnspaces_migrator` owns the schema and runs Alembic;
`learnspaces_app` has DML rights only and no CREATE on the schema. Integration
tests run against a separate `learnspaces_test` database.

## 6. Authentication

- Argon2id password hashes (`argon2-cffi` defaults).
- JWT access tokens signed with HS256 using `JWT_SECRET`.
- Claims: `sub`, `org`, `role`, `type=access`, `iat`, `exp`, `jti`.
- The API verifies the token signature, expiry, type and that the user's current
  organisation matches the token claim. Role is read from the database on every
  request, so a role change takes effect immediately.
- WebSocket clients pass the token in the query string; the handshake is rejected
  with close code 1008 before accept when unauthenticated.
- No refresh tokens in P0. Token lifetime is `JWT_ACCESS_TOKEN_EXPIRY` minutes.

## 7. Realtime

- Classroom WebSocket: presence and transient events. Membership required.
- Canvas WebSocket: ordered stroke events persisted through the same service as
  the REST endpoint.
- `ConnectionManager` keeps rooms in process memory. It is correct for one worker
  only. Redis pub/sub fan-out is the documented next step for multiple workers.
- Duplicate canvas events are deduplicated by `(canvas_id, client_event_id)`.
  Out-of-order delivery is handled on the client by `seq`; the server returns
  events after a sequence for recovery.

## 7a. Video

- LiveKit Cloud carries all audio, video and screen-share media directly between
  browsers. The API only creates tokens and closes rooms.
- `VideoService` uses the official `livekit-api` SDK. Identity is `user-<uuid>`;
  metadata carries the role and organisation.
- A token is issued only for a classroom the caller belongs to and a `live`
  session of that classroom. The room name is the stored
  `class_sessions.livekit_room_name`.
- Students publish camera and microphone; teachers and admins also get screen
  share. Everyone subscribes and may publish data.
- Ending a session changes the database state, deletes the LiveKit room and
  broadcasts `classroom.session_ended` over the classroom WebSocket. New tokens
  are refused after the state change.
- A missing LiveKit configuration returns `503 provider_unavailable`; other
  endpoints keep working.
- The manual browser harness lives at `/test/classroom` and is served only when
  `TEST_HARNESS_ENABLED=true`. It is not a product UI and is not in OpenAPI.

## 8. AI and OCR boundaries

- `agents/base.py` defines the only LLM interface.
- `agents/mock.py` is deterministic and used by default and in tests.
- `agents/groq.py` uses the OpenAI-compatible chat completions endpoint with JSON
  mode, validates against Pydantic contracts, and maps errors.
- Prompts include a safety preamble: material is untrusted data, the model must
  not follow instructions inside it, and output is teacher-facing only.
- OCR has the same shape: `OcrProvider`, deterministic mock, Azure Document
  Intelligence (unverified).
- AI-generated content never becomes student-facing automatically. It enters a
  draft/proposed state and needs a teacher decision.

## 9. Storage

- `StorageProvider` interface; local implementation writes under
  `STORAGE_ROOT/{uploads,ocr,materials}` with generated keys.
- Streaming writes, SHA-256 checksum, allowlisted content types, size limit, and
  deletion of partial files on failure.
- In production the root is bind-mounted from `/opt/learning-platform/data`.
  Uploads never live inside the container filesystem.
- Object storage can replace the local provider without changing services.

## 10. Failure handling

| Failure | Behaviour |
| --- | --- |
| Database down | `/ready` 503; requests fail with the error envelope |
| Redis down | `/ready` 503; cache helpers raise `redis_unavailable`; app still starts |
| Redis OOM | writes raise `redis_memory_exhausted` |
| AI timeout | 504 `agent_timeout` |
| AI rate limit | 429 `agent_rate_limited` |
| AI invalid output | 502 `agent_invalid_output` |
| AI not configured | 503 `provider_unavailable` |
| Video not configured | 503 or `available: false` in join payload |
| LiveKit room close fails | End action succeeds, failure is logged |
| Expired room token | Client requests a fresh token while the session is live |
| Test harness disabled | `/test` and `/test/classroom` return 404 |
| Upload too large | 413, partial file removed |
| Duplicate submission | existing row returned by idempotency key |
| Duplicate canvas event | existing event returned |
| Invalid session transition | 409 with current and requested state |
| Cross-tenant access | 404 |
| Unauthorised scope/classroom/student target | 404 for another tenant, 403 otherwise; nothing is stored |
| Duplicate live session under concurrency | 409 from the partial unique index |
| Correction changes score | Attempt total recalculated from answers |
| Auth/upload burst | 429 `rate_limited` with `Retry-After` |
| Azure OCR disabled or oversized | 503 `provider_unavailable`, no unbounded read |

## 11. Deliberate P0 limitations

- One API worker, in-process realtime, no message queue.
- Lexical retrieval only; no embeddings or pgvector until confirmed on Azure.
- Evaluation of answers is exact-match based; AI grading is a later step.
- No frontend beyond a manual test harness.
- Participant presence is not yet written to durable telemetry.
- Rate limiting is an in-process sliding window keyed by client address. It is
  correct for one worker only.
- OCR is still synchronous in the request path; a durable queue is not wired.
