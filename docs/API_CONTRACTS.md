# API Contracts

Base path for domain routes: `/api/v1`. Health routes are at `/health` and
`/ready`. Interactive documentation: `/docs`, schema: `/openapi.json`.

## 1. Authentication

```
POST /api/v1/auth/register   -> 201 TokenResponse
POST /api/v1/auth/login      -> 200 TokenResponse
GET  /api/v1/auth/me         -> 200 UserRead
GET  /api/v1/auth/me/organisation
```

`register` takes `organisation_name`, `full_name`, `email`, `password`. It always
creates a new organisation with an `admin` user. There is no role field.

`login` takes `email`, `password`. Email is globally unique, so no organisation
selector is needed.

Send `Authorization: Bearer <token>` on every other route. WebSockets use
`?token=<token>` because browsers cannot set headers.

`TokenResponse`:

```json
{
  "access_token": "...",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {"id": "...", "organisation_id": "...", "role": "teacher", "...": "..."},
  "organisation": {"id": "...", "name": "...", "slug": "..."}
}
```

## 2. Error envelope

Every error uses one shape:

```json
{
  "error": {
    "code": "permission_denied",
    "message": "You do not have permission to perform this action.",
    "details": null
  },
  "request_id": "0f0c..."
}
```

Stable codes: `validation_error` (422), `authentication_required` (401),
`invalid_credentials` (401), `permission_denied` (403), `not_found` (404),
`conflict` (409), `payload_too_large` (413), `unsupported_media_type` (415),
`dependency_unavailable` (503), `redis_unavailable` (503),
`redis_memory_exhausted` (503), `database_unavailable` (503),
`provider_unavailable` (503), `agent_timeout` (504), `agent_rate_limited` (429),
`agent_invalid_output` (502), `not_implemented` (501), `internal_error` (500),
`rate_limited` (429, with `Retry-After`).

Knowledge uploads validate the scope/target combination first (`validation_error`
422 for mixed or missing targets). A classroom target requires classroom
management: another tenant returns 404, a same-tenant unassigned teacher returns
403. A student target requires an admin in the organisation or a teacher who
shares an active classroom with that student; an unrelated student returns 404 if
in another tenant and 403 otherwise. No file is written on a rejected request.

Login, registration and upload POST routes are throttled per client address. A
burst returns 429 `rate_limited` with a `Retry-After` header.

Every response has `X-Request-ID`. A client-supplied value is kept when it is a
short printable string; otherwise a new UUID is generated.

## 3. Users and organisations

```
POST /api/v1/users            admin, or teacher creating a student
GET  /api/v1/users            admin/teacher, optional ?role=
GET  /api/v1/users/{id}       admin/teacher, same organisation only
```

Roles: `admin` (organisation-scoped), `teacher`, `student`.

## 4. Classrooms and sessions

| Method | Path | Access |
| --- | --- | --- |
| POST | `/classrooms` | admin, teacher |
| GET | `/classrooms` | member (students see enrolled; teachers assigned; admins all) |
| GET | `/classrooms/{id}` | member of the classroom |
| PATCH | `/classrooms/{id}` | classroom teacher or admin |
| GET | `/classrooms/{id}/members` | classroom teacher or admin |
| POST | `/classrooms/{id}/teachers` | classroom teacher or admin |
| POST | `/classrooms/{id}/students` | classroom teacher or admin |
| POST | `/classrooms/{id}/sessions` | classroom teacher or admin |
| GET | `/classrooms/{id}/sessions` | member |
| POST | `/classrooms/{id}/sessions/{sid}/start` | classroom teacher or admin |
| POST | `/classrooms/{id}/sessions/{sid}/end` | classroom teacher or admin; idempotent for an ended session |
| POST | `/classrooms/{id}/sessions/{sid}/media-cleanup` | classroom teacher or admin; retries room cleanup |
| POST | `/classrooms/{id}/sessions/{sid}/cancel` | classroom teacher or admin |
| POST | `/classrooms/{id}/join` | member |
| GET | `/classrooms/{id}/sessions/{sid}/video-token` | member, live session |

Session state machine:

```
scheduled -> live -> ended
scheduled -> cancelled
```

All other transitions return 409, except that repeating `end` on an ended
session returns 200 and retries any pending media cleanup. Only one session may
be `live` per classroom.

`join` response:

```json
{
  "classroom": {"...": "..."},
  "session": {"status": "live", "...": "..."},
  "websocket_path": "/api/v1/ws/classrooms/<id>",
  "video_available": true,
  "video": {"url": "wss://...", "token": "...", "room": "...", "identity": "...", "expires_in": 600}
}
```

