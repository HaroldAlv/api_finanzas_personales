"""Importación de extractos y conciliación (Módulo C).

Usa el extracto real de agosto 2026 como fixture. Además de validar el parser,
estas pruebas comprueban la cascada de conciliación con transacciones sintéticas
que imitan los comprobantes de Bre-B.
"""

from datetime import timedelta

import pytest
from sqlmodel import select

from app.core.config import settings
from app.models.financial import Category, Transaction
from app.models.reconciliation import BankMovement, BankStatement
from app.services.reconciliation import (
    ReconciliationError,
    ignore_movement,
    match_manually,
    reconcile_statement,
)
from app.services.statement_import import import_statement
from tests.support.constants import AGOSTO_PDF, OWN_ALIAS, OWN_PHONE, TEST_TENANT
from tests.support.factories import create_synthetic_screenshots, mask_name

pytestmark = [
    pytest.mark.integration,
    pytest.mark.statement,
    pytest.mark.skipif(
        not AGOSTO_PDF.exists(), reason="Falta el PDF de ejemplo de agosto"
    ),
]


@pytest.fixture(scope="module")
def parsed(parsed_statement):
    return parsed_statement


def _statement(session, parsed):
    return import_statement(
        session, TEST_TENANT, parsed, source_hash="hash-agosto", replace=True
    ).statement


# ── Importación ────────────────────────────────────────────────────────


def test_import_persists_statement_and_movements(session, parsed):
    result = import_statement(
        session,
        TEST_TENANT,
        parsed,
        source_hash="hash-agosto",
        original_file_path="x.pdf",
    )

    assert result.created is True
    assert result.movements_created == 136
    assert result.statement.movement_count == 136
    assert result.statement.status == "Imported"
    assert result.statement.source_hash == "hash-agosto"
    assert result.statement.account_number_masked == "241**0*3*5**5*7076"

    movements = session.exec(
        select(BankMovement).where(BankMovement.statement_id == result.statement.id)
    ).all()
    assert len(movements) == 136
    assert sum(1 for m in movements if m.subtype == "p2p") == 97
    assert all(m.tenant_id == TEST_TENANT for m in movements)


def test_import_is_idempotent_by_hash(session, parsed):
    first = import_statement(session, TEST_TENANT, parsed, source_hash="hash-agosto")
    second = import_statement(session, TEST_TENANT, parsed, source_hash="hash-agosto")

    assert first.created is True
    assert second.created is False
    assert second.statement.id == first.statement.id
    assert second.movements_created == 0

    total = session.exec(select(BankStatement)).all()
    assert len(total) == 1


def test_reimport_replaces_movements(session, parsed):
    first = import_statement(session, TEST_TENANT, parsed, source_hash="hash-agosto")
    second = import_statement(
        session, TEST_TENANT, parsed, source_hash="hash-agosto", replace=True
    )

    assert second.replaced is True
    assert second.statement.id == first.statement.id
    assert second.movements_created == 136
    movements = session.exec(
        select(BankMovement).where(BankMovement.statement_id == first.statement.id)
    ).all()
    assert len(movements) == 136


# ── Conciliación determinista ──────────────────────────────────────────


def test_august_reconciliation_matches_115_of_117(session, parsed):
    statement = _statement(session, parsed)
    screenshots = create_synthetic_screenshots(session, parsed)
    assert screenshots == 117

    summary = reconcile_statement(session, TEST_TENANT, statement)

    assert summary.total_movements == 136
    # Los 19 movimientos que no son Bre-B (tarjeta, PSE, nómina, etc.) no
    # tienen comprobante y no se intentan emparejar por monto/fecha.
    assert summary.unmatched == 19
    assert summary.matched == 115
    assert summary.matched_by_key == 115
    assert summary.matched_by_date == 0
    assert summary.suggested == 2

    suggested = session.exec(
        select(BankMovement).where(BankMovement.match_status == "suggested")
    ).all()
    assert {m.match_signals["reason"] for m in suggested} == {"ambiguous_key"}
    assert all(m.payee_key == "3118517073" for m in suggested)


