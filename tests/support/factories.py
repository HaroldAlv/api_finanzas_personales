"""Factorías y helpers para construir datos de prueba."""

from datetime import datetime

from app.core.config import settings
from app.models.financial import Transaction
from app.models.reconciliation import BankMovement
from tests.support.constants import TEST_TENANT


def mask_name(name: str) -> str:
    """Convierte 'ESTIVEN DANILO SANTA' en 'E****N D***O S**A'."""
    words = []
    for word in name.split():
        if len(word) <= 2:
            words.append(word)
        else:
            words.append(word[0] + "*" * (len(word) - 2) + word[-1])
    return " ".join(words)


def build_movement(**overrides) -> BankMovement:
    """Construye un movimiento de extracto en memoria (sin persistir)."""
    base = dict(
        statement_id=1,
        tenant_id=TEST_TENANT,
        movement_date=datetime(2026, 8, 10),
        description="ENVIO DE DINERO BRE-B",
        amount=10_000,
        direction="debit",
        subtype="p2p",
    )
    base.update(overrides)
    return BankMovement(**base)


def build_transaction_data(**overrides) -> dict:
    """Devuelve los campos por defecto de una transacción de prueba."""
    base = dict(
        tenant_id=TEST_TENANT,
        amount=10_000,
        date=datetime(2026, 8, 10),
        description="Pago",
        transaction_type="expense",
        name_from=settings.USER_FULL_NAME,
        name_destination="BENEFICIARIO",
        status="PendingReview",
    )
    base.update(overrides)
    return base


def create_transaction(session, **overrides) -> Transaction:
    """Persiste una transacción de prueba y la devuelve refrescada."""
    tx = Transaction(**build_transaction_data(**overrides))
    session.add(tx)
    session.commit()
    session.refresh(tx)
    return tx


def create_synthetic_screenshots(session, parsed) -> int:
    """Crea una transacción por cada movimiento Bre-B, como si viniera del A1."""
    created = 0
    for movement in parsed.movements:
        if movement.subtype not in {"p2p", "qr"}:
            continue
        session.add(
            Transaction(
                tenant_id=TEST_TENANT,
                amount=movement.amount,
                date=movement.movement_date,
                description="Comprobante Bre-B",
                transaction_type="expense",
                name_from=settings.USER_FULL_NAME,
                name_destination=mask_name(movement.payee_name or "BENEFICIARIO"),
                concept_raw="tr",
                destination_key=movement.payee_key,
                destination_entity=movement.entity,
                source_platform="bre_b",
                source="smart_ingestion",
                status="PendingReview",
            )
        )
        created += 1
    session.commit()
    return created
