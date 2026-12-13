# Video classroom and test harness

Date: 2026-12-11 (P0 Batch B.1)
Status: code complete; **real video and audio are not verified** because no LiveKit
Cloud credentials or two-device browser session were available.

The backend issues LiveKit room tokens and manages room lifetime. Media flows
directly between browsers and LiveKit Cloud. Media never passes through the Azure
VPS, so the 887 MiB server only handles API and signalling traffic.

## 1. What was built

| Piece | Where |
| --- | --- |
| Official LiveKit token and room lifecycle | `backend/app/services/video.py` |
| Persistent, retryable media cleanup | `backend/app/services/media_cleanup.py` |
| Token endpoint and end-of-class room close | `backend/app/api/v1/classrooms.py` |
| Bundled browser SDK | `test-harness/vendor/` |
| Gated test pages | `backend/app/api/test_harness.py` |
| Browser harness (login, lobby, room) | `test-harness/classroom.html` |
| Existing manual API harness | `test-harness/index.html` |
| Tests | `backend/tests/test_video.py`, `backend/tests/test_harness.py`, `backend/tests/integration/test_classrooms.py` |

Backend behaviour:

- Tokens are made with the official `livekit-api` Python SDK (`AccessToken`,
  `VideoGrants`). The secret never leaves the server.
- Identity is `user-<uuid>`, so one account maps to one LiveKit participant.
  Two tabs with the same account will replace each other; join with two accounts.
- Teacher and admin tokens can publish camera, microphone, screen share and
  screen-share audio. Student tokens can publish camera and microphone only.
  Everyone can subscribe and publish data.
- Tokens expire after `LIVEKIT_TOKEN_TTL_SECONDS` (default 600 seconds). The
  browser SDK refreshes a connected session; a short TTL limits the time a
  token issued before an end request can be reused.
- The room name comes from the database `class_sessions` row, not from the
  browser. A browser cannot request another classroom's room.
- The video-token route requires an authenticated classroom member, the session
  must belong to that classroom, and the session must be `live`. A non-member in
  the same organisation gets 403; another tenant gets 404; a non-live session
  gets 404.
- Ending a class sets the session to `ended` first, then cleans the media room,
  then broadcasts `classroom.session_ended` to presence sockets. The session row
  is locked while a token is issued, so termination waits and no token is issued
  after it begins. New token requests return 404 once the row is ended.
- Cleanup status is persistent: `media_cleanup_status` is `pending`, `complete`
  or `failed`, with an attempt count. Each attempt is saved before the LiveKit
  call. The API response and the WebSocket event carry this status; a provider
  failure is never reported as success.
- Bounded retries: up to `LIVEKIT_CLEANUP_MAX_ATTEMPTS` (default 3) per end
  request. A failed cycle is retried once per pending session at the next
  application start. Teachers/admins can repeat the end request or call
  `POST /api/v1/classrooms/{id}/sessions/{sid}/media-cleanup`; both are
  idempotent. A completed cleanup makes no provider call.
- Cleanup revokes tokens before deleting the room. The server records every
  identity that was issued a token for the session. On LiveKit Cloud,
  `RemoveParticipant` with a revocation cutoff disconnects that identity and
  rejects its earlier tokens, including tokens that were refreshed before the
  disconnect. `DeleteRoom` then disconnects anyone still connected. A missing
  room or participant is treated as already clean.
- If LiveKit is not configured, token requests return `503 provider_unavailable`
  and the rest of the API still works.

Browser harness behaviour:

- Email/password login with the real `/api/v1/auth/login`. The token is kept in
  page memory, not localStorage.
- Lobby lists authorised classrooms. Teachers can create a classroom, create a
  session, start it, end it, copy an invite link and enrol a student by account.
  Students see their classrooms and live sessions.
- Invite links only pre-select a classroom after login. They do not bypass
  authentication, enrolment or tenancy.
- Live room: local preview, remote tiles, responsive grid, names and roles,
  mic/camera toggles, screen share (teacher/admin), participant count,
  connection state, camera-off placeholder, muted/speaking indication,
  reconnecting state, device selection, explicit "Enable audio" button for
  browser autoplay rules, and a teacher-only End class button.
- Diagnostics use `track.getRTCStatsReport()` (documented LiveKit API) for
  inbound/outbound bytes, resolution, frame rate, packet loss, jitter and
  candidate-pair RTT. Missing values show `N/A`.
- Copy diagnostics produces JSON with role, user agent and metrics only. It
  contains no token, room name, classroom id, email, name or IP address.
- The video-token and join responses send `Cache-Control: no-store` and
  `Pragma: no-cache`. Tokens stay in page memory, never in local or session
  storage, and are not logged.
- After a class ends, the harness refuses to reconnect or request a new token
  for that session, even if it receives a late disconnect event.

## 2. Required environment variables

Server only (never in browser code or the repository):

