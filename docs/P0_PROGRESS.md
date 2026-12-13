# P0 Progress

Last updated: 2026-12-11 (video classroom rendering fix).
See `docs/CODEX_VIDEO_REVIEW.md` for the review, `docs/BATCH_A_FIX_REPORT.md`
for Batch A, `docs/VIDEO_TESTING.md` for video verification and
`docs/FIRST_DEPLOYMENT.md` for the ordered staging runbook.

## 1. Current status summary

| Area | Code | Local verification | Notes |
| --- | --- | --- | --- |
| Repository scaffold and agent docs | Complete | Reviewed | AGENTS.md, knowledge.md, docs |
| Config and env contract | Complete | Unit tested | Rejects non-PostgreSQL URLs; production checks |
| Logging and request ids | Complete | Unit tested (API) | JSON logs, `X-Request-ID` |
| Error envelope | Complete | Unit tested (API) | Stable codes |
| PostgreSQL models and migration | Complete | Offline SQL renders | 19 tables + `0002_one_live_session` + `0003_media_cleanup` + `0004_canvas_event_created_at`; not applied to a real DB yet |
| Auth, roles, tenancy | Complete | Unit tested (security only) | DB flows pending PostgreSQL verification |
| Classrooms and sessions | Complete | State machine unit tested | Partial unique index + classroom row lock; DB flows pending |
| WebSockets | Complete | Auth rejection unit tested | Authorised flow pending PostgreSQL verification |
| Canvases | Complete | Timestamp contract unit tested | Canvas event `created_at` now persisted; DB flows pending PostgreSQL verification |
| Submissions and OCR | Complete | Storage/mock OCR unit tested | DB flow and Azure OCR pending |
| Knowledge base | Complete | Scope validation unit tested | Classroom/student authorisation added; DB flows pending |
| Lesson plans | Complete | Mock agent unit tested | DB flow pending PostgreSQL verification |
| Assessments and approvals | Complete | Mock agent unit tested | Attempt locking, correction totals, reject authorisation; DB flows pending |
| Telemetry | Complete | — | Pending PostgreSQL verification |
| LiveKit tokens and room lifecycle | Complete | Unit tested (official SDK) | TTL 600; persistent cleanup with bounded retries; Cloud unverified |
| Video token security | Complete | Unit tested | `no-store`, tokens kept out of logs and browser storage |
| Video classroom test harness | Complete | Unit tests and synthetic-camera browser rendering | Placeholder overlay fixed; four-stream 2×2 tile grid, repeated camera toggle, screen share, reconnection event and tablet/mobile geometry verified with mock room; deployed LiveKit video remains unverified |
| OCR concurrency limiter | Complete | Concurrent-request unit test | Shared per worker; Azure OCR remains disabled |
| Public endpoint throttling | Complete | Unit tested | In-process, per worker |
| Gated test pages | Complete | Unit tested (flag on/off) | `TEST_HARNESS_ENABLED` defaults false |
| LiveKit container injection | Complete | Config test | Explicit Compose `environment:`; placeholders only in Git |
| CI PostgreSQL + Redis integration | Configured | Previous run: 16/22 passed | Six response timestamp defects fixed locally; PostgreSQL rerun pending |
| Groq provider | Scaffolded | Error mapping unit tested | No credentials; unverified |
| Azure OCR provider | Scaffolded | Parsing/error unit tested | No credentials; unverified |
| Deployment artefacts | Complete (proposals) | Shell/YAML syntax checked | CA mount, migrator role, test DB; not applied |
| First-deployment runbook | Complete | Reviewed | `docs/FIRST_DEPLOYMENT.md`; commands require human action |

## 2. Test results (actual)

Run on macOS, Python 3.12, no PostgreSQL, no Docker:

```
$ ruff check .
All checks passed!

$ pytest -q
90 passed, 1 skipped in 1.51s

$ DATABASE_SSL_MODE=disable alembic upgrade head --sql
OK (19 application tables + alembic_version; 0002 index and 0003 cleanup columns rendered)

$ bun build <inline harness JS> --target=browser
OK (36,738 bytes)
$ bun build test-harness/vendor/livekit-client.umd.min.js --target=browser
OK (pinned 2.26.3 bundle parses)
```

The skipped item is the PostgreSQL integration suite, which is skipped because
`TEST_DATABASE_URL` is not set. **No database behaviour has been verified yet.**
Do not read "90 passed" as an API/database/video sign-off. The integration suite
runs on every GitHub push and pull request against PostgreSQL 18 and Redis 7.
Real LiveKit media and the Azure deployment are not verified. Docker is not
installed on this machine, so image build and `docker compose config` are
pending.

## 3. What is implemented

