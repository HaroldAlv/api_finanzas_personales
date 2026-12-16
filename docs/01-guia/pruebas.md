# Pruebas

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `tests/`

## 1. Ejecutar las pruebas

```powershell
pytest
```

Opciones útiles:

```powershell
pytest -v                          # detalle por prueba
pytest tests/test_reconciliation.py # un archivo
pytest -k "seed"                   # por nombre
pytest --maxfail=1                 # detenerse en el primer fallo
```

## 2. Aislamiento

`tests/conftest.py` configura el entorno **antes** de importar la aplicación:

- `DATABASE_URL` apunta a un SQLite temporal en `%TEMP%`.
- `UPLOAD_DIR` apunta a un directorio temporal.
- `USE_MARKITDOWN=False` y las claves de IA se vacían, para no depender de red.
- El esquema se crea con `SQLModel.metadata.create_all` y se ejecuta el seed una
  vez por sesión.
- Cada prueba limpia la tabla `transaction`.
- El fixture `client` sobreescribe `get_tenant_id` con `test-tenant`.

No se necesita `.env` real ni conexión a internet para la mayoría de las pruebas.

## 3. Cobertura por archivo

| Archivo | Qué cubre |
|---|---|
| `test_seed.py` | Idempotencia del seed, categorías tipadas y no duplicación de categorías del usuario |
| `test_extraction_mapping.py` | Mapeo determinista de la respuesta de IA: campos genéricos, dirección, categorías, llaves propias, fechas |
| `test_extraction_errors.py` | Falta de proveedor de IA, respuestas inválidas y no persistencia ante errores |
| `test_smart_ingest.py` | Dedup por hash, rechazo de MIME, `503` sin proveedor y no persistencia en error |
| `test_statement_parser.py` | Parser del extracto de Banco Caja Social: encabezado, saldos, totales, movimientos, subtipos y formatos de junio/agosto |
| `test_reconciliation.py` | Importación idempotente, reemplazo, cascada de conciliación, política de categorías y match manual |
| `test_statements_api.py` | Contrato HTTP del Módulo C: parse, import, filtros, reconcile, match/ignore, soft delete y aislamiento por tenant |

## 4. Fixtures

Los archivos de ejemplo viven en [`docs/assets/`](../assets/README.md):

| Archivo | Uso |
|---|---|
| `assets/extractos/Ago 01, 2026.pdf` | Extracto de agosto 2026 |
| `assets/extractos/BCS_BOL01_20260630_010_000000007076.PDF` | Extracto de junio 2026 |
| `assets/capturas/{junio,agosto,octubre}/*.jpeg` | Comprobantes Bre-B para `verify_extraction.py` |

Las pruebas de extractos se **saltan** si el PDF no existe o si falta
`STATEMENT_PASSWORD` en la configuración. Para ejecutarlas, configurar la
contraseña real del PDF en `.env`:

```env
STATEMENT_PASSWORD="..."
```

## 5. Verificación del pipeline de extracción

Además de pytest, existe una verificación manual contra las capturas reales:

```powershell
python scripts_db/verify_extraction.py
```

Requiere un proveedor de IA configurado y consume tokens reales.

## 6. Buenas prácticas

1. Toda corrección de bug debe incluir una prueba que lo reproduzca.
2. No usar la base de datos real en pruebas.
3. No hardcodear claves ni rutas absolutas.
4. Mantener los fixtures en `docs/assets/` y referenciarlos de forma relativa al
   repositorio.
5. Ejecutar `pytest` antes de cada commit que toque modelos, schemas o servicios.
