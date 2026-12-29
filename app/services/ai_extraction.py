"""Extracción de datos desde pantallazos y comprobantes (Módulos A y B).

El esquema de salida es **genérico**: sirve para Bre-B, Nequi, Daviplata o
cualquier otra plataforma. Lo que sea específico de un banco se conserva en
``raw_response`` y termina en ``Transaction.raw_extraction``.
"""

import asyncio
import base64
import difflib
import hashlib
import json
import logging
import mimetypes
import re
import shutil
import threading
import unicodedata
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.config import settings
from app.models.financial import Account, Category, OWN_ACCOUNT_TYPES
from app.schemas.transaction import PaymentMethod
from app.services.extraction_profiles import detect_platform, get_platform_hint

logger = logging.getLogger(__name__)

# Valor neutro cuando el comprobante no muestra quién emite el dinero.
DEFAULT_NAME_FROM = "No especificado"

PAYMENT_METHOD_VALUES = {m.value for m in PaymentMethod}
# Smart Ingestion y carga masiva procesan principalmente pantallazos de
# transferencias desde el celular; si el modelo no lo determina, se asume
# transferencia bancaria.
DEFAULT_PAYMENT_METHOD = PaymentMethod.bank_transfer.value


# ── Errores ────────────────────────────────────────────────────────────


class ExtractionError(Exception):
    """La extracción no produjo datos utilizables. No se debe guardar nada."""


class AIProviderNotConfigured(ExtractionError):
    """No hay proveedor de IA con credenciales disponibles."""


# ── Esquema genérico ───────────────────────────────────────────────────


class ExtractionSchema(BaseModel):
    # Base
    amount: float = Field(description="Monto total de la transacción")
    date: str = Field(description="Fecha en formato YYYY-MM-DD")
    time: Optional[str] = Field(default=None, description="Hora en formato HH:MM (24h)")
    direction: Optional[str] = Field(
        default="expense", description="expense si el usuario paga/envía, income si recibe"
    )
    concept: Optional[str] = Field(
        default=None, description="Concepto o motivo tal cual aparece en el comprobante"
    )
    payment_method: Optional[str] = Field(
        default="bank_transfer",
        description="cash | debit_card | credit_card | bank_transfer | digital_wallet | other",
    )

    # Destinatario
    name_destination: str = Field(description="Nombre del destinatario o comercio")
    name_from: Optional[str] = Field(default=None, description="Nombre del emisor")
    destination_key: Optional[str] = Field(
        default=None, description="Llave, NIT, alias o cuenta destino tal cual aparece"
    )
    destination_entity: Optional[str] = Field(
        default=None, description="Banco o billetera destino"
    )

    # Trazabilidad (opcionales y genéricos)
    cost: Optional[float] = Field(default=None, description="Costo o comisión")
    source_reference: Optional[str] = Field(
        default=None, description="Identificador visible más único del comprobante"
    )
    source_platform: Optional[str] = Field(
        default=None, description="bre_b | nequi | daviplata | bancolombia | otro"
    )

    # Cuentas y categoría
    from_account: Optional[str] = Field(default=None)
    destination_account: Optional[str] = Field(default=None)
    suggested_category: Optional[str] = Field(default=None)
    confidence: float = Field(default=0.0, description="Confianza entre 0 y 1")


@dataclass
class ExtractionResult:
    amount: float
    date: datetime
    concept_raw: Optional[str]
    name_destination: str
    name_from: Optional[str]
    description: str
    transaction_type: str
    destination_key: Optional[str]
    destination_entity: Optional[str]
    cost: Optional[float]
    source_reference: Optional[str]
    source_platform: Optional[str]
    suggested_category_id: Optional[int]
    suggested_from_account_id: Optional[int]
    suggested_destination_account_id: Optional[int]
    confidence: float
    raw_response: dict
    payment_method: str = DEFAULT_PAYMENT_METHOD


# ── Conceptos ──────────────────────────────────────────────────────────

