from typing import Any, Dict, Optional, List
from datetime import datetime
from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column, Index
from sqlmodel import SQLModel, Field, Relationship
from app.models.base import TenantBaseModel


# Tipos de cuenta que representan cuentas propias del usuario. Los comercios
# y demás beneficiarios viven en la tabla ``payee``.
OWN_ACCOUNT_TYPES = ("bank", "digital_wallet", "cash")


# ── Global tables (no tenant_id, no is_active) ──────────────────────────

class Category(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    description: Optional[str] = Field(default=None, description="Category context for AI")
    type: str = Field(
        default="expense",
        index=True,
        description="expense | income | transfer",
    )

    transactions: List["Transaction"] = Relationship(back_populates="category")


class Account(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    type: str = Field(default="bank", description="bank, digital_wallet, cash")

    transactions_from: List["Transaction"] = Relationship(
        back_populates="account_from",
        sa_relationship_kwargs={"foreign_keys": "Transaction.id_from_account"},
    )
    transactions_destination: List["Transaction"] = Relationship(
        back_populates="account_destination",
        sa_relationship_kwargs={"foreign_keys": "Transaction.id_destination_account"},
    )


# ── Tenant-scoped tables ────────────────────────────────────────────────

class BatchIngestion(TenantBaseModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    status: str = Field(default="Processing")  # Processing, Completed, Failed
    file_count: int = Field(default=0)
    total_processed: int = Field(default=0)
    total_failed: int = Field(default=0)
    created_at: NaiveDatetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[NaiveDatetime] = Field(default=None)

    transactions: List["Transaction"] = Relationship(back_populates="batch")


class Transaction(TenantBaseModel, table=True):
    __table_args__ = (
        Index("ix_transaction_tenant_date", "tenant_id", "date"),
        Index("ix_transaction_tenant_from_account", "tenant_id", "id_from_account"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    amount: float
    date: NaiveDatetime
    description: str                                            # Required (primary field)
    transaction_type: str = Field(default="expense")            # expense, income, transfer
    payment_method: str = Field(
        default="other",
        index=True,
        description="cash | debit_card | credit_card | bank_transfer | digital_wallet | other",
    )
    name_from: str                                              # Who sends (text)
    name_destination: str                                       # Who receives (text)
    source: str = Field(default="manual")                       # manual, smart_ingestion, bulk
    original_file_path: Optional[str] = Field(default=None)
    status: str = Field(default="Confirmed")                    # PendingReview, Confirmed, ExtractionFailed

    # ── Extracción genérica (Módulo A/B → Módulo C) ────────────────────
    concept_raw: Optional[str] = Field(default=None, description="Concepto tal cual lo escribió el usuario")
    destination_key: Optional[str] = Field(default=None, index=True, description="Llave/NIT/alias/cuenta destino")
    destination_entity: Optional[str] = Field(default=None, description="Banco o billetera destino")
    cost: Optional[float] = Field(default=None, description="Costo o comisión del movimiento")
    source_platform: Optional[str] = Field(default=None, description="bre_b | nequi | bancolombia | manual")
    source_reference: Optional[str] = Field(default=None, index=True, description="ID visible del comprobante, sea cual sea")
    source_hash: Optional[str] = Field(default=None, index=True, description="SHA-256 del archivo de origen (dedup)")
    payee_id: Optional[int] = Field(
        default=None,
        description="FK lógica a payee.id (validada por tenant en la API)",
    )
    extraction_confidence: Optional[float] = Field(default=None)
    raw_extraction: Optional[Dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    reconciliation_status: str = Field(
        default="unmatched",
        index=True,
        description="unmatched | matched | manual | ignored",
    )

    batch_id: Optional[int] = Field(default=None, foreign_key="batchingestion.id", ondelete="SET NULL")
    batch: Optional[BatchIngestion] = Relationship(back_populates="transactions")

    id_from_account: Optional[int] = Field(default=None, foreign_key="account.id", ondelete="RESTRICT")
    account_from: Optional["Account"] = Relationship(
        back_populates="transactions_from",
        sa_relationship_kwargs={"foreign_keys": "Transaction.id_from_account"},
    )

    id_destination_account: Optional[int] = Field(default=None, foreign_key="account.id", ondelete="RESTRICT")
    account_destination: Optional["Account"] = Relationship(
        back_populates="transactions_destination",
        sa_relationship_kwargs={"foreign_keys": "Transaction.id_destination_account"},
    )

    category_id: Optional[int] = Field(default=None, foreign_key="category.id", ondelete="RESTRICT")
    category: Optional["Category"] = Relationship(back_populates="transactions")


class Debt(TenantBaseModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    description: Optional[str] = Field(default=None)
    total_amount: Optional[float] = Field(default=None)
    minimum_payment: Optional[float] = Field(default=None)
    cutoff_day: int                                             # Day of month (1-31)
    due_day: int                                                # Payment day (1-31)
    interest_rate: Optional[float] = Field(default=None)


class FixedIncome(TenantBaseModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    amount: float
    frequency: str = Field(default="monthly")                   # weekly, biweekly, monthly, yearly
    payment_day: Optional[int] = Field(default=None)            # Day of month (1-31)
    id_destination_account: int = Field(foreign_key="account.id", ondelete="RESTRICT")

    payments: List["FixedIncomePayment"] = Relationship(back_populates="fixed_income")


class FixedIncomePayment(TenantBaseModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    id_fixed_income: int = Field(foreign_key="fixedincome.id", ondelete="RESTRICT")
    amount: float
    date: NaiveDatetime
    confirmed: bool = Field(default=False)
    id_transaction: Optional[int] = Field(default=None, foreign_key="transaction.id", ondelete="SET NULL")

    fixed_income: Optional["FixedIncome"] = Relationship(back_populates="payments")
