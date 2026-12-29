"""Utilidades de archivos: hash, validación de MIME/tamaño y guardado."""

import asyncio
import hashlib
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.services.file_handler import (
    compute_sha256,
    remove_upload_file,
    save_upload_file,
)
from tests.support.constants import TEST_TENANT

pytestmark = pytest.mark.unit


class _FakeUpload:
    def __init__(self, content: bytes, content_type: str):
        self._content = content
        self.content_type = content_type

    async def read(self) -> bytes:
        return self._content


def test_compute_sha256(tmp_path):
    file_path = tmp_path / "archivo.bin"
    file_path.write_bytes(b"contenido-de-prueba")

    expected = hashlib.sha256(b"contenido-de-prueba").hexdigest()
    assert compute_sha256(str(file_path)) == expected


@pytest.mark.parametrize(
    "content_type,extension",
    [
        ("image/jpeg", ".jpg"),
        ("image/png", ".png"),
        ("application/pdf", ".pdf"),
    ],
)
def test_save_upload_file_uses_extension_for_mime(content_type, extension):
    path = asyncio.run(
        save_upload_file(_FakeUpload(b"contenido", content_type), TEST_TENANT)
    )
    saved = Path(path)

    assert saved.exists()
    assert saved.suffix == extension
    assert saved.parent == Path(settings.UPLOAD_DIR)
    assert saved.read_bytes() == b"contenido"


def test_save_upload_file_rejects_unsupported_mime():
    with pytest.raises(HTTPException) as exc:
        asyncio.run(save_upload_file(_FakeUpload(b"hola", "text/plain"), TEST_TENANT))

    assert exc.value.status_code == 400
    assert "no soportado" in exc.value.detail


def test_save_upload_file_rejects_oversized_file(monkeypatch):
    monkeypatch.setattr(settings, "MAX_FILE_SIZE_MB", 0)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(save_upload_file(_FakeUpload(b"x", "image/jpeg"), TEST_TENANT))

    assert exc.value.status_code == 400
    assert "excede" in exc.value.detail


def test_remove_upload_file_deletes_file_inside_upload_dir():
    root = Path(settings.UPLOAD_DIR)
    root.mkdir(parents=True, exist_ok=True)
    file_path = root / "temporal.jpg"
    file_path.write_bytes(b"contenido")

    remove_upload_file(str(file_path))

    assert not file_path.exists()


def test_remove_upload_file_rejects_paths_outside_upload_dir(tmp_path, caplog):
    outside = tmp_path / "fuera.jpg"
    outside.write_bytes(b"contenido")

    remove_upload_file(str(outside))

    assert outside.exists()
    assert "fuera de UPLOAD_DIR" in caplog.text
    assert remove_upload_file(None) is None
