# P0 Requirements

Status labels used here:

- **Implemented** — code exists and database-independent behaviour is unit tested.
- **Pending DB verification** — code exists, but it needs PostgreSQL to verify.
- **Scaffolded** — interface, contract and explicit unavailable response exist; the
  feature is not complete.

See `docs/P0_PROGRESS.md` for the current, detailed state. Nothing is marked
verified unless it was actually run.

## P0.1 Authentication and RBAC

Secure registration, login and token validation for student, teacher and admin
accounts; server-side role enforcement; no privilege escalation.

- Public registration creates an organisation and one admin only.
- Admins may create any role inside their organisation; teachers may create
  students; students cannot create users.
- JWT access tokens with `sub`, `org`, `role`, `type`, `exp`, `jti`.
- Argon2id password hashing.
- Status: implemented; login/registration flow pending PostgreSQL verification.

## P0.2 Multi-tenancy

Isolated organisations, classrooms, users, materials and student records.

- Every organisation-scoped query filters by `organisation_id`.
- Classroom access resolves through `classroom_members` (admins are implicit
  members of their own organisation only).
- Cross-tenant requests return 404.
- Status: implemented; cross-tenant rejection pending PostgreSQL verification.

## P0.3 Video conferencing

LiveKit-based room tokens for audio, video, screen sharing, participant
management and reconnection.

- Server generates LiveKit room tokens with the official `livekit-api` SDK and
  role-aware publish grants.
- Membership and a `live` session are checked before a token is issued. The room
  name comes from the database session.
- Students publish camera and microphone; teachers and admins also get screen
  share.
- Ending a session closes the LiveKit room and notifies presence sockets.
- Token generation, room-close failures and the harness flag are unit tested.
- A browser harness at `/test/classroom` provides login, lobby, video room and
  diagnostics. It is disabled unless `TEST_HARNESS_ENABLED=true`.
- Real LiveKit Cloud call is not verified; no credentials exist.
- Status: implemented; real media verification pending credentials and devices.

## P0.4 Classroom lifecycle

Create, schedule, join, start, conduct and end a classroom session with validated
state transitions.

- `classroom` (persistent) and `class_session` (one occurrence) are separate.
- Session states: `scheduled → live → ended`, `scheduled → cancelled`.
- One live session per classroom; transitions lock the row.
- Join returns classroom, current session and an explicit video availability flag.
- Status: implemented; lifecycle pending PostgreSQL verification.

## P0.5 Canvas engine

Individual and shared canvases, real-time strokes, teacher visibility,
persistence and recovery.

- Canvas events have a monotonic `seq` per canvas, unique
  `(canvas_id, client_event_id)` for duplicate delivery, and JSONB payloads.
- Snapshot endpoint persists a compact document; events after a sequence support
  recovery.
- Individual canvases belong to one student. Shared canvases belong to a
  classroom and only teachers create or lock them.
- WebSocket fan-out is in-process for the single P0 worker.
- Status: implemented/scaffolded; Redis pub/sub fan-out and full conflict merge
  are pending.

## P0.6 Notebook submissions

Uploads from phones and desktops, original preservation, OCR, editable
representation and teacher verification.

- Streaming upload with content-type/extension allowlist and size limit.
- Original file stored unchanged; SHA-256 recorded.
- OCR result is derived data in `ocr_text`; mock provider is deterministic and
  labelled. Azure Document Intelligence provider exists but is unverified.
- Teacher verification stores `teacher_corrected_text` separately.
- Idempotency key prevents duplicate uploads on retry.
- Status: implemented/scaffolded; Azure OCR pending credentials and verification.

## P0.7 Knowledge bases

Student-specific and classroom-specific materials with extraction, indexing,
retrieval and access control.

- PDF (PyMuPDF), plain text and Markdown extraction, overlapping chunks in
  PostgreSQL.
- Lexical retrieval with student/classroom scoping.
- Access control reuses classroom membership and ownership rules.
- Status: implemented; pgvector embeddings and hybrid ranking are pending.

## P0.8 Lesson planning

AI-assisted lesson plans, activities, curriculum structure and assessments from
authorised materials.

- Lesson plan agent produces validated structured output.
- Draft plus pending teacher approval; editing invalidates approval.
- Status: implemented with the mock provider; Groq pending credentials.

## P0.9 Agent scaffold

Provider-independent agents, structured outputs, contextual retrieval, failure
handling and teacher approval workflows.

- `LLMProvider` interface, deterministic mock, Groq provider with typed errors.
- Pydantic output contracts; no free-form text passes through.
- Invalid output, timeout, rate limit and unavailability map to API errors.
- Approval queue and per-feature approval rules.
- Status: implemented; Groq integration unverified.

## P0.10 Interactive assessments

Teacher-approved generation, distribution, answers, evaluation and personalised
exercises.

- Generation creates drafts and pending approvals.
- Approval is version-bound; edits invalidate it; distribution requires an
  approved current version.
- One attempt per student per assessment; repeated submits are idempotent.
- Evaluation is deterministic in P0; AI gap analysis proposes interventions that
  require teacher approval.
- Status: implemented; full flow pending PostgreSQL verification.

## P0.11 Learning telemetry

Evidence-backed attempts, corrections, possible gaps, participation and teacher
interventions.

- `learning_events` records actor, classroom, session, source, payload and time.
- Submissions, attempts, distribution, gap review and intervention delivery are
  recorded.
- Gaps and interventions link to the attempt that produced them and are marked
  AI-generated.
- Participation reconnection events are partially covered (WebSocket presence,
  join/leave); durable presence telemetry is pending.
- Status: implemented/scaffolded.

## P0.12 Reliability

Handle disconnections, duplicate submissions, failed uploads, agent timeouts,
service failures and classroom rejoin.

- Idempotency keys for submissions, unique event ids for canvases, one attempt
  per student, one live session per classroom.
- Partial uploads are deleted; storage failures do not create rows.
- Provider failures map to 502/504/503 with stable codes.
- Redis failures return an explicit 503 (readiness) and do not crash startup.
- Database loss surfaces as 503 from readiness; API errors return the error
  envelope.
- Multi-instance realtime, durable job queue and Redis-backed reconnection
  replay remain pending.
- Status: partial; see the edge-case table in `docs/P0_PROGRESS.md`.
