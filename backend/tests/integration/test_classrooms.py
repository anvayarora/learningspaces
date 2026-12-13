"""PostgreSQL integration: classroom lifecycle and session transitions."""

from __future__ import annotations

import asyncio

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration


async def test_classroom_enrolment_and_session_lifecycle(api):
    admin = await register_org(api, "Lifecycle School")
    admin_token = admin["access_token"]

    teacher = await create_user(
        api, admin_token, email="teacher-lifecycle@example.com", role="teacher", name="Teacher One"
    )
    student = await create_user(
        api, admin_token, email="student-lifecycle@example.com", role="student", name="Student One"
    )

    classroom = await api.post(
        "/api/v1/classrooms",
        headers=auth(admin_token),
        json={"name": "Tenses", "subject": "English"},
    )
    assert classroom.status_code == 201, classroom.text
    classroom_id = classroom.json()["id"]

    assigned = await api.post(
        f"/api/v1/classrooms/{classroom_id}/teachers",
        headers=auth(admin_token),
        json={"user_id": teacher["id"]},
    )
    assert assigned.status_code == 200
    assert assigned.json()["role"] == "teacher"

    enrolled = await api.post(
        f"/api/v1/classrooms/{classroom_id}/students",
        headers=auth(admin_token),
        json={"user_id": student["id"]},
    )
    assert enrolled.status_code == 200
    assert enrolled.json()["role"] == "student"

    student_token = await login(api, student["email"])
    teacher_token = await login(api, teacher["email"])

    session = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions",
        headers=auth(teacher_token),
        json={"title": "Week 1", "scheduled_start": "2026-12-12T09:00:00Z"},
    )
    assert session.status_code == 201, session.text
    session_id = session.json()["id"]

    started = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/start",
        headers=auth(teacher_token),
    )
    assert started.status_code == 200
    assert started.json()["status"] == "live"

    # A second start must be rejected by the state machine.
    again = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/start",
        headers=auth(teacher_token),
    )
    assert again.status_code == 409

    join = await api.post(
        f"/api/v1/classrooms/{classroom_id}/join",
        headers=auth(student_token),
    )
    assert join.status_code == 200
    body = join.json()
    assert body["session"]["status"] == "live"
    assert body["session"]["ended_at"] is None
    # LiveKit has no credentials here, so the API must say so explicitly.
    assert body["video_available"] is False
    assert body["video"]["available"] is False

    ended = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/end",
        headers=auth(teacher_token),
    )
    assert ended.status_code == 200
    assert ended.json()["status"] == "ended"

    # Repeated termination is idempotent and retries cleanup.
    ended_again = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/end",
        headers=auth(teacher_token),
    )
    assert ended_again.status_code == 200
    assert ended_again.json()["status"] == "ended"
    # No LiveKit configuration here, so cleanup is recorded as complete.
    assert ended_again.json()["media_cleanup_status"] == "complete"

    retry = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/media-cleanup",
        headers=auth(teacher_token),
    )
    assert retry.status_code == 200
    assert retry.json()["media_cleanup_status"] == "complete"


async def test_video_token_requires_live_session_and_manages_class(api):
    admin = await register_org(api, "Video School")
    admin_token = admin["access_token"]
    student = await create_user(
        api, admin_token, email="student-video@example.com", role="student", name="Student"
    )
    classroom = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Video room"}
    )
    classroom_id = classroom.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_id}/students",
        headers=auth(admin_token),
        json={"user_id": student["id"]},
    )
    student_token = await login(api, student["email"])
    session = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions",
        headers=auth(admin_token),
        json={"title": "Video"},
    )
    session_id = session.json()["id"]

    # Not live yet: no token.
    early = await api.get(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/video-token",
        headers=auth(admin_token),
    )
    assert early.status_code == 404

    await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/start",
        headers=auth(admin_token),
    )

    # LiveKit has no credentials in CI, so the token route is unavailable.
    unavailable = await api.get(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/video-token",
        headers=auth(student_token),
    )
    assert unavailable.status_code == 503

    # Students cannot end the class.
    denied = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/end",
        headers=auth(student_token),
    )
    assert denied.status_code == 403

    ended = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/end",
        headers=auth(admin_token),
    )
    assert ended.status_code == 200
    assert ended.json()["status"] == "ended"
    assert ended.json()["media_cleanup_status"] == "complete"

    # A student cannot invoke cleanup retries.
    denied_cleanup = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/media-cleanup",
        headers=auth(student_token),
    )
    assert denied_cleanup.status_code == 403

    # New tokens are refused once termination has begun.
    after = await api.get(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/video-token",
        headers=auth(student_token),
    )
    assert after.status_code == 404

    join = await api.post(
        f"/api/v1/classrooms/{classroom_id}/join", headers=auth(student_token)
    )
    assert join.status_code == 200
    assert join.json()["video_available"] is False


async def test_video_token_rejects_another_tenant(api):
    first = await register_org(api, "Video Inside")
    classroom = await api.post(
        "/api/v1/classrooms", headers=auth(first["access_token"]), json={"name": "Private"}
    )
    classroom_id = classroom.json()["id"]
    session = await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions",
        headers=auth(first["access_token"]),
        json={"title": "Private"},
    )
    session_id = session.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/start",
        headers=auth(first["access_token"]),
    )

    outside = await register_org(api, "Video Outside")
    response = await api.get(
        f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/video-token",
        headers=auth(outside["access_token"]),
    )
    assert response.status_code == 404


async def test_concurrent_starts_leave_exactly_one_live_session(api):
    admin = await register_org(api, "Concurrent School")
    admin_token = admin["access_token"]
    classroom = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Race"}
    )
    classroom_id = classroom.json()["id"]

    session_ids = []
    room_names = set()
    for title in ("First", "Second"):
        scheduled = await api.post(
            f"/api/v1/classrooms/{classroom_id}/sessions",
            headers=auth(admin_token),
            json={"title": title},
        )
        assert scheduled.status_code == 201, scheduled.text
        session_ids.append(scheduled.json()["id"])
        room_names.add(scheduled.json()["livekit_room_name"])
    # Every session gets its own media room; an old room link cannot join a new
    # session.
    assert len(room_names) == 2

    async def start(session_id: str):
        return await api.post(
            f"/api/v1/classrooms/{classroom_id}/sessions/{session_id}/start",
            headers=auth(admin_token),
        )

    first, second = await asyncio.gather(*(start(session_id) for session_id in session_ids))
    statuses = sorted([first.status_code, second.status_code])
    assert statuses == [200, 409], (first.text, second.text)

    sessions = await api.get(
        f"/api/v1/classrooms/{classroom_id}/sessions", headers=auth(admin_token)
    )
    live = [item for item in sessions.json() if item["status"] == "live"]
    assert len(live) == 1


async def test_enrolment_rejects_users_from_another_organisation(api):
    first = await register_org(api, "Zeta School")
    classroom = await api.post(
        "/api/v1/classrooms",
        headers=auth(first["access_token"]),
        json={"name": "Shared"},
    )
    classroom_id = classroom.json()["id"]

    second = await register_org(api, "Eta School")
    outsider = await create_user(
        api,
        second["access_token"],
        email="outsider-eta@example.com",
        role="student",
    )

    response = await api.post(
        f"/api/v1/classrooms/{classroom_id}/students",
        headers=auth(first["access_token"]),
        json={"user_id": outsider["id"]},
    )
    assert response.status_code == 404
