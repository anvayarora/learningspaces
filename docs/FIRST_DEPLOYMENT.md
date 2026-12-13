# First controlled Azure staging deployment

This is the sequential runbook for the first LearnSpaces deployment on the
existing Azure VPS. A human runs every command. No coding agent pushes, deploys
or changes infrastructure.

**Scope:** one API container, one uvicorn worker, existing Azure PostgreSQL and
Redis, LiveKit Cloud for media, Nginx and HTTPS on `annode.tech`. Synthetic
teacher and student accounts only.

**Paths**

| Item | Path |
| --- | --- |
| Repository on the VPS | `/opt/learning-platform/app` |
| Production environment file | `/opt/learning-platform/config/app.env` |
| Migration-only environment file | `/opt/learning-platform/config/migration.env` |
| Azure PostgreSQL CA bundle | `/opt/learning-platform/config/azure-postgres-ca.pem` |
| Persistent data | `/opt/learning-platform/data/{uploads,ocr,materials}` |
| Compose project name | `learnspaces` |
| Health / readiness | `http://127.0.0.1:8000/health`, `/ready` |

Compose uses `app.env` for runtime configuration and interpolation. The
one-shot migration container uses the separate `migration.env`. Never print
either file or the LiveKit values.

## 0. Preconditions

- [ ] You can SSH to the VPS as `azureuser`.
- [ ] The Azure PostgreSQL server and `learning-redis` container already exist.
- [ ] The domain `annode.tech` resolves to the VPS and a TLS certificate exists.
- [ ] LiveKit Cloud credentials are already in `app.env`. Do not request or copy
      them anywhere else.
- [ ] The branch to deploy is reviewed and merged locally.

## 1. Human commit and push

On the development machine:

```bash
cd /path/to/learnspaces
git status
git diff
git add <reviewed files>
git commit -m "Describe the change"
git push origin main
```

Never commit `.env`, keys, tokens, uploads or student data. Push only after the
review. Record the commit SHA:

```bash
git rev-parse --short HEAD
```

## 2. CI PostgreSQL integration verification

Open GitHub Actions for the pushed commit. The workflow must pass both jobs:

- unit tests (Ruff, pytest, offline migration render);
- PostgreSQL 18 + Redis 7 integration job (`pytest -m integration`).

Do not deploy while CI is red. The integration job is the first real database
verification; local unit tests do not replace it. If it fails, fix it before
continuing.

## 3. VPS repository synchronisation

The VPS pulls `main` about every 60 seconds. It does **not** deploy the app.

```bash
ssh azureuser@annode.tech
cd /opt/learning-platform/app
git fetch --quiet origin main
git merge --ff-only --quiet origin/main
git rev-parse --short HEAD          # must match the pushed SHA
git status --short                  # must be empty
```

If the automatic sync is behind, the manual commands above are safe. Do not run
`git reset`, force-push or edit files on the VPS.

## 4. Environment file and certificate

```bash
sudo install -d -m 750 -o azureuser -g azureuser /opt/learning-platform/config
sudo install -m 600 -o azureuser -g azureuser \
  /opt/learning-platform/app/deployment/config/app.env.example \
  /opt/learning-platform/config/app.env
sudo install -m 600 -o azureuser -g azureuser \
  /opt/learning-platform/app/deployment/config/migration.env.example \
  /opt/learning-platform/config/migration.env
sudo editor /opt/learning-platform/config/app.env
sudo editor /opt/learning-platform/config/migration.env
sudo test -f /opt/learning-platform/config/app.env && echo "env exists"
sudo stat -c '%a %U:%G %n' /opt/learning-platform/config/app.env   # 600
sudo stat -c '%a %U:%G %n' /opt/learning-platform/config/migration.env # 600
```

Check the required settings **without printing secrets**:

```bash
sudo grep -E '^(APP_ENV|DATABASE_SSL_MODE|DATABASE_CA_CERT_PATH|TEST_HARNESS_ENABLED|LIVEKIT_TOKEN_TTL_SECONDS)=' \
  /opt/learning-platform/config/app.env
```

Expected: `APP_ENV=staging` or `production`, `DATABASE_SSL_MODE=verify-full`,
`DATABASE_CA_CERT_PATH=/etc/learnspaces/azure-postgres-ca.pem`,
`LIVEKIT_TOKEN_TTL_SECONDS=600`, and `TEST_HARNESS_ENABLED=true` for this
staging test only.

