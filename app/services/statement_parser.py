"""Parser de extractos de Banco Caja Social (Cuentamiga).

Formato objetivo: agosto 2026 en adelante (5 páginas, columna ``Documento``
por movimiento). El parser es **determinista**: no usa IA.

La dirección (débito/crédito) se deduce del saldo corrido de cada fila, no de
la columna, porque el texto extraído no conserva la posición de las columnas.
Eso además sirve como validación: si el salto de saldo no coincide con el
monto, el extracto se rechaza.

Uso::

    from app.services.statement_parser import parse_statement_pdf

    statement = parse_statement_pdf("extracto.pdf", password="...")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfplumber.utils.exceptions import PdfminerException

from app.core.config import settings

SOURCE_FORMAT = "pdf_bcs"


class StatementParseError(Exception):
    """El extracto no se pudo interpretar o sus totales no cuadran."""


# ── Modelos de salida ──────────────────────────────────────────────────


@dataclass
class ParsedMovement:
    movement_date: datetime
    description: str
    amount: float
    direction: str  # debit | credit
    balance_after: Optional[float] = None
    bank_reference: Optional[str] = None
    place: Optional[str] = None
    payee_key: Optional[str] = None
    payee_name: Optional[str] = None
    entity: Optional[str] = None
    subtype: str = "other"
    raw_text: str = ""


@dataclass
class ParsedStatement:
    period_start: datetime
    period_end: datetime
    opening_balance: float
    closing_balance: float
    total_debits: float
    total_credits: float
    interest_amount: float
    account_number_masked: Optional[str]
    movements: List[ParsedMovement] = field(default_factory=list)
    source_format: str = SOURCE_FORMAT
    password_protected: bool = True


# ── Constantes del formato ─────────────────────────────────────────────

MONTHS = {
    "ENERO": 1,
    "FEBRERO": 2,
    "MARZO": 3,
    "ABRIL": 4,
    "MAYO": 5,
    "JUNIO": 6,
    "JULIO": 7,
    "AGOSTO": 8,
    "SEPTIEMBRE": 9,
    "OCTUBRE": 10,
    "NOVIEMBRE": 11,
    "DICIEMBRE": 12,
}
MONTH_ABBR = {
    "ENE": 1,
    "FEB": 2,
    "MAR": 3,
    "ABR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AGO": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DIC": 12,
}

# Descripciones conocidas, de la más larga a la más corta para que "BRE-B QR"
# no se confunda con "BRE-B".
DESCRIPTIONS = [
    "ENVIO DE DINERO BRE-B QR",
    "ENVIO DE DINERO BRE-B",
    "DEBITO TRANSFERENCIAS LLA",
    "ABONO TRANSFERENCIAS LLAV",
    "COMPRA EN CANAL ELECTRONI",
    "ABONO DE INTERESES",
    "TRASLADO HACIA BOLSILLO",
    "TRASLADO DESDE BOLSILLO",
    "RECIBIDO DE CUENTA",
    "ENVIADO HACIA CUENTA",
    "DEBITO POR PAGOS PSE",
    "RETIRO RED PROPIA",
    "ABONO NOMINA",
]

SUBTYPE_BY_DESCRIPTION = {
    "ENVIO DE DINERO BRE-B QR": "qr",
    "ENVIO DE DINERO BRE-B": "p2p",
    "DEBITO TRANSFERENCIAS LLA": "p2p",
    "ABONO TRANSFERENCIAS LLAV": "p2p",
    "COMPRA EN CANAL ELECTRONI": "card",
    "ABONO DE INTERESES": "interest",
    "TRASLADO HACIA BOLSILLO": "internal",
    "TRASLADO DESDE BOLSILLO": "internal",
    "RECIBIDO DE CUENTA": "internal",
    "ENVIADO HACIA CUENTA": "internal",
    "DEBITO POR PAGOS PSE": "pse",
    "RETIRO RED PROPIA": "other",
    "ABONO NOMINA": "payroll",
}

MOVEMENT_RE = re.compile(
    r"^(?P<month>[A-Z]{3})\s+(?P<day>\d{1,2})\s+(?P<body>.+?)\s+"
    r"(?P<amount>-?[\d,]+\.\d{2})\s+(?P<balance>-?[\d,]+\.\d{2})$"
)
AMOUNT_RE = re.compile(r"-?[\d,]+\.\d{2}")

# Llaves de Bre-B y referencias: se busca la coincidencia más a la derecha.
KEY_PATTERNS = [
    re.compile(r"(?<!\d)00\d{8}(?!\d)"),      # NIT de comercio
    re.compile(r"(?<!\d)3\d{9}(?!\d)"),       # celular
    re.compile(r"(?<!\d)1\d{9}(?!\d)"),       # otra cuenta de 10 dígitos
    re.compile(r"(?<!\d)\d{8}(?!\d)"),        # cuenta de 8 dígitos
    re.compile(r"@[A-Za-z][A-Za-z0-9]*"),     # alias
    re.compile(r"@\d{6,}"),                    # alias numérico
    re.compile(r"(?<!\d)\d{6,10}(?!\d)"),     # documento largo (PSE, etc.)
]

ENTITY_ALIASES = [
    ("NU", "Nu"),
    ("BOLD", "Bold"),
    ("CONFIAR", "ConfiAr"),
    ("BANCO CAJA SOCIAL", "Banco Caja Social"),
    ("BANCOLOMBIA", "Bancolombia"),
    ("BANCO DAVIVIENDA", "Davivienda"),
    ("DAVIVIENDA", "Davivienda"),
    ("DAVIPLATA", "Daviplata"),
    ("NEQUI", "Nequi"),
    ("BBVA", "BBVA"),
]

PAGE_HEADERS = {
    "BC",
    "Continuación Cuentamiga",
    "laicnedifnoC",
    "nóicamrofnI",
}
STOP_PREFIXES = (
    "Continua en la siguiente página",
    "Información Importante",
    "Pag. ",
    "Fecha Transacción",
)


# ── Utilidades ─────────────────────────────────────────────────────────


def _to_float(value: str) -> float:
    return float(value.replace(",", "").replace("$", "").strip())


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip(" .-")
    return cleaned or None


def _normalize_entity(value: Optional[str]) -> Optional[str]:
    text = _clean(value)
    if not text:
        return None
    upper = text.upper()
    for marker, name in ENTITY_ALIASES:
        if upper.startswith(marker) or f" {marker}" in f" {upper}":
            return name
    return text


def _find_key(text: str) -> Optional[Tuple[int, int, str]]:
    """Devuelve (inicio, fin, llave) de la llave más a la derecha del texto."""
    best: Optional[Tuple[int, int, str]] = None
    for pattern in KEY_PATTERNS:
        for match in pattern.finditer(text):
            candidate = (match.start(), match.end(), match.group(0))
            if best is None:
                best = candidate
                continue
            # Preferimos la coincidencia que empieza más a la derecha; si
            # empatan, la más larga.
            if candidate[0] > best[0] or (
                candidate[0] == best[0]
                and (candidate[1] - candidate[0]) > (best[1] - best[0])
            ):
                best = candidate
    return best


def _split_payee(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Separa ``nombre + llave + entidad`` de una línea de continuación."""
    key_match = _find_key(text)
    if not key_match:
        return _clean(text), None, None

    start, end, key = key_match
    name = _clean(text[:start])
    entity = _normalize_entity(text[end:])
    return name, key, entity


