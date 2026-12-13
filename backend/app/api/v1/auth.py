"""Authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, SessionDep, get_auth_service
from app.models.organisation import Organisation
from app.schemas.auth import (
    LoginRequest,
    OrganisationRead,
    OrganisationRegistration,
    TokenResponse,
    UserRead,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: OrganisationRegistration,
    session: SessionDep,
    service=Depends(get_auth_service),
):
    organisation, user = await service.register_organisation(session, payload)
    token, expires_in = service.issue_token(user)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserRead.model_validate(user),
        organisation=OrganisationRead.model_validate(organisation),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    session: SessionDep,
    service=Depends(get_auth_service),
):
    user, organisation = await service.authenticate(
        session, email=payload.email, password=payload.password
    )
    token, expires_in = service.issue_token(user)
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserRead.model_validate(user),
        organisation=OrganisationRead.model_validate(organisation),
    )


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.get("/me/organisation", response_model=OrganisationRead)
async def my_organisation(session: SessionDep, user: CurrentUser) -> OrganisationRead:
    organisation = await session.get(Organisation, user.organisation_id)
    assert organisation is not None  # guaranteed by the FK
    return OrganisationRead.model_validate(organisation)