Install the Azure CA bundle (download it from the Azure portal on a trusted
machine first):

```bash
sudo install -m 640 -o azureuser -g azureuser \
  /path/to/azure-postgres-ca.pem \
  /opt/learning-platform/config/azure-postgres-ca.pem
```

## 5. Application and test databases, restricted roles

Run as the PostgreSQL administrator from a host in the VNet (normally the VPS).
The first script creates both databases. The second creates three cluster-wide
roles once: migration, runtime, and isolated test. Do not run the roles script
again for the test database.

```bash
cd /opt/learning-platform/app
psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres \
  user=annodeadmin sslmode=verify-full \
  sslrootcert=/opt/learning-platform/config/azure-postgres-ca.pem" \
  -v app_db=learnspaces -v test_db=learnspaces_test \
  -f deployment/sql/001_create_database.sql

psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres \
  user=annodeadmin sslmode=verify-full \
  sslrootcert=/opt/learning-platform/config/azure-postgres-ca.pem" \
  -f deployment/sql/002_create_roles.sql
```

`002_create_roles.sql` uses hidden, confirmed psql password prompts for all
three role passwords. Put the runtime URL (`learnspaces_app`) only in `app.env`;
put the migration URL (`learnspaces_migrator`) only in `migration.env`. The
test URL uses `learnspaces_test_app` and belongs only in a test runner's
environment. The test role has CONNECT/CREATE only on `learnspaces_test`, owns
its isolated schema there, and cannot connect to the application database.
The migration role owns the `learnspaces` schema and can run DDL; runtime has
only DML grants and cannot run DDL. All database connections keep verified TLS.

Verify least privilege:

```bash
psql "host=learning-pg-01.postgres.database.azure.com dbname=learnspaces \
  user=learnspaces_app sslmode=verify-full \
  sslrootcert=/opt/learning-platform/config/azure-postgres-ca.pem" \
  -c "select current_user, current_database();"
```

The application must not use `annodeadmin`, and `learnspaces_app` must not have
`CREATE` on schema `learnspaces`.

## 6. Redis network attachment

```bash
docker network inspect learnspaces-net >/dev/null 2>&1 || \
  docker network create learnspaces-net
docker network connect learnspaces-net learning-redis 2>/dev/null || true
docker inspect learning-redis --format '{{json .NetworkSettings.Networks}}'
```

`REDIS_URL` must use the container name, for example
`redis://learning-redis:6379/0`. Do not publish Redis or recreate the container.
This network change needs human approval.

## 7. Persistent storage permissions

The API runs as `10001:10001`.

```bash
sudo groupadd --system --gid 10001 learnspaces 2>/dev/null || true
sudo usermod -aG learnspaces azureuser
sudo chgrp -R learnspaces /opt/learning-platform/data
sudo chmod 2770 /opt/learning-platform/data/{uploads,ocr,materials}
sudo stat -c '%a %U:%G %n' /opt/learning-platform/data/{uploads,ocr,materials}
```

After the container starts, confirm it can write (no world-writable directory is
used):

```bash
docker exec "$(docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env -f compose.yaml ps -q api)" \
  python -c "from pathlib import Path; \
  [ (Path('/data')/c).mkdir(parents=True, exist_ok=True) for c in ('uploads','ocr','materials') ]; \
  print('storage writable')"
```

## 8. Build the Linux amd64 image

```bash
cd /opt/learning-platform/app
SHA="$(git rev-parse --short HEAD)"
docker build --platform linux/amd64 -t "learnspaces-api:$SHA" .
docker image inspect "learnspaces-api:$SHA" --format '{{.Architecture}} {{.Os}}'
```

Expected: `amd64 linux`. The image contains Python 3.12, the gated harness and
the bundled LiveKit browser SDK. It contains no Node.js runtime.

Check the Compose configuration with the production environment file:

```bash
LEARNSPACES_IMAGE="learnspaces-api:$SHA" \
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
  docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env \
  -f compose.yaml config --quiet && echo "compose config OK"
```

## 9. Database migrations

