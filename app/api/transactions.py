from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlmodel import Session, select
from typing import List, Optional
from datetime import datetime

from app.db.database import get_session
from app.core.security import get_tenant_id
from app.models.financial import Transaction, Category
from app.schemas.transaction import TransactionCreate, TransactionUpdate, TransactionResponse, SmartIngestionResponse
from app.services.file_handler import save_upload_file, compute_sha256
from app.services.ai_extraction import (
    AIProviderNotConfigured,
    ExtractionError,
    extract_transaction_data,
)
from app.core.config import settings

router = APIRouter(prefix="/transactions", tags=["Transactions"])

@router.post("", response_model=TransactionResponse)
def create_transaction(
    tx_in: TransactionCreate, 
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id)
):
    """Registro manual de transacción (Módulo A)."""
    new_tx = Transaction(
        amount=tx_in.amount,
        date=tx_in.date,
        description=tx_in.description,
        transaction_type=tx_in.transaction_type,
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
    # 1. Guardar archivo y calcular hash
    file_path = await save_upload_file(file, tenant_id)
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
            existing, "Este archivo ya fue procesado; se devuelve la transacción existente."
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
        name_from=extraction.name_from or settings.USER_FULL_NAME,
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
        original_file_path=file_path,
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
    for key, value in update_data.items():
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
