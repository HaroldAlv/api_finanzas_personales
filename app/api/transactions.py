from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from sqlalchemy import func, or_
from sqlmodel import Session, select
from typing import List, Optional
from datetime import date, datetime, time, timedelta

from app.db.database import get_session
from app.core.security import get_tenant_id
from app.models.financial import Account, Transaction, Category, OWN_ACCOUNT_TYPES
from app.models.reconciliation import Payee
from app.schemas.transaction import (
    SmartIngestionResponse,
    TransactionCandidatePage,
    TransactionCreate,
    TransactionResponse,
    TransactionType,
    TransactionUpdate,
)
from app.services.file_handler import (
    compute_sha256,
    remove_upload_file,
    save_upload_file,
)
from app.services.ai_extraction import (
    AIProviderNotConfigured,
    DEFAULT_NAME_FROM,
    ExtractionError,
    extract_transaction_data,
)

router = APIRouter(prefix="/transactions", tags=["Transactions"])


def _validate_own_account(session: Session, account_id: Optional[int], field: str) -> None:
    if account_id is None:
        return
    account = session.get(Account, account_id)
    if not account or account.type not in OWN_ACCOUNT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"{field} debe ser una cuenta propia válida (banco, billetera o efectivo).",
        )


def _validate_payee(session: Session, payee_id: Optional[int], tenant_id: str) -> None:
    if payee_id is None:
        return
    payee = session.get(Payee, payee_id)
    if not payee or payee.tenant_id != tenant_id or not payee.is_active:
        raise HTTPException(status_code=400, detail="Beneficiario no válido.")


