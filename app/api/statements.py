"""API del Módulo C: carga de extractos y conciliación bancaria."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlmodel import Session, select

from app.core.security import get_tenant_id
from app.db.database import get_session
from app.models.financial import Transaction
from app.models.reconciliation import BankMovement, BankStatement
from app.schemas.statement import (
    BankMovementResponse,
    BankStatementDetail,
    BankStatementSummary,
    ManualMatchRequest,
    ParsedMovementResponse,
    ParsedStatementResponse,
    ReconcileResponse,
    StatementImportResponse,
)
from app.services.file_handler import compute_sha256, save_upload_file
from app.services.reconciliation import (
    ReconciliationError,
    ReconciliationSummary,
    ignore_movement,
    match_manually,
    reconcile_statement,
    reset_statement_matches,
)
from app.services.statement_import import (
    StatementImportError,
    find_imported_statement,
    import_statement as import_parsed_statement,
)
from app.services.statement_parser import StatementParseError, parse_statement_pdf

router = APIRouter(prefix="/statements", tags=["Statements"])


# ── Utilidades ─────────────────────────────────────────────────────────


def _get_statement(
    session: Session, statement_id: int, tenant_id: str
) -> BankStatement:
    statement = session.get(BankStatement, statement_id)
    if (
        not statement
        or statement.tenant_id != tenant_id
        or not statement.is_active
    ):
        raise HTTPException(status_code=404, detail="Extracto no encontrado")
    return statement


def _get_movement(
    session: Session, statement_id: int, movement_id: int, tenant_id: str
) -> BankMovement:
    movement = session.get(BankMovement, movement_id)
    if (
        not movement
        or movement.statement_id != statement_id
        or movement.tenant_id != tenant_id
        or not movement.is_active
    ):
        raise HTTPException(status_code=404, detail="Movimiento no encontrado")
    return movement


def _reconcile_response(summary: ReconciliationSummary) -> ReconcileResponse:
    return ReconcileResponse(
        statement_id=summary.statement_id,
        total_movements=summary.total_movements,
        matched=summary.matched,
        matched_by_key=summary.matched_by_key,
        matched_by_name=summary.matched_by_name,
        matched_by_date=summary.matched_by_date,
        suggested=summary.suggested,
        unmatched=summary.unmatched,
        already_matched=summary.already_matched,
        categories_updated=summary.categories_updated,
        unmatched_movement_ids=summary.unmatched_movement_ids,
    )


def _statement_detail(
    statement: BankStatement, movements: List[BankMovement]
) -> BankStatementDetail:
    base = BankStatementSummary.model_validate(statement).model_dump()
    return BankStatementDetail(
        **base,
        movements=[
            BankMovementResponse.model_validate(movement) for movement in movements
        ],
    )


# ── Carga y parsing ────────────────────────────────────────────────────


@router.post("/parse", response_model=ParsedStatementResponse)
async def parse_statement(
    file: UploadFile = File(...),
    password: Optional[str] = Form(None),
    account_id: Optional[int] = Form(None),
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Parsea y valida un extracto sin guardarlo (vista previa)."""
    file_path = await save_upload_file(file, tenant_id)
    source_hash = compute_sha256(file_path)

    try:
        parsed = parse_statement_pdf(file_path, password=password or None)
    except StatementParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = find_imported_statement(session, tenant_id, source_hash)

    return ParsedStatementResponse(
        period_start=parsed.period_start,
        period_end=parsed.period_end,
        opening_balance=parsed.opening_balance,
        closing_balance=parsed.closing_balance,
        total_debits=parsed.total_debits,
        total_credits=parsed.total_credits,
        interest_amount=parsed.interest_amount,
        account_number_masked=parsed.account_number_masked,
        source_format=parsed.source_format,
        password_protected=parsed.password_protected,
        movement_count=len(parsed.movements),
        movements=[
            ParsedMovementResponse.model_validate(movement)
            for movement in parsed.movements
        ],
        already_imported=existing is not None,
        existing_statement_id=existing.id if existing else None,
    )


