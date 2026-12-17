# Assets de ejemplo

> **Estado:** Vigente
> **Última revisión:** 2026-12-16
> **Código relacionado:** `tests/`, `scripts_db/verify_extraction.py`

Archivos binarios usados como fixtures de pruebas y verificación manual. No son
documentación: no contienen datos reales de producción y no deben usarse para
otros fines.

## Estructura

```text
assets/
├── extractos/
│   ├── Ago 01, 2026.pdf
│   └── BCS_BOL01_20260630_010_000000007076.PDF
└── capturas/
    ├── junio/WhatsApp Image 2026-11-24 at 5.05.33 PM.jpeg
    ├── agosto/WhatsApp Image 2026-11-24 at 5.32.17 PM.jpeg
    └── octubre/WhatsApp Image 2026-11-24 at 5.48.34 PM.jpeg
```

## Uso

| Archivo | Consumidor |
|---|---|
| `extractos/Ago 01, 2026.pdf` | `tests/unit/test_statement_parser.py`, `tests/api/test_statements_api.py`, `tests/integration/test_reconciliation.py` |
| `extractos/BCS_BOL01_20260630_010_000000007076.PDF` | `tests/unit/test_statement_parser.py` |
| `capturas/*` | `scripts_db/verify_extraction.py` |

Las pruebas de extractos se saltan si el PDF no está presente; las de junio
además se saltan si falta `STATEMENT_PASSWORD`. Ver
[pruebas](../01-guia/pruebas.md).

## Reglas

1. No agregar documentos con datos personales reales sin anonimizar.
2. Mantener los nombres originales cuando sean referenciados por código.
3. Si se mueve un archivo, actualizar las rutas en `tests/` y `scripts_db/`.
4. Los binarios grandes deben justificarse; preferir fixtures pequeños.
