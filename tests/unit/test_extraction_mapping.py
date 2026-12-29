"""Mapeo determinista de la respuesta de IA al resultado de extracción."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.services.ai_extraction import ExtractionError, _build_extraction_result

pytestmark = pytest.mark.unit

CATEGORIES = [
    SimpleNamespace(id=1, name="Alimentación", type="expense"),
    SimpleNamespace(id=2, name="Otros", type="expense"),
    SimpleNamespace(id=3, name="Salario", type="income"),
    SimpleNamespace(id=4, name="Transferencias internas", type="transfer"),
]
ACCOUNTS = [SimpleNamespace(id=10, name="Banco Caja Social")]


def _base(**overrides):
    data = {
        "amount": 5000.0,
        "date": "2026-10-30",
        "time": "10:28",
        "direction": "expense",
        "concept": "arepa",
        "payment_method": "debit_card",
        "name_destination": "AREPAS EL PUNTO",
        "name_from": "HAROLD ANDRES AGUILAR BELTRAN",
        "destination_key": "0092359624",
        "destination_entity": "Davivienda",
        "cost": 0.0,
        "source_reference": "47214941069586399462349803316720980",
        "source_platform": "bre_b",
        "from_account": "Banco Caja Social",
        "destination_account": None,
        "suggested_category": "Alimentación",
        "confidence": 0.95,
    }
    data.update(overrides)
    return data


def test_maps_all_generic_fields():
    result = _build_extraction_result(_base(), CATEGORIES, ACCOUNTS, "bre_b")

    assert result.amount == 5000.0
    assert result.date == datetime(2026, 10, 30, 10, 28)
    assert result.concept_raw == "arepa"
    assert result.description == "arepa"
    assert result.transaction_type == "expense"
    assert result.payment_method == "debit_card"
    assert result.name_destination == "AREPAS EL PUNTO"
    assert result.destination_key == "0092359624"
    assert result.destination_entity == "Davivienda"
    assert result.cost == 0.0
    assert result.source_reference == "47214941069586399462349803316720980"
    assert result.source_platform == "bre_b"
    assert result.suggested_category_id == 1
    assert result.suggested_from_account_id == 10
    assert result.confidence == 0.95
    # Los campos específicos del banco quedan disponibles en el JSON
    assert result.raw_response["source_reference"] == "47214941069586399462349803316720980"


def test_tr_uses_destination_description():
    result = _build_extraction_result(
        _base(concept="tr", name_destination="ESTIVEN DANILO SANTA"),
        CATEGORIES,
        ACCOUNTS,
    )
    assert result.concept_raw == "tr"
    assert result.description == "Pago a ESTIVEN DANILO SANTA"


def test_income_direction_and_category():
    result = _build_extraction_result(
        _base(direction="income", concept="nomina", suggested_category="Salario"),
        CATEGORIES,
        ACCOUNTS,
    )
    assert result.transaction_type == "income"
    assert result.suggested_category_id == 3


def test_transfer_to_own_account_is_expense_with_concept():
    # Decisión: mover dinero a una cuenta propia se registra como gasto
    # (sale de la cuenta conciliada) y el concepto manda.
    result = _build_extraction_result(
        _base(direction="transfer", concept="ahorro nequi"),
        CATEGORIES,
        ACCOUNTS,
    )
    assert result.transaction_type == "expense"
    assert result.description == "ahorro nequi"


def test_category_must_match_direction():
    # Una categoría de ingreso no debe asignarse a un gasto
    result = _build_extraction_result(
        _base(direction="expense", suggested_category="Salario"),
        CATEGORIES,
        ACCOUNTS,
    )
    assert result.suggested_category_id is None


def test_category_fuzzy_match_without_accent():
    result = _build_extraction_result(
        _base(suggested_category="Alimentacion"), CATEGORIES, ACCOUNTS
    )
    assert result.suggested_category_id == 1


def test_missing_time_keeps_midnight():
    result = _build_extraction_result(_base(time=None), CATEGORIES, ACCOUNTS)
    assert result.date == datetime(2026, 10, 30, 0, 0)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("cash", "cash"),
        ("Tarjeta de crédito", "credit_card"),
        ("tarjeta débito", "debit_card"),
        ("credit_card", "credit_card"),
        ("transferencia", "bank_transfer"),
        ("digital_wallet", "bank_transfer"),
        ("billetera Nequi", "bank_transfer"),
        ("Daviplata", "bank_transfer"),
        ("desconocido", "bank_transfer"),
        (None, "bank_transfer"),
    ],
)
def test_payment_method_is_normalized(raw, expected):
    result = _build_extraction_result(
        _base(payment_method=raw), CATEGORIES, ACCOUNTS
    )
    assert result.payment_method == expected


@pytest.mark.parametrize(
    "override",
    [
        {"amount": 0},
        {"amount": None},
        {"date": "30/10/2026"},
        {"date": None},
        {"name_destination": ""},
        {"name_destination": "Desconocido"},
    ],
)
def test_invalid_payload_raises(override):
    with pytest.raises(ExtractionError):
        _build_extraction_result(_base(**override), CATEGORIES, ACCOUNTS)