def _parse_header(text: str) -> Tuple[datetime, datetime, Optional[str], List[float]]:
    period = re.search(
        r"(\d{1,2})\s+de\s+([A-Za-zÁÉÍÓÚáéíóú]+)\s+a\s+(\d{1,2})\s+de\s+"
        r"([A-Za-zÁÉÍÓÚáéíóú]+)\s+de\s+(\d{4})",
        text,
    )
    if not period:
        raise StatementParseError(
            "No se encontró el periodo del extracto ('1 de Agosto a 31 de Agosto de 2026')."
        )

    day_start, month_start, day_end, month_end, year = period.groups()
    try:
        start_month = MONTHS[month_start.upper()]
        end_month = MONTHS[month_end.upper()]
    except KeyError as exc:
        raise StatementParseError(f"Mes desconocido en el periodo: {exc}") from exc

    period_start = datetime(int(year), start_month, int(day_start))
    period_end = datetime(int(year), end_month, int(day_end))

    masked = re.search(r"\b\d[\d*]*\*[\d*]*\d\b", text)
    account_masked = masked.group(0) if masked else None

    lines = text.splitlines()
    amounts: List[float] = []
    for index, line in enumerate(lines):
        if line.strip().startswith("Saldo Anterior"):
            for candidate in lines[index : index + 3]:
                amounts = [_to_float(value) for value in AMOUNT_RE.findall(candidate)]
                if len(amounts) >= 5:
                    break
            break

    if len(amounts) < 5:
        raise StatementParseError(
            "No se encontraron los saldos y totales del encabezado."
        )

    if len(amounts) >= 6:
        # Formato junio/julio: incluye "Saldo Bolsillo" antes del Nuevo Saldo.
        opening, credits, debits, interest = amounts[:4]
        closing = amounts[5]
        return period_start, period_end, account_masked, [
            opening,
            credits,
            debits,
            interest,
            closing,
        ]

    return period_start, period_end, account_masked, amounts[:5]