- FastAPI app factory entry point, `/api/v1` versioning, Swagger at `/docs`.
- Environment settings with production safety checks; PostgreSQL-only URLs.
- Request id middleware, JSON logging, access logs, error envelope.
- Async SQLAlchemy 2.0 models with native UUID, JSONB and check constraints.
- One hand-written Alembic migration for the full schema.
- Liveness and readiness endpoints with dependency checks and no secrets.
- Argon2id passwords, JWT access tokens, role dependencies.
- Organisation registration, user creation rules, role enforcement.
- Classroom CRUD, teacher assignment, student enrolment, session scheduling,
  start/end/cancel with validated transitions and row locking.
- LiveKit room-token generation with role-based publish grants.
- Canvas create/read/event/snapshot/lock, ordered events, duplicate delivery
  protection, in-process WebSocket fan-out.
- Streaming notebook uploads with allowlist, size limit, checksum, idempotency,
  mock OCR, teacher verification and separated corrected text.
- Knowledge document ingestion (PDF/text/Markdown), chunking, lexical search with
  access control. Uploads check classroom management or a shared-student
  relationship before any file is written.
- Lesson plan generation (mock provider) and version-bound approval.
- Assessment generation, approval, invalidation on edit, distribution, one
  attempt per student, exact-match evaluation, idempotent and locked
  resubmission, and teacher corrections that recalculate the attempt total.
- Approval and rejection both require the owning classroom's manager, including
  personalised intervention targets.
- In-process throttling for login, registration and upload endpoints.
- Gap suggestions and proposed interventions; teacher approval and delivery
  tracking.
- Learning events for submissions, attempts, distribution, gap review and
  intervention delivery.
- Bounded job runner with retries (scaffold, not wired to durable jobs).
- PostgreSQL 18/Redis 7 integration suite configured in CI; latest workflow run pending.

## 4. Scaffolded but not functional end to end

- **LiveKit Cloud**: tokens are generated with the official SDK and cleanup is
  persistent and retryable, but no room has been joined from this machine. The
  production credentials are stored on the VPS; they were not accessed here.
- **Video test harness**: `/test/classroom` implements login, lobby and the live
  room with a locally served SDK bundle. The JavaScript parses but has not run
  in a browser here; real calls are pending.
- **Groq**: request/validation/error handling written, never called with a real
  key.
- **Azure Document Intelligence**: REST call written, never called with real
  credentials.
- **Redis pub/sub**: not implemented. Realtime fan-out is in-process only.
- **Durable background jobs**: `TaskRunner` is in-process and lost on restart;
  no Redis stream or queue.
- **pgvector retrieval**: not implemented; lexical search only.
- **Durable participation telemetry**: WebSocket presence is transient.
- **Graded/open assessment lifecycle**: statuses exist, but closing an assessment
  and reopening it are not implemented beyond the stored enum.
- **Shared rate limiting and account lockout**: only an in-process window exists.
- **Email, parent accounts, gamification, recorded lectures**: out of P0 scope.

## 5. Edge cases: state

| Edge case | State | Notes |
| --- | --- | --- |
| Phone/laptop/tablet/notebook | Partial | Upload accepts common image formats and PDF; no device-specific paths |
| No stylus/touchscreen | Handled | Notebook photo upload path exists |
| Camera/mic denied | Client-side | Token still issued; UI must handle |
| Late join | Handled | Join returns current live session |
| Teacher disconnect | Partial | WebSocket presence leave event; no reassignment |
| Reconnect from another device | Partial | New token per request; old socket not revoked |
| Duplicate WebSocket events | Handled | Canvas `client_event_id`; classroom events transient |
| Out-of-order canvas events | Handled | Monotonic `seq`, `after_seq` replay |
| Unsaved canvas work | Partial | Snapshot endpoint; no autosave scheduler |
| Simultaneous canvas changes | Partial | Server serialises sequence; no CRDT merge |
| Large uploads | Handled | Streaming + 10 MiB limit |
| Interrupted uploads | Handled | Partial file removed; idempotency key for retry |
| Invalid/malicious uploads | Handled | Content-type + extension allowlist, generated keys |
| Unreadable handwriting / wrong OCR | Partial | Derived text flagged; teacher correction supported; no confidence UX |
| Unsupported formats | Handled | 415 |
| AI timeouts / rate limits | Handled | 504 / 429 with stable codes |
| Invalid AI structured output | Handled | 502, schema validation |
| Repeated teacher approvals | Handled | 409 on decided request; pending dedupe per version |
| Redis unavailable | Handled | Readiness 503; explicit errors; app starts |
| Redis memory limit | Handled | `noeviction` → `redis_memory_exhausted` |
| Database failures | Handled | Readiness 503; error envelope |
| Concurrent classroom state changes | Handled (pending DB test) | Classroom row lock plus partial unique index |
| Concurrent attempt start or submit | Handled (pending DB test) | Unique attempt row, `SELECT ... FOR UPDATE` |
| Teacher correction changes score | Handled (pending DB test) | Attempt total recalculated from answers |
| Login/upload burst | Handled | 429 `rate_limited` per client address, per worker |
| Azure OCR memory use | Handled by disablement | Size cap, bounded read, shared process-wide semaphore; provider off by default |
| LiveKit cleanup fails or times out | Handled | Persistent `pending`/`failed`, bounded retries, idempotent manual retry, startup sweep; never reported as success |
| Token issued just before termination | Handled | Session row lock serialises token issue and end; token TTL 600 |
| Stale LiveKit token after end | Partial | Cloud token revocation for recorded identities plus room deletion; documented provider limits |
| Cross-tenant attempts | Handled | 404 before any state change (pending DB verification) |
| App restart during live session | Partial | Ended-session cleanup is retried once at startup; a still-`live` session has no automatic timeout |
| Persistent data after redeploy | Configured | Bind mounts; permissions need VPS verification |
| Partial deployment / failed health | Proposed | Deploy script contract with rollback |

