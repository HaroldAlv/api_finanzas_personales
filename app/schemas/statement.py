"""DTOs del Módulo C (extractos y conciliación)."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict


# ── Movimientos del extracto ───────────────────────────────────────────


class BankMovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    statement_id: int
    movement_date: datetime
    description: str
    bank_reference: Optional[str] = None
    place: Optional[str] = None
    amount: float
    direction: str
    balance_after: Optional[float] = None
    payee_key: Optional[str] = None
    payee_name: Optional[str] = None
    entity: Optional[str] = None
    subtype: Optional[str] = None
    match_status: str
    matched_transaction_id: Optional[int] = None
    match_score: Optional[float] = None
    match_signals: Optional[Dict[str, Any]] = None
    created_at: Optional[datetime] = None


class BankStatementSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    period_start: datetime
    period_end: datetime
    opening_balance: float
    closing_balance: float
    total_debits: float
    total_credits: float
    interest_amount: float
    account_number_masked: Optional[str] = None
    source_format: str
    source_hash: Optional[str] = None
    password_protected: bool
    status: str
    movement_count: int
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None


class BankStatementDetail(BankStatementSummary):
    movements: List[BankMovementResponse] = []


# ── Vista previa del parser (sin persistir) ────────────────────────────


class ParsedMovementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    movement_date: datetime
    description: str
    amount: float
    direction: str
    balance_after: Optional[float] = None
    bank_reference: Optional[str] = None
    place: Optional[str] = None
    payee_key: Optional[str] = None
    payee_name: Optional[str] = None
    entity: Optional[str] = None
    subtype: str


class ParsedStatementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    period_start: datetime
    period_end: datetime
    opening_balance: float
    closing_balance: float
    total_debits: float
    total_credits: float
    interest_amount: float
    account_number_masked: Optional[str] = None
    source_format: str
    password_protected: bool
    movement_count: int
    movements: List[ParsedMovementResponse]
    already_imported: bool = False
    existing_statement_id: Optional[int] = None


# ── Conciliación ───────────────────────────────────────────────────────


class ReconcileResponse(BaseModel):
    statement_id: int
    total_movements: int
    matched: int
    matched_by_key: int = 0
    matched_by_name: int = 0
    matched_by_date: int = 0
    suggested: int = 0
    unmatched: int = 0
    already_matched: int = 0
    categories_updated: int = 0
    unmatched_movement_ids: List[int] = []


class StatementImportResponse(BaseModel):
    statement: BankStatementSummary
    imported: bool
    replaced: bool
    movements_created: int
    reconciliation: Optional[ReconcileResponse] = None
    message: str


class ManualMatchRequest(BaseModel):
    transaction_id: int