@router.post("/import", response_model=StatementImportResponse)
async def import_statement(
    file: UploadFile = File(...),
    password: Optional[str] = Form(None),
    account_id: Optional[int] = Form(None),
    replace: bool = Form(False),
    reconcile: bool = Form(True),
    window_days: int = Form(3),
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Parsea, guarda y (opcionalmente) concilia un extracto."""
    if window_days < 0 or window_days > 31:
        raise HTTPException(status_code=400, detail="window_days debe estar entre 0 y 31.")

    file_path = await save_upload_file(file, tenant_id)
    source_hash = compute_sha256(file_path)

    try:
        parsed = parse_statement_pdf(file_path, password=password or None)
    except StatementParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        result = import_parsed_statement(
            session,
            tenant_id,
            parsed,
            account_id=account_id,
            source_hash=source_hash,
            original_file_path=file_path,
            replace=replace,
        )
    except StatementImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    summary = None
    if reconcile:
        summary = reconcile_statement(
            session, tenant_id, result.statement, window_days=window_days
        )

    if result.created:
        message = "Extracto importado correctamente."
    elif result.replaced:
        message = "Extracto reemplazado y conciliado de nuevo."
    else:
        message = "El extracto ya estaba importado; se reutiliza el existente."

    return StatementImportResponse(
        statement=BankStatementSummary.model_validate(result.statement),
        imported=result.created,
        replaced=result.replaced,
        movements_created=result.movements_created,
        reconciliation=_reconcile_response(summary) if summary else None,
        message=message,
    )


# ── Consulta ───────────────────────────────────────────────────────────


@router.get("", response_model=List[BankStatementSummary])
def list_statements(
    status: Optional[str] = None,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    query = select(BankStatement).where(
        BankStatement.tenant_id == tenant_id,
        BankStatement.is_active == True,  # noqa: E712
    )
    if status:
        query = query.where(BankStatement.status == status)
    return session.exec(query.order_by(BankStatement.period_end.desc())).all()


@router.get("/{statement_id}", response_model=BankStatementDetail)
def get_statement(
    statement_id: int,
    match_status: Optional[str] = None,
    subtype: Optional[str] = None,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    statement = _get_statement(session, statement_id, tenant_id)

    query = select(BankMovement).where(
        BankMovement.statement_id == statement.id,
        BankMovement.is_active == True,  # noqa: E712
    )
    if match_status:
        query = query.where(BankMovement.match_status == match_status)
    if subtype:
        query = query.where(BankMovement.subtype == subtype)

    movements = session.exec(
        query.order_by(BankMovement.movement_date, BankMovement.id)
    ).all()
    return _statement_detail(statement, movements)


# ── Conciliación ───────────────────────────────────────────────────────


@router.post("/{statement_id}/reconcile", response_model=ReconcileResponse)
def reconcile(
    statement_id: int,
    reset: bool = Query(False),
    window_days: int = Query(3, ge=0, le=31),
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Ejecuta la cascada de conciliación del extracto."""
    statement = _get_statement(session, statement_id, tenant_id)
    summary = reconcile_statement(
        session, tenant_id, statement, reset=reset, window_days=window_days
    )
    return _reconcile_response(summary)


@router.post(
    "/{statement_id}/movements/{movement_id}/match",
    response_model=BankMovementResponse,
)
def manual_match(
    statement_id: int,
    movement_id: int,
    payload: ManualMatchRequest,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Vincula manualmente un movimiento con una transacción."""
    statement = _get_statement(session, statement_id, tenant_id)
    movement = _get_movement(session, statement.id, movement_id, tenant_id)

    transaction = session.get(Transaction, payload.transaction_id)
    if (
        not transaction
        or transaction.tenant_id != tenant_id
        or not transaction.is_active
    ):
        raise HTTPException(status_code=404, detail="Transacción no encontrada")

    expected_type = "income" if movement.direction == "credit" else "expense"
    if transaction.transaction_type != expected_type:
        raise HTTPException(
            status_code=400,
            detail=(
                f"El movimiento es '{movement.direction}' y la transacción es "
                f"'{transaction.transaction_type}'."
            ),
        )
    if abs(transaction.amount - movement.amount) > 0.01:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Los montos no coinciden: movimiento {movement.amount:,.2f} "
                f"vs transacción {transaction.amount:,.2f}."
            ),
        )

    try:
        movement = match_manually(session, tenant_id, movement, transaction)
    except ReconciliationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return movement


@router.post(
    "/{statement_id}/movements/{movement_id}/ignore",
    response_model=BankMovementResponse,
)
def ignore(
    statement_id: int,
    movement_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Marca un movimiento como ignorado (no se vuelve a conciliar)."""
    statement = _get_statement(session, statement_id, tenant_id)
    movement = _get_movement(session, statement.id, movement_id, tenant_id)
    return ignore_movement(session, movement)


@router.delete("/{statement_id}")
def delete_statement(
    statement_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Soft delete del extracto (y desvincula sus transacciones)."""
    statement = _get_statement(session, statement_id, tenant_id)
    reset_statement_matches(session, statement)

    movements = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).all()
    for movement in movements:
        movement.is_active = False
        session.add(movement)

    statement.is_active = False
    session.add(statement)
    session.commit()
    return {"message": "Extracto eliminado", "statement_id": statement.id}
