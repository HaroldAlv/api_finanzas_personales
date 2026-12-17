"""Parser de extractos de Banco Caja Social (formato agosto 2026).

Usa el PDF real como fixture. Si el archivo no está disponible, las pruebas que
lo necesitan se saltan (no fallan en un entorno sin datos). El extracto de junio
requiere además ``STATEMENT_PASSWORD``.
"""

from datetime import datetime

import pytest

from app.core.config import settings
from app.services.statement_parser import (
    StatementParseError,
    _split_body,
    _split_payee,
    parse_statement_pdf,
)
from tests.support.constants import AGOSTO_PDF as PDF
from tests.support.constants import JUNIO_PDF

pytestmark = pytest.mark.statement


@pytest.fixture(scope="module")
def statement(parsed_statement):
    return parsed_statement


# ── Encabezado ─────────────────────────────────────────────────────────


def test_header_period_and_account(statement):
    assert statement.period_start == datetime(2026, 8, 1)
    assert statement.period_end == datetime(2026, 8, 31)
    assert statement.account_number_masked == "241**0*3*5**5*7076"


def test_header_balances(statement):
    assert statement.opening_balance == 4_211_389.99
    assert statement.total_credits == 6_254_086.41
    assert statement.total_debits == 7_336_916.66
    assert statement.interest_amount == 80.41
    assert statement.closing_balance == 3_128_559.74


def test_totals_are_validated(statement):
    credits = sum(m.amount for m in statement.movements if m.direction == "credit")
    debits = sum(m.amount for m in statement.movements if m.direction == "debit")
    assert round(credits, 2) == statement.total_credits
    assert round(debits, 2) == statement.total_debits
    assert (
        round(
            statement.opening_balance + credits - debits, 2
        )
        == statement.closing_balance
    )


# ── Movimientos ────────────────────────────────────────────────────────


def test_movement_counts(statement):
    assert len(statement.movements) == 136
    assert sum(1 for m in statement.movements if m.direction == "debit") == 132
    assert sum(1 for m in statement.movements if m.direction == "credit") == 4


def test_subtype_counts(statement):
    counts = {}
    for movement in statement.movements:
        counts[movement.subtype] = counts.get(movement.subtype, 0) + 1

    assert counts == {
        "p2p": 97,
        "qr": 20,
        "card": 13,
        "internal": 2,
        "payroll": 2,
        "pse": 1,
        "interest": 1,
    }


def test_movements_are_chronological_with_running_balance(statement):
    previous = statement.opening_balance
    dates = []
    for movement in statement.movements:
        assert movement.balance_after is not None
        delta = round(movement.balance_after - previous, 2)
        assert abs(delta) == pytest.approx(movement.amount, abs=0.01)
        assert (delta > 0) == (movement.direction == "credit")
        dates.append(movement.movement_date)
        previous = movement.balance_after

    assert dates == sorted(dates)
    assert previous == statement.closing_balance


def test_first_movement(statement):
    first = statement.movements[0]
    assert first.movement_date == datetime(2026, 8, 1)
    assert first.amount == 40_000.00
    assert first.direction == "debit"
    assert first.bank_reference == "0113P2P0"
    assert first.place == "EL ENSUENO"
    assert first.payee_name == "ANDRES FELIPE ALVIS BERNA"
    assert first.payee_key == "3012910683"
    assert first.entity == "Nequi"
    assert first.subtype == "p2p"


def test_p2p_movement_with_specific_payee(statement):
    matches = [
        m
        for m in statement.movements
        if m.payee_key == "3008463640" and m.amount == 6_000.00
    ]
    assert len(matches) == 1
    movement = matches[0]
    assert movement.movement_date == datetime(2026, 8, 27)
    assert movement.payee_name == "ESTIVEN DANILO SANTA"
    assert movement.entity == "Daviplata"
    assert movement.subtype == "p2p"
    assert movement.description == "ENVIO DE DINERO BRE-B"
    assert movement.direction == "debit"


def test_qr_merchant_movement(statement):
    avianca = [
        m
        for m in statement.movements
        if m.payee_key == "0091871510" and m.amount == 9_500.00
    ]
    assert len(avianca) == 1
    movement = avianca[0]
    assert movement.subtype == "qr"
    assert movement.payee_name == "AVIANCA"
    assert movement.entity == "Davivienda"
    assert movement.bank_reference == "0078P2M0"
    assert movement.direction == "debit"


def test_pse_payment_keeps_recipient_from_continuation(statement):
    pse = [m for m in statement.movements if m.subtype == "pse"]
    assert len(pse) == 1
    movement = pse[0]
    assert movement.movement_date == datetime(2026, 8, 16)
    assert movement.amount == 166_766.66
    assert movement.bank_reference == "0665755"
    assert movement.place == "INTERNET"
    assert movement.payee_name == "Pago ADDI"
    assert movement.payee_key == "570665755"
    assert movement.direction == "debit"


def test_payroll_is_credit(statement):
    payroll = [m for m in statement.movements if m.subtype == "payroll"]
    assert len(payroll) == 2
    assert all(m.direction == "credit" for m in payroll)
    assert sorted(m.amount for m in payroll) == [3_053_500.00, 3_195_506.00]


