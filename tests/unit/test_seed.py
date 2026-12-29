"""El seed debe ser idempotente y dejar las categorías tipadas."""

import pytest
from sqlmodel import Session, select

from app.db.database import engine
from app.db.seed import SEED_ACCOUNTS, SEED_CATEGORIES, run_seed
from app.models.financial import Account, Category

pytestmark = pytest.mark.unit

EXPECTED_TYPES = {"expense", "income", "transfer"}


def test_seed_is_idempotent():
    run_seed(engine)
    run_seed(engine)

    with Session(engine) as session:
        categories = session.exec(select(Category)).all()
        accounts = session.exec(select(Account)).all()

    assert len(categories) == len(SEED_CATEGORIES)
    assert len(accounts) == len(SEED_ACCOUNTS)
    assert all(account.type in {"bank", "digital_wallet", "cash"} for account in accounts)
    names = [c.name for c in categories]
    assert len(names) == len(set(names))


def test_seed_categories_are_typed():
    run_seed(engine)

    with Session(engine) as session:
        categories = {c.name: c for c in session.exec(select(Category)).all()}

    for category in categories.values():
        assert category.type in EXPECTED_TYPES

    assert categories["Hogar"].type == "expense"
    assert categories["Aseo"].type == "expense"
    assert categories["Préstamos"].type == "expense"
    assert categories["Deudas"].type == "expense"
    assert categories["Salario"].type == "income"
    assert categories["Intereses"].type == "income"
    assert categories["Otros ingresos"].type == "income"
    assert categories["Transferencias internas"].type == "transfer"


def test_seed_does_not_duplicate_user_categories():
    with Session(engine) as session:
        session.add(Category(name="Categoría propia", description="creada a mano"))
        session.commit()

    run_seed(engine)

    with Session(engine) as session:
        names = session.exec(select(Category.name)).all()

    assert names.count("Categoría propia") == 1
