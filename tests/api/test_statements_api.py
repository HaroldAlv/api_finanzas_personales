"""API del Módulo C: parse, import, consulta, conciliación y acciones manuales."""

from datetime import datetime

import pytest

from tests.support.api import upload_statement
from tests.support.constants import AGOSTO_PDF, OTHER_TENANT

pytestmark = [
    pytest.mark.api,
    pytest.mark.statement,
    pytest.mark.skipif(
        not AGOSTO_PDF.exists(), reason="Falta el PDF de ejemplo de agosto"
    ),
]


def _import_statement(client, **data) -> int:
    payload = {"reconcile": "false", **data}
    response = upload_statement(client, "/statements/import", data=payload)
    assert response.status_code == 200, response.text
    return response.json()["statement"]["id"]


# ── Parse ──────────────────────────────────────────────────────────────


def test_parse_preview(client):
    response = upload_statement(client, "/statements/parse")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["movement_count"] == 136
    assert body["account_number_masked"] == "241**0*3*5**5*7076"
    assert len(body["movements"]) == 136
    assert body["already_imported"] is False
    assert body["movements"][0]["payee_key"] == "3012910683"


def test_parse_rejects_non_pdf(client):
    response = client.post(
        "/statements/parse",
        files={"file": ("foto.png", b"no-es-un-pdf", "image/png")},
    )
    assert response.status_code == 422


# ── Import ─────────────────────────────────────────────────────────────


def test_import_and_idempotency(client):
    response = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["imported"] is True
    assert body["movements_created"] == 136
    assert body["statement"]["movement_count"] == 136
    assert body["statement"]["status"] == "Imported"
    assert body["reconciliation"] is None
    statement_id = body["statement"]["id"]

    again = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    )
    assert again.status_code == 200
    again_body = again.json()
    assert again_body["imported"] is False
    assert again_body["movements_created"] == 0
    assert again_body["statement"]["id"] == statement_id

    listed = client.get("/statements").json()
    assert len(listed) == 1


def test_import_reconciles_existing_screenshots(
    client, parsed_statement, transaction_factory
):
    parsed = parsed_statement
    movement = next(m for m in parsed.movements if m.subtype == "p2p")
    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date,
        description="Comprobante Bre-B",
        concept_raw="tr",
        destination_key=movement.payee_key,
    )

    response = upload_statement(client, "/statements/import")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reconciliation"]["matched"] == 1
    assert body["reconciliation"]["unmatched"] == 135

    detail = client.get(f"/statements/{body['statement']['id']}").json()
    matched = [m for m in detail["movements"] if m["match_status"] == "matched"]
    assert len(matched) == body["reconciliation"]["matched"]
    assert matched[0]["matched_transaction_id"] is not None


def test_detail_filters_by_match_status(client):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]

    detail = client.get(f"/statements/{statement_id}?match_status=unmatched").json()
    assert len(detail["movements"]) == 136

    detail = client.get(f"/statements/{statement_id}?subtype=qr").json()
    assert len(detail["movements"]) == 20


# ── Conciliación manual ────────────────────────────────────────────────


def test_reconcile_endpoint_is_idempotent(client):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]

    first = client.post(f"/statements/{statement_id}/reconcile").json()
    second = client.post(f"/statements/{statement_id}/reconcile").json()

    assert first["unmatched"] == 136
    assert second["already_matched"] == 0
    assert second["unmatched"] == 136


def test_manual_match_and_validation(client, transaction_factory):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]
    detail = client.get(f"/statements/{statement_id}").json()
    movement = detail["movements"][0]
    tx = transaction_factory(
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
        description="Comprobante Bre-B",
        concept_raw="tr",
        destination_key=movement["payee_key"],
    )

    response = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/match",
        json={"transaction_id": tx.id},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["match_status"] == "matched"
    assert body["matched_transaction_id"] == tx.id
    assert body["match_signals"]["reason"] == "manual"


