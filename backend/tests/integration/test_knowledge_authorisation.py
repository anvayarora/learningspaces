"""PostgreSQL integration: knowledge upload scope and tenancy authorisation."""

from __future__ import annotations

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration

TEXT_BYTES = b"Past tense notes for the classroom."


def _upload(api, token, **data):
    return api.post(
        "/api/v1/knowledge/documents",
        headers=auth(token),
        files={"file": ("notes.txt", TEXT_BYTES, "text/plain")},
        data=data,
    )


async def _school(api, name: str):
    admin = await register_org(api, name)
    admin_token = admin["access_token"]
    teacher = await create_user(
        api, admin_token, email=f"teacher-{name.lower().replace(' ', '-')}@example.com",
        role="teacher", name="Teacher",
    )
    teacher_token = await login(api, teacher["email"])
    classroom = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": f"{name} room"}
    )
    classroom_id = classroom.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_id}/teachers",
        headers=auth(admin_token),
        json={"user_id": teacher["id"]},
    )
    return admin_token, teacher, teacher_token, classroom_id


async def test_classroom_upload_requires_management_of_that_classroom(api):
    admin_token, teacher, teacher_token, classroom_id = await _school(api, "Scoped School")

    # Another teacher in the same organisation, assigned to another classroom.
    other_teacher = await create_user(
        api, admin_token, email="other-teacher-scoped@example.com", role="teacher", name="Other"
    )
    other_classroom = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Other room"}
    )
    other_classroom_id = other_classroom.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{other_classroom_id}/teachers",
        headers=auth(admin_token),
        json={"user_id": other_teacher["id"]},
    )

    response = await _upload(
        api, teacher_token, title="Not mine", scope="classroom",
        classroom_id=other_classroom_id,
    )
    assert response.status_code == 403, response.text

    # Nothing was written or indexed for the unauthorised target.
    listing = await api.get("/api/v1/knowledge/documents", headers=auth(teacher_token))
    assert listing.status_code == 200
    assert listing.json() == []

    allowed = await _upload(
        api, teacher_token, title="Mine", scope="classroom", classroom_id=classroom_id
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["classroom_id"] == classroom_id


async def test_classroom_upload_rejects_another_tenant(api):
    _, _, teacher_token, _ = await _school(api, "Inside School")
    _, _, _, outside_classroom_id = await _school(api, "Outside School B")

    response = await _upload(
        api, teacher_token, title="Cross tenant", scope="classroom",
        classroom_id=outside_classroom_id,
    )
    assert response.status_code == 404, response.text


async def test_student_upload_requires_a_shared_classroom(api):
    admin_token, _, teacher_token, classroom_id = await _school(api, "Students School")
    student = await create_user(
        api, admin_token, email="student-students@example.com", role="student", name="Student"
    )
    await api.post(
        f"/api/v1/classrooms/{classroom_id}/students",
        headers=auth(admin_token),
        json={"user_id": student["id"]},
    )

    # A student the teacher does not share a classroom with.
    unrelated = await create_user(
        api, admin_token, email="unrelated-students@example.com", role="student", name="Other"
    )
    denied = await _upload(
        api, teacher_token, title="Personal", scope="student", student_id=unrelated["id"]
    )
    assert denied.status_code == 403, denied.text

    allowed = await _upload(
        api, teacher_token, title="Personal", scope="student", student_id=student["id"]
    )
    assert allowed.status_code == 201, allowed.text


async def test_student_upload_rejects_cross_tenant_student(api):
    _, _, teacher_token, _ = await _school(api, "Cross A")
    outside_admin, _, _, _ = await _school(api, "Cross B")
    outside_student = await create_user(
        api,
        outside_admin,
        email="outside-student-cross-b@example.com",
        role="student",
        name="Outside",
    )

    response = await _upload(
        api,
        teacher_token,
        title="Cross student",
        scope="student",
        student_id=outside_student["id"],
    )
    assert response.status_code == 404, response.text


async def test_invalid_scope_combinations_are_rejected(api):
    admin_token, _, _, classroom_id = await _school(api, "Invalid School")
    student = await create_user(
        api, admin_token, email="student-invalid@example.com", role="student", name="Student"
    )

    both = await _upload(
        api,
        admin_token,
        title="Both",
        scope="classroom",
        classroom_id=classroom_id,
        student_id=student["id"],
    )
    assert both.status_code == 422, both.text

    missing = await _upload(api, admin_token, title="Missing", scope="classroom")
    assert missing.status_code == 422, missing.text
