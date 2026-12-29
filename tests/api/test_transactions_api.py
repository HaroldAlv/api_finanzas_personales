"""Contrato HTTP del Módulo A: registro manual y gestión de transacciones."""

from datetime import datetime

import pytest

from app.models.financial import Transaction
from tests.support.constants import OTHER_TENANT, TEST_TENANT

pytestmark = pytest.mark.api


def _payload(**overrides) -> dict:
    data = {
        "amount": 150.5,
        "date": "2026-06-24T00:00:00",
        "description": "Compra semanal",
        "transaction_type": "expense",
        "payment_method": "debit_card",
        "name_from": "Usuario de Prueba",
        "name_destination": "Supermercado X",
    }
    data.update(overrides)
    return data


def test_create_transaction_is_manual_and_confirmed(client):
    response = client.post(
        "/transactions",
        json=_payload(
            concept_raw="mercado",
            destination_key="0092359624",
            destination_entity="Davivienda",
            cost=0.0,
            source_platform="bre_b",
            source_reference="REF-1",
        ),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["amount"] == 150.5
    assert body["description"] == "Compra semanal"
    assert body["payment_method"] == "debit_card"
    assert body["status"] == "Confirmed"
    assert body["source"] == "manual"
    assert body["is_active"] is True
    assert body["concept_raw"] == "mercado"
    assert body["destination_key"] == "0092359624"
    assert body["destination_entity"] == "Davivienda"
    assert body["source_platform"] == "bre_b"
    assert body["source_reference"] == "REF-1"


def test_create_transaction_validates_required_fields(client):
    response = client.post("/transactions", json={"description": "incompleta"})

    assert response.status_code == 422


def test_create_transaction_rejects_invalid_type(client):
    response = client.post(
        "/transactions", json=_payload(transaction_type="otro")
    )

    assert response.status_code == 422


def test_create_transaction_requires_payment_method(client):
    payload = _payload()
    payload.pop("payment_method")

    response = client.post("/transactions", json=payload)

    assert response.status_code == 422


def test_create_transaction_rejects_invalid_payment_method(client):
    response = client.post(
        "/transactions", json=_payload(payment_method="bitcoin")
    )

    assert response.status_code == 422


def test_patch_transaction_updates_payment_method(client):
    created = client.post("/transactions", json=_payload()).json()

    response = client.patch(
        f"/transactions/{created['id']}",
        json={"payment_method": "credit_card"},
    )

    assert response.status_code == 200
    assert response.json()["payment_method"] == "credit_card"


def test_patch_transaction_rejects_null_payment_method(client):
    created = client.post("/transactions", json=_payload()).json()

    response = client.patch(
        f"/transactions/{created['id']}", json={"payment_method": None}
    )

    assert response.status_code == 422


def test_transaction_rejects_merchant_account_and_validates_payee(
    client, session
):
    from app.models.financial import Account
    from app.models.reconciliation import Payee

    merchant_account = Account(name="Comercio Prueba", type="merchant")
    other_tenant_payee = Payee(
        name="Comercio Ajeno", kind="merchant", tenant_id=OTHER_TENANT
    )
    session.add(merchant_account)
    session.add(other_tenant_payee)
    session.commit()
    session.refresh(merchant_account)
    session.refresh(other_tenant_payee)

    response = client.post(
        "/transactions",
        json=_payload(id_destination_account=merchant_account.id),
    )
    assert response.status_code == 400

    response = client.post(
        "/transactions", json=_payload(payee_id=other_tenant_payee.id)
    )
    assert response.status_code == 400

    own_payee = client.post(
        "/payees", json={"name": "Comercio Propio", "kind": "merchant"}
    ).json()
    response = client.post(
        "/transactions", json=_payload(payee_id=own_payee["id"])
    )
    assert response.status_code == 200
    assert response.json()["payee_id"] == own_payee["id"]


def test_list_transactions_excludes_inactive_and_other_tenants(
    client, transaction_factory
):
    own = transaction_factory(description="propia", status="Confirmed")
    pending = transaction_factory(
        description="pendiente", status="PendingReview"
    )
    transaction_factory(description="ajena", tenant_id=OTHER_TENANT)

    listed = client.get("/transactions").json()
    assert {tx["id"] for tx in listed} == {own.id, pending.id}

    pending_list = client.get("/transactions?status=PendingReview").json()
    assert [tx["id"] for tx in pending_list] == [pending.id]

    client.delete(f"/transactions/{own.id}")
    assert [tx["id"] for tx in client.get("/transactions").json()] == [pending.id]


def test_list_transaction_candidates_filters_and_paginates(
    client, transaction_factory
):
    target = transaction_factory(
        description="Mercado del centro",
        transaction_type="expense",
        amount=1000,
        date=datetime(2026, 8, 10),
        name_destination="Exito",
    )
    transaction_factory(
        description="Mercado del centro",
        transaction_type="income",
        amount=1000,
        date=datetime(2026, 8, 10),
    )
    transaction_factory(
        description="Mercado del centro",
        transaction_type="expense",
        amount=1001,
        date=datetime(2026, 8, 10),
    )
    transaction_factory(
        description="Mercado del centro",
        transaction_type="expense",
        amount=1000,
        date=datetime(2026, 8, 13),
    )
    transaction_factory(
        description="Transporte",
        transaction_type="expense",
        amount=1000,
        date=datetime(2026, 8, 10),
    )
    transaction_factory(
        description="Mercado del centro",
        transaction_type="expense",
        amount=1000,
        date=datetime(2026, 8, 10),
        tenant_id=OTHER_TENANT,
    )

    params = {
        "transaction_type": "expense",
        "amount_min": 999.99,
        "amount_max": 1000.01,
        "date_from": "2026-08-09",
        "date_to": "2026-08-11",
        "q": "mercado",
    }
    response = client.get("/transactions/candidates", params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["limit"] == 10
    assert body["offset"] == 0
    assert [item["id"] for item in body["items"]] == [target.id]

    # Paginación y filtro por texto/descripción sin romper el contrato de lista.
    for index in range(6):
        transaction_factory(
            description=f"Mercado adicional {index}",
            transaction_type="expense",
            amount=2000,
            date=datetime(2026, 8, 9),
        )
    page_one = client.get(
        "/transactions/candidates",
        params={
            "transaction_type": "expense",
            "amount_min": 1999,
            "amount_max": 2001,
            "q": "mercado",
            "limit": 5,
            "offset": 0,
        },
    ).json()
    page_two = client.get(
        "/transactions/candidates",
        params={
            "transaction_type": "expense",
            "amount_min": 1999,
            "amount_max": 2001,
            "q": "mercado",
            "limit": 5,
            "offset": 5,
        },
    ).json()
    assert page_one["total"] == 6
    assert len(page_one["items"]) == 5
    assert page_two["offset"] == 5
    assert len(page_two["items"]) == 1
    assert {item["id"] for item in page_one["items"] + page_two["items"]}.isdisjoint(
        {target.id}
    )


def test_list_transaction_candidates_validates_ranges(client):
    bad_amount = client.get(
        "/transactions/candidates",
        params={"transaction_type": "expense", "amount_min": 20, "amount_max": 10},
    )
    assert bad_amount.status_code == 400

    bad_dates = client.get(
        "/transactions/candidates",
        params={
            "transaction_type": "expense",
            "date_from": "2026-08-12",
            "date_to": "2026-08-10",
        },
    )
    assert bad_dates.status_code == 400

    bad_type = client.get(
        "/transactions/candidates",
        params={"transaction_type": "otro"},
    )
    assert bad_type.status_code == 422


def test_get_transaction_returns_404_for_missing_inactive_and_other_tenant(
    client, transaction_factory
):
    own = transaction_factory()
    assert client.get(f"/transactions/{own.id}").status_code == 200
    assert client.get("/transactions/999999").status_code == 404

    other = transaction_factory(tenant_id=OTHER_TENANT)
    assert client.get(f"/transactions/{other.id}").status_code == 404

    client.delete(f"/transactions/{own.id}")
    assert client.get(f"/transactions/{own.id}").status_code == 404


def test_patch_transaction_updates_only_sent_fields(client):
    created = client.post("/transactions", json=_payload()).json()

    response = client.patch(
        f"/transactions/{created['id']}",
        json={"description": "Actualizada", "reconciliation_status": "matched"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["description"] == "Actualizada"
    assert body["reconciliation_status"] == "matched"
    assert body["amount"] == created["amount"]
    assert body["name_destination"] == created["name_destination"]


def test_patch_transaction_returns_404_for_other_tenant(
    client, transaction_factory
):
    other = transaction_factory(tenant_id=OTHER_TENANT)

    response = client.patch(
        f"/transactions/{other.id}", json={"description": "No permitido"}
    )

    assert response.status_code == 404


def test_confirm_transaction_changes_status(client, transaction_factory):
    tx = transaction_factory(status="PendingReview")

    response = client.patch(f"/transactions/{tx.id}/confirm")

    assert response.status_code == 200
    assert response.json()["status"] == "Confirmed"


def test_confirm_transaction_returns_404_for_other_tenant(
    client, transaction_factory
):
    other = transaction_factory(tenant_id=OTHER_TENANT, status="PendingReview")

    assert client.patch(f"/transactions/{other.id}/confirm").status_code == 404


def test_delete_transaction_is_soft(client, session):
    created = client.post("/transactions", json=_payload()).json()

    response = client.delete(f"/transactions/{created['id']}")

    assert response.status_code == 200
    assert response.json()["message"] == "Transacción eliminada"
    assert client.get(f"/transactions/{created['id']}").status_code == 404
    session.expire_all()
    stored = session.get(Transaction, created["id"])
    assert stored is not None
    assert stored.is_active is False


def test_transactions_are_isolated_by_tenant(client, client_for, transaction_factory):
    tx = transaction_factory(tenant_id=TEST_TENANT)

    with client_for(OTHER_TENANT) as other:
        assert other.get("/transactions").json() == []
        assert other.get(f"/transactions/{tx.id}").status_code == 404
        assert (
            other.patch(
                f"/transactions/{tx.id}", json={"description": "ajena"}
            ).status_code
            == 404
        )
        assert other.delete(f"/transactions/{tx.id}").status_code == 404
