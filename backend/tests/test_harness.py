from __future__ import annotations

from pathlib import Path

from app.core.config import Settings, get_settings
from app.main import app

HARNESS = Path(__file__).resolve().parents[2] / "test-harness"


def _settings(directory, enabled: bool) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://u:p@h/db",
        test_harness_enabled=enabled,
        test_harness_dir=directory,
    )


def test_harness_is_disabled_by_default(client):
    response = client.get("/test/classroom")
    assert response.status_code == 404


def test_harness_serves_page_only_when_enabled(client, tmp_path):
    (tmp_path / "classroom.html").write_text("<html>harness</html>")
    (tmp_path / "index.html").write_text("<html>index</html>")
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path, True)
    try:
        page = client.get("/test/classroom")
        assert page.status_code == 200
        assert "harness" in page.text
        assert page.headers["cache-control"] == "no-store"
        assert client.get("/test/").status_code == 200
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_harness_missing_file_is_404(client, tmp_path):
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path, True)
    try:
        assert client.get("/test/classroom").status_code == 404
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_harness_pages_are_not_in_openapi(client):
    spec = client.get("/openapi.json").json()
    assert "/test/classroom" not in spec["paths"]
    assert "/test/vendor/{name}" not in spec["paths"]


def test_vendor_bundle_is_served_locally_and_gated(client, tmp_path):
    vendor = tmp_path / "vendor"
    vendor.mkdir()
    (vendor / "livekit-client.umd.min.js").write_text("window.LivekitClient={};", "utf-8")
    (vendor / "VERSION.txt").write_text("livekit-client 2.26.3\n")
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path, True)
    try:
        bundle = client.get("/test/vendor/livekit-client.umd.min.js")
        assert bundle.status_code == 200
        assert "javascript" in bundle.headers["content-type"]
        assert bundle.headers["cache-control"] == "no-store"
        assert client.get("/test/vendor/VERSION.txt").status_code == 200
        # Arbitrary files and traversal are not served.
        assert client.get("/test/vendor/../classroom.html").status_code == 404
        assert client.get("/test/vendor/classroom.html").status_code == 404
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_vendor_bundle_requires_enabled_harness(client, tmp_path):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "VERSION.txt").write_text("x")
    app.dependency_overrides[get_settings] = lambda: _settings(tmp_path, False)
    try:
        assert client.get("/test/vendor/VERSION.txt").status_code == 404
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_harness_uses_bundled_sdk_and_never_stores_tokens():
    html = (HARNESS / "classroom.html").read_text()
    assert "/test/vendor/livekit-client.umd.min.js" in html
    assert "cdn.jsdelivr.net" not in html
    assert "localStorage" not in html
    assert "sessionStorage" not in html
    assert "state.token" in html  # in-memory login token only
    # The reconnect paths are terminal once a session has ended.
    assert "endedSessionId" in html
    assert "Reconnecting is not allowed" in html


def test_student_session_controls_are_independent_of_teacher_tools():
    html = (HARNESS / "classroom.html").read_text()
    student_panel = html.split('id="student-session-panel"', 1)[1].split(
        'id="teacher-panel"', 1
    )[0]
    assert 'id="student-session-list"' in student_panel
    assert 'id="student-session-state"' in student_panel
    assert '"Join Class"' in html
    assert "startSessionPolling" in html
    assert "classroom.session_started" in html
    assert "classroom.session_ended" in html
    assert "history.replaceState" in html
    assert "setCameraEnabled(on)" in html
    assert "setMicrophoneEnabled(on)" in html


def test_classroom_video_tiles_hide_placeholders_and_keep_sources_separate():
    html = (HARNESS / "classroom.html").read_text()
    assert ".tile .placeholder[hidden] { display: none; }" in html
    assert '.grid[data-count="2"]' in html
    assert '.grid[data-count="3"]' in html
    assert '.grid[data-count="5"]' in html
    assert 'video[data-source="${CSS.escape(source)}"]' in html
    assert 'audio[data-track-sid="${CSS.escape(track.sid || source)}"]' in html
    assert 'LK.Track.Source.ScreenShare' in html
    assert "media.muted = local;" in html
    assert "track.detach(media).forEach" not in html


def test_diagnostics_report_has_no_token_material():
    html = (HARNESS / "classroom.html").read_text()
    report = html.split("const report = {", 1)[1].split("const text = JSON.stringify(report", 1)[0]
    assert "token" not in report.lower()
    assert "classroom.id" not in report
    assert "email" not in report.lower()
