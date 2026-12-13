# Batch B.1 LiveKit and Video Classroom Review

> **Addressed in Batch B.2 (2026-12-11):** persistent retryable room cleanup,
> no-store token responses, shared OCR limiter, locally bundled browser SDK and
> the first-deployment runbook. This document is the original review record; see
> `docs/P0_PROGRESS.md` for current status.

**Date:** 2026-12-11  
**Scope:** LiveKit backend, classroom harness, Azure deployment artifacts, and requested Batch A regression checks. No secrets or Azure resources accessed. No application code changed.

## Findings

### High — LiveKit room deletion failure leaves an ended class's media room usable

**Affected:** [classroom end route](/Users/vikesharora/Documents/learnspaces/backend/app/api/v1/classrooms.py:156), [LiveKit cleanup](/Users/vikesharora/Documents/learnspaces/backend/app/services/video.py:106).  
The route commits `ended`, calls `close_room`, ignores its boolean result, broadcasts to presence sockets, and returns success. `close_room` catches provider failure and returns `False`. The app then prevents new token issuance, but existing connected participants can continue if room deletion failed. A still-valid previously issued token can also reconnect to the surviving room until expiry; current default TTL is one hour (configurable up to six hours). The presence event causes the provided harness to leave only when its WebSocket is connected and the client cooperates.  
**Minimal reliable fix:** Make room cleanup retryable and observable. Persist a pending cleanup/outbox record when deletion fails and retry with bounded backoff until LiveKit confirms deletion; make repeated end requests safely retry cleanup. Surface/alert pending cleanup. A shorter token TTL reduces stale-token exposure but does not disconnect already connected participants. LiveKit documents that successful `DeleteRoom` forcibly disconnects participants and, on LiveKit Cloud, revokes their current tokens; a failed delete provides neither effect. [Room service API](https://docs.livekit.io/reference/other/roomservice-api/), [token lifecycle](https://docs.livekit.io/frontends/reference/tokens-grants/).

### Medium — Video-token response has no explicit no-store policy

**Affected:** [video-token endpoint](/Users/vikesharora/Documents/learnspaces/backend/app/api/v1/classrooms.py:240).  
The GET response contains a bearer token granting entry and media permissions for a classroom room. The route does not set `Cache-Control: no-store`. Browser and intermediary caching is not guaranteed, but token responses should not be cacheable.  
**Fix:** Set `Cache-Control: no-store` (and preferably `Pragma: no-cache`) on both this response and any join response embedding a video token.

### Medium — OCR concurrency limit is per request, not shared per process

**Affected:** [submission route](/Users/vikesharora/Documents/learnspaces/backend/app/api/v1/submissions.py:97), [provider factory](/Users/vikesharora/Documents/learnspaces/backend/app/services/ocr.py:154).  
`build_ocr_provider` is called for each request and creates a new provider with its own semaphore. Concurrent OCR requests therefore each receive an independent semaphore; `OCR_MAX_CONCURRENCY` does not cap aggregate concurrency. The OCR file size is bounded and Azure OCR is disabled by default, which limits immediate staging risk if it stays disabled.  
**Fix:** Share one process-level semaphore/provider or inject a shared limiter. Keep `OCR_AZURE_ENABLED=false` for video staging until fixed and verified.

### Low — CDN SDK runtime was unavailable in the browser smoke environment

The harness page loaded, but `window.LivekitClient` was absent in the in-app browser and no console error was recorded. The page depends on the pinned jsDelivr bundle. This may be a browser/network restriction and is not evidence that the URL is invalid; deployment must confirm the bundle loads for test clients or serve the pinned asset locally.

## LiveKit backend readiness

- **SDK compatibility:** Installed `livekit-api` is **1.2.3**, within the declared `livekit-api>=1.2,<2.0` range. Introspection confirmed the used `AccessToken.with_ttl`, `VideoGrants` fields, and `LiveKitAPI` constructor. The implementation uses the official SDK. Its grants match the supported `can_publish_sources` contract; official docs say the source list limits publishable track types. [Python token/grants reference](https://docs.livekit.io/reference/python/livekit/api/access_token.html).
- **Token claims:** Unit tests decode SDK-generated JWTs and verify issuer/key, `user-<uuid>` identity, name, room, join/subscribe/publish grants and expiration. Student sources are camera/microphone; teachers/admins also get screen share and screen-share audio. API secret remains server-side.
- **Room and tenant access:** The token endpoint authenticates the active user, resolves classroom access, verifies session/classroom association and requires `live`. Another tenant is hidden as 404; non-live sessions return 404; same-org nonmembers are denied. Teacher-only termination is enforced by classroom-manager access; admins are also allowed by the platform contract. Teacher/student tokens use the same `class_sessions.livekit_room_name`.
- **Identity/reconnection:** A stable identity per account means a second connection with that account replaces the first; this is LiveKit behavior and is documented for testers. The harness requests a fresh token after a terminal disconnection, and backend token issuance rejects ended sessions. Short disconnects use the SDK's reconnect lifecycle. Neither this nor the unit tests prove real network reconnection. [LiveKit participant identity behavior](https://docs.livekit.io/intro/basics/rooms-participants-tracks/participants/).
- **Availability:** Missing configuration returns an explicit provider-unavailable response; unrelated API startup remains independent of LiveKit.
- **Readiness:** Token-generation code is well-formed and locally verified. Room-end reliability is **not ready** until failed deletion is retryable/observable. No LiveKit Cloud call was made.

## Video harness readiness

Static review found the harness uses the documented v2 browser global (`LivekitClient`), `Room`, `RoomEvent`, `connect`, track attach/detach, camera/microphone/screen-share toggles, device switching, and `startAudio`. The pinned browser SDK is v2.26.3; the official reference for that exact version documents the global name and these APIs. [LiveKit JS SDK v2.26.3](https://docs.livekit.io/reference/client-sdk-js/).

Names and classroom text are assigned with `textContent` or HTML-escaped; user names are not directly interpolated into active markup. Copied diagnostics include role, user-agent, timestamp, and measured metrics, but no token, email, account name, room/classroom ID, or IP. Local and remote tracks are attached/detached, and room teardown clears media and the presence socket. Camera/mic denial is caught and displayed without blocking listen-only participation. `playsInline` and an explicit audio-unlock action support autoplay restrictions; screen share is limited in both UI and token grants to teacher/admin. The UI uses one-time handlers and a bounded fresh-token reconnect attempt path; no duplicate listener/reconnect loop was found in static inspection.

Browser smoke: `/test/classroom` returned the login screen; **Check API** displayed “API is up.” The pinned LiveKit browser bundle did not load in this browser environment. Login, lobby API actions, media rendering, audio playback, camera/mic permissions, screen share, Safari, reconnection, and two-participant behavior were not browser-tested. The JavaScript syntax check passed. Thus the harness is suitable for controlled manual use after client CDN availability is confirmed, but its live media behavior remains unverified.

## Azure deployment compatibility

| Check | Assessment |
|---|---|
| Dockerfile includes harness | PASS (static): copied to `/app/test-harness`; build not run |
| LiveKit production dependency | PASS (static): official Python SDK declared and locally installed at 1.2.3 |
| Server LiveKit env injection | PASS (static): explicit Compose environment keys; deploy/rollback scripts pass the env file for interpolation |
| `TEST_HARNESS_ENABLED` default | PASS: settings default false and production template sets false |
| Nginx `/test`, `/test/classroom`, WebSocket forwarding | PASS (static): test routes proxy to API; `/api/` includes upgrade headers; `nginx -t` not run |
| HTTPS and certificate renewal | PASS (static): proposed config retains Certbot certificate paths, HTTP challenge location, and HTTPS redirect; not applied or tested |
| PostgreSQL verified TLS | PASS (static): previous CA mount remains in Compose and migration script; actual Azure TLS not tested |
| Existing Redis | PASS (static): uses existing external `learnspaces-net`, no Redis service added |
| Ports/containers | PASS (static): no new service or public port; API host mapping remains loopback-only |
| Media path | PASS: browser connects directly to LiveKit; Nginx/VPS carries API and presence signalling only |
| VPS resource profile | PASS by design, UNVERIFIED under load: one worker, API cap 320 MiB, conservative DB pool; no local media relay. No image/runtime load test performed |

## Batch A regression checks

| Correction | Result |
|---|---|
| Knowledge target authorization | Present in service path; validates scope and classroom/student relationship before writing |
| Approval/rejection permissions | Present; both decisions resolve the approval target classroom and require manager access |
| PostgreSQL CA mount | Present in production Compose; migration script mounts the same bundle read-only |
| One-live-session constraint | Present as migration `0002_one_live_session` partial unique index; offline SQL render passed |
| Shared OCR concurrency limiter | **FAIL:** limiter is instantiated per request, not shared; Azure OCR remains disabled by default |
| Authentication throttling | Present in middleware; login/register and uploads are throttled in-process |
| Assessment submit/correction consistency | Present: submit locks attempt; correction recalculates attempt total; integration tests cover correction behavior |
| PostgreSQL integration in CI | Present on push and pull request using isolated PostgreSQL 18 service; not executed in this local review |

## Test report

Executed locally on Python 3.12:

| Check | Result |
|---|---|
| `../.venv/bin/ruff check .` | PASS |
| `../.venv/bin/pytest -q` | **74 passed, 1 skipped**, one Starlette/httpx deprecation warning |
| `../.venv/bin/pytest -q tests/test_video.py tests/test_harness.py` | **10 passed** |
| `DATABASE_SSL_MODE=disable ../.venv/bin/alembic upgrade head --sql` | PASS; rendered both revisions (`0001`, `0002`) to 525 lines; not applied to PostgreSQL |
| Inline harness JS via Node `--check` | PASS; syntax only |
| Local browser smoke | PASS for harness page and `/health`; SDK global absent in this browser environment |

The one skipped suite is PostgreSQL integration because `TEST_DATABASE_URL` is not set. Docker, PostgreSQL, Nginx, LiveKit credentials/service, two real participants, camera/microphone, and mobile Safari were unavailable or intentionally not accessed. No actual media verification is claimed.

## Remaining manual verification

After the cleanup retry and token cache fixes, on a dedicated Azure staging deployment:

1. Confirm the SDK bundle loads from the tester network; otherwise serve the pinned version locally.
2. Verify Compose interpolation injects the LiveKit configuration without printing values; verify PostgreSQL `verify-full`, Redis readiness, storage writes, `/test/classroom`, Nginx `nginx -t`, and WebSocket proxy.
3. With synthetic teacher and student accounts on separate devices/networks, verify join to one room, bidirectional audio/video, denial of student screen sharing, permission denial fallbacks, reconnect, duplicate identity replacement, and teacher-only termination.
4. Force/observe a LiveKit delete failure in a safe staging test and verify cleanup is retried and an existing participant cannot continue/rejoin after cleanup completes.
5. Run PostgreSQL integration CI and review its result; do not target production DB.

## Minimal fixes before deployment

1. **Required:** persist/retry and surface LiveKit room cleanup failures; do not report an unqualified successful end while the media room may still be active.
2. **Required:** return video-token responses with `Cache-Control: no-store`.
3. Keep Azure OCR disabled in video staging; fix the process-wide OCR limiter before enabling it.
4. Confirm external CDN access or package the pinned client asset in the image, then perform the two-device smoke test.

## Verdict

**Code-level integration: PARTIALLY READY.** Token signing, authorization, role grants, provider-off behavior, and browser API usage are supported by code inspection and local tests. The outstanding cleanup failure handling and token caching policy should be fixed before deployment.

**Controlled Azure staging with synthetic accounts: NOT READY yet.** The CA/Redis/ports/media architecture is compatible by static inspection, but LiveKit deletion failure can leave a media room active after the API reports the class ended, and the video-token GET response lacks an explicit no-store policy. Once those two fixes are made, the proposed first staging deployment is reasonable, subject to the listed manual two-device and infrastructure checks. Real video/audio and production readiness remain unverified.