# Conceptos que no aportan información sobre el propósito del gasto.
NON_INFORMATIVE_CONCEPTS = {
    "",
    "-",
    "--",
    ".",
    "..",
    "n/a",
    "na",
    "ninguno",
    "ningun",
    "ok",
    "tr",
    "tr.",
    "transf",
    "transf.",
    "transfer",
    "transferencia",
    "transferencias",
    "pago",
    "envio",
    "envío",
}


def normalize_concept(value: Optional[str]) -> str:
    text = (value or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def is_informative_concept(concept: Optional[str]) -> bool:
    return normalize_concept(concept) not in NON_INFORMATIVE_CONCEPTS


def derive_description(
    concept: Optional[str], name_destination: str, transaction_type: str
) -> str:
    """El concepto manda; si no aporta, se describe el movimiento."""
    if is_informative_concept(concept):
        return concept.strip()

    if transaction_type == "income":
        return f"Ingreso de {name_destination}"
    if transaction_type == "transfer":
        return f"Transferencia a {name_destination}"
    return f"Pago a {name_destination}"


# ── Proveedores de IA (lazy, sin dummies) ──────────────────────────────

_httpx_client: Optional[httpx.AsyncClient] = None
_openai_client = None
_nvidia_client = None
_gemini_client = None


def get_httpx_client() -> httpx.AsyncClient:
    global _httpx_client
    if _httpx_client is None:
        _httpx_client = httpx.AsyncClient()
    return _httpx_client


def _get_openai_client():
    global _openai_client
    if _openai_client is None and settings.OPENAI_API_KEY:
        from openai import AsyncOpenAI

        _openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    return _openai_client


def _get_nvidia_client():
    global _nvidia_client
    if _nvidia_client is None and settings.NVIDIA_API_KEY:
        from openai import AsyncOpenAI

        _nvidia_client = AsyncOpenAI(
            api_key=settings.NVIDIA_API_KEY,
            base_url=settings.NVIDIA_BASE_URL,
        )
    return _nvidia_client


def _get_gemini_client():
    global _gemini_client
    if _gemini_client is None and settings.GEMINI_API_KEY:
        from google import genai

        _gemini_client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _gemini_client


def active_provider() -> str:
    """Devuelve el proveedor activo o falla si no hay credenciales."""
    provider = (settings.AI_PROVIDER or "").strip().lower()

    if provider == "openai":
        if _get_openai_client() is None:
            raise AIProviderNotConfigured(
                "OPENAI_API_KEY no está configurada. No se puede extraer información."
            )
        return "openai"

    if provider == "nvidia":
        if _get_nvidia_client() is None:
            raise AIProviderNotConfigured(
                "NVIDIA_API_KEY no está configurada. No se puede extraer información."
            )
        return "nvidia"

    if provider == "gemini":
        if _get_gemini_client() is None:
            raise AIProviderNotConfigured(
                "GEMINI_API_KEY no está configurada. No se puede extraer información."
            )
        return "gemini"

    if provider == "ollama":
        return "ollama"

    raise AIProviderNotConfigured(f"AI_PROVIDER='{provider}' no está soportado.")


# ── Categorías y prompt ────────────────────────────────────────────────


def load_categories(session: Session) -> List[Category]:
    """Carga las categorías; si la tabla está vacía, siembra las base."""
    categories = list(session.exec(select(Category)).all())
    if categories:
        return categories

    from app.db.seed import SEED_CATEGORIES

    for cat in SEED_CATEGORIES:
        session.add(
            Category(
                name=cat["name"],
                type=cat["type"],
                description="Categoría base generada por seed.",
            )
        )
    session.commit()
    return list(session.exec(select(Category)).all())


def build_prompt(
    categories: List[Category],
    accounts: List[Account],
    platform: str = "generic",
    input_mode: str = "vision",
) -> str:
    mode = (input_mode or "vision").strip().lower()
    if mode not in {"text", "vision"}:
        raise ValueError(f"input_mode no soportado: {input_mode!r}")

    cat_list = ", ".join(f"'{c.name}' ({c.type})" for c in categories)
    own_accounts = [
        a for a in accounts if getattr(a, "type", None) in OWN_ACCOUNT_TYPES
    ]
    acc_list = ", ".join(f"'{a.name}' ({a.type})" for a in own_accounts)
    hint = get_platform_hint(platform)
    hint_block = f"{hint}\n\n" if hint else ""

    if mode == "text":
        intro = (
            "Analiza el siguiente texto extraído de un comprobante o documento "
            "financiero (MarkItDown/OCR) y extrae los datos en este JSON:"
        )
        input_rules = """- Usa únicamente el texto proporcionado; no supongas datos que no aparezcan en él.
- El texto puede venir de OCR: puede faltar algún espacio entre palabras o haber confusiones de caracteres (por ejemplo S en lugar de $, 0/O, I/l/1, 6/ó). Reconstruye las palabras y corrige esas confusiones en nombres, conceptos y descripciones; no alteres el valor de montos, llaves, números de cuenta ni referencias.
- Copia el concepto y la llave textualmente (con ortografía y espacios normales). No los interpretes ni los traduzcas.
- Si una etiqueta y su valor quedaron en líneas distintas (por ejemplo 'ID Transacción:' y el número), únelos para interpretar el campo."""
    else:
        intro = (
            "Analiza la imagen de este comprobante o documento financiero y "
            "extrae los datos en este JSON:"
        )
        input_rules = """- Lee cuidadosamente los campos visibles de la imagen; ignora elementos decorativos o datos que no sean financieros.
- Si un dato está borroso o no aparece, usa null; no lo inventes.
- Copia el concepto y la llave textualmente. No los interpretes ni los traduzcas.
- Copia los asteriscos del nombre enmascarado exactamente como aparecen; no agregues ni quites."""

    return f"""{hint_block}{intro}
{{
  "amount": <float, monto total pagado o recibido>,
  "date": "<YYYY-MM-DD>",
  "time": "<HH:MM en 24h, o null>",
  "direction": "<expense si el usuario envía/paga, income si recibe>",
  "concept": "<el concepto o motivo TAL CUAL aparece, o null>",
  "payment_method": "<EXACTAMENTE una de: cash | debit_card | credit_card | bank_transfer | digital_wallet | other>",
  "name_destination": "<nombre del comercio o destinatario>",
  "name_from": "<nombre del emisor, si se ve, o null>",
  "destination_key": "<llave, NIT, alias o número de cuenta destino TAL CUAL aparece, o null>",
  "destination_entity": "<banco o billetera destino, o null>",
  "cost": <costo o comisión si aparece, o null>,
  "source_reference": "<identificador de la transacción: prefiere 'Número de transacción', o null>",
  "source_platform": "<app de la cuenta origen: bre_b | nequi | daviplata | bancolombia | otro>",
  "from_account": "<EXACTAMENTE una de: [{acc_list}], o null>",
  "destination_account": "<EXACTAMENTE una de: [{acc_list}], o null>",
  "suggested_category": "<EXACTAMENTE una de: [{cat_list}]>",
  "confidence": <float 0-1>
}}

Reglas:
{input_rules}
- No inventes datos. Si un campo no aparece, usa null.
- Si el dinero sale de una cuenta del usuario hacia otra cuenta suya (Nequi, Nu, etc.), usa direction 'expense' y conserva el concepto tal cual.
- Si hay 'Número de transacción' y también 'ID Transacción', usa 'Número de transacción' como source_reference (es más corto y estable).
- source_platform es la app desde la que sale el dinero (cuenta origen), NO la entidad financiera del destinatario. Si el comprobante es Bre-B (llave, NIT, alias o 'Número de transacción' que empieza por 'APIU'), usa 'bre_b' aunque el destino sea otro banco.
- from_account y destination_account deben coincidir con un nombre del catálogo de cuentas propias cuando el comprobante identifique la cuenta o entidad correspondiente. destination_account solo si el comprobante muestra explícitamente una cuenta del usuario como destino (transferencia entre cuentas propias). Para pagos a comercios o terceros usa null.
- payment_method indica cómo se pagó o recibió el dinero: cash (efectivo), debit_card (tarjeta débito), credit_card (tarjeta crédito), bank_transfer (transferencia bancaria, PSE, consignación o transferencia desde celular/billetera como Nequi o Daviplata), digital_wallet (solo si se identifica un pago de billetera que no sea transferencia), other (solo si no se puede determinar).
- Para payment_method: los comprobantes de transferencia desde celular (Bre-B, Nequi, Daviplata, app bancaria, PSE) siempre usan bank_transfer, incluso si la app es una billetera digital. Si el comprobante dice explícitamente 'crédito' o 'tarjeta de crédito' usa credit_card; si dice 'débito' o 'tarjeta débito' usa debit_card; si solo dice 'tarjeta' sin especificar usa debit_card; si es un recibo de caja o pago en efectivo usa cash; si no es claro, usa bank_transfer.
- Elige suggested_category por el CONCEPTO (qué se compró), no por el comercio. Si el concepto describe comida o bebida, usa 'Alimentación'.
- No extraigas la Dirección IP, datos del dispositivo ni información que no sea financiera.
- Usa una categoría 'expense' solo si direction es expense; 'income' si es income.
- Devuelve SOLO el JSON, sin markdown ni backticks."""


# ── Extracción ─────────────────────────────────────────────────────────


async def extract_transaction_data(
    file_path: str,
    session: Session,
    tenant_id: str,
    platform: str = "auto",
) -> ExtractionResult:
    """Extrae una transacción. Lanza ``ExtractionError`` si no es utilizable."""
    categories = load_categories(session)
    accounts = [
        account
        for account in session.exec(select(Account)).all()
        if account.type in OWN_ACCOUNT_TYPES
    ]

    # 1. Texto (solo si MarkItDown devuelve algo útil)
    markdown_text: Optional[str] = None
    if settings.USE_MARKITDOWN:
        try:
            markdown_text = await asyncio.to_thread(preprocess_with_markitdown, file_path)
        except Exception as exc:  # MarkItDown no debe tumbar la extracción
            logger.warning("MarkItDown falló para %s: %s", file_path, exc)
            markdown_text = None

    resolved_platform = detect_platform(markdown_text, platform)
    input_mode = "text" if markdown_text else "vision"
    prompt = build_prompt(
        categories, accounts, resolved_platform, input_mode=input_mode
    )

    # 2. Proveedor de IA
    if markdown_text:
        raw_json_str = await _call_ai_provider_text_only(prompt, markdown_text)
    else:
        base64_image, mime_type = await asyncio.to_thread(_encode_image_with_mime, file_path)
        raw_json_str = await _call_ai_provider(prompt, base64_image, mime_type)

    parsed_data = _parse_json(raw_json_str)
    return _build_extraction_result(parsed_data, categories, accounts, resolved_platform)


def _parse_json(raw_json_str: Optional[str]) -> dict:
    if not raw_json_str or not raw_json_str.strip():
        raise ExtractionError("El proveedor de IA devolvió una respuesta vacía.")

    text = raw_json_str.strip()
    if text.startswith("```"):
        text = "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("```")
        ).strip()

    parsed: Any = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                parsed = None

    if parsed is None:
        logger.error("Respuesta de IA no parseable: %.300s", raw_json_str)
        raise ExtractionError("La respuesta de la IA no es JSON válido.")
    if not isinstance(parsed, dict) or not parsed:
        raise ExtractionError("La respuesta de la IA no contiene datos.")
    return parsed


def _encode_image_with_mime(file_path: str) -> tuple[str, str]:
    mime_type, _ = mimetypes.guess_type(file_path)
    mime_type = mime_type or "image/jpeg"
    with open(file_path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode("utf-8")
    return encoded, mime_type


def _is_response_format_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status in {400, 422}:
        return True
    message = str(exc).lower()
    return "response_format" in message or "json_object" in message


async def _chat_completion_content(
    client,
    *,
    model: str,
    messages: list,
    max_tokens: int = 1024,
    json_mode: bool = True,
) -> str:
    """Llama a un endpoint OpenAI-compatible y devuelve el contenido del mensaje.

    Si el modelo no soporta ``response_format=json_object`` (habitual en algunos
    modelos de NVIDIA NIM), reintenta sin ese parámetro y deja que el prompt y
    ``_parse_json`` hagan el trabajo.
    """
    kwargs: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        response = await client.chat.completions.create(**kwargs)
    except Exception as exc:
        if not json_mode or not _is_response_format_error(exc):
            raise
        logger.info(
            "El proveedor no soporta response_format=json_object; reintentando sin él: %s",
            exc,
        )
        kwargs.pop("response_format", None)
        response = await client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or "{}"


async def _call_ai_provider(prompt: str, base64_image: str, mime_type: str) -> str:
    provider = active_provider()
    if provider == "openai":
        return await _call_openai(prompt, base64_image, mime_type)
    if provider == "nvidia":
        return await _call_nvidia(prompt, base64_image, mime_type)
    if provider == "ollama":
        return await _call_ollama(prompt, base64_image)
    if provider == "gemini":
        return await _call_gemini(prompt, base64_image, mime_type)
    raise AIProviderNotConfigured(f"Proveedor '{provider}' no soportado.")


async def _call_ai_provider_text_only(prompt: str, markdown_text: str) -> str:
    provider = active_provider()
    full_prompt = f"{prompt}\n\nContenido extraído del documento:\n{markdown_text}"

    if provider == "openai":
        client = _get_openai_client()
        try:
            return await _chat_completion_content(
                client,
                model=settings.OPENAI_MODEL,
                messages=[{"role": "user", "content": full_prompt}],
            )
        except Exception as exc:
            logger.exception("Error llamando a OpenAI (texto): %s", exc)
            raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc

    if provider == "nvidia":
        client = _get_nvidia_client()
        try:
            return await _chat_completion_content(
                client,
                model=settings.NVIDIA_MODEL,
                messages=[{"role": "user", "content": full_prompt}],
            )
        except Exception as exc:
            logger.exception("Error llamando a NVIDIA (texto): %s", exc)
            raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc

    if provider == "ollama":
        client = get_httpx_client()
        payload = {
            "model": settings.OLLAMA_MODEL,
            "prompt": full_prompt,
            "stream": False,
            "format": "json",
        }
        try:
            res = await client.post(
                f"{settings.OLLAMA_BASE_URL}/api/generate", json=payload, timeout=60.0
            )
            res.raise_for_status()
            return res.json().get("response", "{}")
        except httpx.HTTPStatusError as exc:
            logger.exception("Ollama respondió con error HTTP %s", exc.response.status_code)
            raise ExtractionError(f"Error de Ollama: {exc}") from exc
        except httpx.RequestError as exc:
            logger.exception("Error de red al llamar a Ollama: %s", exc)
            raise ExtractionError(f"Error de red con Ollama: {exc}") from exc

    if provider == "gemini":
        client = _get_gemini_client()
        try:
            from google.genai import types as genai_types

            response = await asyncio.to_thread(
                client.models.generate_content,
                model=settings.GEMINI_MODEL,
                contents=full_prompt,
                config=genai_types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ExtractionSchema,
                    max_output_tokens=1024,
                ),
            )
            return response.text or "{}"
        except Exception as exc:
            logger.exception("Error llamando a Gemini (texto): %s", exc)
            raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc

    raise AIProviderNotConfigured(f"Proveedor '{provider}' no soportado.")


async def _call_openai(prompt: str, base64_image: str, mime_type: str) -> str:
    client = _get_openai_client()
    try:
        return await _chat_completion_content(
            client,
            model=settings.OPENAI_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{base64_image}",
                                "detail": "high",
                            },
                        },
                    ],
                }
            ],
        )
    except Exception as exc:
        logger.exception("Error llamando a OpenAI: %s", exc)
        raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc


async def _call_nvidia(prompt: str, base64_image: str, mime_type: str) -> str:
    if not settings.NVIDIA_VISION_MODEL:
        raise AIProviderNotConfigured(
            "NVIDIA_VISION_MODEL no está configurado para procesar imágenes."
        )
    client = _get_nvidia_client()
    try:
        return await _chat_completion_content(
            client,
            model=settings.NVIDIA_VISION_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{base64_image}"},
                        },
                    ],
                }
            ],
        )
    except Exception as exc:
        logger.exception("Error llamando a NVIDIA (visión): %s", exc)
        raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc


async def _call_ollama(prompt: str, base64_image: str) -> str:
    client = get_httpx_client()
    payload = {
        "model": settings.OLLAMA_MODEL,
        "prompt": prompt,
        "images": [base64_image],
        "stream": False,
        "format": "json",
    }
    try:
        res = await client.post(
            f"{settings.OLLAMA_BASE_URL}/api/generate", json=payload, timeout=60.0
        )
        res.raise_for_status()
        return res.json().get("response", "{}")
    except httpx.HTTPStatusError as exc:
        logger.exception("Ollama respondió con error HTTP %s", exc.response.status_code)
        raise ExtractionError(f"Error de Ollama: {exc}") from exc
    except httpx.RequestError as exc:
        logger.exception("Error de red al llamar a Ollama: %s", exc)
        raise ExtractionError(f"Error de red con Ollama: {exc}") from exc


async def _call_gemini(prompt: str, base64_image: str, mime_type: str) -> str:
    client = _get_gemini_client()
    try:
        from google.genai import types as genai_types

        image_bytes = base64.b64decode(base64_image)
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=settings.GEMINI_MODEL,
            contents=[
                prompt,
                genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
            ],
            config=genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ExtractionSchema,
                max_output_tokens=1024,
            ),
        )
        return response.text or "{}"
    except Exception as exc:
        logger.exception("Error llamando a Gemini: %s", exc)
        raise ExtractionError(f"Error del proveedor de IA: {exc}") from exc


# ── Construcción y validación del resultado ────────────────────────────


def _parse_datetime(raw_date: Any, raw_time: Any) -> datetime:
    date_text = str(raw_date or "").strip()[:10]
    try:
        dt = datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError as exc:
        raise ExtractionError(
            f"Fecha inválida en el comprobante: {raw_date!r}. No se guardó la transacción."
        ) from exc

    if raw_time:
        match = re.match(r"^\s*(\d{1,2}):(\d{2})", str(raw_time))
        if match:
            hour, minute = int(match.group(1)), int(match.group(2))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                dt = dt.replace(hour=hour, minute=minute)
    return dt


def _resolve_category(
    name: Optional[str], categories: List[Category], direction: str
) -> Optional[int]:
    if not name:
        return None

    name_norm = name.strip().lower()
    candidates = [c for c in categories if c.type == direction] or categories

    for cat in candidates:
        if cat.name.strip().lower() == name_norm:
            return cat.id

    matches = difflib.get_close_matches(
        name_norm, [c.name.strip().lower() for c in candidates], n=1, cutoff=0.85
    )
    if matches:
        for cat in candidates:
            if cat.name.strip().lower() == matches[0]:
                return cat.id
    return None


def _resolve_account_id(name: Optional[str], accounts: List[Account]) -> Optional[int]:
    if not name:
        return None
    name_norm = name.strip().lower()
    for acc in accounts:
        if acc.name.strip().lower() == name_norm:
            return acc.id
    return None


def _normalize_payment_method(value: Any) -> str:
    raw = str(value or "").strip().lower()
    raw = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    text = raw.replace("-", "_").replace(" ", "_")
    # Opción de producto: las transferencias desde celular, incluidas
    # Nequi/Daviplata, se registran como bank_transfer en extracción.
    if text == PaymentMethod.digital_wallet.value:
        return PaymentMethod.bank_transfer.value
    if text in PAYMENT_METHOD_VALUES:
        return text
    aliases = {
        "card": PaymentMethod.debit_card.value,
        "debit": PaymentMethod.debit_card.value,
        "credit": PaymentMethod.credit_card.value,
        "transfer": PaymentMethod.bank_transfer.value,
        "transferencia": PaymentMethod.bank_transfer.value,
        "wallet": PaymentMethod.bank_transfer.value,
        "billetera": PaymentMethod.bank_transfer.value,
        "efectivo": PaymentMethod.cash.value,
    }
    if text in aliases:
        return aliases[text]
    if "credito" in text or "credit" in text:
        return PaymentMethod.credit_card.value
    if "debito" in text or "debit" in text:
        return PaymentMethod.debit_card.value
    if "efectivo" in text or "cash" in text:
        return PaymentMethod.cash.value
    if (
        "transfer" in text
        or "pse" in text
        or "consignacion" in text
        or "billetera" in text
        or "wallet" in text
        or "nequi" in text
        or "daviplata" in text
    ):
        return PaymentMethod.bank_transfer.value
    return DEFAULT_PAYMENT_METHOD


def _build_extraction_result(
    parsed_data: dict,
    categories: List[Category],
    accounts: List[Account],
    platform: str = "generic",
) -> ExtractionResult:
    # Monto
    try:
        amount = float(parsed_data.get("amount") or 0)
    except (TypeError, ValueError) as exc:
        raise ExtractionError("El monto extraído no es numérico.") from exc
    if amount <= 0:
        raise ExtractionError("El monto extraído es cero o negativo.")

    # Fecha y hora
    parsed_date = _parse_datetime(parsed_data.get("date"), parsed_data.get("time"))

    # Destinatario
    name_destination = str(parsed_data.get("name_destination") or "").strip()
    if not name_destination or name_destination.lower() in {"desconocido", "unknown", "null"}:
        raise ExtractionError("No se pudo determinar el destinatario del comprobante.")

    # Dirección. Las transferencias a cuentas propias se registran como gasto
    # (el dinero sale de la cuenta conciliada) conservando el concepto.
    direction = str(parsed_data.get("direction") or "expense").strip().lower()
    if direction == "transfer":
        direction = "expense"
    if direction not in {"expense", "income"}:
        direction = "expense"

    concept = str(parsed_data.get("concept") or "").strip() or None
    description = derive_description(concept, name_destination, direction)

    try:
        confidence = float(parsed_data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    cost = parsed_data.get("cost")
    try:
        cost = float(cost) if cost is not None and str(cost).strip() != "" else None
    except (TypeError, ValueError):
        cost = None

    source_platform = (
        str(parsed_data.get("source_platform") or "").strip() or platform
    )

    return ExtractionResult(
        amount=amount,
        date=parsed_date,
        concept_raw=concept,
        name_destination=name_destination,
        name_from=parsed_data.get("name_from"),
        description=description,
        transaction_type=direction,
        destination_key=(
            str(parsed_data.get("destination_key") or "").strip() or None
        ),
        destination_entity=(
            str(parsed_data.get("destination_entity") or "").strip() or None
        ),
        cost=cost,
        source_reference=(
            str(parsed_data.get("source_reference") or "").strip() or None
        ),
        source_platform=source_platform,
        suggested_category_id=_resolve_category(
            parsed_data.get("suggested_category"), categories, direction
        ),
        suggested_from_account_id=_resolve_account_id(
            parsed_data.get("from_account"), accounts
        ),
        suggested_destination_account_id=_resolve_account_id(
            parsed_data.get("destination_account"), accounts
        ),
        confidence=confidence,
        raw_response=parsed_data,
        payment_method=_normalize_payment_method(parsed_data.get("payment_method")),
    )


_OCR_LATIN_MODEL_FILENAME = "latin_PP-OCRv5_rec_mobile.onnx"
_OCR_LATIN_MODEL_URL = (
    "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/"
    "PP-OCRv5/rec/latin_PP-OCRv5_rec_mobile.onnx"
)
_OCR_LATIN_MODEL_SHA256 = "b20bd37c168a570f583afbc8cd7925603890efbcdc000a59e22c269d160b5f5a"
_OCR_MODEL_DIR = Path(__file__).resolve().parent.parent / "data" / "models" / "ocr"

_ocr_engine = None
_ocr_engine_lock = threading.Lock()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_latin_ocr_model() -> Optional[Path]:
    """Devuelve la ruta del modelo rec latino, descargándolo si aún no existe.

    PP-OCRv5 latin conserva espacios y caracteres como tildes, ñ o ``$``, a
    diferencia del modelo chino que incluye ``rapidocr-onnxruntime`` por
    defecto. Si falla la descarga o la verificación se devuelve ``None`` para
    que RapidOCR use su modelo incluido y la extracción no se caiga.
    """
    model_path = _OCR_MODEL_DIR / _OCR_LATIN_MODEL_FILENAME
    if model_path.exists():
        if _sha256_file(model_path) == _OCR_LATIN_MODEL_SHA256:
            return model_path
        logger.warning("Modelo OCR latino corrupto; se volverá a descargar: %s", model_path)

    tmp_path = model_path.with_suffix(".tmp")
    try:
        model_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Descargando modelo OCR latino desde %s", _OCR_LATIN_MODEL_URL)
        with urllib.request.urlopen(_OCR_LATIN_MODEL_URL, timeout=120) as response:
            with open(tmp_path, "wb") as target:
                shutil.copyfileobj(response, target)
        if _sha256_file(tmp_path) != _OCR_LATIN_MODEL_SHA256:
            raise ValueError("SHA-256 del modelo OCR latino no coincide")
        tmp_path.replace(model_path)
        return model_path
    except Exception as exc:
        logger.warning(
            "No se pudo obtener el modelo OCR latino (%s); se usará el modelo por defecto de RapidOCR.",
            exc,
        )
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def _get_ocr_engine():
    """Carga RapidOCR una sola vez (los modelos ONNX tardan en inicializar)."""
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_engine_lock:
            if _ocr_engine is None:
                from rapidocr_onnxruntime import RapidOCR

                model_path = _ensure_latin_ocr_model()
                kwargs = {"rec_model_path": str(model_path)} if model_path else {}
                _ocr_engine = RapidOCR(**kwargs)
    return _ocr_engine


def _ocr_image(file_path: str) -> Optional[str]:
    """Extrae texto de una imagen con OCR local (RapidOCR)."""
    try:
        result, _ = _get_ocr_engine()(file_path)
    except Exception as exc:  # El OCR no debe tumbar la extracción
        logger.warning("OCR falló para %s: %s", file_path, exc)
        return None

    if not result:
        return None
    texts = getattr(result, "txts", None)
    if texts is not None:
        lines = [str(t).strip() for t in texts if t and str(t).strip()]
    else:
        lines = [
            str(item[1]).strip()
            for item in result
            if len(item) > 1 and item[1] and str(item[1]).strip()
        ]
    text = "\n".join(lines).strip()
    return text or None


def preprocess_with_markitdown(file_path: str) -> Optional[str]:
    """Convierte un archivo a Markdown. Devuelve None si no hay texto útil.

    MarkItDown no hace OCR sobre imágenes (solo lee metadatos EXIF), así que si
    el archivo es una imagen y MarkItDown no aporta texto suficiente se
    complementa con OCR local (RapidOCR) antes de recurrir al modelo de visión.
    """
    from markitdown import MarkItDown

    md = MarkItDown()
    result = md.convert(file_path)
    text = (result.text_content or "").strip()

    mime_type, _ = mimetypes.guess_type(file_path)
    if (mime_type or "").startswith("image/") and len(text) < settings.MARKITDOWN_MIN_CHARS:
        ocr_text = _ocr_image(file_path)
        if ocr_text:
            text = f"{text}\n{ocr_text}".strip() if text else ocr_text

    if len(text) < settings.MARKITDOWN_MIN_CHARS:
        return None
    return text
