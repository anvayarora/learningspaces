# Independent P0 Backend Review

**Review date:** 2026-12-11  
**Scope:** current working tree; Batch A implementation prioritized. No Azure, secrets, or deployment services accessed. No application code changed.

## A. Executive summary

The repository is a coherent FastAPI/SQLAlchemy modular monolith with useful separation between routes, services, models, provider interfaces, and migrations. Its deterministic unit suite, lint, offline migration rendering, application import, OpenAPI generation, Swagger, liveness, and one unauthenticated negative request all passed in this review. The reviewed checkout is not a verified database-backed application: PostgreSQL integration tests did not run, and no PostgreSQL or Docker executable was available locally.

Batch A is a substantial scaffold with meaningful domain logic, but several security and concurrency claims exceed what the code enforces. Most urgently, the knowledge upload route lacks classroom/student authorization, and production Compose does not expose the CA file required by the production DB URL settings. The proposed deployment path is therefore not ready to run. Azure integration, LiveKit, Groq, OCR, storage ownership, and reverse proxy operation remain unverified. The result is a promising development foundation, not a deployable or student-data-ready service.

## B. P0 requirements matrix

| Requirement | Implementation status | Verification status | Evidence | Remaining work |
|---|---|---|---|---|
| 1. Authentication and RBAC | Implemented | Unit-level only; DB flows unverified | Argon2id, JWT, role dependencies, organisation registration and user creation | Run registration/login and role escalation tests against PostgreSQL; add throttling before public exposure |
| 2. Multi-tenancy | Partially implemented | Static only for affected routes; DB integration pending | Organisation filters and shared classroom access helper; knowledge upload omits target checks | Enforce tenant and membership validation on every scoped write; negative cross-tenant tests |
| 3. LiveKit | Scaffolded | Token unit tests only; Cloud unverified | Server-issued role grant; explicit unavailable path without credentials | Verify Cloud join/reconnect and grants in staging |
| 4. Classroom/session lifecycle | Implemented | State machine unit-tested; DB lifecycle unverified | Session transitions and row lock; concurrent “one live session” invariant is racy | Add DB-enforced invariant and concurrent PostgreSQL test |
| 5. Canvas | Partially implemented | Unit contract only; DB/WebSocket flows pending | Persistent event sequence, duplicate key, snapshot; in-process fan-out | PostgreSQL race/recovery tests; Redis fan-out and merge remain deferred |
| 6. Notebook submissions/OCR | Partially implemented | Storage/mock OCR tests; DB and Azure OCR unverified | Streaming local storage, checksum, mock and Azure provider interfaces | Verify persisted upload/OCR/verification flow; bound Azure OCR request memory and test provider |
| 7. Knowledge bases | Partially implemented | Extraction/chunking unit tests; ingestion/retrieval DB flows pending | PDF/text extraction and lexical search exist | Fix upload authorization; DB retrieval and tenant negative tests; embeddings appropriately deferred |
| 8. Lesson planning | Implemented with mock | Mock agent tests; DB flow pending | Structured plan draft and versioned approval | PostgreSQL flow and provider staging validation |
| 9. Provider-independent agents | Implemented/scaffolded | Mock and error mapping unit tests; Groq unverified | Provider interface, structured contracts, typed errors | Verify real provider in staging; confirm prompt-injection handling across all prompt paths |
| 10. Teacher-approved assessments | Partially implemented | Unit portions only; full flow pending DB | Draft/approval/version invalidation/distribution and attempt logic | Test complete workflow and races; check attempt locking and approval authorization |
| 11. Learning telemetry | Partially implemented | Static only; PostgreSQL persistence unverified | Learning event/gap/intervention tables and REST writes; presence transient | Verify evidence persistence and authorization; durable participation remains deferred |
| 12. Reliability/failure handling | Partially implemented | Unit error paths only; infrastructure unavailable | Stable error envelope, bounded in-process runner, streaming upload | DB/Redis outage and deployment verification; durable jobs and multi-worker realtime deferred |

Batch A intentionally defers real provider validation, Redis fan-out, durable jobs, embeddings, durable presence, and complete assessment lifecycle. Those are not scored as missing Batch A features. The concern is that the currently implemented paths have authorization, concurrency, and deployment gaps independent of those deferrals.

## C. Issues and findings

### High — Classroom knowledge uploads bypass classroom and student authorization

