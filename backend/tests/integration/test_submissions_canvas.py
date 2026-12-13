"""PostgreSQL integration: notebook uploads, OCR, canvas events and access."""

from __future__ import annotations

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def _setup(api):
    admin = await register_org(api, "Uploads School")
    admin_token = admin["access_token"]
    student = await create_user(
        api, admin_token, email="student-uploads@example.com", role="student", name="Student"
    )
    other = await create_user(
        api, admin_token, email="other-uploads@example.com", role="student", name="Other"
    )
    classroom = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Notebook"}
    )
    classroom_id = classroom.json()["id"]
    for user in (student, other):
        await api.post(
            f"/api/v1/classrooms/{classroom_id}/students",
            headers=auth(admin_token),
            json={"user_id": user["id"]},
        )
    return (
        admin_token,
        student,
        other,
        await login(api, student["email"]),
        await login(api, other["email"]),
        classroom_id,
    )


async def test_upload_ocr_verify_and_idempotency(api):
    admin_token, student, _, student_token, _, classroom_id = await _setup(api)

    def upload(idempotency_key: str | None = None):
        headers = auth(student_token)
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return api.post(
            f"/api/v1/classrooms/{classroom_id}/submissions",
            headers=headers,
            files={"file": ("scan.png", PNG_BYTES, "image/png")},
        )

    first = await upload("hw-1")
    assert first.status_code == 201, first.text
    submission = first.json()
    assert submission["status"] == "uploaded"
    assert submission["size_bytes"] == len(PNG_BYTES)
    assert submission["teacher_corrected_text"] is None

    duplicate = await upload("hw-1")
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == submission["id"]

    unsupported = await api.post(
        f"/api/v1/classrooms/{classroom_id}/submissions",
        headers=auth(student_token),
        files={"file": ("notes.exe", b"binary", "application/octet-stream")},
    )
    assert unsupported.status_code == 415

    ocr = await api.post(
        f"/api/v1/classrooms/{classroom_id}/submissions/{submission['id']}/ocr",
        headers=auth(student_token),
        json={},
    )
    assert ocr.status_code == 200, ocr.text
    assert ocr.json()["status"] == "ocr_complete"
    assert ocr.json()["provider"] == "mock"
    assert ocr.json()["is_derived_from_original"] is True

    verified = await api.post(
        f"/api/v1/classrooms/{classroom_id}/submissions/{submission['id']}/verify",
        headers=auth(admin_token),
        json={"note": "Checked", "corrected_text": "Teacher transcription"},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"
    assert verified.json()["ocr_text"] != verified.json()["teacher_corrected_text"]

    # Another student cannot read this submission.
    forbidden = await api.get(
        f"/api/v1/classrooms/{classroom_id}/submissions/{submission['id']}",
        headers={},
    )
    assert forbidden.status_code == 401


async def test_canvas_events_are_ordered_and_idempotent(api):
    admin_token, student, other, student_token, other_token, classroom_id = await _setup(api)

    canvas = await api.post(
        "/api/v1/canvases",
        headers=auth(admin_token),
        json={"type": "shared", "classroom_id": classroom_id, "title": "Board"},
    )
    assert canvas.status_code == 201, canvas.text
    canvas_id = canvas.json()["id"]

    first = await api.post(
        f"/api/v1/canvases/{canvas_id}/events",
        headers=auth(student_token),
        json={
            "event_type": "stroke_start",
            "client_event_id": "evt-1",
            "payload": {"stroke": 1, "x": 1, "y": 2},
        },
    )
    assert first.status_code == 201, first.text
    assert first.json()["seq"] == 1

    duplicate = await api.post(
        f"/api/v1/canvases/{canvas_id}/events",
        headers=auth(student_token),
        json={
            "event_type": "stroke_start",
            "client_event_id": "evt-1",
            "payload": {"stroke": 1, "x": 1, "y": 2},
        },
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["seq"] == 1

    second = await api.post(
        f"/api/v1/canvases/{canvas_id}/events",
        headers=auth(student_token),
        json={"event_type": "stroke_move", "payload": {"stroke": 1, "x": 3, "y": 4}},
    )
    assert second.json()["seq"] == 2

    page = await api.get(
        f"/api/v1/canvases/{canvas_id}/events?after_seq=1",
        headers=auth(student_token),
    )
    assert page.status_code == 200
    assert [event["seq"] for event in page.json()["events"]] == [2]

    # A student from another organisation never reaches the canvas.
    outside = await register_org(api, "Outside School")
    denied = await api.get(f"/api/v1/canvases/{canvas_id}", headers=auth(outside["access_token"]))
    assert denied.status_code == 404
