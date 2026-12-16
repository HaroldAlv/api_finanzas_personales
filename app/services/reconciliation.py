"""Motor de conciliación bancaria (Módulo C).

Cruza los movimientos del extracto (``BankMovement``) con las transacciones
capturadas desde comprobantes (``Transaction``) usando una cascada:

1. monto + fecha ±3 días + llave destino (determinista),
2. nombre enmascarado del comprobante contra el nombre completo del extracto,
3. fecha más cercana dentro de la ventana,
4. grupo ambiguo → ``suggested`` (no se contabiliza solo).

También aplica la política de categorías acordada: el concepto útil manda; si
el concepto no aporta (``tr``, vacío, etc.), una transferencia a un tercero va a
``Préstamos`` y una transferencia a cuenta propia va a ``Otros`` + revisión.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import or_
from sqlmodel import Session, select

from app.core.config import settings
from app.models.financial import Category, Transaction
from app.models.reconciliation import (
    BankMovement,
    BankStatement,
    CategorizationRule,
    ConceptMemory,
)
from app.services.ai_extraction import is_informative_concept, normalize_concept

DATE_WINDOW_DAYS = 3

# Solo los movimientos Bre-B tienen comprobante (pantallazo) en el flujo
# A/B. Los consumos con tarjeta, PSE, nómina, intereses y traslados internos
# no se emparejan automáticamente: hacerlo por monto/fecha producía falsos
# positivos. Se pueden conciliar a mano si hace falta.
MATCHABLE_SUBTYPES = {"p2p", "qr"}

SCORE_KEY = 1.0
SCORE_MASKED_NAME = 0.9
SCORE_FULL_NAME = 0.85
SCORE_CLOSEST_DATE = 0.6
SCORE_AMBIGUOUS = 0.4


class ReconciliationError(Exception):
    """No se puede conciliar (p. ej. la transacción ya está usada)."""


@dataclass
class ReconciliationSummary:
    statement_id: int
    total_movements: int
    matched_by_key: int = 0
    matched_by_name: int = 0
    matched_by_date: int = 0
    suggested: int = 0
    unmatched: int = 0
    already_matched: int = 0
    categories_updated: int = 0
    unmatched_movement_ids: List[int] = field(default_factory=list)

    @property
    def matched(self) -> int:
        return self.matched_by_key + self.matched_by_name + self.matched_by_date


# ── Normalización ──────────────────────────────────────────────────────


def strip_accents(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def normalize_key(value: Optional[str]) -> str:
    """Normaliza llaves: sin espacios, guiones ni puntos, en mayúsculas.

    También quita el indicativo de Colombia de los celulares, porque el
    comprobante puede traer ``+57`` y el extracto solo los 10 dígitos.
    """
    if not value:
        return ""
    normalized = re.sub(r"[\s\-\.\(\)]", "", value).upper()
    if normalized.startswith("+57") and len(normalized) == 13 and normalized[3] == "3":
        normalized = normalized[3:]
    elif normalized.startswith("573") and len(normalized) == 12:
        normalized = normalized[2:]
    return normalized


def normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    text = strip_accents(value).upper()
    return re.sub(r"\s+", " ", text).strip()


def _normalize_concept_key(value: Optional[str]) -> str:
    return normalize_text(normalize_concept(value))


def name_pattern(masked_name: Optional[str]) -> Optional[re.Pattern]:
    """Convierte un nombre con asteriscos en una expresión regular anclada."""
    text = normalize_text(masked_name)
    if not text:
        return None

    if "*" not in text:
        return re.compile(r"^" + re.escape(text) + r"$")

    parts: List[str] = []
    for char in text:
        if char == "*":
            if not parts or parts[-1] != r"[A-Z]*":
                parts.append(r"[A-Z]*")
        elif char == " ":
            parts.append(r"\s+")
        else:
            parts.append(re.escape(char))
    return re.compile("^" + "".join(parts) + "$")


# ── Cuentas propias / comercios ────────────────────────────────────────


def own_account_keys() -> set[str]:
    raw = settings.OWN_ACCOUNT_KEYS or ""
    return {normalize_key(part) for part in raw.split(",") if part.strip()}


def is_own_account(key: Optional[str]) -> bool:
    return bool(key) and normalize_key(key) in own_account_keys()


def is_merchant_key(key: Optional[str]) -> bool:
    normalized = normalize_key(key)
    return normalized.startswith("00") and len(normalized) >= 9


# ── Candidatos ─────────────────────────────────────────────────────────


def _expected_type(direction: str) -> str:
    return "income" if direction == "credit" else "expense"


def _candidate_transactions(
    session: Session,
    tenant_id: Optional[str],
    movement: BankMovement,
    used_ids: set[int],
    window_days: int,
) -> List[Transaction]:
    base = movement.movement_date.replace(hour=0, minute=0, second=0, microsecond=0)
    start = base - timedelta(days=window_days)
    end = base + timedelta(days=window_days, hours=23, minutes=59, seconds=59)

    rows = session.exec(
        select(Transaction).where(
            Transaction.tenant_id == tenant_id,
            Transaction.is_active == True,  # noqa: E712
            Transaction.transaction_type == _expected_type(movement.direction),
            or_(
                Transaction.reconciliation_status.is_(None),
                Transaction.reconciliation_status == "unmatched",
            ),
            Transaction.amount >= movement.amount - 0.01,
            Transaction.amount <= movement.amount + 0.01,
            Transaction.date >= start,
            Transaction.date <= end,
        )
    ).all()

    return [tx for tx in rows if tx.id not in used_ids]


def _pick_closest(
    candidates: Sequence[Transaction], movement_date: datetime
) -> Tuple[Transaction, List[Transaction]]:
    def distance(tx: Transaction) -> float:
        return round(abs((tx.date - movement_date).total_seconds()), 6)

    minimum = min(distance(tx) for tx in candidates)
    tied = [tx for tx in candidates if distance(tx) == minimum]
    best = min(tied, key=lambda tx: tx.id or 0)
    return best, tied


def _date_diff_days(tx: Transaction, movement: BankMovement) -> float:
    return round(abs((tx.date - movement.movement_date).total_seconds()) / 86400, 2)


# ── Categorización ─────────────────────────────────────────────────────


def _category_id(session: Session, name: str) -> Optional[int]:
    category = session.exec(select(Category).where(Category.name == name)).first()
    return category.id if category else None


# Marcas que indican pago de una obligación (tarjeta Nu, Addi, etc.) en un
# débito PSE. El concepto útil, si existe, tiene prioridad sobre esta lista.
DEBT_PAYMENT_MARKERS = ("NU", "NUBANK", "ADDI", "TARJETA", "CREDITO", "OBLIGACION")


def _looks_like_debt_payment(movement: BankMovement) -> bool:
    haystack = normalize_text(
        " ".join(filter(None, [movement.payee_name, movement.entity, movement.place]))
    )
    return any(marker in haystack for marker in DEBT_PAYMENT_MARKERS)


def _movement_default_category(
    session: Session, movement: BankMovement
) -> Optional[int]:
    """Categoría determinista cuando el concepto no aporta información."""
    mapping = {
        "payroll": "Salario",
        "interest": "Intereses",
        "internal": "Transferencias internas",
    }
    name = mapping.get(movement.subtype or "")
    if name is None and movement.subtype == "pse" and _looks_like_debt_payment(movement):
        name = "Deudas"
    return _category_id(session, name) if name else None


def _resolve_concept_category(
    session: Session, tenant_id: Optional[str], concept: Optional[str]
) -> Optional[int]:
    key = _normalize_concept_key(concept)
    if not key:
        return None

    memory = session.exec(
        select(ConceptMemory).where(
            ConceptMemory.tenant_id == tenant_id,
            ConceptMemory.concept_normalized == key,
        )
    ).first()
    if memory:
        return memory.category_id

    rules = session.exec(
        select(CategorizationRule)
        .where(CategorizationRule.tenant_id == tenant_id)
        .order_by(CategorizationRule.priority)
    ).all()
    for rule in rules:
        keyword = _normalize_concept_key(rule.keyword)
        if keyword and keyword in key:
            return rule.category_id
    return None


def _remember_concept(
    session: Session, tenant_id: Optional[str], concept: Optional[str], category_id: int
) -> None:
    key = _normalize_concept_key(concept)
    if not key:
        return

    memory = session.exec(
        select(ConceptMemory).where(
            ConceptMemory.tenant_id == tenant_id,
            ConceptMemory.concept_normalized == key,
        )
    ).first()
    if memory:
        memory.times_used += 1
        memory.last_used = datetime.utcnow()
        session.add(memory)
        return

    session.add(
        ConceptMemory(
            tenant_id=tenant_id,
            concept_normalized=key,
            category_id=category_id,
            times_used=1,
            last_used=datetime.utcnow(),
        )
    )


def apply_category_policy(
    session: Session,
    tenant_id: Optional[str],
    transaction: Transaction,
    movement: BankMovement,
) -> bool:
    """Aplica la política de categorías. Devuelve True si cambió algo.

    Prioridad:

    1. concepto útil escrito por el usuario (memoria → reglas → categoría IA),
    2. cuenta propia → ``Otros`` + ``PendingReview``,
    3. transferencia a tercero sin concepto útil → ``Préstamos``,
    4. nómina/intereses/traslado interno/PSE de deuda → categoría determinista,
    5. resto → ``Otros`` + ``PendingReview``.
    """
    concept = transaction.concept_raw
    key = transaction.destination_key or movement.payee_key
    previous = (transaction.category_id, transaction.status)

    if is_informative_concept(concept):
        resolved = None
        if transaction.category_id is None:
            resolved = _resolve_concept_category(session, tenant_id, concept)
            if resolved is not None:
                transaction.category_id = resolved

        definitive = transaction.category_id is not None
        if not definitive:
            default = _movement_default_category(session, movement)
            if default is not None:
                transaction.category_id = default
                definitive = True

        if transaction.category_id is not None:
            _remember_concept(session, tenant_id, concept, transaction.category_id)
            if definitive:
                transaction.status = "Confirmed"
        return (transaction.category_id, transaction.status) != previous

    if is_own_account(key):
        category_id = _category_id(session, "Otros")
        if category_id is not None:
            transaction.category_id = category_id
        transaction.status = "PendingReview"
    elif movement.subtype == "p2p" and key and not is_merchant_key(key):
        category_id = _category_id(session, "Préstamos")
        if category_id is not None:
            transaction.category_id = category_id
        transaction.status = "Confirmed"
    else:
        category_id = _movement_default_category(session, movement)
        if category_id is not None:
            transaction.category_id = category_id
            transaction.status = "Confirmed"
        else:
            if transaction.category_id is None:
                fallback = _category_id(session, "Otros")
                if fallback is not None:
                    transaction.category_id = fallback
            transaction.status = "PendingReview"

    return (transaction.category_id, transaction.status) != previous


# ── Enlaces ────────────────────────────────────────────────────────────


def _link(
    session: Session,
    tenant_id: Optional[str],
    movement: BankMovement,
    transaction: Transaction,
    reason: str,
    score: float,
    summary: Optional[ReconciliationSummary] = None,
) -> None:
    movement.match_status = "matched"
    movement.matched_transaction_id = transaction.id
    movement.match_score = score
    movement.match_signals = {
        "reason": reason,
        "date_diff_days": _date_diff_days(transaction, movement),
    }
    transaction.reconciliation_status = "matched"

    if apply_category_policy(session, tenant_id, transaction, movement):
        if summary is not None:
            summary.categories_updated += 1

    session.add(movement)
    session.add(transaction)


def _suggest(
    movement: BankMovement,
    candidates: Sequence[Transaction],
    reason: str,
    score: float = SCORE_AMBIGUOUS,
) -> None:
    movement.match_status = "suggested"
    movement.matched_transaction_id = None
    movement.match_score = score
    movement.match_signals = {
        "reason": reason,
        "candidate_count": len(candidates),
        "candidate_ids": [tx.id for tx in candidates][:10],
    }


def _clear_movement(movement: BankMovement, status: str = "unmatched") -> None:
    movement.match_status = status
    movement.matched_transaction_id = None
    movement.match_score = None
    movement.match_signals = None


def _unlink_previous(session: Session, movement: BankMovement) -> None:
    """Desvincula la transacción actual del movimiento, si existe."""
    if not movement.matched_transaction_id:
        return

    previous_id = movement.matched_transaction_id
    still_used = session.exec(
        select(BankMovement).where(
            BankMovement.matched_transaction_id == previous_id,
            BankMovement.id != movement.id,
            BankMovement.match_status == "matched",
        )
    ).first()
    if not still_used:
        previous = session.get(Transaction, previous_id)
        if previous and previous.reconciliation_status in {"matched", "manual"}:
            previous.reconciliation_status = "unmatched"
            session.add(previous)


def reset_statement_matches(session: Session, statement: BankStatement) -> None:
    movements = session.exec(
        select(BankMovement).where(BankMovement.statement_id == statement.id)
    ).all()
    for movement in movements:
        if movement.match_status == "ignored":
            continue
        _unlink_previous(session, movement)
        _clear_movement(movement)
        session.add(movement)
    session.commit()


# ── Conciliación ───────────────────────────────────────────────────────


def reconcile_statement(
    session: Session,
    tenant_id: Optional[str],
    statement: BankStatement,
    *,
    reset: bool = False,
    window_days: int = DATE_WINDOW_DAYS,
) -> ReconciliationSummary:
    """Ejecuta la cascada de conciliación para un extracto."""
    if reset:
        reset_statement_matches(session, statement)

    movements = session.exec(
        select(BankMovement)
        .where(BankMovement.statement_id == statement.id)
        .order_by(BankMovement.movement_date, BankMovement.id)
    ).all()

    summary = ReconciliationSummary(
        statement_id=statement.id, total_movements=len(movements)
    )
    used_ids: set[int] = set()

    for movement in movements:
        if movement.match_status == "ignored":
            continue

        if movement.match_status == "matched" and not reset:
            summary.already_matched += 1
            if movement.matched_transaction_id:
                used_ids.add(movement.matched_transaction_id)
            continue

        if movement.subtype not in MATCHABLE_SUBTYPES:
            _clear_movement(movement)
            summary.unmatched += 1
            summary.unmatched_movement_ids.append(movement.id)
            session.add(movement)
            continue

        candidates = _candidate_transactions(
            session, tenant_id, movement, used_ids, window_days
        )
        if not candidates:
            _clear_movement(movement)
            summary.unmatched += 1
            summary.unmatched_movement_ids.append(movement.id)
            session.add(movement)
            continue

        # 1. Llave destino
        if movement.payee_key:
            key = normalize_key(movement.payee_key)
            key_matches = [
                tx for tx in candidates if normalize_key(tx.destination_key) == key
            ]
            if key_matches:
                best, tied = _pick_closest(key_matches, movement.movement_date)
                if len(tied) == 1:
                    _link(
                        session,
                        tenant_id,
                        movement,
                        best,
                        "key",
                        SCORE_KEY,
                        summary,
                    )
                    used_ids.add(best.id)
                    summary.matched_by_key += 1
                else:
                    _suggest(movement, tied, "ambiguous_key")
                    session.add(movement)
                    summary.suggested += 1
                continue

        # 2. Nombre enmascarado / nombre completo
        statement_name = normalize_text(movement.payee_name)
        if statement_name:
            name_matches = []
            for tx in candidates:
                pattern = name_pattern(tx.name_destination)
                if pattern and pattern.match(statement_name):
                    name_matches.append(tx)
            if name_matches:
                best, tied = _pick_closest(name_matches, movement.movement_date)
                if len(tied) == 1:
                    masked = "*" in (best.name_destination or "")
                    _link(
                        session,
                        tenant_id,
                        movement,
                        best,
                        "masked_name" if masked else "name",
                        SCORE_MASKED_NAME if masked else SCORE_FULL_NAME,
                        summary,
                    )
                    used_ids.add(best.id)
                    summary.matched_by_name += 1
                else:
                    _suggest(movement, tied, "ambiguous_name")
                    session.add(movement)
                    summary.suggested += 1
                continue

        # 3. Fecha más cercana
        best, tied = _pick_closest(candidates, movement.movement_date)
        if len(tied) == 1:
            _link(
                session,
                tenant_id,
                movement,
                best,
                "closest_date",
                SCORE_CLOSEST_DATE,
                summary,
            )
            used_ids.add(best.id)
            summary.matched_by_date += 1
        else:
            _suggest(movement, tied, "ambiguous_date")
            session.add(movement)
            summary.suggested += 1

    session.commit()
    return summary


# ── Acciones manuales ──────────────────────────────────────────────────


def match_manually(
    session: Session,
    tenant_id: Optional[str],
    movement: BankMovement,
    transaction: Transaction,
) -> BankMovement:
    conflict = session.exec(
        select(BankMovement).where(
            BankMovement.matched_transaction_id == transaction.id,
            BankMovement.id != movement.id,
            BankMovement.match_status == "matched",
        )
    ).first()
    if conflict:
        raise ReconciliationError(
            f"La transacción {transaction.id} ya está conciliada con el movimiento {conflict.id}."
        )

    _unlink_previous(session, movement)

    movement.match_status = "matched"
    movement.matched_transaction_id = transaction.id
    movement.match_score = 1.0
    movement.match_signals = {"reason": "manual"}

    transaction.reconciliation_status = "manual"
    apply_category_policy(session, tenant_id, transaction, movement)

    session.add(movement)
    session.add(transaction)
    session.commit()
    session.refresh(movement)
    return movement


def ignore_movement(session: Session, movement: BankMovement) -> BankMovement:
    _unlink_previous(session, movement)
    _clear_movement(movement, status="ignored")
    session.add(movement)
    session.commit()
    session.refresh(movement)
    return movement
