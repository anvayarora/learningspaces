# Deployment

All commands here are **proposals for a human to run on the Azure VPS**. No agent
executes them. Nothing in this document changes the existing infrastructure.

For the first controlled staging deployment, use the ordered checklist in
`docs/FIRST_DEPLOYMENT.md`; this file gives the reference detail.

## 1. Contract

1. GitHub `main` is pulled to `/opt/learning-platform/app` about every 60 seconds
   by the existing sync. That is code sync, not deployment.
2. Production configuration is read from `/opt/learning-platform/config/app.env`
   (outside Git, mode 600).
3. The API image is built from the repository root and runs as UID/GID 10001 with
   **one** uvicorn worker.
4. The API listens on `127.0.0.1:8000` on the VPS host. PostgreSQL, Redis and the
   API port are never published publicly.
5. Persistent files are bind-mounted from `/opt/learning-platform/data`.
6. Migrations run before the new container starts, as a separate step.
7. A deployment is complete only when `/ready` returns 200.
8. If the new container fails, the script rolls back to the previous image.

Automatic application deployment stays **disabled** until the scaffold passes
validation on Azure and a human explicitly approves enabling it.

## 2. Environment file

Create separate, mode-600 runtime and migration files from their templates:

```bash
sudo install -d -m 750 -o azureuser -g azureuser /opt/learning-platform/config
sudo install -m 600 -o azureuser -g azureuser \
  deployment/config/app.env.example /opt/learning-platform/config/app.env
sudo editor /opt/learning-platform/config/app.env
sudo install -m 600 -o azureuser -g azureuser \
  deployment/config/migration.env.example /opt/learning-platform/config/migration.env
sudo editor /opt/learning-platform/config/migration.env
```

Production requirements enforced at startup:

- `JWT_SECRET` is long, random and not the template value.
- `DATABASE_SSL_MODE=verify-full`.
- `DATABASE_CA_CERT_PATH=/etc/learnspaces/azure-postgres-ca.pem`, the in-container
  path. Compose mounts the host file read-only there (override the host path with
  `LEARNSPACES_CA_CERT`).
- `app.env` contains only the DML-only `learnspaces_app` URL.
- `migration.env` contains only the `learnspaces_migrator` URL. The API Compose
  service never receives this file or the migration credentials.
- `LOG_LEVEL` is not `DEBUG`.

Place the Azure CA bundle on the host and keep it readable without world access:

```bash
sudo install -m 640 -o azureuser -g azureuser \
  /path/to/downloaded/azure-postgres-ca.pem \
  /opt/learning-platform/config/azure-postgres-ca.pem
```

Generate the JWT secret once:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(64))"
```

Never commit the filled file. Never print it in logs or chat.

## 3. Database setup (human approval required)

Scripts: `deployment/sql/001_create_database.sql` and
`deployment/sql/002_create_roles.sql`.

The Azure database is private. Run the scripts from a host inside the VNet, or
from the VPS, using the administrator account only for setup. Do not change Azure
networking to run them from the Mac.

1. Create the application database **and** the isolated test database (as
   administrator, connected to `postgres`):

```bash
psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres user=annodeadmin sslmode=verify-full sslrootcert=/path/to/ca.pem" \
  -v app_db=learnspaces -v test_db=learnspaces_test \
  -f deployment/sql/001_create_database.sql
```

2. Create all server-wide roles once while connected to the maintenance
   database. PostgreSQL roles are cluster-wide; do not rerun this for the test
   database:

```bash
psql "host=learning-pg-01.postgres.database.azure.com port=5432 dbname=postgres user=annodeadmin sslmode=verify-full sslrootcert=/path/to/ca.pem" \
  -f deployment/sql/002_create_roles.sql
```

`002_create_roles.sql` uses hidden, confirmed psql password prompts. Never place
passwords in the SQL file. It creates:

- `learnspaces_migrator`: owns schema `learnspaces`, runs Alembic. Never used by
  the API.
- `learnspaces_app`: `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT`, CONNECT and
  USAGE only, DML grants on tables and sequences, **no CREATE** on the schema.
- `learnspaces_test_app`: can connect to and create objects only in
  `learnspaces_test`; it is explicitly denied access to `learnspaces`.

Default privileges grant the runtime role DML on future tables and sequences.
Per-database `search_path` settings keep each role in its intended schema.
PUBLIC database and schema privileges are revoked. Integration tests use the
test-only role; do not create duplicate roles when configuring the test database.

3. Verify least privilege:

```bash
psql "host=... dbname=learnspaces user=learnspaces_app sslmode=verify-full sslrootcert=..." \
  -c "select current_user, current_database(), current_schema();"
```

The application must not use `annodeadmin`.

## 4. Redis network (human approval required)

The existing Redis container publishes on host loopback only, so the API container
cannot reach it at `127.0.0.1`. Proposed one-time change:

```bash
docker network create learnspaces-net
docker network connect learnspaces-net learning-redis
docker inspect learning-redis --format '{{json .NetworkSettings.Networks}}'
```

Then `REDIS_URL=redis://learning-redis:6379/0`. Do not recreate the container.
Do not expose it publicly. Redis auth is not enabled; adding it is a separate
approved change.

## 5. Storage permissions

The API runs as 10001:10001. Grant group access without world-writable
directories:

```bash
sudo groupadd --system --gid 10001 learnspaces || true
sudo usermod -aG learnspaces azureuser
sudo chgrp -R learnspaces /opt/learning-platform/data
sudo chmod 2770 /opt/learning-platform/data/{uploads,ocr,materials}
```

