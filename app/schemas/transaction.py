from pydantic import BaseModel, ConfigDict
from typing import Optional
from datetime import datetime
from enum import Enum


class TransactionType(str, Enum):
    expense = "expense"
    income = "income"
    transfer = "transfer"


class PaymentMethod(str, Enum):
    cash = "cash"
    debit_card = "debit_card"
    credit_card = "credit_card"
    bank_transfer = "bank_transfer"
    digital_wallet = "digital_wallet"
    other = "other"


# --- Requests ---
class TransactionCreate(BaseModel):
    """Registro manual de transacción."""
    amount: float
    date: datetime
    description: str                                    # Required
    transaction_type: TransactionType = TransactionType.expense
    payment_method: PaymentMethod                       # Required
    name_from: str
    name_destination: str
    id_from_account: Optional[int] = None               # FK optional
    id_destination_account: Optional[int] = None        # FK optional
    category_id: Optional[int] = None
    # Campos genéricos (opcionales) para registro manual asistido
    concept_raw: Optional[str] = None
    destination_key: Optional[str] = None
    destination_entity: Optional[str] = None
    cost: Optional[float] = None
    source_platform: Optional[str] = None
    source_reference: Optional[str] = None
    payee_id: Optional[int] = None

class TransactionUpdate(BaseModel):
    """Actualización de transacción."""
    amount: Optional[float] = None
    date: Optional[datetime] = None
    description: Optional[str] = None
    transaction_type: Optional[TransactionType] = None
    payment_method: Optional[PaymentMethod] = None
    name_from: Optional[str] = None
    name_destination: Optional[str] = None
    id_from_account: Optional[int] = None
    id_destination_account: Optional[int] = None
    category_id: Optional[int] = None
    concept_raw: Optional[str] = None
    destination_key: Optional[str] = None
    destination_entity: Optional[str] = None
    cost: Optional[float] = None
    source_platform: Optional[str] = None
    source_reference: Optional[str] = None
    payee_id: Optional[int] = None
    reconciliation_status: Optional[str] = None

# --- Responses ---
class TransactionResponse(BaseModel):
    """DTO de respuesta."""
    id: int
    amount: float
    date: datetime
    description: str
    transaction_type: TransactionType
    payment_method: PaymentMethod
    name_from: str
    name_destination: str
    status: str
    source: str
    id_from_account: Optional[int] = None
    id_destination_account: Optional[int] = None
    category_id: Optional[int] = None
    batch_id: Optional[int] = None
    is_active: bool
    # Extracción genérica
    concept_raw: Optional[str] = None
    destination_key: Optional[str] = None
    destination_entity: Optional[str] = None
    cost: Optional[float] = None
    source_platform: Optional[str] = None
    source_reference: Optional[str] = None
    payee_id: Optional[int] = None
    extraction_confidence: Optional[float] = None
    reconciliation_status: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class SmartIngestionResponse(BaseModel):
    """Resultado de la extracción IA de un solo archivo."""
    transaction: TransactionResponse
    ai_confidence: float
    raw_extraction: dict
    message: str
    deduplicated: bool = False


class TransactionCandidatePage(BaseModel):
    """Página de candidatos para conciliación manual."""
    items: list[TransactionResponse]
    total: int
    limit: int
    offset: int
