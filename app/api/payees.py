from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from app.core.security import get_tenant_id
from app.db.database import get_session
from app.db.seed import seed_merchants_for_tenant
from app.models.reconciliation import Payee
from app.schemas.payee import PayeeCreate, PayeeResponse

router = APIRouter(prefix="/payees", tags=["Payees"])


@router.get("", response_model=List[PayeeResponse])
def list_payees(
    kind: Optional[str] = None,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    """Lista beneficiarios/comercios del tenant. Filtrable por ``kind``."""
    # Garantiza que un tenant nuevo tenga el catálogo base de comercios.
    if seed_merchants_for_tenant(session, tenant_id):
        session.commit()

    query = select(Payee).where(
        Payee.tenant_id == tenant_id,
        Payee.is_active == True,  # noqa: E712
    )
    if kind:
        query = query.where(Payee.kind == kind)
    return session.exec(query.order_by(Payee.name)).all()


@router.get("/{payee_id}", response_model=PayeeResponse)
def get_payee(
    payee_id: int,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    payee = session.get(Payee, payee_id)
    if not payee or payee.tenant_id != tenant_id or not payee.is_active:
        raise HTTPException(status_code=404, detail="Beneficiario no encontrado")
    return payee


@router.post("", response_model=PayeeResponse)
def create_payee(
    payee_in: PayeeCreate,
    session: Session = Depends(get_session),
    tenant_id: str = Depends(get_tenant_id),
):
    normalized_name = payee_in.name.strip()
    if not normalized_name:
        raise HTTPException(status_code=422, detail="El nombre no puede estar vacío")

    new_payee = Payee(
        name=normalized_name,
        kind=payee_in.kind,
        is_loan=payee_in.is_loan,
        default_category_id=payee_in.default_category_id,
        default_auto=payee_in.default_auto,
        notes=payee_in.notes,
        tenant_id=tenant_id,
    )
    session.add(new_payee)
    session.commit()
    session.refresh(new_payee)
    return new_payee