| Variable | Purpose |
| --- | --- |
| `LIVEKIT_URL` | LiveKit Cloud WebSocket URL, `wss://<project>.livekit.cloud` |
| `LIVEKIT_API_KEY` | Server API key |
| `LIVEKIT_API_SECRET` | Server API secret |
| `LIVEKIT_TOKEN_TTL_SECONDS` | Token lifetime, default 600 seconds |
| `LIVEKIT_CLEANUP_MAX_ATTEMPTS` | Provider attempts per end request, default 3 |
| `TEST_HARNESS_ENABLED` | `true` only in approved test environments |
| `TEST_HARNESS_DIR` | Optional path to the harness files; the image sets `/app/test-harness` |

The production Compose file lists the LiveKit values under `environment:` so the
backend container receives them explicitly. Empty placeholders live in the
templates; real values stay only in `/opt/learning-platform/config/app.env`.

`.env.example` and `deployment/config/app.env.example` list all of these.

## 3. Create a LiveKit Cloud project

1. Open <https://cloud.livekit.io> and sign in.
2. Create a project (for example `learnspaces-pilot`). Choose the region closest
   to the testers; LiveKit Cloud handles global media routing.
3. Open **Settings → Keys** (or **Project settings → API keys**).
4. Create an API key. Copy the key and secret immediately; the secret is shown
   once.
5. Copy the project URL (`wss://...livekit.cloud`).
6. Do not enable recording, egress or agents. The free tier is enough for a
   two-participant pilot. Do not buy extra infrastructure.

The free plan limits concurrent participants and minutes. Check the current
limits in the LiveKit dashboard before a long test.

## 4. Server environment configuration

On the VPS, edit `/opt/learning-platform/config/app.env` (mode 600):

```bash
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=APIxxxxxxxxxxxx
LIVEKIT_API_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
LIVEKIT_TOKEN_TTL_SECONDS=600
LIVEKIT_CLEANUP_MAX_ATTEMPTS=3
TEST_HARNESS_ENABLED=true
```

The credentials are already stored on the VPS. Do not copy them into the
repository, chat, tickets or logs. Only placeholders exist in `.env.example` and
`deployment/config/app.env.example`.

`compose.yaml` injects these variables into the container with an explicit
`environment:` block, in addition to `env_file`. Its values come from Compose
interpolation. Restart only the API container after the normal review:

```bash
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
  docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env \
  -f compose.yaml up -d api
curl -fsS http://127.0.0.1:8000/ready
```

`deployment/scripts/deploy-app.sh` and `rollback.sh` already pass `--env-file`.
If you export the three variables in the shell instead, the same command works
without the second `--env-file`.

To confirm the values reached the container without printing secrets:

```bash
docker exec "$(docker compose --project-name learnspaces --env-file \
  /opt/learning-platform/config/app.env -f compose.yaml ps -q api)" \
  python -c "from app.core.config import get_settings as g; s=g(); print('livekit_configured:', bool(s.livekit_url and s.livekit_api_key and s.livekit_api_secret))"
```

This prints only a boolean.

`TEST_HARNESS_ENABLED=true` makes `/test` and `/test/classroom` return pages. With
`false` both return 404. The flag protects the test UI, not the API: all API
actions still require a real login and classroom permission.

To turn the harness off later, set `TEST_HARNESS_ENABLED=false` and restart.

## 5. Docker and Nginx changes

Repository changes only; a human applies them.

- `Dockerfile` copies `test-harness/` into the image at `/app/test-harness` and
  sets `TEST_HARNESS_DIR`. `docker build -t learnspaces-api:<sha> .` from the
  repository root picks it up.
- The pinned `livekit-client@2.26.3` UMD bundle and its Apache-2.0 licence are
  committed under `test-harness/vendor/` and served from
  `/test/vendor/livekit-client.umd.min.js`. The image needs no Node.js runtime
  and the browser needs no CDN. `/test/vendor/` is gated by
  `TEST_HARNESS_ENABLED` and serves only the allowlisted files.
- `deployment/nginx/learning-platform.conf` adds `location /test/` and
  `location = /test`, both proxied to `127.0.0.1:8000`. The existing `/api/`
  block already forwards WebSocket upgrades, which the harness uses for the
  classroom presence socket.
- No new port, container, PostgreSQL or Redis instance is added. Media does not
  use Nginx.

Validate before reloading:

```bash
sudo cp deployment/nginx/learning-platform.conf /etc/nginx/sites-available/learning-platform
sudo nginx -t && sudo systemctl reload nginx
```

Consider restricting `/test/` to tester IP addresses or HTTP basic auth while
the harness is enabled.

## 6. Test with a teacher and a student on two devices

1. Admin creates the teacher and student accounts (existing `/api/v1/users`) and
   gives each person their own login.
2. On device A, open `https://annode.tech/test/classroom` and log in as the
   teacher.
