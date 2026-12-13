"""Dependency injection for routes and WebSockets."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from agents.base import LLMProvider
from agents.factory import build_provider
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationRequired, NotFound, PermissionDenied
from app.core.redis import RedisClient
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models.classroom import Classroom
from app.models.enums import UserRole
from app.models.user import User
from app.services.auth import AuthService
from app.services.jobs import TaskRunner
from app.services.storage import StorageProvider, build_storage
from app.services.video import VideoService

bearer_scheme = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]


@lru_cache
def _storage() -> StorageProvider:
    return build_storage(get_settings().storage_root)


@lru_cache
def _redis() -> RedisClient:
    return RedisClient(get_settings())


@lru_cache
def _task_runner() -> TaskRunner:
    return TaskRunner(max_concurrency=2)


@lru_cache
def _provider() -> LLMProvider:
    return build_provider(get_settings())


def get_storage() -> StorageProvider:
    return _storage()


def get_redis() -> RedisClient:
    return _redis()


def get_task_runner() -> TaskRunner:
    return _task_runner()


def get_llm_provider() -> LLMProvider:
    return _provider()


def get_video_service() -> VideoService:
    return VideoService(get_settings())


def get_auth_service(settings: SettingsDep) -> AuthService:
    return AuthService(settings)


async def get_current_user(
    session: SessionDep,
    settings: SettingsDep,
    credentials: CredentialsDep,
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthenticationRequired()
    claims = decode_access_token(settings, credentials.credentials)
    try:
        user_id = uuid.UUID(str(claims["sub"]))
        organisation_id = uuid.UUID(str(claims["org"]))
    except (ValueError, KeyError) as exc:
        raise AuthenticationRequired("Access token claims are invalid.") from exc

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationRequired("Account is not active.")
    if user.organisation_id != organisation_id:
        raise AuthenticationRequired("Token organisation does not match the account.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole):
    async def _dependency(user: CurrentUser) -> User:
        if user.role not in roles:
            raise PermissionDenied()
        return user

    return _dependency


require_admin = require_roles(UserRole.ADMIN)
require_staff = require_roles(UserRole.ADMIN, UserRole.TEACHER)


async def get_classroom_for_user(
    session: SessionDep, user: CurrentUser, classroom_id: uuid.UUID
) -> Classroom:
    classroom = await session.get(Classroom, classroom_id)
    if classroom is None or classroom.organisation_id != user.organisation_id:
        raise NotFound("Classroom was not found.")
    return classroom


async def token_from_query(token: str = Query(..., min_length=10)) -> str:
    return token


async def user_from_token(session: SessionDep, settings: SettingsDep, token: str) -> User:
    """Authenticate a WebSocket handshake (browsers cannot set headers)."""
    claims = decode_access_token(settings, token)
    user = await session.get(User, uuid.UUID(str(claims["sub"])))
    if user is None or not user.is_active:
        raise AuthenticationRequired("Account is not active.")
    if str(user.organisation_id) != str(claims["org"]):
        raise AuthenticationRequired("Token organisation does not match the account.")
    return user
