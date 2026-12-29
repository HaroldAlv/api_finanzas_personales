"""Verificación en vivo de la extracción A/B contra los fixtures reales.

Uso:
    .\\.venv\\Scripts\\python.exe scripts_db\\verify_extraction.py
    .\\.venv\\Scripts\\python.exe scripts_db\\verify_extraction.py <ruta1> <ruta2>

Requiere el proveedor de IA configurado en ``.env`` (por ejemplo
``OPENAI_API_KEY`` o ``NVIDIA_API_KEY``). No guarda nada en la BD: solo extrae
y compara con los valores esperados.
"""

import argparse
import asyncio
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlmodel import Session  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.db.database import engine  # noqa: E402
from app.services.ai_extraction import (  # noqa: E402
    AIProviderNotConfigured,
    ExtractionError,
    active_provider,
    extract_transaction_data,
)


@dataclass
class Expectation:
    label: str
    path: str
    amount: Optional[float] = None
    date: Optional[str] = None
    concept: Optional[str] = None
    destination_key: Optional[str] = None
    destination_entity: Optional[str] = None
    masked_name: Optional[str] = None  # con asteriscos normalizados a uno solo
    platform: Optional[str] = None
    own_account_transfer: bool = False


FIXTURES: List[Expectation] = [
    Expectation(
        label="junio · persona",
        path="docs/assets/capturas/junio/WhatsApp Image 2026-11-24 at 5.05.33 PM.jpeg",
        amount=50000.0,
        date="2026-06-18",
        concept="tr",
        destination_key="3008463640",
        masked_name="ES*N D*LO S*TA",
        platform="bre_b",
    ),
    Expectation(
        label="agosto · persona",
        path="docs/assets/capturas/agosto/WhatsApp Image 2026-11-24 at 5.32.17 PM.jpeg",
        amount=6000.0,
        date="2026-08-27",
        concept="tr",
        destination_key="3008463640",
        masked_name="ES*N D*LO S*TA",
        platform="bre_b",
    ),
    Expectation(
        label="octubre · QR comercio",
        path="docs/assets/capturas/octubre/WhatsApp Image 2026-11-24 at 5.48.34 PM.jpeg",
        amount=5000.0,
        date="2026-10-30",
        concept="arepa",
        destination_key="0092359624",
        destination_entity="Davivienda",
        masked_name="AREPAS EL PUNTO",
        platform="bre_b",
    ),
]


def _check(label: str, ok: bool, detail: str) -> bool:
    print(f"    [{'OK ' if ok else 'FAIL'}] {detail}")
    return ok


async def verify(expectations: List[Expectation]) -> int:
    try:
        provider = active_provider()
    except AIProviderNotConfigured as exc:
        print(f"ERROR: {exc}")
        return 1

    models = {
        "openai": settings.OPENAI_MODEL,
        "nvidia": settings.NVIDIA_MODEL,
        "ollama": settings.OLLAMA_MODEL,
        "gemini": settings.GEMINI_MODEL,
    }
    print(f"Proveedor: {provider} · modelo: {models.get(provider, '')}\n")
    failures = 0

    with Session(engine) as session:
        for exp in expectations:
            path = PROJECT_ROOT / exp.path
            print(f"── {exp.label}")
            print(f"   {exp.path}")

            if not path.exists():
                print("    [FAIL] archivo no encontrado\n")
                failures += 1
                continue

            try:
                result = await extract_transaction_data(
                    str(path), session, tenant_id="fixture-tenant"
                )
            except ExtractionError as exc:
                print(f"    [FAIL] extracción: {exc}\n")
                failures += 1
                continue

            print(f"    monto:        {result.amount:,.2f}")
            print(f"    fecha:        {result.date.isoformat(sep=' ')}")
            print(f"    dirección:    {result.transaction_type}")
            print(f"    concepto:     {result.concept_raw!r}")
            print(f"    descripción:  {result.description!r}")
            print(f"    destinatario: {result.name_destination!r}")
            print(f"    llave:        {result.destination_key!r}")
            print(f"    entidad:      {result.destination_entity!r}")
            print(f"    costo:        {result.cost!r}")
            print(f"    referencia:   {result.source_reference!r}")
            print(f"    plataforma:   {result.source_platform!r}")
            print(f"    categoría_id: {result.suggested_category_id!r}")
            print(f"    confianza:    {result.confidence:.2f}")

            ok = True
            ok &= _check(exp.label, result.amount > 0, "monto > 0")
            ok &= _check(exp.label, isinstance(result.date, datetime), "fecha válida")
            ok &= _check(
                exp.label, bool(result.name_destination.strip()), "destinatario presente"
            )
            if exp.amount is not None:
                ok &= _check(
                    exp.label,
                    abs(result.amount - exp.amount) < 0.01,
                    f"monto esperado {exp.amount:,.2f}",
                )
            if exp.date is not None:
                ok &= _check(
                    exp.label,
                    result.date.strftime("%Y-%m-%d") == exp.date,
                    f"fecha esperada {exp.date}",
                )
            if exp.concept is not None:
                ok &= _check(
                    exp.label,
                    (result.concept_raw or "").strip().lower() == exp.concept.lower(),
                    f"concepto esperado {exp.concept!r}",
                )
            if exp.destination_key is not None:
                ok &= _check(
                    exp.label,
                    result.destination_key == exp.destination_key,
                    f"llave esperada {exp.destination_key!r}",
                )
            if exp.destination_entity is not None:
                ok &= _check(
                    exp.label,
                    (result.destination_entity or "").lower()
                    == exp.destination_entity.lower(),
                    f"entidad esperada {exp.destination_entity!r}",
                )
            if exp.masked_name is not None:
                normalized = re.sub(r"\*+", "*", result.name_destination.strip())
                ok &= _check(
                    exp.label,
                    normalized == exp.masked_name,
                    f"nombre normalizado {normalized!r} == {exp.masked_name!r}",
                )
            if exp.platform is not None:
                ok &= _check(
                    exp.label,
                    result.source_platform == exp.platform,
                    f"plataforma esperada {exp.platform!r} (obtenida {result.source_platform!r})",
                )
            if not exp.own_account_transfer:
                ok &= _check(
                    exp.label,
                    result.suggested_destination_account_id is None,
                    "sin cuenta destino inventada",
                )

            if not ok:
                failures += 1

            print("\n    raw_extraction:")
            for line in str(result.raw_response).splitlines():
                print(f"      {line}")
            print()

    print(f"Resultado: {len(expectations) - failures}/{len(expectations)} fixtures OK")
    return 0 if failures == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="Rutas de imágenes a verificar")
    args = parser.parse_args()

    expectations = FIXTURES
    if args.paths:
        expectations = [
            Expectation(label=os.path.basename(p), path=p) for p in args.paths
        ]

    return asyncio.run(verify(expectations))


if __name__ == "__main__":
    raise SystemExit(main())
