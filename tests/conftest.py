"""Configuración de pruebas.

Fija un SQLite temporal y un directorio de subidas aislado **antes** de importar
cualquier módulo de la app, porque ``app.db.database`` crea el engine al importar.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TEST_TMP = Path(tempfile.mkdtemp(prefix="finanzas_tests_"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_TMP / 'test.db'}"
os.environ["UPLOAD_DIR"] = str(_TEST_TMP / "uploads")
os.environ["USE_MARKITDOWN"] = "False"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["AI_PROVIDER"] = "openai"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-unit-tests-0123456789"
os.environ["JWT_ALGORITHM"] = "HS256"
os.environ["USER_FULL_NAME"] = "Usuario de Prueba"
os.environ["OWN_ACCOUNT_KEYS"] = "3222450443,@HAB909"

from sqlmodel import Session, SQLModel, delete  # noqa: E402

import app.models  # noqa: E402,F401  (registra todas las tablas)
from app.db.database import engine  # noqa: E402
from app.db.seed import run_seed  # noqa: E402
from app.models.financial import (  # noqa: E402
    Account,
    BatchIngestion,
    Category,
    Debt,
    FixedIncome,
    FixedIncomePayment,
    Transaction,
)
from app.models.reconciliation import (  # noqa: E402
    BankMovement,
    BankStatement,
    CategorizationRule,
    ConceptMemory,
    Payee,
    PayeeKey,
    PayeeRule,
)
from tests.support.constants import AGOSTO_PDF, TEST_TENANT  # noqa: E402
from tests.support.factories import build_movement, create_transaction  # noqa: E402

# Orden seguro para borrar entre pruebas (hijos antes que padres).
_CLEANUP_MODELS = (
    PayeeRule,
    PayeeKey,
    Payee,
    BankMovement,
    BankStatement,
    ConceptMemory,
    CategorizationRule,
    FixedIncomePayment,
    FixedIncome,
    Debt,
    Transaction,
    BatchIngestion,
    Account,
    Category,
)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    SQLModel.metadata.create_all(engine)
    run_seed(engine)
    yield
    engine.dispose()
    shutil.rmtree(_TEST_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_db(_schema):
    """Deja la BD en el estado inicial del seed antes de cada prueba."""
    with Session(engine) as db:
        for model in _CLEANUP_MODELS:
            db.exec(delete(model))
        db.commit()
    run_seed(engine)
    shutil.rmtree(_TEST_TMP / "uploads", ignore_errors=True)
    yield


@pytest.fixture()
def session(_reset_db):
    with Session(engine) as s:
        yield s


@pytest.fixture()
def transaction_factory(session):
    def _create(**overrides):
        return create_transaction(session, **overrides)

    return _create


@pytest.fixture()
def movement_factory():
    return build_movement


@pytest.fixture(scope="session")
def parsed_statement():
    if not AGOSTO_PDF.exists():
        pytest.skip("Falta el PDF de ejemplo de agosto")
    from app.services.statement_parser import parse_statement_pdf

    return parse_statement_pdf(str(AGOSTO_PDF))


@pytest.fixture()
def client(_reset_db):
    from fastapi.testclient import TestClient

    from app.core.security import get_tenant_id
    from app.main import app

    previous = app.dependency_overrides.get(get_tenant_id)
    app.dependency_overrides[get_tenant_id] = lambda: TEST_TENANT
    try:
        with TestClient(app) as c:
            yield c
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_tenant_id, None)
        else:
            app.dependency_overrides[get_tenant_id] = previous


@pytest.fixture()
def api_client(_reset_db):
    """Cliente sin override de autenticación, para probar JWT reales."""
    from fastapi.testclient import TestClient

    from app.core.security import get_tenant_id
    from app.main import app

    previous = app.dependency_overrides.pop(get_tenant_id, None)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        if previous is not None:
            app.dependency_overrides[get_tenant_id] = previous


@pytest.fixture()
def client_for():
    """Fábrica de clientes con un tenant concreto, sin dejar overrides sucios."""
    from contextlib import contextmanager

    from fastapi.testclient import TestClient

    from app.core.security import get_tenant_id
    from app.main import app

    @contextmanager
    def _client_for(tenant_id: str):
        previous = app.dependency_overrides.get(get_tenant_id)
        app.dependency_overrides[get_tenant_id] = lambda: tenant_id
        try:
            with TestClient(app) as c:
                yield c
        finally:
            if previous is None:
                app.dependency_overrides.pop(get_tenant_id, None)
            else:
                app.dependency_overrides[get_tenant_id] = previous

    return _client_for
