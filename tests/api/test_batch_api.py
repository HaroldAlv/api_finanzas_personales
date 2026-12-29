"""Contrato HTTP del Módulo B: carga masiva y consulta de lotes."""

from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlmodel import select

from app.core.config import settings
from app.models.financial import BatchIngestion
from tests.support.constants import JPEG_BYTES, OTHER_TENANT, TEST_TENANT

pytestmark = pytest.mark.api


def _upload(client, files_count: int, account_id: int = 1):
    files = [
        ("files", (f"comprobante-{i}.jpg", JPEG_BYTES, "image/jpeg"))
        for i in range(files_count)
    ]
    return client.post(
        "/batch/ingest",
        files=files,
        data={"id_from_account": str(account_id)},
    )


def test_batch_rejects_more_than_ten_files(client, monkeypatch):
    async def fake_process_batch(**kwargs):
        return None

    monkeypatch.setattr("app.api.batch.process_batch", fake_process_batch)

    response = _upload(client, 11)

    assert response.status_code == 400
    assert "10" in response.json()["detail"]


def test_batch_ingest_creates_batch(client, session, monkeypatch):
    calls = []

    async def fake_process_batch(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr("app.api.batch.process_batch", fake_process_batch)

    response = _upload(client, 2)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["batch_id"] > 0
    assert body["file_count"] == 2
    assert body["status"] == "Processing"
    assert body["message"] == "Lote en procesamiento."
    assert len(calls) == 1
    assert calls[0]["batch_id"] == body["batch_id"]
    assert calls[0]["tenant_id"] == TEST_TENANT
    assert len(calls[0]["file_paths"]) == 2

    detail = client.get(f"/batch/{body['batch_id']}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["batch_id"] == body["batch_id"]
    assert detail_body["status"] == "Processing"
    assert detail_body["file_count"] == 2
    assert detail_body["total_processed"] == 0
    assert detail_body["total_failed"] == 0
    assert detail_body["transactions"] == []

    session.expire_all()
    stored = session.exec(
        select(BatchIngestion).where(BatchIngestion.id == body["batch_id"])
    ).first()
    assert stored is not None
    assert stored.tenant_id == TEST_TENANT


def test_batch_ingest_validates_required_fields(client):
    response = client.post("/batch/ingest", data={"id_from_account": "1"})

    assert response.status_code == 422


def test_batch_ingest_cleans_saved_files_when_upload_fails(client, monkeypatch):
    import app.api.batch as batch_api

    original_save = batch_api.save_upload_file
    call_count = 0

    async def flaky_save(upload_file, tenant_id):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise HTTPException(status_code=400, detail="fallo simulado")
        return await original_save(upload_file, tenant_id)

    monkeypatch.setattr("app.api.batch.save_upload_file", flaky_save)

    response = _upload(client, 2)

    assert response.status_code == 400
    root = Path(settings.UPLOAD_DIR)
    uploaded_files = list(root.glob("*")) if root.exists() else []
    assert uploaded_files == []


def test_get_batch_returns_404_for_missing_and_other_tenant(
    client, session, monkeypatch
):
    async def fake_process_batch(**kwargs):
        return None

    monkeypatch.setattr("app.api.batch.process_batch", fake_process_batch)
    other_batch = BatchIngestion(
        tenant_id=OTHER_TENANT, status="Processing", file_count=1
    )
    session.add(other_batch)
    session.commit()
    session.refresh(other_batch)

    assert client.get(f"/batch/{other_batch.id}").status_code == 404
    assert client.get("/batch/999999").status_code == 404
