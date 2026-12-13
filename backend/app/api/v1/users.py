"""Organisation-scoped user administration."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select

from app.api.deps import SessionDep, get_auth_service, require_staff
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.auth import UserCreate, UserRead
from app.services.auth import AuthService

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    session: SessionDep,
    actor: User = Depends(require_staff),
    service: AuthService = Depends(get_auth_service),
) -> UserRead:
    user = await service.create_user(session, actor=actor, payload=payload)
    return UserRead.model_validate(user)


@router.get("", response_model=list[UserRead])
async def list_users(
    session: SessionDep,
    actor: User = Depends(require_staff),
    role: UserRole | None = Query(default=None),
) -> list[UserRead]:
    query = select(User).where(User.organisation_id == actor.organisation_id)
    if role is not None:
        query = query.where(User.role == role)
    query = query.order_by(User.full_name)
    users = (await session.execute(query)).scalars().all()
    return [UserRead.model_validate(user) for user in users]


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID,
    session: SessionDep,
    actor: User = Depends(require_staff),
) -> UserRead:
    user = await session.get(User, user_id)
    if user is None or user.organisation_id != actor.organisation_id:
        from app.core.errors import NotFound

        raise NotFound("User was not found.")
    return UserRead.model_validate(user)