def test_manual_match_rejects_amount_mismatch(client, transaction_factory):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]

    tx = transaction_factory(
        amount=movement["amount"] + 1,
        date=datetime.fromisoformat(movement["movement_date"]),
        description="Comprobante",
    )

    response = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/match",
        json={"transaction_id": tx.id},
    )
    assert response.status_code == 400


def test_ignore_movement(client):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]

    response = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/ignore"
    )

    assert response.status_code == 200
    assert response.json()["match_status"] == "ignored"


def test_delete_statement_is_soft(client):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]

    response = client.delete(f"/statements/{statement_id}")
    assert response.status_code == 200
    assert client.get("/statements").json() == []
    assert client.get(f"/statements/{statement_id}").status_code == 404


def test_tenant_isolation(client, client_for):
    statement_id = upload_statement(
        client, "/statements/import", data={"reconcile": "false"}
    ).json()["statement"]["id"]

    with client_for(OTHER_TENANT) as other:
        assert other.get(f"/statements/{statement_id}").status_code == 404
        assert other.get("/statements").json() == []


# ── Casos contractuales adicionales ────────────────────────────────────


@pytest.mark.parametrize("path", ["/statements/parse", "/statements/import"])
def test_invalid_pdf_returns_422(client, path):
    response = client.post(
        path,
        files={"file": ("roto.pdf", b"%PDF-1.4 archivo roto", "application/pdf")},
    )

    assert response.status_code == 422


def test_parse_reports_already_imported_statement(client):
    statement_id = _import_statement(client)

    response = upload_statement(client, "/statements/parse")

    assert response.status_code == 200
    body = response.json()
    assert body["already_imported"] is True
    assert body["existing_statement_id"] == statement_id


@pytest.mark.parametrize("window_days", ["-1", "32"])
def test_import_rejects_invalid_window_days(client, window_days):
    response = upload_statement(
        client, "/statements/import", data={"window_days": window_days}
    )

    assert response.status_code == 400
    assert "window_days" in response.json()["detail"]


def test_import_rejects_nonexistent_account(client):
    response = upload_statement(
        client, "/statements/import", data={"account_id": "999999"}
    )

    assert response.status_code == 400
    assert "999999" in response.json()["detail"]


def test_list_statements_filters_by_status(client):
    _import_statement(client)

    assert len(client.get("/statements?status=Imported").json()) == 1
    assert client.get("/statements?status=Parsed").json() == []


