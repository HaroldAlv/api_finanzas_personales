"""Helpers para emitir JWT de prueba."""

from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import settings
from tests.support.constants import TEST_TENANT


def make_token(
    claims: dict | None = None,
    *,
    tenant_id: str | None = TEST_TENANT,
    role: str | None = None,
    modules: tuple[str, ...] | list[str] | str | None = ("personal-finances",),
    expires_in_minutes: int | None = 60,
) -> str:
    """Emite un JWT firmado con la clave de pruebas."""
    payload: dict = {}
    if tenant_id is not None:
        payload["tenantId"] = tenant_id
    if role is not None:
        payload["role"] = role
    if modules is not None:
        payload["modules"] = modules
    if expires_in_minutes is not None:
        payload["exp"] = datetime.now(timezone.utc) + timedelta(
            minutes=expires_in_minutes
        )
    if claims:
        payload.update(claims)
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
