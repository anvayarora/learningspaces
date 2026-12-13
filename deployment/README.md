# Deployment proposals

Nothing here has been applied. A human must review and approve every step.

| File | Purpose |
| --- | --- |
| `config/app.env.example` | runtime-only environment template for `/opt/learning-platform/config/app.env` |
| `config/migration.env.example` | one-shot Alembic environment template; never passed to the API |
| `sql/001_create_database.sql` | create the `learnspaces` database |
| `sql/002_create_roles.sql` | cluster-wide runtime, migrator and test-only roles with scoped grants |
| `nginx/learning-platform.conf` | proposed reverse proxy incl. WebSocket upgrade |
| `scripts/deploy-app.sh` | pull → build → migrate → start → readiness → rollback |
| `scripts/rollback.sh` | start the previous image |
| `systemd/learnspaces-app.service` | optional unit for the deploy script |

Read `docs/DEPLOYMENT.md` for the full contract, prerequisites and checklist.

Key points:

- Existing infrastructure is left untouched by these files.
- The current GitHub sync is not a deployment.
- Migrations run separately, as `learnspaces_migrator`, with only
  `migration.env` and the CA bundle mounted at `/etc/learnspaces/azure-postgres-ca.pem`.
- The API runs as `learnspaces_app` (DML only) and is bound to `127.0.0.1:8000`.
- `compose.yaml` mounts the host CA file read-only into the API container and
  injects `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` explicitly.
  Scripts pass `--env-file` for Compose interpolation; real values stay in
  `/opt/learning-platform/config/app.env` only.
- Redis must join `learnspaces-net` before the API can reach it.
- `001_create_database.sql` creates `learnspaces` and `learnspaces_test`;
  `002_create_roles.sql` creates the cluster-wide roles once and scopes the
  test-only role to the test database.
- Do not enable automatic deployment until validation passes on Azure.
- See `docs/BATCH_A_FIX_REPORT.md` for the exact manual command sequence.