@router.post("", response_model=TransactionResponse)
def create_transaction(
    tx_in: TransactionCreate, 
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Registro manual de transacción (Módulo A)."""
    _validate_own_account(session, tx_in.id_from_account, "id_from_account")
    _validate_own_account(session, tx_in.id_destination_account, "id_destination_account")
    _validate_payee(session, tx_in.payee_id, tenant_id)

    new_tx = Transaction(
        amount=tx_in.amount,
        date=tx_in.date,
        description=tx_in.description,
        transaction_type=tx_in.transaction_type.value,
        payment_method=tx_in.payment_method.value,
        name_from=tx_in.name_from,
        name_destination=tx_in.name_destination,
        id_from_account=tx_in.id_from_account,
        id_destination_account=tx_in.id_destination_account,
        category_id=tx_in.category_id,
        concept_raw=tx_in.concept_raw,
        destination_key=tx_in.destination_key,
        destination_entity=tx_in.destination_entity,
        cost=tx_in.cost,
        source_platform=tx_in.source_platform,
        source_reference=tx_in.source_reference,
        payee_id=tx_in.payee_id,
        tenant_id=tenant_id,
        status="Confirmed",
        source="manual",
    )
    session.add(new_tx)
    session.commit()
    session.refresh(new_tx)
    return new_tx

def _deduplicated_response(tx: Transaction, message: str) -> SmartIngestionResponse:
    return SmartIngestionResponse(
        transaction=tx,
        ai_confidence=tx.extraction_confidence or 0.0,
        raw_extraction=tx.raw_extraction or {},
        message=message,
        deduplicated=True,
    )

@router.post("/smart-ingest", response_model=SmartIngestionResponse)
async def smart_ingest(
    file: UploadFile = File(...),
    platform: str = Form("auto"),
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Smart Ingestion de un solo archivo con IA (Módulo A)."""
    # 1. Guardar archivo temporalmente y calcular hash
    file_path = await save_upload_file(file, tenant_id)
    try:
        file_hash = compute_sha256(file_path)

        # 2. Dedup por archivo (evita re-llamar a la IA si ya se procesó)
        existing = session.exec(
            select(Transaction).where(
                Transaction.tenant_id == tenant_id,
                Transaction.source_hash == file_hash,
                Transaction.is_active == True,
            )
        ).first()
        if existing:
            return _deduplicated_response(
                existing,
                "Este archivo ya fue procesado; se devuelve la transacción existente.",
            )

        # 3. Extraer datos con IA
        try:
            extraction = await extract_transaction_data(
                file_path, session, tenant_id, platform=platform
            )
        except AIProviderNotConfigured as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except ExtractionError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        # 4. Dedup por referencia del comprobante (mismo pago, distinto archivo)
        if extraction.source_reference:
            duplicate = session.exec(
                select(Transaction).where(
                    Transaction.tenant_id == tenant_id,
                    Transaction.source_reference == extraction.source_reference,
                    Transaction.is_active == True,
                )
            ).first()
            if duplicate:
                return _deduplicated_response(
                    duplicate,
                    "Ya existe una transacción con esa referencia de comprobante.",
                )

        # 5. Guardar en BD como PendingReview
        new_tx = Transaction(
            amount=extraction.amount,
            date=extraction.date,
            description=extraction.description,
            transaction_type=extraction.transaction_type,
            payment_method=extraction.payment_method,
            name_from=extraction.name_from or DEFAULT_NAME_FROM,
            name_destination=extraction.name_destination,
            concept_raw=extraction.concept_raw,
            destination_key=extraction.destination_key,
            destination_entity=extraction.destination_entity,
            cost=extraction.cost,
            source_platform=extraction.source_platform,
            source_reference=extraction.source_reference,
            source_hash=file_hash,
            extraction_confidence=extraction.confidence,
            raw_extraction=extraction.raw_response,
            source="smart_ingestion",
            original_file_path=None,
            status="PendingReview",
            id_from_account=extraction.suggested_from_account_id,
            id_destination_account=extraction.suggested_destination_account_id,
            category_id=extraction.suggested_category_id,
            tenant_id=tenant_id,
        )
        session.add(new_tx)
        session.commit()
        session.refresh(new_tx)

        return SmartIngestionResponse(
            transaction=new_tx,
            ai_confidence=extraction.confidence,
            raw_extraction=extraction.raw_response,
            message="Archivo procesado correctamente.",
        )
    finally:
        remove_upload_file(file_path)

@router.get("", response_model=List[TransactionResponse])
def get_transactions(
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
    status: Optional[str] = None
):
    """Obtener transacciones del tenant."""
    statement = select(Transaction).where(
        Transaction.tenant_id == tenant_id,
        Transaction.is_active == True
    )
    if status:
        statement = statement.where(Transaction.status == status)
        
    transactions = session.exec(statement).all()
    return transactions

@router.get("/candidates", response_model=TransactionCandidatePage)
def get_transaction_candidates(
    transaction_type: TransactionType,
    amount_min: Optional[float] = Query(None, ge=0),
    amount_max: Optional[float] = Query(None, ge=0),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    q: Optional[str] = Query(None, max_length=200),
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Búsqueda paginada de transacciones candidatas para conciliación manual."""
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        raise HTTPException(
            status_code=400,
            detail="amount_min no puede ser mayor que amount_max.",
        )
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(
            status_code=400,
            detail="date_from no puede ser posterior a date_to.",
        )

    filters = [
        Transaction.tenant_id == tenant_id,
        Transaction.is_active == True,
        Transaction.transaction_type == transaction_type.value,
    ]
    if amount_min is not None:
        filters.append(Transaction.amount >= amount_min)
    if amount_max is not None:
        filters.append(Transaction.amount <= amount_max)
    if date_from is not None:
        filters.append(Transaction.date >= datetime.combine(date_from, time.min))
    if date_to is not None:
        filters.append(
            Transaction.date < datetime.combine(date_to + timedelta(days=1), time.min)
        )

    texto = (q or "").strip()
    if texto:
        patron = f"%{texto}%"
        filters.append(
            or_(
                Transaction.description.ilike(patron),
                Transaction.name_from.ilike(patron),
                Transaction.name_destination.ilike(patron),
                Transaction.concept_raw.ilike(patron),
                Transaction.destination_key.ilike(patron),
                Transaction.destination_entity.ilike(patron),
            )
        )

    total = session.exec(
        select(func.count()).select_from(Transaction).where(*filters)
    ).one()
    sentencia = (
        select(Transaction)
        .where(*filters)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = session.exec(sentencia).all()
    return TransactionCandidatePage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{tx_id}", response_model=TransactionResponse)
def get_transaction(
    tx_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Obtener una transacción por ID."""
    tx = session.get(Transaction, tx_id)
    if not tx or tx.tenant_id != tenant_id or not tx.is_active:
        raise HTTPException(status_code=404, detail="Transacción no encontrada")
    return tx

@router.patch("/{tx_id}", response_model=TransactionResponse)
def update_transaction(
    tx_id: int,
    tx_in: TransactionUpdate,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Actualizar parcialmente una transacción."""
    tx = session.get(Transaction, tx_id)
    if not tx or tx.tenant_id != tenant_id or not tx.is_active:
        raise HTTPException(status_code=404, detail="Transacción no encontrada")

    update_data = tx_in.model_dump(exclude_unset=True)

    # payment_method es obligatorio: no se permite dejarlo en null.
    if "payment_method" in update_data:
        value = update_data["payment_method"]
        if value is None:
            raise HTTPException(status_code=422, detail="payment_method es obligatorio.")
        update_data["payment_method"] = value.value

    for key in ("id_from_account", "id_destination_account"):
        if key in update_data:
            _validate_own_account(session, update_data[key], key)

    if "payee_id" in update_data:
        _validate_payee(session, update_data["payee_id"], tenant_id)

    for key, value in update_data.items():
        if hasattr(value, "value"):
            value = value.value
        setattr(tx, key, value)

    session.add(tx)
    session.commit()
    session.refresh(tx)
    return tx

@router.patch("/{tx_id}/confirm", response_model=TransactionResponse)
def confirm_transaction(
    tx_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Confirmar una transacción PendingReview."""
    tx = session.get(Transaction, tx_id)
    if not tx or tx.tenant_id != tenant_id or not tx.is_active:
        raise HTTPException(status_code=404, detail="Transacción no encontrada")
        
    tx.status = "Confirmed"
    session.add(tx)
    session.commit()
    session.refresh(tx)
    return tx

@router.delete("/{tx_id}")
def delete_transaction(
    tx_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Soft Delete."""
    tx = session.get(Transaction, tx_id)
    if not tx or tx.tenant_id != tenant_id or not tx.is_active:
        raise HTTPException(status_code=404, detail="Transacción no encontrada")
        
    tx.is_active = False
    session.add(tx)
    session.commit()
    return {"message": "Transacción eliminada"}