**Affected:** [knowledge.py](/Users/vikesharora/Documents/learnspaces/backend/app/api/v1/knowledge.py:29), [knowledge service](/Users/vikesharora/Documents/learnspaces/backend/app/services/knowledge.py:42).  
**Description:** Any staff member can submit arbitrary `classroom_id` or `student_id`. The route checks only the broad staff role; `ingest` checks that the target field is present but never loads it, checks organisation ownership, or calls `resolve_classroom_access`/`require_classroom_manager`. The model has independent foreign keys, not a tenant-consistency constraint.  
**Reproduction:** Authenticate as a teacher assigned to classroom A and upload a `scope=classroom` document with classroom B's UUID (or a student UUID the teacher does not manage). The write is accepted if the referenced row exists.  
**Expected/actual:** Expected: cross-tenant target returns 404 and same-tenant unassigned teacher is denied. Actual: target assignment is trusted and document is indexed.  
**Impact:** Cross-class content can be written into an unrelated knowledge base and may be exposed to its members/used as AI context.  
**Recommended fix:** Validate scope/target combinations and tenant consistency in the service before storing bytes; require classroom manager access and an allowed student relationship. Add negative PostgreSQL tests.

### High — Production DB CA path is not mounted into the container

**Affected:** [compose.yaml](/Users/vikesharora/Documents/learnspaces/compose.yaml:20), [production env template](/Users/vikesharora/Documents/learnspaces/deployment/config/app.env.example:12), [deployment docs](/Users/vikesharora/Documents/learnspaces/docs/DEPLOYMENT.md:36).  
**Description:** The environment config sets `DATABASE_CA_CERT_PATH=/opt/learning-platform/config/azure-postgres-ca.pem`, while Compose mounts only the three data directories. The path exists on the host by documented setup, but is absent from the API and migration containers. The app uses that path to build a verified TLS context.  
**Reproduction:** Follow documented production env setup and `docker compose up`; the configured CA file is not present inside the container. Verified PostgreSQL connections/migration cannot use the specified CA. Docker was unavailable here, so this is static evidence, not an executed deployment.  
**Expected/actual:** Expected: the CA bundle is readable at the configured in-container path. Actual: no mount or image copy provides it.  
**Impact:** First migration/readiness against Azure is expected to fail, blocking deployment.  
**Recommended fix:** Mount the CA file read-only at a stable container path (and ensure the separate migration `docker run` receives it), or use a documented trusted CA bundle available inside the image; validate with Compose and a staging TLS connection.

### High — “One live session per classroom” is not concurrency-safe

**Affected:** [classroom session service](/Users/vikesharora/Documents/learnspaces/backend/app/services/classrooms.py:253), [ClassSession schema](/Users/vikesharora/Documents/learnspaces/backend/app/models/classroom.py:78).  
**Description:** `start_session` locks only the target session row, then checks for any live session and updates it. Two concurrent starts for different scheduled sessions can each lock a different row, both observe zero, and both commit. There is no partial unique index/constraint on live sessions.  
**Reproduction:** With two scheduled sessions in one classroom, issue concurrent start requests.  
**Expected/actual:** Expected: at most one live row. Actual: both transactions can pass the count check.  
**Impact:** Duplicate live sessions and divergent room/token state.  
**Recommended fix:** Serialize starts by locking the parent classroom row or enforce a PostgreSQL partial unique index for live sessions; add a concurrent integration test.

### Medium — Approval rejection is not restricted to the target classroom

**Affected:** [approvals.py](/Users/vikesharora/Documents/learnspaces/backend/app/api/v1/approvals.py:82).  
**Description:** Approval rejection checks organisation scope and staff role, then changes the approval record without resolving classroom membership. The approve path does check manager access. Any teacher in an organisation can therefore reject another teacher's pending approval.  
**Reproduction:** Teacher A and Teacher B belong to separate classrooms in one organisation; Teacher A rejects a pending approval for Teacher B's classroom.  
**Expected/actual:** Expected: only that classroom's manager can decide. Actual: rejection is allowed for org-wide staff.  
**Impact:** Unauthorized changes to teacher-controlled AI workflows; indirect denial of service to another class.  
**Recommended fix:** Resolve the approval target and enforce `require_classroom_manager` for reject as well as approve, including intervention targets. Add a negative role/membership test.

### Medium — Azure OCR reads the entire upload into process memory

**Affected:** [ocr.py](/Users/vikesharora/Documents/learnspaces/backend/app/services/ocr.py:84).  
**Description:** The upload is size-bounded to 10 MiB, but the Azure provider calls `handle.read()` and sends the complete body. This violates the stated bounded-streaming approach and can multiply memory use under concurrent requests on the 320 MiB container. OCR is also performed synchronously in the request despite the job runner being unwired.  
**Expected/actual:** Expected: bounded request memory and background work for OCR. Actual: whole file allocation and request worker waits for provider polling.  
**Impact:** Memory pressure/latency on the small VPS, especially with concurrent OCR.  
**Recommended fix:** Use bounded streaming or a provider-accepted URL/object flow and put OCR behind bounded durable work before enabling Azure OCR on the VPS.