Ending a session sets the database state first, then revokes issued LiveKit
tokens and deletes the room, then sends
`{"type": "classroom.session_ended", "classroom_id": "...", "session_id": "...", "media_cleanup_status": "complete | pending | failed"}`
to classroom WebSocket clients. A student calling end gets 403. After the end,
video-token requests return 404. A session response includes
`media_cleanup_status` and `media_cleanup_attempts`.

`media-cleanup` is idempotent. It returns 200 without a provider call when
cleanup is `complete`, and returns 409 when the session has not ended. A failed
provider call leaves `pending` or (after the bounded attempts) `failed`; it is
never reported as complete. Up to `LIVEKIT_CLEANUP_MAX_ATTEMPTS` calls are made
per end request, and pending rows are retried once at application start.

Video-token and join responses send `Cache-Control: no-store` and
`Pragma: no-cache`. Tokens are not cached, logged or stored by the harness.

A video token is issued only for a live session. Teacher and student tokens may
publish; teacher tokens also allow `screen_share`. If LiveKit is not configured
the token endpoint returns 503 and `join` reports video as unavailable.

When LiveKit is not configured and a session is live:

```json
{"video_available": false, "video": {"available": false, "reason": "Video is not configured for this environment."}}
```

## 5. Canvases

| Method | Path | Access |
| --- | --- | --- |
| POST | `/canvases` | student creates own individual canvas; teacher/admin creates classroom canvas |
| GET | `/canvases/{id}` | owner or classroom member |
| GET | `/canvases/{id}/events?after_seq=&limit=` | owner or classroom member |
| POST | `/canvases/{id}/events` | owner or classroom member |
| PUT | `/canvases/{id}/snapshot` | individual owner; shared requires teacher/admin |
| POST | `/canvases/{id}/lock?locked=true` | individual owner; shared teacher/admin |

Event payload:

```json
{
  "event_type": "stroke_start | stroke_move | stroke_end | clear | snapshot",
  "client_event_id": "device-unique-id",
  "payload": {"stroke": 1, "points": [[1, 2], [3, 4]]}
}
```

The server assigns `seq`. Repeating a `client_event_id` returns the stored event,
so retries after a reconnect do not duplicate strokes. Events are ordered by
`seq`; clients should sort and request `after_seq` after a gap.

## 6. Notebook submissions

| Method | Path | Access |
| --- | --- | --- |
| POST | `/classrooms/{id}/submissions` | enrolled student (multipart `file`, optional `class_session_id`, `Idempotency-Key` header) |
| GET | `/classrooms/{id}/submissions` | classroom teacher or admin |
| GET | `/classrooms/{id}/submissions/{sid}` | owner or classroom teacher/admin |
| POST | `/classrooms/{id}/submissions/{sid}/ocr` | owner or teacher/admin |
| POST | `/classrooms/{id}/submissions/{sid}/verify` | classroom teacher or admin |

Allowed upload types: JPEG, PNG, WebP, HEIC, PDF. Max size: `MAX_UPLOAD_SIZE`
(default 10 MiB). Empty files and type/extension mismatches are rejected.

OCR response:

```json
{
  "submission_id": "...",
  "status": "ocr_complete",
  "text": "...",
  "provider": "mock",
  "confidence": 0.0,
  "error": null,
  "is_derived_from_original": true
}
```

`ocr_text` is derived data. `teacher_corrected_text` is stored separately and the
original file is never modified.

## 7. Knowledge base

| Method | Path | Access |
| --- | --- | --- |
| POST | `/knowledge/documents` | admin/teacher (multipart: `file`, `title`, `scope`, `classroom_id` or `student_id`) |
| GET | `/knowledge/documents` | scoped to the caller |
| GET | `/knowledge/documents/{id}` | scoped to the caller |
| POST | `/knowledge/search` | scoped to the caller |

Scope is `student` or `classroom`. Supported extraction: PDF, plain text,
Markdown. Search is lexical and returns excerpts with source document ids.

## 8. Lesson plans

```
POST  /api/v1/lesson-plans/generate   classroom teacher or admin
GET   /api/v1/lesson-plans            admin/teacher, optional ?classroom_id=
GET   /api/v1/lesson-plans/{id}       admin/teacher with classroom access
PATCH /api/v1/lesson-plans/{id}       classroom teacher or admin
POST  /api/v1/lesson-plans/{id}/approve
```

Editing a plan increments `version`, resets `status` to `draft` and clears
`approved_version`. A pending approval request is created for the new version.

## 9. Assessments and attempts

| Method | Path | Access |
| --- | --- | --- |
| POST | `/assessments/generate` | classroom teacher or admin |
| GET | `/classrooms/{id}/assessments` | members; students see distributed/closed only |
| GET | `/assessments/{id}` | members; students see distributed/closed only |
| PATCH | `/assessments/{id}` | classroom teacher or admin |
| POST | `/assessments/{id}/approve` | classroom teacher or admin |
| POST | `/assessments/{id}/distribute` | classroom teacher or admin |
| POST | `/assessments/{id}/attempts` | enrolled student |
| GET | `/attempts/{id}` | owning student or classroom teacher/admin |
| POST | `/attempts/{id}/submit` | owning student |
| POST | `/answers/{id}/correct` | classroom teacher or admin |

