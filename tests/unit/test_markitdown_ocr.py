"""Preprocesamiento con MarkItDown + OCR local para imágenes."""

import pytest

from app.services import ai_extraction

pytestmark = pytest.mark.unit


class _FakeResult:
    def __init__(self, text_content):
        self.text_content = text_content


def _patch_markitdown(monkeypatch, text_content):
    class _FakeMarkItDown:
        def convert(self, file_path):
            return _FakeResult(text_content)

    monkeypatch.setattr("markitdown.MarkItDown", _FakeMarkItDown)


def test_image_falls_back_to_ocr_when_markitdown_returns_no_text(monkeypatch, tmp_path):
    _patch_markitdown(monkeypatch, "")
    monkeypatch.setattr(
        ai_extraction,
        "_ocr_image",
        lambda path: "Valor: $ 5.000,00\nDestino: AREPAS EL PUNTO\nConcepto: arepa",
    )
    image = tmp_path / "comprobante.jpg"
    image.write_bytes(b"\xff\xd8\xff")

    text = ai_extraction.preprocess_with_markitdown(str(image))

    assert text is not None
    assert "AREPAS EL PUNTO" in text


def test_image_preserves_markitdown_metadata_and_adds_ocr(monkeypatch, tmp_path):
    _patch_markitdown(monkeypatch, "ImageSize: 591x1280")
    monkeypatch.setattr(
        ai_extraction,
        "_ocr_image",
        lambda path: "Valor: $ 5.000,00\nDestino: AREPAS EL PUNTO\nConcepto: arepa",
    )
    image = tmp_path / "captura.png"
    image.write_bytes(b"")

    text = ai_extraction.preprocess_with_markitdown(str(image))

    assert "ImageSize" in text
    assert "Valor" in text


def test_image_returns_none_when_ocr_finds_nothing(monkeypatch, tmp_path):
    _patch_markitdown(monkeypatch, "")
    monkeypatch.setattr(ai_extraction, "_ocr_image", lambda path: None)
    image = tmp_path / "vacia.jpg"
    image.write_bytes(b"")

    assert ai_extraction.preprocess_with_markitdown(str(image)) is None


def test_non_image_does_not_call_ocr(monkeypatch, tmp_path):
    _patch_markitdown(monkeypatch, "")
    calls = []
    monkeypatch.setattr(ai_extraction, "_ocr_image", lambda path: calls.append(path))
    document = tmp_path / "escaneado.pdf"
    document.write_bytes(b"%PDF-1.4")

    assert ai_extraction.preprocess_with_markitdown(str(document)) is None
    assert calls == []


def test_skips_ocr_when_markitdown_already_has_text(monkeypatch, tmp_path):
    _patch_markitdown(monkeypatch, "x" * 100)
    calls = []
    monkeypatch.setattr(ai_extraction, "_ocr_image", lambda path: calls.append(path))
    image = tmp_path / "con_texto.jpg"
    image.write_bytes(b"")

    text = ai_extraction.preprocess_with_markitdown(str(image))

    assert text == "x" * 100
    assert calls == []


def test_ocr_image_handles_engine_errors(monkeypatch, tmp_path):
    def _boom(path):
        raise RuntimeError("modelo no disponible")

    monkeypatch.setattr(ai_extraction, "_get_ocr_engine", lambda: _boom)
    image = tmp_path / "captura.jpg"
    image.write_bytes(b"")

    assert ai_extraction._ocr_image(str(image)) is None


def test_get_ocr_engine_uses_latin_model_when_available(monkeypatch, tmp_path):
    model = tmp_path / "latin.onnx"
    model.write_bytes(b"modelo")
    captured = {}

    class _FakeRapidOCR:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    import rapidocr_onnxruntime

    monkeypatch.setattr(rapidocr_onnxruntime, "RapidOCR", _FakeRapidOCR)
    monkeypatch.setattr(ai_extraction, "_ensure_latin_ocr_model", lambda: model)
    monkeypatch.setattr(ai_extraction, "_ocr_engine", None)

    ai_extraction._get_ocr_engine()

    assert captured == {"rec_model_path": str(model)}


def test_get_ocr_engine_falls_back_to_bundled_model(monkeypatch):
    captured = {}

    class _FakeRapidOCR:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    import rapidocr_onnxruntime

    monkeypatch.setattr(rapidocr_onnxruntime, "RapidOCR", _FakeRapidOCR)
    monkeypatch.setattr(ai_extraction, "_ensure_latin_ocr_model", lambda: None)
    monkeypatch.setattr(ai_extraction, "_ocr_engine", None)

    ai_extraction._get_ocr_engine()

    assert captured == {}