### Medium — CI does not run PostgreSQL integration tests on normal pushes/PRs

**Affected:** [.github/workflows/ci.yml](/Users/vikesharora/Documents/learnspaces/.github/workflows/ci.yml:65).  
**Description:** The integration job is conditional on `workflow_dispatch`; routine push and pull request checks run only unit tests and offline SQL rendering. Thus the core DB flows can regress without CI exercising them.  
**Expected/actual:** Expected: isolated PostgreSQL integration checks gate code changes. Actual: those checks require a manual workflow dispatch.  
**Impact:** Migration, transaction, constraint, and tenant regressions may merge unseen.  
**Recommended fix:** Run against an isolated ephemeral PostgreSQL service for PRs (never production); keep any Azure-only checks separate.

### Low — No database-backed verification available in this review

**Affected:** `backend/tests/integration/` and deployment setup.  
**Description:** No local Docker or database service was available and `TEST_DATABASE_URL` was not set. This is a verification gap rather than a proven implementation defect.  
**Impact:** Registration, RBAC, tenancy, sessions, canvas, submissions, assessments, and readiness claims remain unverified end to end.  
**Recommended fix:** Run integration suite against a dedicated PostgreSQL test database before first deployment; do not use production data.

## D. Testing report

Executed from `backend/` on macOS with Python 3.12:

| Command/check | Result |
|---|---|
| `../.venv/bin/ruff check .` | Passed: all checks passed |
| `../.venv/bin/pytest -q` | Passed: 57 passed, 1 skipped; one Starlette/httpx deprecation warning |
| `DATABASE_SSL_MODE=disable ../.venv/bin/alembic upgrade head --sql` | Passed: PostgreSQL dialect generated 519 lines of SQL; migration was not applied to a database |
| Import app and generate OpenAPI | Passed: app imported, OpenAPI generated with 57 paths |
| FastAPI TestClient `GET /health`, `/openapi.json`, `/docs` | Passed: 200 for all three |
| FastAPI TestClient unauthenticated `GET /api/v1/users` | Passed negative check: 401 `authentication_required` |

Skipped/pending: the single skipped item is the PostgreSQL integration suite because `TEST_DATABASE_URL` is unset. No Docker executable, local PostgreSQL, or Redis service was available. No actual registration/login, role, cross-tenant, classroom, upload, WebSocket, readiness, compose, container build, or database migration application was performed. No external credentials were used. `docker compose config`, `docker build --platform linux/amd64`, live readiness, and Azure TLS remain unverified. CI YAML inspection shows a Linux amd64 build job and manual-only PostgreSQL job; their execution was not observed.

Coverage gaps include systematic negative tests for every role and tenant boundary, concurrency tests for session/approval/attempt transitions, full authorized WebSocket flows, provider timeouts through route handling, and database migration upgrade on PostgreSQL 18.

## E. Azure deployment readiness

`PASS` means repository artifacts support the requirement by static inspection; it does not mean deployed behavior was verified.

| # | Requirement | Status | Evidence / remaining work |
|---:|---|---|---|
| 1 | Linux amd64 production image | PASS (static) | Python slim image; CI specifies `--platform linux/amd64`; build not run here |
| 2 | Resource use fits ~887 MiB RAM | UNVERIFIED | API capped 320 MiB, 512 MiB including swap; Redis already 256 MiB; DB client pool allows 10 connections; runtime load not measured |
| 3 | Single initial worker | PASS (static) | Docker CMD uses one Uvicorn worker |
| 4 | Pools/background concurrency bounded | PASS (static) | pool 5 + overflow 5; runner max concurrency 2; OCR synchronous and memory-bound as noted |
| 5 | Verified TLS and correct PostgreSQL hostname | FAIL | Hostname and `verify-full` template are correct, but configured CA path is not mounted into app/migration containers |
| 6 | Non-admin production application credentials | PASS (static) | SQL template creates non-superuser role; role/schema grants and actual execution not verified |
| 7 | Local dev independent of Azure private DB | PASS (static) | Local compose provisions PostgreSQL/Redis; Docker unavailable here |
| 8 | Redis via private Docker network, not container loopback | PASS (static) | External `learnspaces-net`, `learning-redis` template; network existence/connectivity unverified |
| 9 | No duplicate production PostgreSQL/Redis | PASS (static) | Production Compose defines API only |
| 10 | Uploads survive container replacement | PASS (static) | Bind mounts for uploads/OCR/materials; persistence not exercised |
| 11 | Container permissions match persistent storage | UNVERIFIED | UID/GID 10001 and proposed host group steps documented; actual mount write not tested |
| 12 | Port 8000 host-loopback only | PASS (static) | Compose maps `127.0.0.1:8000:8000` |
| 13 | Nginx HTTP/HTTPS/WebSocket forwarding | PASS (static) | HTTP redirect, HTTPS, `/api/` upgrade headers; config not installed or `nginx -t` run |
| 14 | External services configurable/no hardcoded credentials | PASS (static) | Environment templates; placeholders only; providers not verified |
| 15 | Sync distinguished from deploy | PASS (static) | Docs explicitly describe sync as code-only; no automatic deployment enabled |
| 16 | Migration, health check, failed deployment, rollback | UNVERIFIED | Proposed script includes each; not executed. Migration happens before upgrade and is not reversed; compatibility/rollback with changed schema needs staged migration discipline and manual review |

