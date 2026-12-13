"""Guards for the deployment contract: explicit LiveKit injection, no secrets."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "compose.yaml"
TEMPLATES = (
    ROOT / ".env.example",
    ROOT / "deployment" / "config" / "app.env.example",
)
LIVEKIT_KEYS = ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")


def test_compose_injects_livekit_variables_explicitly():
    text = COMPOSE.read_text()
    assert "environment:" in text
    for key in LIVEKIT_KEYS:
        # The value comes from Compose interpolation, which the deploy script
        # feeds from app.env. It is not left only to env_file.
        assert f"{key}: ${{{key}:-" in text, key
    assert "LIVEKIT_TOKEN_TTL_SECONDS" in text


def test_deploy_scripts_feed_compose_interpolation():
    for name in ("deploy-app.sh", "rollback.sh"):
        text = (ROOT / "deployment" / "scripts" / name).read_text()
        assert '--env-file "$ENV_FILE"' in text, name


def test_repository_templates_hold_only_empty_placeholders():
    for template in TEMPLATES:
        for line in template.read_text().splitlines():
            for key in LIVEKIT_KEYS:
                if line.startswith(f"{key}="):
                    assert line.split("=", 1)[1].strip() == "", (template, key)


def test_compose_does_not_contain_credential_values():
    text = COMPOSE.read_text()
    lower = text.lower()
    assert "apikey" not in lower.replace("livekit_api_key", "")
    assert "lk_" not in lower
    assert "wss://" not in lower