def test_matched_transactions_get_category_policy(session, parsed):
    statement = _statement(session, parsed)
    create_synthetic_screenshots(session, parsed)
    reconcile_statement(session, TEST_TENANT, statement)

    categories = {
        category.name: category.id for category in session.exec(select(Category)).all()
    }
    linked = session.exec(
        select(Transaction).where(Transaction.reconciliation_status == "matched")
    ).all()
    assert len(linked) == 115

    own = [
        tx
        for tx in linked
        if tx.destination_key in {OWN_PHONE, OWN_ALIAS}
    ]
    assert len(own) == 38
    assert all(tx.category_id == categories["Otros"] for tx in own)
    assert all(tx.status == "PendingReview" for tx in own)

    third_party = [
        tx
        for tx in linked
        if tx.destination_key not in {OWN_PHONE, OWN_ALIAS}
        and not (tx.destination_key or "").startswith("00")
    ]
    assert len(third_party) == 57
    assert all(tx.category_id == categories["Préstamos"] for tx in third_party)
    assert all(tx.status == "Confirmed" for tx in third_party)


# ── Señales alternativas ───────────────────────────────────────────────


def test_masked_name_matches_when_key_is_missing(
    session, parsed, transaction_factory
):
    statement = _statement(session, parsed)
    movement = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).first()

    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date,
        description="Comprobante",
        name_destination=mask_name(movement.payee_name),
        concept_raw="tr",
        destination_key=None,
    )

    summary = reconcile_statement(session, TEST_TENANT, statement)

    matched = session.exec(
        select(BankMovement).where(BankMovement.id == movement.id)
    ).first()
    assert matched.match_status == "matched"
    assert matched.match_signals["reason"] in {"masked_name", "name"}
    assert summary.matched_by_name == 1


def test_date_outside_window_does_not_match(
    session, parsed, transaction_factory
):
    statement = _statement(session, parsed)
    movement = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).first()

    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date + timedelta(days=5),
        description="Comprobante",
        name_destination="OTRA PERSONA",
        concept_raw="tr",
        destination_key=None,
    )

    summary = reconcile_statement(session, TEST_TENANT, statement)

    assert summary.unmatched == 136


def test_duplicate_candidates_are_suggested_not_matched(
    session, parsed, transaction_factory
):
    statement = _statement(session, parsed)
    movement = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).first()

    for _ in range(2):
        transaction_factory(
            amount=movement.amount,
            date=movement.movement_date,
            description="Comprobante",
            name_destination="IGUAL",
            concept_raw="tr",
            destination_key=None,
        )

    summary = reconcile_statement(session, TEST_TENANT, statement)

    refreshed = session.get(BankMovement, movement.id)
    assert refreshed.match_status == "suggested"
    assert refreshed.match_signals["candidate_count"] == 2
    assert summary.suggested >= 1


def test_manual_match_and_conflict(session, parsed, transaction_factory):
    statement = _statement(session, parsed)
    movements = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).all()
    first, second = movements[0], movements[1]

    tx = transaction_factory(
        amount=first.amount,
        date=first.movement_date,
        destination_key=first.payee_key,
    )
    match_manually(session, TEST_TENANT, first, tx)
    assert first.match_status == "matched"
    assert tx.reconciliation_status == "manual"

    with pytest.raises(ReconciliationError):
        match_manually(session, TEST_TENANT, second, tx)


# ── Señales por nombre y fecha ─────────────────────────────────────────


def _unique_matchable_movement(parsed):
    counts: dict[float, int] = {}
    for candidate in parsed.movements:
        if candidate.subtype in {"p2p", "qr"} and candidate.payee_name:
            counts[candidate.amount] = counts.get(candidate.amount, 0) + 1
    return next(
        movement
        for movement in parsed.movements
        if movement.subtype in {"p2p", "qr"}
        and movement.payee_name
        and counts[movement.amount] == 1
    )


