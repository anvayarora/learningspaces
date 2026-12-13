# Existing Infrastructure

This document records the provisioned environment. **Nothing here may be
recreated, resized, deleted or modified without explicit human approval.** It is
context for code and deployment proposals, not an instruction to change Azure.

## 1. GitHub

- Repository: `anvayarora/learnspaces` (private).
- Main branch: `main`.
- Local folder: `~/Documents/learnspaces` (macOS).
- Coding agents: Freebuff and Codex.
- The human developer commits and pushes. Agents work locally.

## 2. Azure VPS

- Provider: Microsoft Azure, Azure for Students (USD 100 initial credit).
- Region: Indonesia Central.
- Resource group: `learning-platform-rg`.
- VM: `learning-vm-01`.
- Public IP: `70.153.82.175`.
- Size: `Standard_B2ats_v2`, x86-64, Ubuntu 24.04 LTS.
- 2 vCPUs, about **887 MiB usable RAM**, 2 GiB swap, 32 GiB OS disk.
- SSH user: `azureuser`.
- Installed: Docker, Docker Compose, Git, Nginx, UFW, PostgreSQL client,
  Certbot.
- Installed by us so far: `learning-redis` container only.

The memory limit drives the whole deployment: one API worker, small pools,
bounded jobs, no local inference or media processing. Watch swap use.

## 3. Domain and TLS

- Domain: `annode.tech`; HTTPS at `https://annode.tech`.
- DNS A record: `70.153.82.175`.
- Reverse proxy: Nginx; TLS: Let's Encrypt; renewal configured and tested.
- Existing site file: `/etc/nginx/sites-available/learning-platform`.
- Ports: 80 (redirects to HTTPS), 443, 22 (to be restricted through Azure NSG).
- The domain currently returns a plain-text infrastructure readiness response.
- The application proxy is **not** configured yet. A proposed configuration is in
  `deployment/nginx/learning-platform.conf`; do not apply it.

## 4. PostgreSQL

- Azure Database for PostgreSQL Flexible Server, name `learning-pg-01`.
- Host: `learning-pg-01.postgres.database.azure.com` (always use the hostname,
  never the private IP).
- Version 18.7 at provisioning, compute `Standard_B1ms`, 1 vCore, 2 GB RAM,
  32 GiB storage.
- Private VNet integration; resolved private IP `172.16.1.4`.
- TLS verified (TLS 1.3). Administrator `annodeadmin`; authentication from the VPS
  was verified.
- Planned application database: `learnspaces`.
- Planned runtime role: `learnspaces_app`.
- The database, restricted role and application schema are **not created yet**.
  Scripts and instructions are in `deployment/sql/`.
- The admin account must not be used by the application.

Production connection rules:

- `sslmode=verify-full` equivalent: `DATABASE_SSL_MODE=verify-full`.
- Provide `DATABASE_CA_CERT_PATH` with the Azure CA bundle (or the system trust
  store) on the VPS.
- Use `postgresql+asyncpg://` URLs only.

Local development:

- The Azure database is private and unreachable from the Mac.
- Do not weaken Azure networking for local development.
- Use a local PostgreSQL container from `compose.dev.yaml` (PostgreSQL 18 image)
  when Docker is available. On the current Mac, Docker is absent, so local checks
  are database-independent unit tests.

## 5. Redis

- Existing container: `learning-redis`.
- Image: `redis:7-alpine`; host binding `127.0.0.1:6379`.
- Volume: `learning-redis-data`; append-only persistence enabled.
- `maxmemory` 128 MiB, container memory limit 256 MiB, policy `noeviction`.
- PING/PONG verified.
- Do not create a replacement or duplicate production Redis.

**Networking constraint:** `127.0.0.1:6379` inside the API container is not the
host Redis. Proposed approach (needs human approval before applying):

```bash
# One-time on the VPS, with approval:
docker network create learnspaces-net
docker network connect learnspaces-net learning-redis
# Verify:
docker inspect learning-redis --format '{{json .NetworkSettings.Networks}}'
```

Then attach the API service to the external `learnspaces-net` network (already in
`compose.yaml`) and use:

```text
REDIS_URL=redis://learning-redis:6379/0
```

Consequences to accept explicitly:

- Connecting the existing container changes its networks but keeps its config,
  data volume and restart policy. Do not recreate it.
- Since Redis is already published on host loopback, keep that publish or remove
  it deliberately; do not also publish it on a public interface.
- Redis authentication is not enabled today. Adding a password or ACL requires a
  documented, approved change and a restart. Until then the private Docker network
  is the isolation boundary.
- Application writes must assume Redis can be full (`noeviction`): handle OOM
  explicitly (implemented as `redis_memory_exhausted`).

## 6. Persistent file storage

- Directories: `/opt/learning-platform/data/uploads`, `.../ocr`, `.../materials`.
- Owned by `azureuser`, restrictive permissions.
- Mounted into the API container as bind mounts; `STORAGE_ROOT=/data`.
- The container runs as UID/GID 10001. Access must be granted without making
  directories world-writable, for example (proposed, needs approval):

```bash
sudo groupadd --system --gid 10001 learnspaces
sudo usermod -aG learnspaces azureuser
sudo chgrp -R learnspaces /opt/learning-platform/data
sudo chmod 2770 /opt/learning-platform/data/{uploads,ocr,materials}
```

Confirm the runtime UID and test writes from inside the container before enabling
deployment. Never store persistent student files in the container filesystem.

## 7. Deployment

- VPS repository: `/opt/learning-platform/app`.
- Config directory: `/opt/learning-platform/config`.
- Planned env file: `/opt/learning-platform/config/app.env` (outside Git).
- Compose project name: `learnspaces`.
- Existing sync script: `/usr/local/bin/learnspaces-deploy`.
- Existing systemd service/timer: `learnspaces-deploy.service` /
  `learnspaces-deploy.timer`, which pull GitHub `main` about every 60 seconds.
- Sync was tested with a committed test file.
- **Important:** the current script only syncs code. It does not build, migrate,
  restart or health-check the application. Do not treat a successful sync as a
  deployment.

Proposed deployment contract: `docs/DEPLOYMENT.md`, scripts in `deployment/`.

## 8. What is verified, and what is not

Verified by the human developer before this batch:

- VPS access, installed tooling, TLS, renewal, existing Nginx site.
- PostgreSQL administrator connectivity from the VPS, private networking, TLS.
- Redis container connectivity and settings.
- GitHub-to-VPS sync.

Not verified yet:

- Application database, roles, schema and least-privilege access.
- Application access to the Azure database with `verify-full`.
- API → Redis connectivity across Docker networks.
- Container write access to the persistent data directories.
- LiveKit, Groq and Azure Document Intelligence credentials and calls.
- Any application deployment, health check or migration on the VPS.