3. Create a classroom if needed, select it, create a session, then click
   **Start**. The lobby shows it as `live`.
4. On device B (different network is best: one mobile hotspot, one home
   Wi-Fi), open the same URL and log in as the student.
5. Open the classroom. The student sees the live session. Click **Join live**.
   If the student is not enrolled, the classroom is not listed.
6. In the room: confirm two tiles, each with a name and role. Speak in both
   directions. Toggle mic and camera on each side. Confirm the other side shows
   the camera-off placeholder and a muted indicator.
7. Open **Panel → Connection diagnostics** on both devices. Wait about 6 seconds
   for two samples. Check RTT, packet loss, jitter and bitrates. Use **Copy
   diagnostics** on each device and keep the JSON.
8. Optionally share the screen from the teacher device if it is a desktop
   browser.
9. On the teacher device, click **End class**. Both devices should show that the
   class ended and return to the lobby. The notice should say the media room was
   closed. Try the student join link again: the session is no longer live and no
   token is issued. If cleanup is pending, repeat End class or call the
   media-cleanup endpoint as the teacher, then check the returned
   `media_cleanup_status`.
10. Refresh the student tab while live and join again. This checks re-token
    issuance. A second tab with the same account will replace the first; that is
    expected for one LiveKit identity.

India–Thailand quality check: run the two devices on different networks, keep the
call live for at least five minutes, and compare diagnostics before and after a
network switch (Wi-Fi to mobile data).

## 7. Automated tests (actual, local)

```
$ ruff check .
All checks passed!

$ pytest -q
90 passed, 1 skipped
```

Covered by unit tests: token claims from the official SDK, 600-second default
TTL, teacher publish sources, student camera/microphone-only publishing, missing
configuration, token revocation before room deletion, provider failure during
cleanup, persistent cleanup states and bounded retries, repeated termination,
no-store token headers, tokens absent from logs, harness disabled by default,
local vendor bundle gating, no browser storage, ended-session reconnect guard,
and the shared OCR limiter under concurrent requests.

Covered by the PostgreSQL integration suite (prepared, not run locally): token
requires a live session, unconfigured LiveKit returns 503, students cannot end a
class or retry cleanup, repeated end is idempotent, ended sessions reject
new tokens, and another tenant gets 404.

Automated tests never call LiveKit Cloud. Token tests use the official SDK
locally with fake credentials, and the room-close failure test replaces the
LiveKit API with a stub. CI has no LiveKit credentials.

**Not verified:** real LiveKit Cloud connection, actual audio/video, screen
sharing, reconnection, autoplay behaviour, device switching, mobile Safari and
the diagnostics values. These need credentials and real devices.

## 8. Known limitations

- One LiveKit identity per account: a second tab replaces the first. Use one
  browser per participant for the pilot.
- Tokens are valid for ten minutes by default. LiveKit refreshes tokens for a
  connected participant; if the token has expired, the harness requests a fresh
  token and reconnects, unless the session has ended.
- Screen sharing is restricted to teachers/admins and is not supported by all
  mobile browsers. The button is hidden for students.
- The server does not store participant presence. Diagnostics are client-side
  only.
- Diagnostics use per-track WebRTC stats. Room-level aggregate stats are not
  exposed by the JavaScript SDK; values can differ between participants.
- If the teacher's browser closes without clicking End class, the session stays
  `live` until a teacher ends it. There is no automatic room timeout in P0.
- The harness serves the pinned SDK `livekit-client@2.26.3` from the application
  image, so testers do not need a CDN. The bundle is copied into the image at
  build time; updating it is a reviewed dependency change.
- LiveKit Cloud-only behaviour: token revocation with a cutoff is documented for
  `RemoveParticipant` ([participant management](https://docs.livekit.io/intro/basics/rooms-participants-tracks/participants/))
  and [token lifecycle](https://docs.livekit.io/frontends/authentication/tokens/).
  [`DeleteRoom`](https://docs.livekit.io/reference/other/roomservice-api/)
  disconnects participants but is not documented as revoking tokens by itself.
  The cutoff rejects tokens whose `nbf` is earlier than the cutoff, which
  includes tokens refreshed before the revocation call. Without LiveKit Cloud, or if the
  revocation call fails, a previously issued token can reconnect until it
  expires. Cleanup stays `pending`/`failed` in that case.
- If LiveKit cannot revoke and delete during an outage, connected participants
  may keep media until the provider call succeeds. The retry endpoint and the
  startup sweep are the recovery path; there is no durable queue in P0.
- A participant who never requested a token cannot be listed for revocation.
  Room deletion and the unique per-session room name still stop new joins after
  cleanup succeeds.
- A second tab with the same account replaces the first; this is LiveKit
  identity behaviour.
- Rate limits and tenant isolation still apply to every harness API call.
- No recording, TURN, self-hosted LiveKit or extra cloud resources.