Manual server steps remain: create database/application role and decide migration ownership; install environment and CA with correct ownership/permissions; mount CA into both migration and API execution; attach existing Redis to approved private network; prepare persistent directories and verify UID 10001 writes; build and migrate against staging/dedicated DB; verify `/health` and `/ready`; test Nginx with `nginx -t` and WebSocket/TLS; run integration suite against dedicated test DB; validate provider credentials in staging; verify memory/log behavior; human review before enabling deployment automation. No infrastructure was changed.

## F. Prioritized fix list

### Must fix before first deployment

1. Make the PostgreSQL CA available at the configured in-container path for both Alembic and API; prove `verify-full` against staging.
2. Fix knowledge document target authorization and add negative tenant/membership integration tests.
3. Make single-live-session enforcement database-safe and exercise concurrent starts.
4. Run the complete PostgreSQL integration suite on a dedicated database and resolve failures before application deployment.
5. Validate Compose, Linux amd64 image, persistent storage writes, Redis network connectivity, readiness, and Nginx/WebSockets on a staging host.

### Must fix before continuing P0 feature development

1. Enforce classroom manager access for approval rejection and test teacher-to-teacher isolation.
2. Address bounded/durable OCR work before enabling Azure OCR on the constrained VPS.
3. Add routine CI execution of PostgreSQL integration tests against an ephemeral isolated database.
4. Add database concurrency tests/constraints around assessment attempts and any state transitions claimed idempotent.

### Can defer to P1

- Multi-worker Redis pub/sub fan-out, durable jobs, durable participation presence, broader retrieval/ranking, rate limiting/login throttling, and operational metrics beyond P0 requirements.

### Can defer to P2

- Polished frontend, parent accounts, gamification, recorded lectures, and other product areas explicitly outside the backend foundation.

## G. Final scores

| Area | Score / 100 | Basis |
|---|---:|---|
| Architecture and maintainability | 72 | Clear modular boundaries and provider seams; some route-level domain decisions and unfinished durability |
| Functional correctness | 56 | Broad workflows exist, but DB behavior is unverified and concurrency gaps are present |
| Security and tenant isolation | 48 | Sound auth primitives and shared access helper; knowledge writes and approval rejection have gaps |
| Database design | 68 | Native PostgreSQL types, constraints, and explicit migration; tenant consistency/invariant constraints and real DB application unverified |
| Test coverage and reliability | 60 | 57 passing units and migration render; integration suite skipped and important adversarial/concurrency coverage absent |
| Azure deployment compatibility | 45 | Thoughtful resource/network/loopback proposals, but CA mount blocker and no deployment validation |
| Batch A completion | 68 | Most scaffold paths exist; multiple end-to-end and authorization claims remain pending or partial |
| Overall P0 completion | 34 | Remaining P0 batches and external integrations intentionally incomplete |

Scores assess evidence in this repository and the checks run here; they are not production telemetry.

## H. Final verdict

- **Continued P0 development: READY, with the High findings treated as gates for affected work.** The modular foundation and unit checks support continued implementation. Fix knowledge authorization and session concurrency before building additional classroom-scoped workflows on top of them.
- **Deployment to existing Azure VPS: NOT READY.** Verified TLS cannot use the configured CA path as currently composed, and the PostgreSQL integration/deployment checks have not run. Redis network, storage permissions, readiness, and proxy behavior also remain unverified.
- **Real student data: NOT READY.** Tenant-scoped knowledge writes can target unauthorized resources, database behavior has not been verified, and real OCR/provider and operational failure paths have not been tested. Complete authorization fixes, integration tests, and staging deployment validation first.
