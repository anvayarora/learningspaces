"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import (
    approvals,
    assessments,
    auth,
    canvases,
    classrooms,
    knowledge,
    lesson_plans,
    submissions,
    telemetry,
    users,
    ws,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(classrooms.router)
api_router.include_router(canvases.router)
api_router.include_router(submissions.router)
api_router.include_router(knowledge.router)
api_router.include_router(lesson_plans.router)
api_router.include_router(assessments.router)
api_router.include_router(telemetry.router)
api_router.include_router(approvals.router)
api_router.include_router(ws.router)
