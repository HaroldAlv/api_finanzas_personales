from typing import Iterable, Optional

from sqlmodel import Session, select
from app.models.financial import (
    Account,
    BatchIngestion,
    Category,
    Debt,
    FixedIncome,
    Transaction,
)
from app.models.reconciliation import Payee

# Solo cuentas propias del usuario. Los comercios/beneficiarios viven en `payee`.
SEED_ACCOUNTS = [
    {"name": "Banco Caja Social",    "type": "bank"},
    {"name": "Bancolombia",          "type": "bank"},
    {"name": "Davivienda",           "type": "bank"},
    {"name": "Banco de Bogotá",      "type": "bank"},
    {"name": "BBVA",                 "type": "bank"},
    {"name": "Nequi",                "type": "digital_wallet"},
    {"name": "Daviplata",            "type": "digital_wallet"},
    {"name": "Efectivo",             "type": "cash"},
]

# Comercios base por tenant (tabla `payee`, kind="merchant").
SEED_MERCHANTS = [
    "Éxito",
    "Carulla",
    "Alkosto",
    "Mercado Libre",
    "Falabella",
    "Homecenter",
    "Olímpica",
    "D1",
    "Ara",
    "Jumbo",
    "Didi",
    "Rappi",
    "Uber",
    "Cabify",
    "Transmilenio",
    "Metro",
    "Panaderia",
    "Farmacia",
    "Ferreteria",
    "Restaurante",
    "Parqueadero",
    "Papeleria",
    "Otros",
    "Entretenimiento",
]

# (nombre, tipo) — el tipo separa gasto, ingreso y transferencia en los reportes.
SEED_CATEGORIES = [
    # Gasto
    {"name": "Alimentación",              "type": "expense"},
    {"name": "Hogar",                     "type": "expense"},
    {"name": "Aseo",                      "type": "expense"},
    {"name": "Transporte",                "type": "expense"},
    {"name": "Vivienda",                  "type": "expense"},
    {"name": "Servicios",                 "type": "expense"},
    {"name": "Ocio y Entretenimiento",    "type": "expense"},
    {"name": "Salud",                     "type": "expense"},
    {"name": "Educación",                 "type": "expense"},
    {"name": "Ropa y Calzado",            "type": "expense"},
    {"name": "Préstamos",                 "type": "expense"},
    {"name": "Deudas",                    "type": "expense"},
    {"name": "Otros",                     "type": "expense"},
    # Ingreso
    {"name": "Salario",                   "type": "income"},
    {"name": "Intereses",                 "type": "income"},
    {"name": "Otros ingresos",            "type": "income"},
    # Transferencia (excluida de los totales)
    {"name": "Transferencias internas",   "type": "transfer"},
]


def seed_merchants_for_tenant(session: Session, tenant_id: Optional[str]) -> int:
    """Crea los comercios base que falten para un tenant. Devuelve cuántos creó."""
    if not tenant_id:
        return 0

    existing = {
        name.strip().lower()
        for name in session.exec(
            select(Payee.name).where(
                Payee.tenant_id == tenant_id,
                Payee.kind == "merchant",
                Payee.is_active == True,  # noqa: E712
            )
        ).all()
    }

    created = 0
    for name in SEED_MERCHANTS:
        if name.strip().lower() not in existing:
            session.add(Payee(name=name, kind="merchant", tenant_id=tenant_id))
            created += 1
    return created


def _known_tenants(session: Session) -> Iterable[str]:
    tenants = set()
    for model in (Transaction, FixedIncome, BatchIngestion, Debt):
        for tenant_id in session.exec(select(model.tenant_id).distinct()).all():
            if tenant_id:
                tenants.add(tenant_id)
    return tenants


def run_seed(engine):
    """Ejecuta el seed data inicial. Es idempotente."""
    with Session(engine) as session:
        # Cuentas propias: inserta las que falten sin duplicar
        existing_accounts = {
            a.name.strip().lower() for a in session.exec(select(Account)).all()
        }
        for acc_data in SEED_ACCOUNTS:
            if acc_data["name"].strip().lower() not in existing_accounts:
                session.add(Account(**acc_data))

        # Categorías: inserta solo las que faltan (permite agregar nuevas sin duplicar)
        existing = {name for name in session.exec(select(Category.name)).all()}
        for cat_data in SEED_CATEGORIES:
            if cat_data["name"] not in existing:
                session.add(
                    Category(
                        name=cat_data["name"],
                        type=cat_data["type"],
                        description="Categoría base generada por seed.",
                    )
                )

        # Comercios base para los tenants ya existentes
        for tenant_id in _known_tenants(session):
            seed_merchants_for_tenant(session, tenant_id)

        session.commit()