Verify from inside the container before the first real upload. The directories
remain non-world-writable.

## 6. Build and run

```bash
cd /opt/learning-platform/app
docker build -t learnspaces-api:<git-sha> .
```

Migrations (from the host, using the image so dependencies match):

```bash
docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  learnspaces-api:<git-sha> alembic upgrade head
```

The CA mount is required: the in-container path is what
`DATABASE_CA_CERT_PATH` names. Migrations run as `learnspaces_migrator`, never as
the runtime role.

Start with Compose (project name `learnspaces`):

```bash
docker compose --project-name learnspaces \
  --env-file /opt/learning-platform/config/app.env \
  -f compose.yaml up -d api
```

`compose.yaml` lists the LiveKit variables under `environment:` explicitly. The
second `--env-file` supplies the Compose interpolation values. Do not start the
service without it (or without exporting these variables): an empty value would
override the `env_file` entry and disable video.

Verify:

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
```

`/ready` must show both PostgreSQL and Redis as true. A 200 on `/health` alone is
not enough.

## 7. Nginx

Proposed configuration: `deployment/nginx/learning-platform.conf`. It proxies:

- `/api/` (REST and WebSockets, with upgrade headers)
- `/docs`, `/openapi.json`
- `/health`, `/ready` (local access only recommended)

Do not apply it automatically. The existing site currently serves a plain-text
readiness response. Keep a backup and test with `nginx -t` before reload.

## 8. Health-checked deploy and rollback

Proposed scripts:

- `deployment/scripts/deploy-app.sh` — pull → build → migrate → start → wait for
  readiness → roll back on failure.
- `deployment/scripts/rollback.sh` — start the previous image tag.

The script keeps the previous image tag in
`/opt/learning-platform/config/previous_image`. It never runs migrations
automatically in reverse.

Migration rollback is manual and reviewed:

```bash
# Show current revision
docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  learnspaces-api:<sha> alembic current

# Downgrade exactly one revision (only after backup and approval)
docker run --rm \
  --env-file /opt/learning-platform/config/migration.env \
  -v /opt/learning-platform/config/azure-postgres-ca.pem:/etc/learnspaces/azure-postgres-ca.pem:ro \
  learnspaces-api:<sha> alembic downgrade -1
```

The current head is `0003_media_cleanup`. Downgrading it drops only the media
cleanup columns and index. Downgrading `0002_one_live_session` drops the partial
unique index, but a downgrade to base drops all tables. That is destructive;
require a backup and explicit approval.

## 9. Validation on Azure

After deployment, run the PostgreSQL integration suite against a **dedicated**
test database, never production:

```bash
export TEST_DATABASE_URL='postgresql+asyncpg://learnspaces_test_app:PASSWORD@learning-pg-01.postgres.database.azure.com:5432/learnspaces_test'
export TEST_DATABASE_SSL_MODE=verify-full
export TEST_DATABASE_CA_CERT_PATH=/opt/learning-platform/config/azure-postgres-ca.pem
cd /opt/learning-platform/app/backend
python3.12 -m venv /tmp/ls-test-venv
/tmp/ls-test-venv/bin/pip install -r requirements-dev.txt
RATE_LIMIT_ENABLED=false /tmp/ls-test-venv/bin/pytest -m integration -q
```

This requires the `learnspaces_test` database and its isolated test role, which
can apply Alembic and truncate only synthetic test data. Create it deliberately;
do not point tests at `learnspaces`. The GitHub Actions workflow runs the same suite on
every push and pull request against an ephemeral PostgreSQL 18 and Redis 7.

## 10. Deployment checklist

- [ ] `app.env` exists, mode 600, strong secret, `verify-full`, in-container CA path set.
- [ ] CA bundle exists at the host path and is mounted into API and migration containers.
- [ ] `learnspaces`, `learnspaces_test`, migration, runtime and test-only roles created once.
- [ ] Runtime role has no CREATE on the schema; least privilege verified.
- [ ] Redis reached by container name; network change approved.
- [ ] Storage group/permissions set; write test passed as 10001.
- [ ] Image builds for `linux/amd64`.
- [ ] `alembic upgrade head` succeeds on PostgreSQL; `alembic current` shows
      `0003_media_cleanup (head)`.
- [ ] `/health` and `/ready` return 200.
- [ ] `livekit_configured` is true in the running container; token TTL is 600.
- [ ] An ended session refuses new tokens; media cleanup status is complete or
      retried through `/media-cleanup`.
- [ ] Nginx proxies HTTP and WebSocket, TLS renewal still works.
- [ ] `/test/` is proxied and returns 404 unless `TEST_HARNESS_ENABLED=true`.
- [ ] LiveKit variables are set; `/test/classroom` joins with two accounts.
- [ ] Integration suite passes against `learnspaces_test`.
- [ ] Log rotation and container memory limits confirmed.
- [ ] Human approval recorded before enabling automatic deploy.

## 11. Resource limits

- One uvicorn worker; `mem_limit: 320m`, swap limit 512m.
- DB pool 5 + 5 overflow per worker.
- Upload limit 10 MiB by default, streamed in chunks; throttled at 20 per minute
  per client address.
- Login and registration throttled at 10 per minute per client address.
- Azure OCR disabled by default; when enabled, concurrency 2 and a 20 MiB file cap.
- Video media never touches the VPS: browsers connect to LiveKit Cloud directly.
  The harness static page is tiny; no extra container or port is added.
- Background concurrency 2; no durable queue yet.
- Logs are JSON to stdout, Docker log rotation 10 MiB × 3.
- No OCR, embeddings or media processing on the VPS.
