"""PostgreSQL integration: draft assessment, approval, attempt and intervention."""

from __future__ import annotations

import asyncio

import pytest

from tests.integration.conftest import auth, create_user, login, register_org

pytestmark = pytest.mark.integration


async def _classroom_with_student(api):
    admin = await register_org(api, "Flows School")
    admin_token = admin["access_token"]
    student = await create_user(
        api, admin_token, email="student@flows.example.com", role="student", name="Student"
    )
    classroom = await api.post(
        "/api/v1/classrooms",
        headers=auth(admin_token),
        json={"name": "Tense work"},
    )
    classroom_id = classroom.json()["id"]
    await api.post(
        f"/api/v1/classrooms/{classroom_id}/students",
        headers=auth(admin_token),
        json={"user_id": student["id"]},
    )
    student_token = await login(api, student["email"])
    return admin_token, student, student_token, classroom_id


async def test_assessment_stays_draft_until_approved(api, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    admin_token, student, student_token, classroom_id = await _classroom_with_student(api)

    generated = await api.post(
        "/api/v1/assessments/generate",
        headers=auth(admin_token),
        json={"classroom_id": classroom_id, "topic": "Past tense", "question_count": 2},
    )
    assert generated.status_code == 201, generated.text
    assessment = generated.json()
    assert assessment["status"] == "draft"
    assert assessment["ai_generated"] is True
    assert len(assessment["questions"]) == 2

    # Students cannot see a draft, and cannot answer it.
    listing = await api.get(
        f"/api/v1/classrooms/{classroom_id}/assessments",
        headers=auth(student_token),
    )
    assert listing.status_code == 200
    assert listing.json() == []
    hidden = await api.get(f"/api/v1/assessments/{assessment['id']}", headers=auth(student_token))
    assert hidden.status_code == 404

    pending = await api.get("/api/v1/approvals", headers=auth(admin_token))
    assert pending.status_code == 200
    assert any(item["target_id"] == assessment["id"] for item in pending.json())

    # Editing approved content invalidates the approval.
    approved = await api.post(
        f"/api/v1/assessments/{assessment['id']}/approve",
        headers=auth(admin_token),
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    edited = await api.patch(
        f"/api/v1/assessments/{assessment['id']}",
        headers=auth(admin_token),
        json={"title": "Edited title"},
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "draft"
    assert edited.json()["approved_version"] is None

    # Distribution requires a fresh approval.
    premature = await api.post(
        f"/api/v1/assessments/{assessment['id']}/distribute",
        headers=auth(admin_token),
    )
    assert premature.status_code == 409

    await api.post(
        f"/api/v1/assessments/{assessment['id']}/approve",
        headers=auth(admin_token),
    )
    distributed = await api.post(
        f"/api/v1/assessments/{assessment['id']}/distribute",
        headers=auth(admin_token),
    )
    assert distributed.status_code == 200
    assert distributed.json()["status"] == "distributed"

    attempt = await api.post(
        f"/api/v1/assessments/{assessment['id']}/attempts",
        headers=auth(student_token),
    )
    assert attempt.status_code == 201, attempt.text
    attempt_id = attempt.json()["id"]

    questions = (
        await api.get(f"/api/v1/assessments/{assessment['id']}", headers=auth(student_token))
    ).json()["questions"]
    answers = [
        {
            "question_id": question["id"],
            # Deliberately wrong to trigger gap analysis.
            "response": "wrong answer",
        }
        for question in questions
    ]
    submitted = await api.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=auth(student_token),
        json={"answers": answers},
    )
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["attempt"]["status"] == "submitted"
    assert body["attempt"]["score"] == 0.0
    assert len(body["answers"]) == 2
    assert all(answer["ai_generated_evaluation"] for answer in body["answers"])
    assert body["gaps"]
    assert all(gap["ai_generated"] for gap in body["gaps"])
    assert body["interventions"]
    assert all(item["requires_teacher_approval"] for item in body["interventions"])

    # Repeated submission must not duplicate answers or gaps.
    again = await api.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=auth(student_token),
        json={"answers": answers},
    )
    assert again.status_code == 200
    assert len(again.json()["answers"]) == 2
    assert len(again.json()["gaps"]) == len(body["gaps"])

    # Interventions need explicit teacher approval before delivery.
    interventions = await api.get(
        f"/api/v1/classrooms/{classroom_id}/interventions",
        headers=auth(admin_token),
    )
    intervention = interventions.json()[0]
    delivered_early = await api.post(
        f"/api/v1/interventions/{intervention['id']}/deliver",
        headers=auth(admin_token),
    )
    assert delivered_early.status_code == 409

    approved_intervention = await api.post(
        f"/api/v1/interventions/{intervention['id']}/approve",
        headers=auth(admin_token),
    )
    assert approved_intervention.status_code == 200
    assert approved_intervention.json()["status"] == "approved"

    delivered = await api.post(
        f"/api/v1/interventions/{intervention['id']}/deliver",
        headers=auth(admin_token),
    )
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "delivered"

    events = await api.get(
        f"/api/v1/classrooms/{classroom_id}/telemetry", headers=auth(admin_token)
    )
    assert events.status_code == 200
    event_types = {event["event_type"] for event in events.json()}
    assert "assessment.submitted" in event_types
    assert "intervention.delivered" in event_types


async def test_concurrent_attempt_start_returns_one_attempt(api):
    admin_token, _, student_token, classroom_id = await _classroom_with_student(api)
    generated = await api.post(
        "/api/v1/assessments/generate",
        headers=auth(admin_token),
        json={"classroom_id": classroom_id, "topic": "Past tense", "question_count": 1},
    )
    assessment_id = generated.json()["id"]
    await api.post(
        f"/api/v1/assessments/{assessment_id}/approve", headers=auth(admin_token)
    )
    await api.post(
        f"/api/v1/assessments/{assessment_id}/distribute", headers=auth(admin_token)
    )

    async def start():
        return await api.post(
            f"/api/v1/assessments/{assessment_id}/attempts",
            headers=auth(student_token),
        )

    first, second = await asyncio.gather(start(), start())
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]