def test_replace_statement_unlinks_matched_transaction(
    client, transaction_factory
):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    tx = transaction_factory(
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
        destination_key=movement["payee_key"],
    )
    matched = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/match",
        json={"transaction_id": tx.id},
    )
    assert matched.status_code == 200

    response = upload_statement(
        client,
        "/statements/import",
        data={"replace": "true", "reconcile": "false"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["imported"] is False
    assert body["replaced"] is True
    assert body["movements_created"] == 136
    assert body["statement"]["id"] == statement_id
    tx_after = client.get(f"/transactions/{tx.id}").json()
    assert tx_after["reconciliation_status"] == "unmatched"
    detail = client.get(f"/statements/{statement_id}").json()
    assert len(detail["movements"]) == 136
    assert all(m["match_status"] == "unmatched" for m in detail["movements"])


def test_manual_match_rejects_wrong_transaction_type(client, transaction_factory):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    tx = transaction_factory(
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
        transaction_type="income",
    )

    response = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/match",
        json={"transaction_id": tx.id},
    )

    assert response.status_code == 400
    assert "income" in response.json()["detail"]


def test_manual_match_rejects_missing_or_other_tenant_transaction(
    client, transaction_factory
):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    url = f"/statements/{statement_id}/movements/{movement['id']}/match"

    missing = client.post(url, json={"transaction_id": 999999})
    assert missing.status_code == 404

    other = transaction_factory(
        tenant_id=OTHER_TENANT,
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
    )
    alien = client.post(url, json={"transaction_id": other.id})
    assert alien.status_code == 404


def test_manual_match_conflict_returns_409(
    client, parsed_statement, transaction_factory
):
    groups: dict[tuple[float, str], list] = {}
    for candidate in parsed_statement.movements:
        groups.setdefault((candidate.amount, candidate.direction), []).append(candidate)
    pair = next(
        (
            group
            for group in groups.values()
            if len(group) >= 2 and group[0].direction == "debit"
        ),
        None,
    )
    assert pair is not None
    amount, direction = pair[0].amount, pair[0].direction

    statement_id = _import_statement(client)
    movements = client.get(f"/statements/{statement_id}").json()["movements"]
    candidates = [
        m
        for m in movements
        if m["amount"] == amount and m["direction"] == direction
    ]
    assert len(candidates) >= 2
    first, second = candidates[0], candidates[1]
    tx = transaction_factory(
        amount=first["amount"],
        date=datetime.fromisoformat(first["movement_date"]),
        destination_key=first["payee_key"],
    )
    first_match = client.post(
        f"/statements/{statement_id}/movements/{first['id']}/match",
        json={"transaction_id": tx.id},
    )
    assert first_match.status_code == 200, first_match.text

    conflict = client.post(
        f"/statements/{statement_id}/movements/{second['id']}/match",
        json={"transaction_id": tx.id},
    )

    assert conflict.status_code == 409


def test_reconcile_with_reset_recomputes_already_matched(
    client, transaction_factory
):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    transaction_factory(
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
        destination_key=movement["payee_key"],
    )

    first = client.post(f"/statements/{statement_id}/reconcile").json()
    assert first["matched"] == 1
    assert first["already_matched"] == 0

    second = client.post(f"/statements/{statement_id}/reconcile").json()
    assert second["matched"] == 0
    assert second["already_matched"] == 1

    reset = client.post(f"/statements/{statement_id}/reconcile?reset=true").json()
    assert reset["matched"] == 1
    assert reset["already_matched"] == 0


def test_ignored_movement_is_persisted_and_not_reconciled(client):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    ignored = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/ignore"
    )
    assert ignored.status_code == 200

    summary = client.post(f"/statements/{statement_id}/reconcile").json()

    assert summary["total_movements"] == 136
    assert summary["unmatched"] == 135
    detail = client.get(f"/statements/{statement_id}?match_status=ignored").json()
    assert [m["id"] for m in detail["movements"]] == [movement["id"]]


def test_delete_statement_unlinks_transactions(client, transaction_factory):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]
    tx = transaction_factory(
        amount=movement["amount"],
        date=datetime.fromisoformat(movement["movement_date"]),
    )
    matched = client.post(
        f"/statements/{statement_id}/movements/{movement['id']}/match",
        json={"transaction_id": tx.id},
    )
    assert matched.status_code == 200

    response = client.delete(f"/statements/{statement_id}")

    assert response.status_code == 200
    assert response.json() == {
        "message": "Extracto eliminado",
        "statement_id": statement_id,
    }
    assert client.get(f"/statements/{statement_id}").status_code == 404
    tx_after = client.get(f"/transactions/{tx.id}").json()
    assert tx_after["reconciliation_status"] == "unmatched"


def test_tenant_isolation_on_write_endpoints(client, client_for):
    statement_id = _import_statement(client)
    movement = client.get(f"/statements/{statement_id}").json()["movements"][0]

    with client_for(OTHER_TENANT) as other:
        assert other.post(f"/statements/{statement_id}/reconcile").status_code == 404
        assert (
            other.post(
                f"/statements/{statement_id}/movements/{movement['id']}/match",
                json={"transaction_id": 1},
            ).status_code
            == 404
        )
        assert (
            other.post(
                f"/statements/{statement_id}/movements/{movement['id']}/ignore"
            ).status_code
            == 404
        )
        assert other.delete(f"/statements/{statement_id}").status_code == 404
