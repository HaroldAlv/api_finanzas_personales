"""Prompt genérico, parser JSON y proveedor NVIDIA (OpenAI-compatible)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.models.financial import Account, Category
from app.services import ai_extraction
from app.services.ai_extraction import (
    AIProviderNotConfigured,
    _parse_json,
    active_provider,
    build_prompt,
)

pytestmark = pytest.mark.unit


class _StatusError(Exception):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


def _response(content):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


class _FakeClient:
    def __init__(self, responses):
        self.calls = []
        self._responses = list(responses)
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


@pytest.fixture
def prompt_catalogs():
    categories = [
        Category(id=1, name="Alimentación", type="expense"),
        Category(id=2, name="Salario", type="income"),
    ]
    accounts = [
        Account(id=1, name="Cuenta Principal", type="bank"),
        Account(id=2, name="Comercio Viejo", type="merchant"),
    ]
    return categories, accounts


def test_build_prompt_text_mode_is_generic_and_mentions_ocr_normalization(
    prompt_catalogs,
):
    categories, accounts = prompt_catalogs

    prompt = build_prompt(
        categories, accounts, platform="bre_b", input_mode="text"
    )

    assert "'Alimentación' (expense)" in prompt
    assert "'Cuenta Principal' (bank)" in prompt
    assert "Comercio Viejo" not in prompt
    assert "payment_method" in prompt
    assert "debit_card" in prompt
    assert "credit_card" in prompt
    assert "Bre-B" in prompt
    assert "texto extraído" in prompt
    assert "únicamente el texto proporcionado" in prompt
    assert "OCR" in prompt
    assert "espacios" in prompt.lower()
    assert "líneas distintas" in prompt
    for personal in ("Harold", "24103557076", "Banco Caja Social", "*******7076"):
        assert personal not in prompt


def test_build_prompt_vision_mode_mentions_image_and_omits_ocr_rules(
    prompt_catalogs,
):
    categories, accounts = prompt_catalogs

    prompt = build_prompt(categories, accounts, platform="bre_b")

    assert "'Alimentación' (expense)" in prompt
    assert "'Cuenta Principal' (bank)" in prompt
    assert "Comercio Viejo" not in prompt
    assert "payment_method" in prompt
    assert "Bre-B" in prompt
    assert "imagen" in prompt
    assert "borroso" in prompt
    assert "OCR" not in prompt
    assert "espacios" not in prompt.lower()
    for personal in ("Harold", "24103557076", "Banco Caja Social", "*******7076"):
        assert personal not in prompt


def test_build_prompt_rejects_unknown_input_mode(prompt_catalogs):
    categories, accounts = prompt_catalogs

    with pytest.raises(ValueError):
        build_prompt(categories, accounts, input_mode="audio")


@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"amount": 1000, "date": "2026-10-30"}\n```',
        'Aquí tienes el resultado:\n{"amount": 1000, "date": "2026-10-30"}\nFin.',
    ],
)
def test_parse_json_extracts_fenced_or_wrapped_json(raw):
    assert _parse_json(raw) == {"amount": 1000, "date": "2026-10-30"}


def test_active_provider_requires_nvidia_key(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")
    monkeypatch.setattr(ai_extraction, "_nvidia_client", None)

    with pytest.raises(AIProviderNotConfigured):
        active_provider()


def test_nvidia_text_only_uses_text_model_and_prompt(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setattr(settings, "NVIDIA_MODEL", "nvidia/test-text-model")
    fake_client = _FakeClient([_response('{"amount": 5000}')])
    monkeypatch.setattr(ai_extraction, "_get_nvidia_client", lambda: fake_client)

    raw = asyncio.run(
        ai_extraction._call_ai_provider_text_only("PROMPT JSON", "Valor: $ 5.000,00")
    )

    assert json.loads(raw) == {"amount": 5000}
    call = fake_client.calls[0]
    assert call["model"] == "nvidia/test-text-model"
    assert call["response_format"] == {"type": "json_object"}
    assert "Valor: $ 5.000,00" in call["messages"][0]["content"]


def test_nvidia_retries_without_response_format_when_unsupported(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setattr(settings, "NVIDIA_MODEL", "nvidia/test-text-model")
    fake_client = _FakeClient(
        [
            _StatusError("response_format is not supported", status_code=400),
            _response('{"amount": 5000}'),
        ]
    )
    monkeypatch.setattr(ai_extraction, "_get_nvidia_client", lambda: fake_client)

    raw = asyncio.run(ai_extraction._call_ai_provider_text_only("PROMPT", "TEXTO"))

    assert json.loads(raw) == {"amount": 5000}
    assert len(fake_client.calls) == 2
    assert "response_format" in fake_client.calls[0]
    assert "response_format" not in fake_client.calls[1]


def test_nvidia_vision_uses_configured_vision_model(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setattr(settings, "NVIDIA_VISION_MODEL", "nvidia/test-vl-model")
    fake_client = _FakeClient([_response('{"amount": 5000}')])
    monkeypatch.setattr(ai_extraction, "_get_nvidia_client", lambda: fake_client)

    raw = asyncio.run(
        ai_extraction._call_ai_provider("PROMPT", "QUJD", "image/jpeg")
    )

    assert json.loads(raw) == {"amount": 5000}
    call = fake_client.calls[0]
    assert call["model"] == "nvidia/test-vl-model"
    content = call["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "PROMPT"}
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"


def test_nvidia_vision_requires_vision_model(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "nvidia")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.setattr(settings, "NVIDIA_VISION_MODEL", "")
    monkeypatch.setattr(ai_extraction, "_get_nvidia_client", lambda: object())

    with pytest.raises(AIProviderNotConfigured):
        asyncio.run(ai_extraction._call_ai_provider("PROMPT", "QUJD", "image/jpeg"))