async def test_teacher_correction_updates_attempt_total(api):
    admin_token, _, student_token, classroom_id = await _classroom_with_student(api)
    generated = await api.post(
        "/api/v1/assessments/generate",
        headers=auth(admin_token),
        json={"classroom_id": classroom_id, "topic": "Past tense", "question_count": 2},
    )
    assessment_id = generated.json()["id"]
    await api.post(
        f"/api/v1/assessments/{assessment_id}/approve", headers=auth(admin_token)
    )
    await api.post(
        f"/api/v1/assessments/{assessment_id}/distribute", headers=auth(admin_token)
    )
    attempt = await api.post(
        f"/api/v1/assessments/{assessment_id}/attempts", headers=auth(student_token)
    )
    attempt_id = attempt.json()["id"]
    questions = (
        await api.get(
            f"/api/v1/assessments/{assessment_id}", headers=auth(student_token)
        )
    ).json()["questions"]
    submitted = await api.post(
        f"/api/v1/attempts/{attempt_id}/submit",
        headers=auth(student_token),
        json={"answers": [{"question_id": q["id"], "response": "wrong"} for q in questions]},
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["attempt"]["score"] == 0.0

    for answer in submitted.json()["answers"]:
        corrected = await api.post(
            f"/api/v1/answers/{answer['id']}/correct",
            headers=auth(admin_token),
            json={"is_correct": True, "awarded_points": 1.0, "feedback": "Good"},
        )
        assert corrected.status_code == 200, corrected.text

    result = await api.get(f"/api/v1/attempts/{attempt_id}", headers=auth(admin_token))
    body = result.json()
    expected = sum(answer["awarded_points"] or 0 for answer in body["answers"])
    assert expected == 2.0
    assert body["attempt"]["score"] == expected


async def test_lesson_plan_edit_invalidates_approval(api):
    monkeypatch = None  # noqa: F841 - keep the test signature simple
    admin_token, _, _, classroom_id = await _classroom_with_student(api)
    generated = await api.post(
        "/api/v1/lesson-plans/generate",
        headers=auth(admin_token),
        json={"classroom_id": classroom_id, "topic": "Present perfect"},
    )
    assert generated.status_code == 201, generated.text
    plan_id = generated.json()["id"]

    approved = await api.post(f"/api/v1/lesson-plans/{plan_id}/approve", headers=auth(admin_token))
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    edited = await api.patch(
        f"/api/v1/lesson-plans/{plan_id}",
        headers=auth(admin_token),
        json={"summary": "Changed summary"},
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "draft"
    assert edited.json()["approved_version"] is None
