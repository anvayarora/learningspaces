"""PostgreSQL integration: authentication, RBAC and tenant isolation."""

from __future__ import annotations

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration


async def test_registration_creates_organisation_admin_and_token(api):
    body = await register_org(api, "Alpha Academy")
    assert body["user"]["role"] == "admin"
    assert body["organisation"]["slug"] == "alpha-academy"
    assert body["access_token"]

    me = await api.get("/api/v1/auth/me", headers=auth(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == body["user"]["email"]


async def test_role_escalation_is_blocked(api):
    admin = await register_org(api, "Beta School")
    teacher = await create_user(
        api,
        admin["access_token"],
        email="teacher-beta@example.com",
        role="teacher",
    )
    teacher_token = await login(api, teacher["email"])

    response = await api.post(
        "/api/v1/users",
        headers=auth(teacher_token),
        json={
            "full_name": "New Admin",
            "email": "sneaky-admin-beta@example.com",
            "password": "strong-password-123",
            "role": "admin",
        },
    )
    assert response.status_code == 403

    student = await create_user(
        api,
        admin["access_token"],
        email="student-beta@example.com",
        role="student",
    )
    student_token = await login(api, student["email"])
    response = await api.get("/api/v1/classrooms", headers=auth(student_token))
    assert response.status_code == 200
    assert response.json() == []

    response = await api.post(
        "/api/v1/classrooms",
        headers=auth(student_token),
        json={"name": "Student classroom"},
    )
    assert response.status_code == 403


async def test_cross_tenant_classroom_access_is_rejected(api):
    first = await register_org(api, "Gamma School")
    classroom = await api.post(
        "/api/v1/classrooms",
        headers=auth(first["access_token"]),
        json={"name": "Gamma English"},
    )
    assert classroom.status_code == 201
    classroom_id = classroom.json()["id"]

    second = await register_org(api, "Delta School")
    response = await api.get(
        f"/api/v1/classrooms/{classroom_id}",
        headers=auth(second["access_token"]),
    )
    assert response.status_code == 404

    response = await api.post(
        f"/api/v1/classrooms/{classroom_id}/join",
        headers=auth(second["access_token"]),
    )
    assert response.status_code == 404


async def test_duplicate_email_is_rejected(api):
    admin = await register_org(api, "Epsilon School")
    response = await api.post(
        "/api/v1/users",
        headers=auth(admin["access_token"]),
        json={
            "full_name": "Copy",
            "email": admin["user"]["email"],
            "password": "strong-password-123",
            "role": "student",
        },
    )
    assert response.status_code == 409
