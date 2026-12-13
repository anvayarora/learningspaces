#!/usr/bin/env bash
# PROPOSED health-checked application deployment.
#
# Do not enable automatic execution until a human has approved it and the
# scaffold has passed validation on the VPS.
#
# Contract:
#   1. fast-forward the existing checkout to origin/main
#   2. build an image tagged with the commit
#   3. run Alembic migrations as a separate container
#   4. start the new image and wait for /ready
#   5. roll back to the previous image if readiness fails
#
# Migrations are never reversed automatically. A failed migration leaves the
# previous container untouched only if it fails before the container restart.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/learning-platform/app}"
CONFIG_DIR="${CONFIG_DIR:-/opt/learning-platform/config}"
ENV_FILE="${ENV_FILE:-$CONFIG_DIR/app.env}"
MIGRATION_ENV_FILE="${MIGRATION_ENV_FILE:-$CONFIG_DIR/migration.env}"
PROJECT_NAME="${PROJECT_NAME:-learnspaces}"
HEALTH_URL="http://127.0.0.1:8000/ready"
STATE_FILE="$CONFIG_DIR/current_image"
PREVIOUS_FILE="$CONFIG_DIR/previous_image"
# Host path of the Azure PostgreSQL CA bundle. It is mounted into the migration
# container at the in-container path used by DATABASE_CA_CERT_PATH.
CA_CERT_FILE="${CA_CERT_FILE:-$CONFIG_DIR/azure-postgres-ca.pem}"
CA_CERT_CONTAINER_PATH="/etc/learnspaces/azure-postgres-ca.pem"

log() { printf '[deploy] %s\n' "$*"; }
fail() { printf '[deploy] ERROR: %s\n' "$*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || fail "environment file not found: $ENV_FILE"
[ -f "$MIGRATION_ENV_FILE" ] || fail "migration environment file not found: $MIGRATION_ENV_FILE"
command -v docker >/dev/null || fail "docker is not available"
command -v git >/dev/null || fail "git is not available"

# LiveKit values are injected into the container by compose.yaml. Warn without
# printing values when they are absent; the API stays up but video is disabled.
livekit_missing=""
for key in LIVEKIT_URL LIVEKIT_API_KEY LIVEKIT_API_SECRET; do
    value="$(sed -n "s/^$key=//p" "$ENV_FILE" | tail -1)"
    [ -n "$value" ] || livekit_missing="$livekit_missing $key"
done
[ -z "$livekit_missing" ] || log "WARNING: video disabled; missing:$livekit_missing"

cd "$APP_DIR"

log "fetching origin/main"
git fetch --quiet origin main
git merge --ff-only --quiet origin/main
SHA="$(git rev-parse --short HEAD)"
IMAGE="learnspaces-api:$SHA"
log "deploying commit $SHA"

log "building $IMAGE for linux/amd64"
docker build --platform linux/amd64 -t "$IMAGE" .

log "running migrations"
[ -f "$CA_CERT_FILE" ] || fail "database CA bundle not found: $CA_CERT_FILE"
if ! docker run --rm \
    --env-file "$MIGRATION_ENV_FILE" \
    -v "$CA_CERT_FILE:$CA_CERT_CONTAINER_PATH:ro" \
    "$IMAGE" alembic upgrade head; then
    fail "migrations failed; the running container was not replaced"
fi

PREVIOUS=""
if [ -f "$STATE_FILE" ]; then
    PREVIOUS="$(cat "$STATE_FILE")"
fi

compose() {
    # The second --env-file is for Compose interpolation. compose.yaml injects
    # the LiveKit variables into the container explicitly from these values.
    docker compose --project-name "$PROJECT_NAME" \
        --env-file "$ENV_FILE" -f compose.yaml "$@"
}

start_image() {
    local image="$1"
    LEARNSPACES_IMAGE="$image" \
    LEARNSPACES_ENV_FILE="$ENV_FILE" \
    LEARNSPACES_CA_CERT="$CA_CERT_FILE" \
        compose up -d api
}

log "starting $IMAGE"
start_image "$IMAGE"

ready=""
for _ in $(seq 1 12); do
    if curl --fail --silent --show-error --max-time 3 "$HEALTH_URL" >/dev/null; then
        ready="yes"
        break
    fi
    sleep 5
done

if [ -z "$ready" ]; then
    log "readiness check failed"
    docker logs --tail 100 "$(compose ps -q api)" || true
    if [ -n "$PREVIOUS" ]; then
        log "rolling back to $PREVIOUS"
        start_image "$PREVIOUS"
        for _ in $(seq 1 12); do
            if curl --fail --silent --max-time 3 "$HEALTH_URL" >/dev/null; then
                log "rollback is ready; deployment failed"
                exit 1
            fi
            sleep 5
        done
        fail "rollback did not become ready"
    fi
    fail "new image did not become ready and there is no previous image"
fi

if [ -n "$PREVIOUS" ]; then
    printf '%s\n' "$PREVIOUS" > "$PREVIOUS_FILE"
fi
printf '%s\n' "$IMAGE" > "$STATE_FILE"
log "deployment of $SHA succeeded"
