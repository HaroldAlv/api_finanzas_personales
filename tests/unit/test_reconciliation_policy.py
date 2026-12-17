"""Política de categorías y normalización de llaves (Módulo C)."""

import pytest
from sqlmodel import select

from app.models.financial import Category
from app.models.reconciliation import CategorizationRule, ConceptMemory
from app.services.reconciliation import apply_category_policy, normalize_key
from tests.support.constants import OWN_PHONE, TEST_TENANT

pytestmark = pytest.mark.unit


def _category_id(session, name: str) -> int:
    return session.exec(select(Category).where(Category.name == name)).first().id


def test_informative_concept_wins_over_loan_policy(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(
        concept_raw="arepa",
        category_id=_category_id(session, "Alimentación"),
        destination_key="3008463640",
    )
    changed = apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    assert changed is True
    assert tx.category_id == _category_id(session, "Alimentación")
    assert tx.status == "Confirmed"


def test_informative_concept_can_come_from_rules(
    session, transaction_factory, movement_factory
):
    session.add(
        CategorizationRule(
            tenant_id=TEST_TENANT,
            keyword="mercado",
            category_id=_category_id(session, "Hogar"),
            priority=10,
        )
    )
    session.commit()
    tx = transaction_factory(
        concept_raw="mercado de la semana", destination_key="3008463640"
    )

    apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    assert tx.category_id == _category_id(session, "Hogar")
    assert tx.status == "Confirmed"


def test_tr_to_third_party_becomes_loan(session, transaction_factory, movement_factory):
    tx = transaction_factory(concept_raw="tr", destination_key="3008463640")

    apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    assert tx.category_id == _category_id(session, "Préstamos")
    assert tx.status == "Confirmed"


def test_tr_to_own_account_requires_review(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr", destination_key=OWN_PHONE)

    apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    assert tx.category_id == _category_id(session, "Otros")
    assert tx.status == "PendingReview"


def test_nu_pse_payment_goes_to_debts(session, transaction_factory, movement_factory):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(subtype="pse", payee_name="Pago tarjeta Nu", entity="Nu")

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Deudas")
    assert tx.status == "Confirmed"


def test_non_informative_card_stays_pending(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(subtype="card", payee_name=None, payee_key=None)

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Otros")
    assert tx.status == "PendingReview"


def test_concept_memory_takes_precedence_over_rules(
    session, transaction_factory, movement_factory
):
    memory = ConceptMemory(
        tenant_id=TEST_TENANT,
        concept_normalized="MERCADO",
        category_id=_category_id(session, "Salud"),
        times_used=1,
    )
    session.add(memory)
    session.add(
        CategorizationRule(
            tenant_id=TEST_TENANT,
            keyword="mercado",
            category_id=_category_id(session, "Hogar"),
            priority=1,
        )
    )
    session.commit()
    tx = transaction_factory(concept_raw="mercado", destination_key="3008463640")

    apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    assert tx.category_id == _category_id(session, "Salud")
    assert tx.status == "Confirmed"
    assert session.get(ConceptMemory, memory.id).times_used == 2


def test_informative_concept_is_remembered(session, transaction_factory, movement_factory):
    tx = transaction_factory(
        concept_raw="arepa",
        category_id=_category_id(session, "Alimentación"),
    )

    apply_category_policy(session, TEST_TENANT, tx, movement_factory())

    remembered = session.exec(
        select(ConceptMemory).where(
            ConceptMemory.tenant_id == TEST_TENANT,
            ConceptMemory.concept_normalized == "AREPA",
        )
    ).first()
    assert remembered is not None
    assert remembered.category_id == _category_id(session, "Alimentación")
    assert remembered.times_used == 1


def test_payroll_without_informative_concept_goes_to_salario(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(
        subtype="payroll", direction="credit", amount=3_053_500.0
    )

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Salario")
    assert tx.status == "Confirmed"


def test_interest_without_informative_concept_goes_to_intereses(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(subtype="interest", direction="credit", amount=80.41)

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Intereses")
    assert tx.status == "Confirmed"


def test_internal_transfer_without_informative_concept(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(subtype="internal", amount=5_000.0)

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Transferencias internas")
    assert tx.status == "Confirmed"


def test_qr_merchant_without_informative_concept_stays_pending(
    session, transaction_factory, movement_factory
):
    tx = transaction_factory(concept_raw="tr")
    movement = movement_factory(subtype="qr", payee_key="0091871510")

    apply_category_policy(session, TEST_TENANT, tx, movement)

    assert tx.category_id == _category_id(session, "Otros")
    assert tx.status == "PendingReview"


def test_normalize_key_removes_country_code_and_separators():
    assert normalize_key("+57 301 291 0683") == "3012910683"
    assert normalize_key("573012910683") == "3012910683"
    assert normalize_key("@hab909") == "@HAB909"
    assert normalize_key(" 00-918-715-10 ") == "0091871510"