## 6. Decisions recorded

1. **PostgreSQL only.** SQLite is not used for development or tests. Database
   checks move to the Azure integration suite. See `docs/ARCHITECTURE.md`.
2. **Python 3.12 only.** Local Homebrew 3.12, Docker `python:3.12-slim`, CI 3.12.
3. **No repository layer.** Queries live in services for P0 to avoid duplicate
   abstractions.
4. **No `agents/` at repo root.** The `agents` package is inside `backend/` so
   there is one Python project and one Docker build context.
5. **PostgreSQL lexical search** instead of embeddings, because pgvector support
   on the Azure instance is unconfirmed and embeddings are too heavy for the VPS.
6. **In-process realtime** because P0 runs one worker; Redis fan-out is the next
   step.
7. **JWT in WebSocket query string**, the standard browser limitation; tokens are
   short-lived.
8. **`is_active` filters and org checks on every token use**, so role or account
   changes take effect immediately.
9. **Approval is version-bound**; any edit invalidates it.
10. **Integration tests must never run against production**; `TEST_DATABASE_URL`
    must point to `learnspaces_test`.
11. **Migrations and runtime use separate credentials.** One-shot migrations
    receive `learnspaces_migrator` from `migration.env`; the API receives only
    `DATABASE_URL` (`learnspaces_app`), which is DML-only. The isolated
    `learnspaces_test_app` role is scoped to `learnspaces_test`.
12. **The CA path is an in-container path.** Compose mounts the host CA file
    read-only at `/etc/learnspaces/azure-postgres-ca.pem`.
13. **LiveKit cleanup is separate from class state.** The class becomes `ended`
    first. `media_cleanup_status` records provider cleanup and is retried
    without reopening the class or issuing tokens.
14. **Video tokens are short-lived response-only secrets.** TTL 600, no-store
    headers, no logs, no browser storage; the pinned SDK is served from the
    image, not a CDN.

## 7. Pending verification on Azure

1. `alembic upgrade head` against real PostgreSQL 18.7, including 0003.
2. Register/login, RBAC and cross-tenant rejection.
2a. Knowledge upload authorisation and approval reject isolation (new negative
   tests in `tests/integration/`).
2b. Concurrent session start, attempt start and teacher score correction.
3. Classroom lifecycle and invalid transition rejection.
4. Unauthorised WebSocket rejection and authorised classroom/canvas flow.
5. Upload → OCR (mock) → verify persistence and file storage.
6. Assessment draft → approval → distribution → attempt → gap/intervention.
7. Redis connectivity through `learnspaces-net` and readiness.
8. Storage writes as UID 10001.
9. LiveKit two-device media and room cleanup with real credentials.
10. Nginx HTTP/WebSocket proxy, TLS renewal and the bundled `/test/vendor/` asset.
11. Groq and Azure OCR (keep Azure OCR disabled until separately verified).

## 8. Recommended next batch (Batch B)

1. Inspect the first CI PostgreSQL/Redis integration run; create the Azure
   `learnspaces_test` database and run the same suite there; fix anything it
   exposes.
2. Wire Redis pub/sub fan-out for classroom/canvas (realtime is still in-process).
3. Harden the assessment lifecycle: close, reopen and a teacher grading contract.
4. Add durable background jobs with retry/visibility for OCR and ingestion.
5. Add durability for a session that stays `live` if a teacher never ends it,
   plus durable participation telemetry.
6. Replace in-process throttling with a shared limiter when more workers exist.
7. Verify LiveKit with real credentials and two devices, then keep
   `TEST_HARNESS_ENABLED=true` only during the pilot. Verify Groq and Azure OCR
   separately, then decide whether to set `OCR_AZURE_ENABLED=true`.
