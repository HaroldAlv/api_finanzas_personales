"""Extracción de datos desde pantallazos y comprobantes (Módulos A y B).

El esquema de salida es **genérico**: sirve para Bre-B, Nequi, Daviplata o
cualquier otra plataforma. Lo que sea específico de un banco se conserva en
``raw_response`` y termina en ``Transaction.raw_extraction``.
"""

import asyncio
import base64
import difflib
import json
import logging
import mimetypes
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.config import settings
from app.models.financial import Account, Category
from app.services.extraction_profiles import detect_platform, get_platform_hint

logger = logging.getLogger(__name__)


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


def build_prompt(categories: List[Category], accounts: List[Account], platform: str = "generic") -> str:
    cat_list = ", ".join(f"'{c.name}' ({c.type})" for c in categories)
    acc_list = ", ".join(f"'{a.name}' ({a.type})" for a in accounts)
    masked = settings.USER_ACCOUNT_NUMBER[-4:]
    hint = get_platform_hint(platform)

    return f"""Información del usuario: {settings.USER_FULL_NAME}. Su cuenta principal es Banco Caja Social número {settings.USER_ACCOUNT_NUMBER} (aparece como *******{masked} en las capturas). Si ves ese número en la imagen, la cuenta origen o destino es 'Banco Caja Social'.

{hint}

Analiza esta imagen/documento financiero y extrae los datos en este JSON:
{{
  "amount": <float, monto total pagado o recibido>,
  "date": "<YYYY-MM-DD>",
  "time": "<HH:MM en 24h, o null>",
  "direction": "<expense si el usuario envía/paga, income si recibe>",
  "concept": "<el concepto o motivo TAL CUAL aparece, o null>",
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
- Copia el concepto y la llave textualmente. No los interpretes ni los traduzcas.
- Copia los asteriscos del nombre enmascarado exactamente como aparecen; no agregues ni quites.
- No inventes datos. Si un campo no aparece, usa null.
- Si el dinero sale de una cuenta del usuario hacia otra cuenta suya (Nequi, Nu, etc.), usa direction 'expense' y conserva el concepto tal cual.
- Si hay 'Número de transacción' y también 'ID Transacción', usa 'Número de transacción' como source_reference (es más corto y estable).
- source_platform es la app desde la que sale el dinero (cuenta origen), NO la entidad financiera del destinatario. Si la cuenta origen es Banco Caja Social y el comprobante es Bre-B (llave, NIT, alias, 'Número de transacción' que empieza por APIU), usa 'bre_b' aunque el destino sea otro banco.
- destination_account solo si el comprobante muestra explícitamente una cuenta del usuario como destino (transferencia entre cuentas propias). Para pagos a comercios o terceros usa null.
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
    accounts = list(session.exec(select(Account)).all())

    # 1. Texto (solo si MarkItDown devuelve algo útil)
    markdown_text: Optional[str] = None
    if settings.USE_MARKITDOWN:
        try:
            markdown_text = await asyncio.to_thread(preprocess_with_markitdown, file_path)
        except Exception as exc:  # MarkItDown no debe tumbar la extracción
            logger.warning("MarkItDown falló para %s: %s", file_path, exc)
            markdown_text = None

    resolved_platform = detect_platform(markdown_text, platform)
    prompt = build_prompt(categories, accounts, resolved_platform)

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
    try:
        parsed = json.loads(raw_json_str)
    except json.JSONDecodeError as exc:
        logger.error("Respuesta de IA no parseable: %.300s", raw_json_str)
        raise ExtractionError("La respuesta de la IA no es JSON válido.") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise ExtractionError("La respuesta de la IA no contiene datos.")
    return parsed


def _encode_image_with_mime(file_path: str) -> tuple[str, str]:
    mime_type, _ = mimetypes.guess_type(file_path)
    mime_type = mime_type or "image/jpeg"
    with open(file_path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode("utf-8")
    return encoded, mime_type


async def _call_ai_provider(prompt: str, base64_image: str, mime_type: str) -> str:
    provider = active_provider()
    if provider == "openai":
        return await _call_openai(prompt, base64_image, mime_type)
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
            response = await client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                messages=[{"role": "user", "content": full_prompt}],
                response_format={"type": "json_object"},
                max_tokens=1024,
            )
            return response.choices[0].message.content or "{}"
        except Exception as exc:
            logger.exception("Error llamando a OpenAI (texto): %s", exc)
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
        response = await client.chat.completions.create(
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
            response_format={"type": "json_object"},
            max_tokens=1024,
        )
        return response.choices[0].message.content or "{}"
    except Exception as exc:
        logger.exception("Error llamando a OpenAI: %s", exc)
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
    )


def preprocess_with_markitdown(file_path: str) -> Optional[str]:
    """Convierte un archivo a Markdown. Devuelve None si no hay texto útil."""
    from markitdown import MarkItDown

    md = MarkItDown()
    result = md.convert(file_path)
    text = (result.text_content or "").strip()
    if len(text) < settings.MARKITDOWN_MIN_CHARS:
        return None
    return text