Migrations run once, as `learnspaces_migrator`, in a separate container. The
current head is `0003_media_cleanup`.

```bash
docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  "learnspaces-api:$SHA" alembic upgrade head

docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  "learnspaces-api:$SHA" alembic current
```

Expected revision: `0003_media_cleanup (head)`. This step is the first check
that the new cleanup columns and check constraint exist in PostgreSQL.

## 10. Integration suite against the test database

Never point this at `learnspaces`. Use `learnspaces_test` and the isolated
`learnspaces_test_app` role.

```bash
cd /opt/learning-platform/app/backend
python3.12 -m venv /tmp/ls-test-venv
/tmp/ls-test-venv/bin/pip install -r requirements-dev.txt
export TEST_DATABASE_URL='postgresql+asyncpg://learnspaces_test_app:PASSWORD@learning-pg-01.postgres.database.azure.com:5432/learnspaces_test'
export TEST_DATABASE_SSL_MODE=verify-full
export TEST_DATABASE_CA_CERT_PATH=/opt/learning-platform/config/azure-postgres-ca.pem
RATE_LIMIT_ENABLED=false /tmp/ls-test-venv/bin/pytest -m integration -q
rm -rf /tmp/ls-test-venv
```

All integration tests must pass. These cover classroom lifecycle, repeated end,
cleanup retry authorisation, token refusal after end, tenancy and concurrent
starts. A failure blocks the deployment.

## 11. Application startup

```bash
cd /opt/learning-platform/app
SHA="$(git rev-parse --short HEAD)"
LEARNSPACES_IMAGE="learnspaces-api:$SHA" \
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
LEARNSPACES_CA_CERT=/opt/learning-platform/config/azure-postgres-ca.pem \
  docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env \
  -f compose.yaml up -d api

docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env -f compose.yaml ps
docker logs --tail 80 "$(docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env -f compose.yaml ps -q api)"
```

The second `--env-file` is required. `compose.yaml` injects `LIVEKIT_URL`,
`LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` explicitly from these values; without
it the empty value overrides `env_file` and disables video.

If startup fails, read the container logs, fix the cause, and do not enable any
automatic deployment.

## 12. Health, readiness and LiveKit configuration

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
```

`/ready` must return 200 with `database: true` and `redis: true`.

Confirm LiveKit configuration without printing values:

```bash
docker exec "$(docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env -f compose.yaml ps -q api)" \
  python -c "from app.core.config import get_settings as g; s=g(); \
  print('livekit_configured:', bool(s.livekit_url and s.livekit_api_key and s.livekit_api_secret)); \
  print('token_ttl:', s.livekit_token_ttl_seconds)"
```

Expected: `livekit_configured: True` and `token_ttl: 600`.

Check that the gated harness and its local SDK are served:

```bash
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/test/classroom
curl -fsS -o /dev/null -w '%{http_code}\n' \
  http://127.0.0.1:8000/test/vendor/livekit-client.umd.min.js
```

Both must be 200 while `TEST_HARNESS_ENABLED=true`.

## 13. Nginx and HTTPS

Back up the current site, install the proposed configuration and test it:

```bash
sudo cp /etc/nginx/sites-available/learning-platform \
  /etc/nginx/sites-available/learning-platform.bak.$(date +%Y%m%d%H%M)
sudo cp /opt/learning-platform/app/deployment/nginx/learning-platform.conf \
  /etc/nginx/sites-available/learning-platform