def test_internal_movements_are_credit_and_debit_pair(statement):
    internal = [m for m in statement.movements if m.subtype == "internal"]
    assert len(internal) == 2
    assert {m.direction for m in internal} == {"credit", "debit"}
    assert all(m.amount == 5_000.00 for m in internal)


def test_interest_is_credit(statement):
    interest = [m for m in statement.movements if m.subtype == "interest"]
    assert len(interest) == 1
    assert interest[0].amount == 80.41
    assert interest[0].direction == "credit"


def test_every_bre_b_movement_has_a_key(statement):
    bre_b = [m for m in statement.movements if m.subtype in {"p2p", "qr"}]
    assert len(bre_b) == 117
    assert all(m.payee_key for m in bre_b)
    assert all(m.payee_name for m in bre_b)


def test_card_movements_have_no_key(statement):
    cards = [m for m in statement.movements if m.subtype == "card"]
    assert len(cards) == 13
    assert all(m.payee_key is None for m in cards)


# ── Formato junio (anterior, con columna Saldo Bolsillo) ───────────────


@pytest.mark.skipif(
    not JUNIO_PDF.exists() or not settings.STATEMENT_PASSWORD,
    reason="Falta el PDF de junio o STATEMENT_PASSWORD",
)
def test_june_statement_parses_with_previous_format():
    statement = parse_statement_pdf(str(JUNIO_PDF))

    assert statement.password_protected is True
    assert statement.period_start == datetime(2026, 6, 1)
    assert statement.period_end == datetime(2026, 6, 30)
    assert statement.opening_balance == 1_289_711.16
    assert statement.total_debits == 4_482_690.00
    assert statement.total_credits == 7_493_476.77
    assert statement.closing_balance == 4_300_497.93

    assert len(statement.movements) == 105
    assert sum(1 for m in statement.movements if m.direction == "debit") == 98
    assert sum(1 for m in statement.movements if m.direction == "credit") == 7

    # En junio el banco no publica la llave del beneficiario en las filas
    # de transferencia; por eso el emparejamiento era solo ~50%.
    p2p = [m for m in statement.movements if m.subtype == "p2p"]
    assert len(p2p) == 84
    assert sum(1 for m in p2p if m.payee_key) == 0


# ── Errores ────────────────────────────────────────────────────────────


def test_fixture_is_not_encrypted(statement):
    # El PDF de ejemplo abre sin contraseña; el parser lo reporta así.
    assert statement.password_protected is False


@pytest.mark.skipif(not JUNIO_PDF.exists(), reason="Falta el PDF de junio")
def test_wrong_password_on_encrypted_pdf_raises():
    with pytest.raises(StatementParseError, match="contraseña"):
        parse_statement_pdf(str(JUNIO_PDF), password="clave-incorrecta")


def test_missing_file_raises():
    with pytest.raises(StatementParseError):
        parse_statement_pdf("no-existe.pdf", password="x")


# ── Piezas de parsing ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,name,key,entity",
    [
        ("ANDRES FELIPE ALVIS BERNA3012910683 NEQUI", "ANDRES FELIPE ALVIS BERNA", "3012910683", "Nequi"),
        ("MARIA DEL AGUILAR BELTRAN52433781 BANCOLOMBIA", "MARIA DEL AGUILAR BELTRAN", "52433781", "Bancolombia"),
        ("KEVIN ROCHA @KRB191 NU. COLOMBIA COMPANI", "KEVIN ROCHA", "@KRB191", "Nu"),
        ("AVIANCA 0091871510 BANCO DAVIVIENDA", "AVIANCA", "0091871510", "Davivienda"),
        ("Pago ADDI 570665755", "Pago ADDI", "570665755", None),
        ("INTER RAPIDISPNOMINA QUINCENA", "INTER RAPIDISPNOMINA QUINCENA", None, None),
        ("JHOYS NATALIA MUNOZ LIBOGOTA DC COTD*1650", "JHOYS NATALIA MUNOZ LIBOGOTA DC COTD*1650", None, None),
    ],
)
def test_split_payee(text, name, key, entity):
    assert _split_payee(text) == (name, key, entity)


@pytest.mark.parametrize(
    "body,description,document,place",
    [
        ("ENVIO DE DINERO BRE-B QR 0078P2M0 EL ENSUENO", "ENVIO DE DINERO BRE-B QR", "0078P2M0", "EL ENSUENO"),
        ("ENVIO DE DINERO BRE-B 0113P2P0 EL ENSUENO", "ENVIO DE DINERO BRE-B", "0113P2P0", "EL ENSUENO"),
        ("COMPRA EN CANAL ELECTRONI REDEBAN", "COMPRA EN CANAL ELECTRONI", "REDEBAN", None),
        ("ABONO NOMINA 23737510 ACH", "ABONO NOMINA", "23737510", "ACH"),
        ("DEBITO POR PAGOS PSE 0665755 INTERNET", "DEBITO POR PAGOS PSE", "0665755", "INTERNET"),
    ],
)
def test_split_body(body, description, document, place):
    assert _split_body(body) == (description, document, place)
