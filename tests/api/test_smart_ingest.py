"""Ingesta inteligente: dedup y manejo de errores del proveedor de IA."""

import hashlib
from datetime import datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.core.config import settings
from app.models.financial import Transaction
from app.services.ai_extraction import ExtractionError, ExtractionResult
from tests.support.api import upload_smart_ingest
from tests.support.constants import JPEG_BYTES, TEST_TENANT, TEST_USER_FULL_NAME

pytestmark = pytest.mark.api


def _uploaded_files() -> list[Path]:
    root = Path(settings.UPLOAD_DIR)
    return list(root.glob("*")) if root.exists() else []


def test_smart_ingest_returns_503_without_provider(client):
    response = upload_smart_ingest(client)

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]
    assert _uploaded_files() == []


def test_smart_ingest_does_not_persist_on_provider_error(client, session):
    upload_smart_ingest(client)

    assert session.exec(select(Transaction)).all() == []
    assert _uploaded_files() == []


def test_smart_ingest_deduplicates_by_file_hash(
    client, session, transaction_factory
):
    file_hash = hashlib.sha256(JPEG_BYTES).hexdigest()
    existing = transaction_factory(
        amount=5000.0,
        date=datetime(2026, 10, 30, 10, 28),
        description="arepa",
        name_destination="AREPAS EL PUNTO",
        source="smart_ingestion",
        source_hash=file_hash,
        tenant_id=TEST_TENANT,
    )

    response = upload_smart_ingest(client)

    assert response.status_code == 200
    body = response.json()
    assert body["deduplicated"] is True
    assert body["transaction"]["id"] == existing.id
    # El dedup ocurre antes de llamar a la IA, así que no se crea otra fila
    assert len(session.exec(select(Transaction)).all()) == 1
    assert _uploaded_files() == []


def test_smart_ingest_rejects_unsupported_mime(client):
    response = upload_smart_ingest(
        client, content=b"hola", name="nota.txt", content_type="text/plain"
    )

    assert response.status_code == 400


def _extraction(**overrides) -> ExtractionResult:
    base = dict(
        amount=5000.0,
        date=datetime(2026, 10, 30, 10, 28),
        concept_raw="arepa",
        name_destination="AREPAS EL PUNTO",
        name_from=TEST_USER_FULL_NAME,
        description="arepa",
        transaction_type="expense",
        payment_method="debit_card",
        destination_key="0092359624",
        destination_entity="Davivienda",
        cost=0.0,
        source_reference="REF-123",
        source_platform="bre_b",
        suggested_category_id=None,
        suggested_from_account_id=None,
        suggested_destination_account_id=None,
        confidence=0.95,
        raw_response={"foo": "bar"},
    )
    base.update(overrides)
    return ExtractionResult(**base)


def test_smart_ingest_success_persists_pending_transaction(
    client, session, monkeypatch
):
    async def fake_extract(*args, **kwargs):
        return _extraction()

    monkeypatch.setattr(
        "app.api.transactions.extract_transaction_data", fake_extract
    )

    response = upload_smart_ingest(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deduplicated"] is False
    assert body["ai_confidence"] == 0.95
    assert body["raw_extraction"] == {"foo": "bar"}
    assert body["message"] == "Archivo procesado correctamente."
    tx = body["transaction"]
    assert tx["amount"] == 5000.0
    assert tx["description"] == "arepa"
    assert tx["payment_method"] == "debit_card"
    assert tx["status"] == "PendingReview"
    assert tx["source"] == "smart_ingestion"
    assert tx["source_platform"] == "bre_b"
    assert tx["destination_key"] == "0092359624"
    assert tx["destination_entity"] == "Davivienda"
    assert tx["source_reference"] == "REF-123"
    assert tx["extraction_confidence"] == 0.95

    stored = session.exec(select(Transaction)).all()
    assert len(stored) == 1
    assert stored[0].source_hash == hashlib.sha256(JPEG_BYTES).hexdigest()
    assert stored[0].tenant_id == TEST_TENANT
    assert stored[0].original_file_path is None
    assert _uploaded_files() == []


def test_smart_ingest_returns_422_on_extraction_error_and_saves_nothing(
    client, session, monkeypatch
):
    async def fake_extract(*args, **kwargs):
        raise ExtractionError("no se pudo leer el comprobante")

    monkeypatch.setattr(
        "app.api.transactions.extract_transaction_data", fake_extract
    )

    response = upload_smart_ingest(client)

    assert response.status_code == 422
    assert "no se pudo leer" in response.json()["detail"]
    assert session.exec(select(Transaction)).all() == []
    assert _uploaded_files() == []


def test_smart_ingest_deduplicates_by_source_reference(
    client, session, transaction_factory, monkeypatch
):
    existing = transaction_factory(
        source_reference="REF-123",
        source="smart_ingestion",
        tenant_id=TEST_TENANT,
    )

    async def fake_extract(*args, **kwargs):
        return _extraction(source_reference="REF-123")

    monkeypatch.setattr(
        "app.api.transactions.extract_transaction_data", fake_extract
    )

    response = upload_smart_ingest(client, content=b"otro-archivo-jpeg")

    assert response.status_code == 200
    body = response.json()
    assert body["deduplicated"] is True
    assert body["transaction"]["id"] == existing.id
    assert len(session.exec(select(Transaction)).all()) == 1
    assert _uploaded_files() == []


def test_smart_ingest_rejects_oversized_file(client, monkeypatch):
    monkeypatch.setattr(settings, "MAX_FILE_SIZE_MB", 0)

    response = upload_smart_ingest(client)

    assert response.status_code == 400
    assert "excede" in response.json()["detail"]