def test_full_name_matches_without_key(session, parsed, transaction_factory):
    statement = _statement(session, parsed)
    target = _unique_matchable_movement(parsed)
    movement = session.exec(
        select(BankMovement).where(
            BankMovement.statement_id == statement.id,
            BankMovement.amount == target.amount,
        )
    ).first()

    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date,
        description="Comprobante",
        name_destination=movement.payee_name,
        concept_raw="tr",
        destination_key=None,
    )

    summary = reconcile_statement(session, TEST_TENANT, statement)

    refreshed = session.get(BankMovement, movement.id)
    assert refreshed.match_status == "matched"
    assert refreshed.match_signals["reason"] == "name"
    assert summary.matched_by_name == 1


def test_closest_date_matches_without_key_or_name(
    session, parsed, transaction_factory
):
    statement = _statement(session, parsed)
    target = _unique_matchable_movement(parsed)
    movement = session.exec(
        select(BankMovement).where(
            BankMovement.statement_id == statement.id,
            BankMovement.amount == target.amount,
        )
    ).first()

    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date + timedelta(days=2),
        description="Comprobante",
        name_destination="OTRA PERSONA",
        concept_raw="tr",
        destination_key=None,
    )

    summary = reconcile_statement(session, TEST_TENANT, statement)

    refreshed = session.get(BankMovement, movement.id)
    assert refreshed.match_status == "matched"
    assert refreshed.match_signals["reason"] == "closest_date"
    assert refreshed.match_signals["date_diff_days"] == 2.0
    assert summary.matched_by_date == 1


def test_custom_window_days_controls_date_matching(
    session, parsed, transaction_factory
):
    statement = _statement(session, parsed)
    target = _unique_matchable_movement(parsed)
    movement = session.exec(
        select(BankMovement).where(
            BankMovement.statement_id == statement.id,
            BankMovement.amount == target.amount,
        )
    ).first()
    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date + timedelta(days=5),
        description="Comprobante",
        name_destination="OTRA PERSONA",
        destination_key=None,
    )

    narrow = reconcile_statement(
        session, TEST_TENANT, statement, window_days=3
    )
    assert narrow.matched == 0
    assert narrow.unmatched == 136

    wide = reconcile_statement(session, TEST_TENANT, statement, window_days=7)
    assert wide.matched_by_date == 1
    assert session.get(BankMovement, movement.id).match_status == "matched"


def test_reset_recomputes_matches(session, parsed, transaction_factory):
    statement = _statement(session, parsed)
    target = _unique_matchable_movement(parsed)
    movement = session.exec(
        select(BankMovement).where(
            BankMovement.statement_id == statement.id,
            BankMovement.amount == target.amount,
        )
    ).first()
    transaction_factory(
        amount=movement.amount,
        date=movement.movement_date,
        destination_key=movement.payee_key,
    )

    first = reconcile_statement(session, TEST_TENANT, statement)
    assert first.matched == 1

    second = reconcile_statement(session, TEST_TENANT, statement)
    assert second.matched == 0
    assert second.already_matched == 1

    reset = reconcile_statement(session, TEST_TENANT, statement, reset=True)
    assert reset.matched == 1
    assert reset.already_matched == 0


def test_ignored_movement_is_not_reconciled(session, parsed, transaction_factory):
    statement = _statement(session, parsed)
    target = _unique_matchable_movement(parsed)
    movement = session.exec(
        select(BankMovement).where(
            BankMovement.statement_id == statement.id,
            BankMovement.amount == target.amount,
        )
    ).first()
    tx = transaction_factory(
        amount=movement.amount,
        date=movement.movement_date,
        destination_key=movement.payee_key,
    )

    reconcile_statement(session, TEST_TENANT, statement)
    session.refresh(movement)
    assert movement.match_status == "matched"

    ignore_movement(session, movement)
    assert movement.match_status == "ignored"

    summary = reconcile_statement(session, TEST_TENANT, statement, reset=True)

    refreshed = session.get(BankMovement, movement.id)
    assert refreshed.match_status == "ignored"
    assert summary.matched == 0
    assert summary.unmatched == 135
    session.refresh(tx)
    assert tx.reconciliation_status == "unmatched"
