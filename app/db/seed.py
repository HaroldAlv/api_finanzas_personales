from sqlmodel import Session, select
from app.models.financial import Account, Category

SEED_ACCOUNTS = [
    {"name": "Banco Caja Social",    "type": "bank"},
    {"name": "Bancolombia",          "type": "bank"},
    {"name": "Davivienda",           "type": "bank"},
    {"name": "Banco de Bogotá",      "type": "bank"},
    {"name": "BBVA",                 "type": "bank"},
    {"name": "Nequi",                "type": "digital_wallet"},
    {"name": "Daviplata",            "type": "digital_wallet"},
    {"name": "Efectivo",             "type": "cash"},
    {"name": "Éxito",                "type": "merchant"},
    {"name": "Carulla",              "type": "merchant"},
    {"name": "Alkosto",              "type": "merchant"},
    {"name": "Mercado Libre",        "type": "merchant"},
    {"name": "Falabella",            "type": "merchant"},
    {"name": "Homecenter",           "type": "merchant"},
    {"name": "Olímpica",             "type": "merchant"},
    {"name": "D1",                   "type": "merchant"},
    {"name": "Ara",                  "type": "merchant"},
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


def run_seed(engine):
    """Ejecuta el seed data inicial. Es idempotente."""
    with Session(engine) as session:
        # Cuentas
        if not session.exec(select(Account)).first():
            for acc_data in SEED_ACCOUNTS:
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

        session.commit()
