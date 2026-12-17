"""CRUD de deudas y obligaciones."""

import pytest

from app.models.financial import Debt
from tests.support.constants import OTHER_TENANT, TEST_TENANT

pytestmark = pytest.mark.api


def _payload(**overrides) -> dict:
    data = {
        "name": "Tarjeta Nu",
        "description": "Compra de electrodomésticos",
        "total_amount": 2_500_000,
        "minimum_payment": 120_000,
        "cutoff_day": 15,
        "due_day": 5,
        "interest_rate": 2.1,
    }
    data.update(overrides)
    return data


def test_create_debt(client):
    response = client.post("/debts", json=_payload())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] > 0
    assert body["name"] == "Tarjeta Nu"
    assert body["total_amount"] == 2_500_000
    assert body["cutoff_day"] == 15
    assert body["due_day"] == 5
    assert body["is_active"] is True


def test_create_debt_validates_required_fields_and_days(client):
    assert client.post("/debts", json={"name": "Sin días"}).status_code == 422
    assert (
        client.post("/debts", json=_payload(cutoff_day=0)).status_code == 422
    )
    assert client.post("/debts", json=_payload(due_day=32)).status_code == 422


def test_list_and_get_debts_exclude_inactive_and_other_tenants(
    client, client_for, session
):
    created = client.post("/debts", json=_payload()).json()

    assert [d["id"] for d in client.get("/debts").json()] == [created["id"]]

    with client_for(OTHER_TENANT) as other_client:
        other = other_client.post(
            "/debts", json=_payload(name="Deuda ajena")
        ).json()
        assert [d["id"] for d in other_client.get("/debts").json()] == [other["id"]]
        assert other_client.get(f"/debts/{created['id']}").status_code == 404

    assert client.get("/debts/999999").status_code == 404
    assert client.delete(f"/debts/{created['id']}").status_code == 200
    assert client.get(f"/debts/{created['id']}").status_code == 404
    assert client.get("/debts").json() == []
    session.expire_all()
    stored = session.get(Debt, created["id"])
    assert stored is not None and stored.is_active is False


def test_patch_debt_updates_only_sent_fields(client):
    created = client.post("/debts", json=_payload()).json()

    response = client.patch(
        f"/debts/{created['id']}",
        json={"minimum_payment": 150_000, "due_day": 10},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["minimum_payment"] == 150_000
    assert body["due_day"] == 10
    assert body["name"] == created["name"]
    assert body["cutoff_day"] == created["cutoff_day"]


def test_patch_debt_validates_day_range(client):
    created = client.post("/debts", json=_payload()).json()

    assert (
        client.patch(
            f"/debts/{created['id']}", json={"cutoff_day": 40}
        ).status_code
        == 422
    )


def test_debt_operations_return_404_for_other_tenant(client, client_for):
    with client_for(OTHER_TENANT) as other:
        created = other.post("/debts", json=_payload()).json()

    assert client.get(f"/debts/{created['id']}").status_code == 404
    assert (
        client.patch(f"/debts/{created['id']}", json={"name": "x"}).status_code
        == 404
    )
    assert client.delete(f"/debts/{created['id']}").status_code == 404


def test_delete_debt_message_and_soft_delete(client):
    created = client.post("/debts", json=_payload()).json()

    response = client.delete(f"/debts/{created['id']}")

    assert response.status_code == 200
    assert response.json() == {"message": "Deuda eliminada"}
    assert client.get("/debts").json() == []
    assert client.get(f"/debts/{created['id']}").status_code == 404


def test_debts_are_scoped_by_tenant(client, client_for):
    created = client.post("/debts", json=_payload()).json()

    with client_for(OTHER_TENANT) as other:
        assert other.get("/debts").json() == []
        assert other.get(f"/debts/{created['id']}").status_code == 404