def _line_generator(pdf) -> List[str]:
    """Devuelve las líneas de la tabla de movimientos, sin encabezados ni pie."""
    lines: List[str] = []
    for page in pdf.pages:
        page_lines = [line.rstrip() for line in (page.extract_text() or "").splitlines()]
        start = None
        for index, line in enumerate(page_lines):
            if line.startswith("Fecha Transacción"):
                start = index + 1
                break
        if start is None:
            continue

        for line in page_lines[start:]:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped in PAGE_HEADERS:
                continue
            if any(stripped.startswith(prefix) for prefix in STOP_PREFIXES):
                break
            lines.append(stripped)
    return lines


def _parse_amounts(line: str) -> Tuple[str, str, float, float]:
    match = MOVEMENT_RE.match(line)
    if not match:
        raise StatementParseError(f"Fila de movimiento no reconocida: {line!r}")
    return (
        match.group("month"),
        match.group("day"),
        _to_float(match.group("amount")),
        _to_float(match.group("balance")),
    )


def _split_body(body: str) -> Tuple[str, Optional[str], Optional[str]]:
    for description in DESCRIPTIONS:
        if body.startswith(description):
            rest = body[len(description) :].strip()
            if not rest:
                return description, None, None
            tokens = rest.split()
            document = tokens[0]
            place = _clean(" ".join(tokens[1:]))
            return description, document, place
    return body, None, None


# ── Parser principal ───────────────────────────────────────────────────


