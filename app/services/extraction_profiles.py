"""Perfiles de extracción por plataforma.

El modelo de datos es genérico. Cada plataforma solo aporta una pista de prompt
para que el modelo de IA sepa dónde mirar. Agregar una plataforma nueva no
requiere cambios de base de datos.
"""

from typing import Optional

DEFAULT_PLATFORM = "generic"

# Etiquetas visibles en la app
PLATFORM_LABELS = {
    "bre_b": "Bre-B",
    "nequi": "Nequi",
    "daviplata": "Daviplata",
    "bancolombia": "Bancolombia",
    "generic": "Genérico",
}

# Pistas que se anexan al prompt base
PLATFORM_HINTS = {
    "bre_b": (
        "El comprobante parece ser de Bre-B. Suele mostrar 'Llave', "
        "'Entidad financiera', 'Concepto', 'Costo de la transacción', "
        "'ID Transacción', 'Número de transacción' y 'Número de confirmación'. "
        "La llave puede ser un celular de 10 dígitos, un NIT que empieza en 00, "
        "un alias con @ o un número de cuenta."
    ),
    "nequi": (
        "El comprobante parece ser de Nequi. Busca el número de celular destino, "
        "el nombre del destinatario y el concepto o motivo del envío."
    ),
    "daviplata": (
        "El comprobante parece ser de Daviplata. Busca el celular destino, "
        "el nombre del destinatario y el concepto."
    ),
    "bancolombia": (
        "El comprobante parece ser de Bancolombia. Busca la cuenta o llave destino, "
        "el nombre del destinatario y el concepto de la transferencia."
    ),
    "generic": "",
}


def _normalize(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def detect_platform(text_hint: Optional[str] = None, explicit: Optional[str] = None) -> str:
    """Resuelve la plataforma del comprobante.

    Prioridad: ``explicit`` válido > detección por texto > ``generic``.
    """
    explicit_norm = _normalize(explicit)
    if explicit_norm and explicit_norm not in {"auto", "detect"}:
        return explicit_norm if explicit_norm in PLATFORM_HINTS else DEFAULT_PLATFORM

    text = _normalize(text_hint)
    if not text:
        return DEFAULT_PLATFORM

    if "bre-b" in text or "bre b" in text or "llave" in text:
        return "bre_b"
    if "nequi" in text:
        return "nequi"
    if "daviplata" in text:
        return "daviplata"
    if "bancolombia" in text:
        return "bancolombia"
    return DEFAULT_PLATFORM


def get_platform_hint(platform: str) -> str:
    return PLATFORM_HINTS.get(platform, "")
