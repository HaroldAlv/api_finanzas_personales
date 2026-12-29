"""Importación de extractos bancarios al Módulo C.

Convierte el resultado del parser (``ParsedStatement``) en filas persistentes de
``BankStatement`` + ``BankMovement``. La importación es idempotente:

- primero busca por ``source_hash`` (mismo PDF, aunque cambie la ruta),
- luego por cuenta + periodo (mismo extracto subido de nuevo).

No concilia: eso lo hace ``reconciliation.reconcile_statement`` para poder
re-ejecutar la cascada sin volver a leer el PDF.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import delete
from sqlmodel import Session, select

from app.models.financial import Account, OWN_ACCOUNT_TYPES
from app.models.reconciliation import BankMovement, BankStatement
from app.services.statement_parser import ParsedStatement

# Nombre esperado de la cuenta según el formato del extracto. Si no se indica
# ``account_id`` se usa la primera cuenta bancaria que coincida.
ACCOUNT_HINTS = {
    "pdf_bcs": ("caja social",),
}


class StatementImportError(Exception):
    """No se pudo importar el extracto (cuenta inexistente, etc.)."""


@dataclass
class StatementImportResult:
    statement: BankStatement
    created: bool
    movements_created: int
    replaced: bool


def resolve_account_id(
    session: Session,
    account_id: Optional[int],
    parsed: ParsedStatement,
) -> int:
    """Resuelve la cuenta destino de la importación."""
    if account_id is not None:
        account = session.get(Account, account_id)
        if not account or account.type not in OWN_ACCOUNT_TYPES:
            raise StatementImportError(
                f"La cuenta {account_id} no existe o no es una cuenta propia."
            )
        return account.id

    accounts = session.exec(
        select(Account).where(Account.type == "bank")
    ).all()
    hints = ACCOUNT_HINTS.get(parsed.source_format, ())
    for account in accounts:
        name = (account.name or "").lower()
        if any(hint in name for hint in hints):
            return account.id

    if accounts:
        return accounts[0].id

    raise StatementImportError(
        "No hay cuentas bancarias registradas; indica 'account_id' al importar."
    )


def find_imported_statement(
    session: Session,
    tenant_id: Optional[str],
    source_hash: Optional[str],
) -> Optional[BankStatement]:
    """Busca un extracto ya importado con el mismo PDF."""
    if not source_hash:
        return None
    return session.exec(
        select(BankStatement).where(
            BankStatement.tenant_id == tenant_id,
            BankStatement.source_hash == source_hash,
            BankStatement.is_active == True,  # noqa: E712
        )
    ).first()


def _find_existing_statement(
    session: Session,
    tenant_id: Optional[str],
    account_id: int,
    parsed: ParsedStatement,
    source_hash: Optional[str],
) -> Optional[BankStatement]:
    if source_hash:
        existing = session.exec(
            select(BankStatement).where(
                BankStatement.tenant_id == tenant_id,
                BankStatement.account_id == account_id,
                BankStatement.source_hash == source_hash,
                BankStatement.is_active == True,  # noqa: E712
            )
        ).first()
        if existing:
            return existing

    return session.exec(
        select(BankStatement).where(
            BankStatement.tenant_id == tenant_id,
            BankStatement.account_id == account_id,
            BankStatement.period_start == parsed.period_start,
            BankStatement.period_end == parsed.period_end,
            BankStatement.is_active == True,  # noqa: E712
        )
    ).first()


def _build_statement(
    tenant_id: Optional[str],
    account_id: int,
    parsed: ParsedStatement,
    source_hash: Optional[str],
    original_file_path: Optional[str],
) -> BankStatement:
    return BankStatement(
        tenant_id=tenant_id,
        account_id=account_id,
        period_start=parsed.period_start,
        period_end=parsed.period_end,
        opening_balance=parsed.opening_balance,
        closing_balance=parsed.closing_balance,
        total_debits=parsed.total_debits,
        total_credits=parsed.total_credits,
        interest_amount=parsed.interest_amount,
        account_number_masked=parsed.account_number_masked,
        source_format=parsed.source_format,
        original_file_path=original_file_path,
        source_hash=source_hash,
        password_protected=parsed.password_protected,
        status="Imported",
        movement_count=len(parsed.movements),
        processed_at=datetime.utcnow(),
    )


def import_statement(
    session: Session,
    tenant_id: Optional[str],
    parsed: ParsedStatement,
    *,
    account_id: Optional[int] = None,
    source_hash: Optional[str] = None,
    original_file_path: Optional[str] = None,
    replace: bool = False,
) -> StatementImportResult:
    """Persiste un extracto ya parseado y validado."""
    resolved_account_id = resolve_account_id(session, account_id, parsed)
    existing = _find_existing_statement(
        session, tenant_id, resolved_account_id, parsed, source_hash
    )

    if existing and not replace:
        return StatementImportResult(
            statement=existing,
            created=False,
            movements_created=0,
            replaced=False,
        )

    if existing:
        # Reimportación explícita: se desvinculan las transacciones conciliadas
        # y se reemplazan los movimientos del extracto.
        from app.services.reconciliation import reset_statement_matches

        reset_statement_matches(session, existing)
        session.exec(
            delete(BankMovement).where(BankMovement.statement_id == existing.id)
        )
        existing.account_id = resolved_account_id
        existing.period_start = parsed.period_start
        existing.period_end = parsed.period_end
        existing.opening_balance = parsed.opening_balance
        existing.closing_balance = parsed.closing_balance
        existing.total_debits = parsed.total_debits
        existing.total_credits = parsed.total_credits
        existing.interest_amount = parsed.interest_amount
        existing.account_number_masked = parsed.account_number_masked
        existing.source_format = parsed.source_format
        existing.original_file_path = original_file_path
        existing.source_hash = source_hash
        existing.password_protected = parsed.password_protected
        existing.status = "Imported"
        existing.movement_count = len(parsed.movements)
        existing.error_message = None
        existing.processed_at = datetime.utcnow()
        statement = existing
        replaced = True
        created = False
    else:
        statement = _build_statement(
            tenant_id, resolved_account_id, parsed, source_hash, original_file_path
        )
        replaced = False
        created = True

    session.add(statement)
    session.commit()
    session.refresh(statement)

    movements = [
        BankMovement(
            tenant_id=tenant_id,
            statement_id=statement.id,
            movement_date=movement.movement_date,
            description=movement.description,
            bank_reference=movement.bank_reference,
            place=movement.place,
            amount=movement.amount,
            direction=movement.direction,
            balance_after=movement.balance_after,
            raw_text=movement.raw_text or None,
            payee_key=movement.payee_key,
            payee_name=movement.payee_name,
            entity=movement.entity,
            subtype=movement.subtype,
            match_status="unmatched",
        )
        for movement in parsed.movements
    ]
    session.add_all(movements)

    statement.movement_count = len(movements)
    statement.processed_at = datetime.utcnow()
    session.add(statement)
    session.commit()
    session.refresh(statement)

    return StatementImportResult(
        statement=statement,
        created=created,
        movements_created=len(movements),
        replaced=replaced,
    )