def parse_statement_pdf(
    file_path: str, password: Optional[str] = None
) -> ParsedStatement:
    """Lee un extracto de Banco Caja Social y valida sus totales.

    Lanza :class:`StatementParseError` si el PDF está protegido con otra clave,
    si el formato no corresponde o si los totales no cuadran.
    """
    password = password or settings.STATEMENT_PASSWORD or None

    try:
        with pdfplumber.open(file_path, password=password) as pdf:
            if not pdf.pages:
                raise StatementParseError("El PDF no tiene páginas.")

            header_text = pdf.pages[0].extract_text() or ""
            period_start, period_end, account_masked, totals = _parse_header(
                header_text
            )
            opening, header_credits, header_debits, interest, closing = totals
            header_debits = abs(header_debits)
            password_protected = bool(getattr(pdf.doc, "encryption", None))
            lines = _line_generator(pdf)
    except StatementParseError:
        raise
    except PDFPasswordIncorrect as exc:
        raise StatementParseError(
            "El extracto está protegido y la contraseña no es correcta."
        ) from exc
    except PdfminerException as exc:
        cause = exc.args[0] if exc.args else None
        if isinstance(cause, PDFPasswordIncorrect):
            raise StatementParseError(
                "El extracto está protegido y la contraseña no es correcta."
            ) from exc
        raise StatementParseError(f"No se pudo abrir el extracto: {exc}") from exc
    except Exception as exc:  # archivo corrupto, cifrado no soportado, etc.
        raise StatementParseError(f"No se pudo abrir el extracto: {exc}") from exc

    movements: List[ParsedMovement] = []
    current: Optional[ParsedMovement] = None
    current_lines: List[str] = []

    def flush() -> None:
        nonlocal current, current_lines
        if current is None:
            return
        if current_lines:
            current.raw_text = "\n".join([current.raw_text, *current_lines])
            name, key, entity = _split_payee(" ".join(current_lines))
            current.payee_name = name
            current.payee_key = key
            current.entity = entity
        movements.append(current)
        current = None
        current_lines = []

    for line in lines:
        match = MOVEMENT_RE.match(line)
        if not match:
            if current is not None:
                current_lines.append(line)
            continue

        flush()
        month_abbr, day, amount, balance = _parse_amounts(line)
        month = MONTH_ABBR.get(month_abbr)
        if month is None:
            raise StatementParseError(f"Mes desconocido en movimiento: {line!r}")
        year = period_start.year if month >= period_start.month else period_end.year

        description, document, place = _split_body(match.group("body"))
        subtype = SUBTYPE_BY_DESCRIPTION.get(description, "other")

        current = ParsedMovement(
            movement_date=datetime(year, month, int(day)),
            description=description,
            amount=amount,
            direction="debit",  # se corrige con el saldo corrido
            balance_after=balance,
            bank_reference=document,
            place=place,
            subtype=subtype,
            raw_text=line,
        )

    flush()

    if not movements:
        raise StatementParseError("No se encontraron movimientos en el extracto.")

    # Dirección por saldo corrido + validación aritmética
    previous = opening
    for movement in movements:
        if movement.balance_after is None:
            raise StatementParseError("Movimiento sin saldo; no se puede conciliar.")
        delta = round(movement.balance_after - previous, 2)
        if abs(abs(delta) - movement.amount) > 0.01:
            raise StatementParseError(
                f"Salto de saldo inconsistente en {movement.movement_date:%Y-%m-%d} "
                f"{movement.description}: monto {movement.amount:,.2f}, salto {delta:,.2f}."
            )
        movement.direction = "credit" if delta > 0 else "debit"
        previous = movement.balance_after

    total_debits = round(
        sum(m.amount for m in movements if m.direction == "debit"), 2
    )
    total_credits = round(
        sum(m.amount for m in movements if m.direction == "credit"), 2
    )

    if abs(total_debits - header_debits) > 0.01:
        raise StatementParseError(
            f"Los débitos no cuadran: calculado {total_debits:,.2f}, "
            f"encabezado {header_debits:,.2f}."
        )
    if abs(total_credits - header_credits) > 0.01:
        raise StatementParseError(
            f"Los créditos no cuadran: calculado {total_credits:,.2f}, "
            f"encabezado {header_credits:,.2f}."
        )
    if abs(round(previous, 2) - closing) > 0.01:
        raise StatementParseError(
            f"El saldo final no cuadra: calculado {previous:,.2f}, "
            f"encabezado {closing:,.2f}."
        )

    return ParsedStatement(
        period_start=period_start,
        period_end=period_end,
        opening_balance=opening,
        closing_balance=closing,
        total_debits=total_debits,
        total_credits=total_credits,
        interest_amount=interest,
        account_number_masked=account_masked,
        movements=movements,
        source_format=SOURCE_FORMAT,
        password_protected=password_protected,
    )
