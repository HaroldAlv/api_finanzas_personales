"""Comportamiento ante fallos: sin proveedor de IA y respuestas inválidas.

Regla de negocio: si no se puede extraer información confiable **no se guarda
nada**. Nunca se inventan datos (el antiguo *dummy* fue eliminado).
"""

import asyncio
import json

import pytest

from app.services.ai_extraction import (
    AIProviderNotConfigured,
    ExtractionError,
    _parse_json,
    active_provider,
    extract_transaction_data,
)

pytestmark = pytest.mark.unit


def test_active_provider_raises_without_key(monkeypatch):
    monkeypatch.setattr("app.services.ai_extraction.settings.AI_PROVIDER", "openai")
    monkeypatch.setattr("app.services.ai_extraction.settings.OPENAI_API_KEY", "")
    monkeypatch.setattr("app.services.ai_extraction._openai_client", None)

    with pytest.raises(AIProviderNotConfigured):
        active_provider()


def test_active_provider_raises_for_unknown_provider(monkeypatch):
    monkeypatch.setattr("app.services.ai_extraction.settings.AI_PROVIDER", "magia")
    with pytest.raises(AIProviderNotConfigured):
        active_provider()


@pytest.mark.parametrize("payload", ["", "   ", None])
def test_parse_json_rejects_empty(payload):
    with pytest.raises(ExtractionError):
        _parse_json(payload)


@pytest.mark.parametrize("payload", ["no soy json", "{roto", "[1, 2, 3]", "{}"])
def test_parse_json_rejects_unusable(payload):
    with pytest.raises(ExtractionError):
        _parse_json(payload)


def test_parse_json_accepts_object():
    data = {"amount": 1000.0, "date": "2026-08-01"}
    assert _parse_json(json.dumps(data)) == data


def test_extract_without_provider_raises_and_saves_nothing(tmp_path, session):
    from sqlmodel import select

    from app.models.financial import Transaction

    image = tmp_path / "comprobante.jpg"
    image.write_bytes(b"\xff\xd8\xff\xe0contenido-de-prueba")

    with pytest.raises(AIProviderNotConfigured):
        asyncio.run(extract_transaction_data(str(image), session, "test-tenant"))

    assert session.exec(select(Transaction)).all() == []
