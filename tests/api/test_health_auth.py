"""Salud del servicio y validación real del JWT."""

import jwt
import pytest

from app.core.config import settings
from tests.support.auth import auth_headers, make_token
from tests.support.constants import TEST_TENANT

pytestmark = pytest.mark.api


def test_ping_is_public(api_client):
    response = api_client.get("/ping")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_secure_ping_requires_authentication(api_client):
    response = api_client.get("/api/secure-ping")

    assert response.status_code == 401


def test_secure_ping_rejects_token_with_invalid_signature(api_client):
    token = jwt.encode(
        {"tenantId": TEST_TENANT, "modules": ["personal-finances"]},
        "clave-incorrecta-para-firma-invalida-0123456789",
        algorithm=settings.JWT_ALGORITHM,
    )

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 401


def test_secure_ping_accepts_regular_user_with_module(api_client):
    token = make_token(tenant_id=TEST_TENANT, modules=["personal-finances"])

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["tenant_id"] == TEST_TENANT


def test_secure_ping_accepts_modules_as_json_string(api_client):
    token = make_token(tenant_id=TEST_TENANT, modules='["personal-finances"]')

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["tenant_id"] == TEST_TENANT


def test_secure_ping_accepts_dotnet_role_claim_for_superadmin(api_client):
    token = make_token(
        tenant_id=None,
        modules=None,
        claims={
            "http://schemas.microsoft.com/ws/2008/06/identity/claims/role": "SuperAdmin"
        },
    )

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["tenant_id"] is None


def test_secure_ping_rejects_user_without_module(api_client):
    token = make_token(tenant_id=TEST_TENANT, modules=["otro-modulo"])

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 403


def test_secure_ping_rejects_regular_user_without_tenant(api_client):
    token = make_token(tenant_id=None, modules=["personal-finances"])

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 400


def test_secure_ping_allows_superadmin_without_tenant(api_client):
    token = make_token(tenant_id=None, role="SuperAdmin", modules=None)

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["tenant_id"] is None


def test_expired_token_is_accepted_documented_behavior(api_client):
    """Comportamiento actual documentado: verify_exp=False (ver seguridad)."""
    token = make_token(
        tenant_id=TEST_TENANT, modules=["personal-finances"], expires_in_minutes=-5
    )

    response = api_client.get("/api/secure-ping", headers=auth_headers(token))

    assert response.status_code == 200
    assert response.json()["tenant_id"] == TEST_TENANT
