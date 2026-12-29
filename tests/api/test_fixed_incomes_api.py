"""CRUD de ingresos fijos y confirmación de pagos."""

import pytest
from sqlmodel import select

from app.models.financial import Account, FixedIncomePayment, Transaction
from app.services.ai_extraction import DEFAULT_NAME_FROM
from tests.support.constants import OTHER_TENANT, TEST_TENANT

pytestmark = pytest.mark.api


def _account_ids(session) -> tuple[int, int]:
    accounts = session.exec(select(Account)).all()
    return accounts[0].id, accounts[1].id


def _payload(account_id: int, **overrides) -> dict:
    data = {
        "name": "Salario",
        "amount": 4_500_000,
        "frequency": "monthly",
        "payment_day": 30,
        "id_destination_account": account_id,
    }
    data.update(overrides)
    return data


def test_create_fixed_income(client, session):
    account_id, _ = _account_ids(session)

    response = client.post("/fixed-incomes", json=_payload(account_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] > 0
    assert body["name"] == "Salario"
    assert body["amount"] == 4_500_000
    assert body["frequency"] == "monthly"
    assert body["payment_day"] == 30
    assert body["id_destination_account"] == account_id
    assert body["is_active"] is True


def test_create_fixed_income_validates_fields_and_payment_day(client, session):
    account_id, _ = _account_ids(session)

    assert client.post("/fixed-incomes", json={"name": "Sin monto"}).status_code == 422
    assert (
        client.post(
            "/fixed-incomes", json=_payload(account_id, payment_day=0)
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/fixed-incomes", json=_payload(account_id, payment_day=32)
        ).status_code
        == 422
    )


def test_list_get_patch_and_soft_delete_fixed_income(client, session):
    account_id, second_account = _account_ids(session)
    created = client.post("/fixed-incomes", json=_payload(account_id)).json()

    assert [i["id"] for i in client.get("/fixed-incomes").json()] == [created["id"]]
    assert client.get(f"/fixed-incomes/{created['id']}").status_code == 200
    assert client.get("/fixed-incomes/999999").status_code == 404

    patched = client.patch(
        f"/fixed-incomes/{created['id']}",
        json={"amount": 4_800_000, "payment_day": 15},
    )
    assert patched.status_code == 200
    assert patched.json()["amount"] == 4_800_000
    assert patched.json()["payment_day"] == 15
    assert patched.json()["name"] == created["name"]
    assert patched.json()["id_destination_account"] == account_id

    deleted = client.delete(f"/fixed-incomes/{created['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"message": "Ingreso fijo eliminado"}
    assert client.get("/fixed-incomes").json() == []
    assert client.get(f"/fixed-incomes/{created['id']}").status_code == 404
    assert second_account != account_id


def test_fixed_incomes_are_isolated_by_tenant(client, client_for, session):
    account_id, _ = _account_ids(session)
    created = client.post("/fixed-incomes", json=_payload(account_id)).json()

    with client_for(OTHER_TENANT) as other:
        assert other.get("/fixed-incomes").json() == []
        assert other.get(f"/fixed-incomes/{created['id']}").status_code == 404
        assert (
            other.patch(
                f"/fixed-incomes/{created['id']}", json={"name": "ajeno"}
            ).status_code
            == 404
        )
        assert other.delete(f"/fixed-incomes/{created['id']}").status_code == 404
        assert (
            other.post(
                f"/fixed-incomes/{created['id']}/confirm-payment",
                json={"amount": 4_500_000},
            ).status_code
            == 404
        )


def test_confirm_payment_creates_transaction_and_payment(client, session):
    account_id, from_account_id = _account_ids(session)
    income = client.post("/fixed-incomes", json=_payload(account_id)).json()

    response = client.post(
        f"/fixed-incomes/{income['id']}/confirm-payment",
        json={
            "amount": 4_500_000,
            "date": "2026-06-30T00:00:00",
            "id_from_account": from_account_id,
        },
    )

    assert response.status_code == 200, response.text
    payment = response.json()
    assert payment["id_fixed_income"] == income["id"]
    assert payment["amount"] == 4_500_000
    assert payment["date"].startswith("2026-06-30T00:00:00")
    assert payment["confirmed"] is True
    assert payment["id_transaction"] is not None
    assert payment["is_active"] is True

    tx_response = client.get(f"/transactions/{payment['id_transaction']}")
    assert tx_response.status_code == 200
    tx = tx_response.json()
    assert tx["transaction_type"] == "income"
    assert tx["payment_method"] == "bank_transfer"
    assert tx["status"] == "Confirmed"
    assert tx["description"] == "Pago de ingreso fijo: Salario"
    assert tx["name_from"] == DEFAULT_NAME_FROM
    assert tx["name_destination"] == "Salario"
    assert tx["amount"] == 4_500_000
    assert tx["date"].startswith("2026-06-30T00:00:00")
    assert tx["id_from_account"] == from_account_id
    assert tx["id_destination_account"] == account_id
    assert tx["source"] == "manual"

    session.expire_all()
    stored_payment = session.exec(
        select(FixedIncomePayment).where(
            FixedIncomePayment.id == payment["id"]
        )
    ).first()
    stored_tx = session.exec(
        select(Transaction).where(Transaction.id == payment["id_transaction"])
    ).first()
    assert stored_payment is not None
    assert stored_payment.id_transaction == stored_tx.id
    assert stored_tx.tenant_id == TEST_TENANT


def test_confirm_payment_uses_current_date_when_omitted(client, session):
    account_id, _ = _account_ids(session)
    income = client.post("/fixed-incomes", json=_payload(account_id)).json()

    response = client.post(
        f"/fixed-incomes/{income['id']}/confirm-payment",
        json={"amount": 4_500_000},
    )

    assert response.status_code == 200, response.text
    payment = response.json()
    assert payment["date"] is not None
    tx = client.get(f"/transactions/{payment['id_transaction']}").json()
    assert tx["date"] is not None


def test_confirm_payment_returns_404_for_inactive_income(client, session):
    account_id, _ = _account_ids(session)
    income = client.post("/fixed-incomes", json=_payload(account_id)).json()
    client.delete(f"/fixed-incomes/{income['id']}")

    response = client.post(
        f"/fixed-incomes/{income['id']}/confirm-payment",
        json={"amount": 4_500_000},
    )

    assert response.status_code == 404