sudo nginx -t && sudo systemctl reload nginx
```

Then verify from the VPS and from a test client:

```bash
curl -fsS https://annode.tech/health
curl -fsS https://annode.tech/ready
curl -fsS -o /dev/null -w '%{http_code}\n' https://annode.tech/test/classroom
curl -fsS -o /dev/null -w '%{http_code}\n' https://annode.tech/test/vendor/VERSION.txt
sudo certbot renew --dry-run
```

The `/api/` location must forward WebSocket upgrade headers; the classroom
presence socket depends on it. Media never uses Nginx: browsers connect to
LiveKit Cloud directly.

## 14. Synthetic teacher and student accounts

Use a new organisation for the pilot. Register an admin through the API, then
create one teacher and one student. Logins are synthetic; keep passwords in a
password manager, not in Git.

```bash
BASE=https://annode.tech
curl -fsS -X POST "$BASE/api/v1/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{"organisation_name":"Staging Pilot","full_name":"Pilot Admin","email":"pilot-admin@example.com","password":"SYNTHETIC-ADMIN-PASSWORD"}'
```

Use the returned `access_token`:

```bash
TOKEN=...   # shell variable only; do not paste into logs
curl -fsS -X POST "$BASE/api/v1/users" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"email":"pilot-teacher@example.com","full_name":"Pilot Teacher","role":"teacher","password":"SYNTHETIC-TEACHER-PASSWORD"}'
curl -fsS -X POST "$BASE/api/v1/users" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"email":"pilot-student@example.com","full_name":"Pilot Student","role":"student","password":"SYNTHETIC-STUDENT-PASSWORD"}'
```

Create a classroom as the teacher, enrol the student, create and start a
session. The harness can do all of this through the normal UI.

## 15. First cross-device video call

Use one teacher device and one student device on different networks (for
example home Wi-Fi and a mobile hotspot). Both open
`https://annode.tech/test/classroom`.

1. Teacher logs in, creates a classroom and a session, starts it.
2. Student logs in (after enrolment), opens the classroom and joins.
3. Confirm two tiles with names and roles, audio in both directions, camera
   toggles, mic toggles, and the camera-off placeholder.
4. Confirm the student cannot see or use screen share; the teacher can.
5. Open the diagnostics panel on both devices and copy the reports. Check RTT,
   packet loss, jitter, bitrates, resolution and frame rate. `N/A` means the
   metric is unavailable, not zero.
6. Keep the call live for at least five minutes. Switch one device between
   Wi-Fi and mobile data and confirm reconnection.
7. Teacher clicks End class. Both sides return to the lobby. The response shows
   `media_cleanup_status: complete` when LiveKit confirmed the deletion.
8. Try the student join link again. It must fail because the session is ended.
9. Start a new session and confirm a new room identifier in the session data.
   An old room link must not join the new session.

## 16. Rollback and recovery

Application rollback (does not reverse migrations):

```bash
cd /opt/learning-platform/app
cat /opt/learning-platform/config/previous_image
./deployment/scripts/rollback.sh
curl -fsS http://127.0.0.1:8000/ready
```

Or start the previous image directly:

```bash
LEARNSPACES_IMAGE="$(cat /opt/learning-platform/config/previous_image)" \
LEARNSPACES_ENV_FILE=/opt/learning-platform/config/app.env \
LEARNSPACES_CA_CERT=/opt/learning-platform/config/azure-postgres-ca.pem \
  docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env \
  -f compose.yaml up -d api
```

Database downgrade is manual, needs a backup and explicit approval. Do not
downgrade automatically:

```bash
docker run --rm --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  "learnspaces-api:$SHA" alembic downgrade -1
```

Media cleanup recovery:

1. Call the retry endpoint as a teacher or admin for the ended session:
   `POST /api/v1/classrooms/{classroom_id}/sessions/{session_id}/media-cleanup`.
2. A restart retries pending cleanup once. Check the response
   `media_cleanup_status`.
3. If LiveKit still fails, use the LiveKit Cloud dashboard to delete the room.
   The unique room name is in the session row. Do not print tokens.
4. Old tokens expire after `LIVEKIT_TOKEN_TTL_SECONDS` (600 by default). New
   tokens are refused as soon as the session is ended, whatever the provider
   state.

## 17. Staging sign-off

- [ ] CI unit and PostgreSQL jobs passed for the deployed SHA.
- [ ] VPS checkout matches the pushed SHA; Compose config passes.
- [ ] `alembic current` shows `0003_media_cleanup (head)`.
- [ ] `/ready` returns 200 with database and Redis true.
- [ ] HTTPS health and harness pages return 200.
- [ ] `livekit_configured: True`, token TTL 600.
- [ ] Integration suite passed against `learnspaces_test`.
- [ ] Two-device call worked: audio, video, screen share, diagnostics, end.
- [ ] Ended session refuses tokens and reconnects; a new session gets a new room.
- [ ] Rollback path was reviewed, not necessarily executed.
- [ ] After staging, set `TEST_HARNESS_ENABLED=false` and restart unless a
      controlled test window is still open.
