"""Procesamiento asíncrono de lotes (Módulo B)."""

import asyncio
import hashlib
from datetime import datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.core.config import settings
from app.models.financial import Account, BatchIngestion, Transaction
from app.services.ai_extraction import ExtractionError, ExtractionResult
from app.services.batch_processor import process_batch
from tests.support.constants import TEST_TENANT

pytestmark = pytest.mark.unit


def _upload_file(name: str, content: bytes) -> Path:
    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True)
    file_path = root / name
    file_path.write_bytes(content)
    return file_path


def _batch(session, file_count: int = 1) -> BatchIngestion:
    batch = BatchIngestion(
        tenant_id=TEST_TENANT, status="Processing", file_count=file_count
    )
    session.add(batch)
    session.commit()
    session.refresh(batch)
    return batch


def _account_id(session) -> int:
    return session.exec(select(Account)).first().id


def _extraction(**overrides) -> ExtractionResult:
    base = dict(
        amount=5000.0,
        date=datetime(2026, 10, 30, 10, 28),
        concept_raw="arepa",
        name_destination="AREPAS EL PUNTO",
        name_from="Usuario de Prueba",
        description="arepa",
        transaction_type="expense",
        payment_method="cash",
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


def test_process_batch_completes_and_creates_transactions(session, monkeypatch):
    batch = _batch(session)
    account_id = _account_id(session)
    file_path = _upload_file("comprobante.jpg", b"contenido-jpeg")

    async def fake_extract(*args, **kwargs):
        return _extraction()

    monkeypatch.setattr(
        "app.services.batch_processor.extract_transaction_data", fake_extract
    )

    asyncio.run(
        process_batch(
            batch.id, [str(file_path)], TEST_TENANT, id_from_account=account_id
        )
    )
    session.expire_all()
    refreshed = session.get(BatchIngestion, batch.id)

    assert refreshed.status == "Completed"
    assert refreshed.total_processed == 1
    assert refreshed.total_failed == 0
    assert refreshed.completed_at is not None

    transactions = session.exec(select(Transaction)).all()
    assert len(transactions) == 1
    tx = transactions[0]
    assert tx.batch_id == batch.id
    assert tx.source == "bulk"
    assert tx.status == "PendingReview"
    assert tx.id_from_account == account_id
    assert tx.amount == 5000.0
    assert tx.payment_method == "cash"
    assert tx.tenant_id == TEST_TENANT
    assert tx.original_file_path is None
    assert not file_path.exists()


def test_process_batch_deduplicates_by_file_hash(
    session, transaction_factory, monkeypatch
):
    batch = _batch(session)
    account_id = _account_id(session)
    file_path = _upload_file("duplicado.jpg", b"mismo-archivo")
    file_hash = hashlib.sha256(b"mismo-archivo").hexdigest()
    existing = transaction_factory(source_hash=file_hash, tenant_id=TEST_TENANT)
    calls = []

    async def fake_extract(*args, **kwargs):
        calls.append(args)
        return _extraction()

    monkeypatch.setattr(
        "app.services.batch_processor.extract_transaction_data", fake_extract
    )

    asyncio.run(
        process_batch(
            batch.id, [str(file_path)], TEST_TENANT, id_from_account=account_id
        )
    )
    session.expire_all()
    refreshed = session.get(BatchIngestion, batch.id)

    assert calls == []
    assert refreshed.status == "Completed"
    assert refreshed.total_processed == 1
    assert refreshed.total_failed == 0
    transactions = session.exec(select(Transaction)).all()
    assert [tx.id for tx in transactions] == [existing.id]
    assert not file_path.exists()


def test_process_batch_marks_failed_when_all_files_fail(session, monkeypatch):
    batch = _batch(session)
    account_id = _account_id(session)
    file_path = _upload_file("roto.jpg", b"contenido")

    async def fake_extract(*args, **kwargs):
        raise ExtractionError("no se pudo extraer")

    monkeypatch.setattr(
        "app.services.batch_processor.extract_transaction_data", fake_extract
    )

    asyncio.run(
        process_batch(
            batch.id, [str(file_path)], TEST_TENANT, id_from_account=account_id
        )
    )
    session.expire_all()
    refreshed = session.get(BatchIngestion, batch.id)

    assert refreshed.status == "Failed"
    assert refreshed.total_processed == 0
    assert refreshed.total_failed == 1
    assert session.exec(select(Transaction)).all() == []
    assert not file_path.exists()


def test_process_batch_marks_partially_completed(session, monkeypatch):
    batch = _batch(session, file_count=2)
    account_id = _account_id(session)
    ok_file = _upload_file("ok.jpg", b"ok")
    bad_file = _upload_file("bad.jpg", b"bad")

    async def fake_extract(path, *args, **kwargs):
        if str(path).endswith("bad.jpg"):
            raise ExtractionError("fallo")
        return _extraction()

    monkeypatch.setattr(
        "app.services.batch_processor.extract_transaction_data", fake_extract
    )

    asyncio.run(
        process_batch(
            batch.id,
            [str(ok_file), str(bad_file)],
            TEST_TENANT,
            id_from_account=account_id,
        )
    )
    session.expire_all()
    refreshed = session.get(BatchIngestion, batch.id)

    assert refreshed.status == "PartiallyCompleted"
    assert refreshed.total_processed == 1
    assert refreshed.total_failed == 1
    assert len(session.exec(select(Transaction)).all()) == 1
    assert not ok_file.exists()
    assert not bad_file.exists()
