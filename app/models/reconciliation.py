"""Modelos del Módulo C (conciliación bancaria) y de identidad de beneficiarios.

Regla de diseño: las columnas son genéricas (sirven para cualquier plataforma de
pago). Todo lo específico de un banco o app vive en ``Transaction.raw_extraction``.
"""

from typing import Any, Dict, List, Optional
from datetime import datetime

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column, Index, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import TenantBaseModel


# ── Beneficiarios ───────────────────────────────────────────────────────


class Payee(TenantBaseModel, table=True):
    """Persona, comercio o cuenta propia que recibe dinero."""

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    kind: str = Field(default="person", description="person | merchant | own")
    is_loan: bool = Field(default=False, description="Transferencias con concepto inútil se tratan como préstamo")
    default_category_id: Optional[int] = Field(
        default=None, foreign_key="category.id", ondelete="SET NULL"
    )
    default_auto: bool = Field(
        default=False,
        description="Si es True se asigna la categoría por defecto sin revisión",
    )
    notes: Optional[str] = Field(default=None)

    keys: List["PayeeKey"] = Relationship(
        back_populates="payee",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    rules: List["PayeeRule"] = Relationship(
        back_populates="payee",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class PayeeKey(TenantBaseModel, table=True):
    """Un beneficiario puede tener varias llaves (celular, NIT, alias, cuenta)."""

    __table_args__ = (
        UniqueConstraint("tenant_id", "value", name="uq_payeekey_tenant_value"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    payee_id: int = Field(foreign_key="payee.id", ondelete="CASCADE")
    value: str = Field(index=True, description="Llave tal cual aparece en el comprobante")
    kind: Optional[str] = Field(
        default=None, description="phone | nit | alias | account"
    )

    payee: Optional[Payee] = Relationship(back_populates="keys")


class PayeeRule(TenantBaseModel, table=True):
    """Regla (beneficiario + rango de monto) → categoría."""

    id: Optional[int] = Field(default=None, primary_key=True)
    payee_id: int = Field(foreign_key="payee.id", ondelete="CASCADE")
    category_id: int = Field(foreign_key="category.id", ondelete="RESTRICT")
    amount_min: Optional[float] = Field(default=None)
    amount_max: Optional[float] = Field(default=None)
    priority: int = Field(default=100)

    payee: Optional[Payee] = Relationship(back_populates="rules")


# ── Categorización aprendida ────────────────────────────────────────────


class ConceptMemory(TenantBaseModel, table=True):
    """Concepto ya clasificado, reutilizable en meses siguientes."""

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "concept_normalized", name="uq_conceptmemory_tenant_concept"
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    concept_normalized: str = Field(index=True)
    category_id: int = Field(foreign_key="category.id", ondelete="RESTRICT")
    times_used: int = Field(default=1)
    last_used: Optional[NaiveDatetime] = Field(default=None)


class CategorizationRule(TenantBaseModel, table=True):
    """Palabra clave dentro del concepto → categoría."""

    id: Optional[int] = Field(default=None, primary_key=True)
    keyword: str = Field(index=True)
    category_id: int = Field(foreign_key="category.id", ondelete="RESTRICT")
    priority: int = Field(default=100)


# ── Extractos y movimientos bancarios ───────────────────────────────────


class BankStatement(TenantBaseModel, table=True):
    """Extracto bancario cargado y validado."""

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="account.id", ondelete="RESTRICT")

    period_start: NaiveDatetime
    period_end: NaiveDatetime

    opening_balance: float = Field(default=0.0)
    closing_balance: float = Field(default=0.0)
    total_debits: float = Field(default=0.0)
    total_credits: float = Field(default=0.0)
    interest_amount: float = Field(default=0.0)

    account_number_masked: Optional[str] = Field(default=None)
    source_format: str = Field(default="pdf_bcs")
    original_file_path: Optional[str] = Field(default=None)
    source_hash: Optional[str] = Field(
        default=None, index=True, description="SHA-256 del PDF (importación idempotente)"
    )
    password_protected: bool = Field(default=True)

    status: str = Field(default="Parsed", description="Parsed | Failed | Imported")
    movement_count: int = Field(default=0)
    error_message: Optional[str] = Field(default=None)

    created_at: NaiveDatetime = Field(default_factory=datetime.utcnow)
    processed_at: Optional[NaiveDatetime] = Field(default=None)

    movements: List["BankMovement"] = Relationship(
        back_populates="statement",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class BankMovement(TenantBaseModel, table=True):
    """Una fila del extracto bancario."""

    __table_args__ = (
        Index("ix_bankmovement_statement_status", "statement_id", "match_status"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    statement_id: int = Field(foreign_key="bankstatement.id", ondelete="CASCADE")

    movement_date: NaiveDatetime = Field(index=True)
    description: str
    bank_reference: Optional[str] = Field(
        default=None, description="Columna 'Documento' del extracto (solo trazabilidad)"
    )
    place: Optional[str] = Field(default=None)
    amount: float
    direction: str = Field(default="debit", description="debit | credit")
    balance_after: Optional[float] = Field(default=None)
    raw_text: Optional[str] = Field(default=None)

    payee_key: Optional[str] = Field(default=None, index=True)
    payee_name: Optional[str] = Field(default=None)
    entity: Optional[str] = Field(default=None)
    subtype: Optional[str] = Field(
        default="other",
        description="p2p | qr | card | pse | internal | payroll | interest | other",
    )

    match_status: str = Field(
        default="unmatched", description="unmatched | suggested | matched | ignored"
    )
    matched_transaction_id: Optional[int] = Field(
        default=None, foreign_key="transaction.id", ondelete="SET NULL"
    )
    match_score: Optional[float] = Field(default=None)
    match_signals: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON)
    )

    created_at: NaiveDatetime = Field(default_factory=datetime.utcnow)

    statement: Optional[BankStatement] = Relationship(back_populates="movements")
