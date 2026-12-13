"""Account creation, login and organisation registration."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Conflict, InvalidCredentials, NotFound, PermissionDenied
from app.core.security import create_access_token, hash_password, verify_password
from app.models.enums import UserRole
from app.models.organisation import Organisation
from app.models.user import User
from app.schemas.auth import OrganisationRegistration, UserCreate

_SLUG = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    base = _SLUG.sub("-", name.lower()).strip("-") or "organisation"
    return base[:60]


class AuthService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def _unique_slug(self, session: AsyncSession, name: str) -> str:
        base = _slugify(name)
        candidate = base
        counter = 1
        while (
            await session.execute(select(Organisation.id).where(Organisation.slug == candidate))
        ).scalar_one_or_none() is not None:
            counter += 1
            candidate = f"{base}-{counter}"
        return candidate

    async def _email_exists(self, session: AsyncSession, email: str) -> bool:
        return (
            await session.execute(select(User.id).where(func.lower(User.email) == email.lower()))
        ).scalar_one_or_none() is not None

    async def register_organisation(
        self, session: AsyncSession, payload: OrganisationRegistration
    ) -> tuple[Organisation, User]:
        email = payload.email.lower()
        if await self._email_exists(session, email):
            raise Conflict("An account with this email already exists.")

        organisation = Organisation(
            name=payload.organisation_name.strip(),
            slug=await self._unique_slug(session, payload.organisation_name),
        )
        session.add(organisation)
        await session.flush()

        user = User(
            organisation_id=organisation.id,
            email=email,
            full_name=payload.full_name.strip(),
            role=UserRole.ADMIN,  # public registration can only create an org admin
            password_hash=hash_password(payload.password),
        )
        session.add(user)
        await session.commit()
        await session.refresh(organisation)
        await session.refresh(user)
        return organisation, user

    async def create_user(self, session: AsyncSession, *, actor: User, payload: UserCreate) -> User:
        """Create a user inside the actor's organisation only.

        Admins may create any role in their organisation. Teachers may create
        students only. Students can never create users.
        """
        if actor.role == UserRole.TEACHER and payload.role != UserRole.STUDENT:
            raise PermissionDenied("Teachers can only create student accounts.")
        if actor.role == UserRole.STUDENT:
            raise PermissionDenied("Students cannot create accounts.")

        email = payload.email.lower()
        if await self._email_exists(session, email):
            raise Conflict("An account with this email already exists.")

        user = User(
            organisation_id=actor.organisation_id,
            email=email,
            full_name=payload.full_name.strip(),
            role=payload.role,
            password_hash=hash_password(payload.password),
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return user

    async def authenticate(
        self, session: AsyncSession, *, email: str, password: str
    ) -> tuple[User, Organisation]:
        user = (
            await session.execute(
                select(User).where(func.lower(User.email) == email.lower().strip())
            )
        ).scalar_one_or_none()
        if user is None or not verify_password(password, user.password_hash):
            raise InvalidCredentials()
        if not user.is_active:
            raise PermissionDenied("This account is disabled.")

        organisation = await session.get(Organisation, user.organisation_id)
        if organisation is None or not organisation.is_active:
            raise PermissionDenied("This organisation is not active.")

        user.last_login_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(user)
        return user, organisation

    def issue_token(self, user: User) -> tuple[str, int]:
        return create_access_token(
            self.settings,
            user_id=str(user.id),
            organisation_id=str(user.organisation_id),
            role=user.role,
        )

    async def get_user(self, session: AsyncSession, user_id: uuid.UUID) -> User:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            raise NotFound("User was not found.")
        return user
