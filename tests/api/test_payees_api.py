"""Catálogo de beneficiarios/comercios separado de las cuentas propias."""

import pytest

from app.db.seed import SEED_MERCHANTS
from tests.support.constants import OTHER_TENANT

pytestmark = pytest.mark.api


def test_list_payees_seeds_base_merchants_for_tenant(client):
    response = client.get("/payees?kind=merchant")

    assert response.status_code == 200
    payees = response.json()
    names = {payee["name"] for payee in payees}
    assert set(SEED_MERCHANTS).issubset(names)
    assert all(payee["kind"] == "merchant" for payee in payees)

    # Idempotente
    again = client.get("/payees?kind=merchant").json()
    assert len(again) == len(payees)


def test_create_payee_and_list_by_kind(client):
    response = client.post(
        "/payees",
        json={
            "name": "Tienda Nueva",
            "kind": "merchant",
            "notes": "Frecuente",
        },
    )

    assert response.status_code == 200, response.text
    created = response.json()
    assert created["name"] == "Tienda Nueva"
    assert created["kind"] == "merchant"
    assert created["notes"] == "Frecuente"

    merchants = client.get("/payees?kind=merchant").json()
    assert created["id"] in {payee["id"] for payee in merchants}

    person = client.post(
        "/payees", json={"name": "Persona X", "kind": "person"}
    ).json()
    assert person["kind"] == "person"
    only_persons = client.get("/payees?kind=person").json()
    assert [p["id"] for p in only_persons] == [person["id"]]


def test_payees_are_isolated_by_tenant(client, client_for):
    created = client.post(
        "/payees", json={"name": "Comercio Propio", "kind": "merchant"}
    ).json()

    with client_for(OTHER_TENANT) as other:
        assert other.get(f"/payees/{created['id']}").status_code == 404
        names = {p["name"] for p in other.get("/payees?kind=merchant").json()}
        assert "Comercio Propio" not in names


def test_get_missing_payee_returns_404(client):
    assert client.get("/payees/999999").status_code == 404
