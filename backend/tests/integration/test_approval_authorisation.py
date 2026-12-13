"""PostgreSQL integration: approval decisions stay inside the owning classroom."""

from __future__ import annotations

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration


async def _two_teacher_classrooms(api):
    admin = await register_org(api, "Approval School")
    admin_token = admin["access_token"]

    teacher_a = await create_user(
        api, admin_token, email="teacher-a@approval.example.com", role="teacher", name="Teacher A"
    )
    teacher_b = await create_user(
        api, admin_token, email="teacher-b@approval.example.com", role="teacher", name="Teacher B"
    )
    student_b = await create_user(
        api, admin_token, email="student-b@approval.example.com", role="student", name="Student S"
    )
    teacher_a_token = await login(api, teacher_a["email"])
    teacher_b_token = await login(api, teacher_b["email"])
    student_b_token = await login(api, student_b["email"])

    classroom_a = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Room A"}
    )
    classroom_a_id = classroom_a.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_a_id}/teachers",
        headers=auth(admin_token),
        json={"user_id": teacher_a["id"]},
    )

    classroom_b = await api.post(
        "/api/v1/classrooms", headers=auth(admin_token), json={"name": "Room B"}
    )
    classroom_b_id = classroom_b.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_b_id}/teachers",
        headers=auth(admin_token),
        json={"user_id": teacher_b["id"]},
    )
    await api.post(
        f"/api/v1/classrooms/{classroom_b_id}/students",
        headers=auth(admin_token),
        json={"user_id": student_b["id"]},
    )
    return {
        "admin_token": admin_token,
        "teacher_a_token": teacher_a_token,
        "teacher_b_token": teacher_b_token,
        "student_b_token": student_b_token,
        "classroom_a_id": classroom_a_id,
        "classroom_b_id": classroom_b_id,
    }


async def _create_pending_assessment(api, ctx) -> dict:
    generated = await api.post(
        "/api/v1/assessments/generate",
        headers=auth(ctx["teacher_b_token"]),
        json={"classroom_id": ctx["classroom_b_id"], "topic": "Past tense",
              "question_count": 1},
    )
    assert generated.status_code == 201, generated.text
    pending = await api.get("/api/v1/approvals", headers=auth(ctx["teacher_b_token"]))
    approval = next(
        item for item in pending.json() if item["target_id"] == generated.json()["id"]
    )
    return {"assessment": generated.json(), "approval": approval}


async def test_other_teacher_cannot_approve_or_reject(api):
    ctx = await _two_teacher_classrooms(api)
    item = await _create_pending_assessment(api, ctx)

    approve = await api.post(
        f"/api/v1/approvals/{item['approval']['id']}/approve",
        headers=auth(ctx["teacher_a_token"]),
        json={},
    )
    assert approve.status_code == 403, approve.text

    reject = await api.post(
        f"/api/v1/approvals/{item['approval']['id']}/reject",
        headers=auth(ctx["teacher_a_token"]),
        json={"note": "Not mine"},
    )
    assert reject.status_code == 403, reject.text

    # The owning teacher can still decide.
    allowed = await api.post(
        f"/api/v1/approvals/{item['approval']['id']}/reject",
        headers=auth(ctx["teacher_b_token"]),
        json={"note": "Revise"},
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["status"] == "rejected"


async def test_other_teacher_cannot_decide_a_personalised_intervention(api):
    ctx = await _two_teacher_classrooms(api)
    item = await _create_pending_assessment(api, ctx)

    await api.post(
        f"/api/v1/assessments/{item['assessment']['id']}/approve",
        headers=auth(ctx["teacher_b_token"]),
    )
    await api.post(
        f"/api/v1/assessments/{item['assessment']['id']}/distribute",
        headers=auth(ctx["teacher_b_token"]),
    )
    attempt = await api.post(
        f"/api/v1/assessments/{item['assessment']['id']}/attempts",
        headers=auth(ctx["student_b_token"]),
    )
    questions = (
        await api.get(
            f"/api/v1/assessments/{item['assessment']['id']}",
            headers=auth(ctx["student_b_token"]),
        )
    ).json()["questions"]
    await api.post(
        f"/api/v1/attempts/{attempt.json()['id']}/submit",
        headers=auth(ctx["student_b_token"]),
        json={"answers": [{"question_id": q["id"], "response": "wrong"} for q in questions]},
    )

    queue = await api.get("/api/v1/approvals", headers=auth(ctx["teacher_b_token"]))
    interventions = [row for row in queue.json() if row["target_type"] == "intervention"]
    assert interventions, queue.text
    intervention_approval = interventions[0]

    for action in ("approve", "reject"):
        response = await api.post(
            f"/api/v1/approvals/{intervention_approval['id']}/{action}",
            headers=auth(ctx["teacher_a_token"]),
            json={},
        )
        assert response.status_code == 403, response.text
