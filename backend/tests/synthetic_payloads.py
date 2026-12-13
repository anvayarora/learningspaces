"""Builders for integration account requests, validated by the API schemas."""

from __future__ import annotations

from app.schemas.auth import OrganisationRegistration, UserCreate


def organisation_registration_payload(name: str) -> dict:
    slug = name.lower().replace(" ", "-")
    request = OrganisationRegistration(
        organisation_name=name,
        full_name="Org Admin",
        email=f"admin-{slug}@example.com",
        password="strong-password-123",
    )
    return request.model_dump(mode="json")


def user_creation_payload(*, email: str, role: str, name: str = "User") -> dict:
    request = UserCreate(
        full_name=name,
        email=email,
        password="strong-password-123",
        role=role,
    )
    return request.model_dump(mode="json")
