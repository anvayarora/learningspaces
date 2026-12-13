# P0 test harness

Minimal manual verification pages. They are not the product frontend.

FastAPI serves them only when `TEST_HARNESS_ENABLED=true`:

- `/test` — original API, WebSocket and canvas checks (`index.html`).
- `/test/classroom` — login, classroom lobby and LiveKit video room
  (`classroom.html`). See `docs/VIDEO_TESTING.md`.

When the flag is false, both routes return 404. The Docker image copies this
directory to `/app/test-harness` and sets `TEST_HARNESS_DIR`.

Local use:

```bash
cd backend
TEST_HARNESS_ENABLED=true \
LIVEKIT_URL=wss://your-project.livekit.cloud \
LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=... \
  ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000/test/classroom
```

What `/test/classroom` checks:

- Real login and token handling in memory.
- Classroom list, creation, session create/start/end, invite link and enrolment.
- LiveKit room join, participant grid, mic/camera, screen share (teacher).
- Reconnection, device selection and WebRTC diagnostics.

Limitations:

- Media comes from LiveKit Cloud. Real calls need valid credentials.
- One LiveKit identity per account: a second tab replaces the first.
- Use two accounts and two devices for a proper test.
- This page is for verification only. Do not extend it into a product UI.
