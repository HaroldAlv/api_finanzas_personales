"""Catálogos globales de cuentas y categorías."""

import pytest

from app.db.seed import SEED_ACCOUNTS, SEED_CATEGORIES
from tests.support.constants import OTHER_TENANT

pytestmark = pytest.mark.api


def test_list_accounts_returns_seed(client):
    response = client.get("/accounts")

    assert response.status_code == 200
    accounts = response.json()
    assert len(accounts) == len(SEED_ACCOUNTS)
    by_name = {account["name"]: account for account in accounts}
    assert by_name["Banco Caja Social"]["type"] == "bank"
    assert by_name["Nequi"]["type"] == "digital_wallet"


def test_get_account_and_not_found(client):
    account = client.get("/accounts").json()[0]

    response = client.get(f"/accounts/{account['id']}")

    assert response.status_code == 200
    assert response.json() == account
    assert client.get("/accounts/999999").status_code == 404


def test_list_accounts_never_returns_merchants(client, session):
    from app.models.financial import Account

    session.add(Account(name="Comercio legado", type="merchant"))
    session.commit()

    accounts = client.get("/accounts").json()

    assert all(account["type"] != "merchant" for account in accounts)
    assert "Comercio legado" not in {account["name"] for account in accounts}


def test_create_account_rejects_merchant_type(client):
    response = client.post(
        "/accounts", json={"name": "No permitido", "type": "merchant"}
    )

    assert response.status_code == 422


def test_create_account_default_and_custom_type(client):
    default_response = client.post("/accounts", json={"name": "Banco Falabella"})
    custom_response = client.post(
        "/accounts", json={"name": "Efectivo Extra", "type": "cash"}
    )

    assert default_response.status_code == 200
    assert default_response.json()["type"] == "bank"
    assert custom_response.status_code == 200
    assert custom_response.json()["type"] == "cash"

    listed = client.get("/accounts").json()
    assert len(listed) == len(SEED_ACCOUNTS) + 2
    assert client.get(f"/accounts/{custom_response.json()['id']}").json()["name"] == "Efectivo Extra"


def test_list_categories_returns_seed(client):
    response = client.get("/categories")

    assert response.status_code == 200
    categories = {c["name"]: c for c in response.json()}
    assert len(categories) == len(SEED_CATEGORIES)
    assert categories["Otros"]["type"] == "expense"
    assert categories["Salario"]["type"] == "income"
    assert categories["Transferencias internas"]["type"] == "transfer"


def test_get_category_and_not_found(client):
    category = client.get("/categories").json()[0]

    response = client.get(f"/categories/{category['id']}")

    assert response.status_code == 200
    assert response.json() == category
    assert client.get("/categories/999999").status_code == 404


def test_create_category_default_and_custom_type(client):
    default_response = client.post("/categories", json={"name": "Mascotas"})
    custom_response = client.post(
        "/categories",
        json={
            "name": "Bonos",
            "description": "Ingresos extraordinarios",
            "type": "income",
        },
    )

    assert default_response.status_code == 200
    assert default_response.json()["type"] == "expense"
    assert default_response.json()["description"] is None
    assert custom_response.status_code == 200
    assert custom_response.json()["type"] == "income"
    assert custom_response.json()["description"] == "Ingresos extraordinarios"

    listed = client.get("/categories").json()
    assert len(listed) == len(SEED_CATEGORIES) + 2


def test_catalogs_are_global_across_tenants(client, client_for):
    account = client.post("/accounts", json={"name": "Cuenta global"}).json()
    category = client.post(
        "/categories", json={"name": "Categoría global"}
    ).json()

    with client_for(OTHER_TENANT) as other:
        assert other.get(f"/accounts/{account['id']}").status_code == 200
        assert other.get(f"/categories/{category['id']}").status_code == 200
        names = {c["name"] for c in other.get("/categories").json()}
        assert "Categoría global" in names
