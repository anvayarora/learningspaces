#!/usr/bin/env bash
# PROPOSED rollback to the previously deployed image.
# Does not reverse database migrations. Reverting a migration is a separate,
# reviewed action with a backup.
set -euo pipefail

CONFIG_DIR="${CONFIG_DIR:-/opt/learning-platform/config}"
ENV_FILE="${ENV_FILE:-$CONFIG_DIR/app.env}"
PROJECT_NAME="${PROJECT_NAME:-learnspaces}"
APP_DIR="${APP_DIR:-/opt/learning-platform/app}"
HEALTH_URL="http://127.0.0.1:8000/ready"
PREVIOUS_FILE="$CONFIG_DIR/previous_image"
STATE_FILE="$CONFIG_DIR/current_image"
CA_CERT_FILE="${CA_CERT_FILE:-$CONFIG_DIR/azure-postgres-ca.pem}"

[ -f "$PREVIOUS_FILE" ] || { echo "no previous image recorded" >&2; exit 1; }
PREVIOUS="$(cat "$PREVIOUS_FILE")"
cd "$APP_DIR"

echo "[rollback] starting $PREVIOUS"
LEARNSPACES_IMAGE="$PREVIOUS" \
LEARNSPACES_ENV_FILE="$ENV_FILE" \
LEARNSPACES_CA_CERT="$CA_CERT_FILE" \
    docker compose --project-name "$PROJECT_NAME" \
        --env-file "$ENV_FILE" -f compose.yaml up -d api

for _ in $(seq 1 12); do
    if curl --fail --silent --max-time 3 "$HEALTH_URL" >/dev/null; then
        echo "[rollback] $PREVIOUS is ready"
        if [ -f "$STATE_FILE" ]; then
            cp "$STATE_FILE" "$PREVIOUS_FILE"
        fi
        printf '%s\n' "$PREVIOUS" > "$STATE_FILE"
        exit 0
    fi
    sleep 5
done

echo "[rollback] previous image did not become ready" >&2
exit 1