Rules:

- Generated content starts as `draft`; a student cannot see or answer it.
- `approve` requires `draft`; approval is bound to the current `version`.
- Editing content invalidates the approval and returns the assessment to draft.
- `distribute` requires `approved` and `approved_version == version`.
- One attempt per student per assessment. Repeated start or submit returns the
  same data, not duplicates.
- Evaluation compares normalised text with the answer key. Answers are marked
  `ai_generated_evaluation` and can be corrected by a teacher.
- Incorrect answers produce `suspected` gaps and `proposed` interventions. They
  are teacher-approval-gated.

Submit request:

```json
{"answers": [{"question_id": "...", "response": "past tense"}]}
```

Result contains `attempt`, `answers`, `gaps`, `interventions`.

## 10. Telemetry, gaps and interventions

```
GET  /api/v1/classrooms/{id}/telemetry        classroom teacher or admin
GET  /api/v1/classrooms/{id}/gaps             classroom teacher or admin
GET  /api/v1/students/{id}/gaps               self or admin
POST /api/v1/gaps/{id}/review                 classroom teacher or admin
GET  /api/v1/classrooms/{id}/interventions    classroom teacher or admin
GET  /api/v1/interventions                    admin/teacher
POST /api/v1/interventions/{id}/approve
POST /api/v1/interventions/{id}/reject
POST /api/v1/interventions/{id}/deliver       approved only
```

Gap review status: `suspected`, `confirmed`, `dismissed`.

## 11. Approvals

```
GET  /api/v1/approvals?status=pending
GET  /api/v1/approvals/{id}
POST /api/v1/approvals/{id}/approve   {"note": "..."}
POST /api/v1/approvals/{id}/reject    {"note": "..."}
```

One pending approval exists per target version. Decision endpoints delegate to
the content-specific rules; already-decided requests return 409.

## 12. WebSockets

```
WS /api/v1/ws/classrooms/{classroom_id}?token=<jwt>
WS /api/v1/ws/canvases/{canvas_id}?token=<jwt>
```

Unauthenticated, cross-tenant or non-member handshakes are closed with **1008**
before accept.

Classroom messages:

```json
{"type": "classroom.connected", "classroom_id": "...", "user_id": "...", "role": "student", "participants": ["..."]}
{"type": "classroom.participant_joined", "user_id": "...", "participants": ["..."]}
{"type": "classroom.participant_left", "user_id": "...", "participants": ["..."]}
{"type": "classroom.event", "event": "...", "payload": {}, "user_id": "..."}
{"type": "classroom.session_started", "classroom_id": "...", "session_id": "...", "title": "..."}
{"type": "classroom.session_ended", "classroom_id": "...", "session_id": "...", "media_cleanup_status": "complete | pending | failed"}
{"type": "pong"}
```

Session lifecycle events are sent to authorised classroom WebSocket clients.
Clients can refresh `GET /classrooms/{classroom_id}/sessions` after a lifecycle
event; student clients also poll that endpoint while waiting so a dropped socket
does not hide a live session.

Client may send `{"type": "ping"}` or `{"type": "classroom.event", "event": "...", "payload": {}}`.

Canvas messages:

```json
{"type": "canvas.connected", "canvas_id": "...", "events": [{"seq": 1, "event_type": "stroke_start", "payload": {}, "client_event_id": "..."}]}
{"type": "canvas.event", "canvas_id": "...", "seq": 2, "event_type": "stroke_move", "payload": {}, "actor_id": "..."}
{"type": "error", "code": "...", "message": "..."}
```

Client canvas event: `{"type": "canvas.event", "event_type": "stroke_move", "client_event_id": "...", "payload": {}}`.

## 13. Test harness (not part of the public API)

```
GET /test            manual API/WebSocket/canvas page
GET /test/classroom  login, classroom lobby and LiveKit video room
GET /test/vendor/livekit-client.umd.min.js  pinned browser SDK
GET /test/vendor/LICENSE-livekit-client.txt  Apache-2.0 licence
GET /test/vendor/VERSION.txt  version information
```

All return 404 unless `TEST_HARNESS_ENABLED=true`. They are excluded from
OpenAPI and send `Cache-Control: no-store`. Only allowlisted vendor files are
served. See `docs/VIDEO_TESTING.md`.

## 14. Health

```
GET /health   -> 200 {"status": "ok"}
GET /ready    -> 200 {"status": "ready", "checks": {"database": true, "redis": true}}
              -> 503 {"status": "not_ready", "checks": {"database": false, "redis": true}}
```

No credentials, hosts or versions are exposed.
