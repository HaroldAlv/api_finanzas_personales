"""Reglas de autorización y extracción de claims del JWT."""

import pytest
from fastapi import HTTPException

from app.core.security import (
    _get_modules,
    _get_role,
    get_current_user,
    get_tenant_id,
)

pytestmark = pytest.mark.unit


def test_get_role_reads_short_claim():
    assert _get_role({"role": "SuperAdmin"}) == "SuperAdmin"


def test_get_role_supports_dotnet_claim_variants():
    assert (
        _get_role(
            {
                "http://schemas.microsoft.com/ws/2008/06/identity/claims/role": "SuperAdmin"
            }
        )
        == "SuperAdmin"
    )
    assert (
        _get_role(
            {"http://schemas.xmlsoap.org/ws/2005/05/identity/claims/role": "User"}
        )
        == "User"
    )


def test_get_modules_accepts_list_and_json_string():
    assert _get_modules({"modules": ["personal-finances"]}) == ["personal-finances"]
    assert _get_modules({"modules": '["personal-finances"]'}) == ["personal-finances"]


def test_get_modules_invalid_or_missing_returns_empty_list():
    assert _get_modules({}) == []
    assert _get_modules({"modules": "{roto"}) == []
    assert _get_modules({"modules": None}) == []


def test_get_current_user_allows_regular_user_with_module():
    payload = {"role": "User", "modules": ["personal-finances"]}
    assert get_current_user(payload) == payload


def test_get_current_user_rejects_regular_user_without_module():
    with pytest.raises(HTTPException) as exc:
        get_current_user({"role": "User", "modules": ["otro-modulo"]})

    assert exc.value.status_code == 403


def test_get_current_user_allows_superadmin_without_module():
    payload = {"role": "SuperAdmin"}
    assert get_current_user(payload) == payload


def test_get_tenant_id_returns_tenant_for_regular_user():
    payload = {"role": "User", "modules": ["personal-finances"], "tenantId": "t-1"}
    assert get_tenant_id(payload) == "t-1"


def test_get_tenant_id_requires_tenant_for_regular_user():
    with pytest.raises(HTTPException) as exc:
        get_tenant_id({"role": "User", "modules": ["personal-finances"]})

    assert exc.value.status_code == 400


def test_get_tenant_id_allows_superadmin_without_tenant():
    assert get_tenant_id({"role": "SuperAdmin"}) is None
