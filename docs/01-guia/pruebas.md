# Pruebas

> **Estado:** Vigente
> **Última revisión:** 2026-12-16
> **Código relacionado:** `tests/`, `pytest.ini`, `requirements-dev.txt`

## 1. Instalación y ejecución

Las dependencias de pruebas (`pytest` y `pytest-cov`) están separadas de las de
producción:

```powershell
pip install -r requirements-dev.txt
pytest
```

Opciones útiles:

```powershell
pytest -v                                        # detalle por prueba
pytest tests/unit/test_seed.py                   # un archivo
pytest -k "seed"                                 # por nombre
pytest --maxfail=1                               # detenerse en el primer fallo
pytest --cov=app --cov-report=term-missing       # cobertura
```

### Markers

Los markers están registrados en `pytest.ini` y se combinan entre sí:

| Marker | Qué agrupa |
|---|---|
| `unit` | Lógica y servicios con SQLite temporal, sin HTTP ni PDFs reales |
| `api` | Contrato HTTP con `TestClient` |
| `integration` | Flujos completos de importación y conciliación de extractos |
| `statement` | Pruebas de extractos que usan PDFs reales de `docs/assets/extractos/` |

```powershell
pytest -m unit                 # suite rápida de lógica/servicios
pytest -m api                  # contrato HTTP
pytest -m integration          # conciliación con el extracto real
pytest -m "not statement"      # todo lo que no dependa de PDFs reales
pytest -m statement            # solo pruebas de extractos
```

## 2. Estructura

```text
tests/
├── conftest.py                 # entorno, engine, reset de BD, fixtures comunes
├── support/
│   ├── api.py                  # helpers de subida HTTP
│   ├── auth.py                 # emisión de JWT de prueba
│   ├── constants.py            # tenant, rutas de assets y bytes de ejemplo
│   └── factories.py            # factorías de transacciones/movimientos
├── unit/
│   ├── test_seed.py
│   ├── test_security.py
│   ├── test_file_handler.py
│   ├── test_batch_processor.py
│   ├── test_extraction_errors.py
│   ├── test_extraction_mapping.py
│   ├── test_reconciliation_policy.py
│   └── test_statement_parser.py
├── api/
│   ├── test_health_auth.py
│   ├── test_transactions_api.py
│   ├── test_debts_api.py
│   ├── test_fixed_incomes_api.py
│   ├── test_catalogos_api.py
│   ├── test_batch_api.py
│   ├── test_smart_ingest.py
│   └── test_statements_api.py
└── integration/
    └── test_reconciliation.py
```

## 3. Aislamiento

`tests/conftest.py` configura el entorno **antes** de importar la aplicación:

- `DATABASE_URL` apunta a un SQLite temporal en `%TEMP%`.
- `UPLOAD_DIR` apunta a un directorio temporal que se limpia antes de cada prueba.
- `USE_MARKITDOWN=False`, las claves de IA se vacían, `AI_PROVIDER=openai`,
  `JWT_SECRET_KEY` usa una clave de prueba de más de 32 bytes,
  `USER_FULL_NAME=Usuario de Prueba` y `OWN_ACCOUNT_KEYS` usan valores
  deterministas para no depender del `.env` local.
- `STATEMENT_PASSWORD` no se sobreescribe: solo las pruebas de junio lo necesitan
  y lo toman del `.env`.
- El esquema se crea con `SQLModel.metadata.create_all` y se ejecuta el seed una
  vez por sesión.
- Antes de cada prueba, el fixture autouse `_reset_db` borra todas las tablas de
  dominio en orden seguro y vuelve a ejecutar `run_seed`, dejando la BD en un
  estado idéntico al inicial. Las pruebas no deben limpiar tablas manualmente.
- El fixture `client` sobreescribe `get_tenant_id` con `test-tenant` y restaura
  el estado previo al terminar. Para probar otro tenant se usa el context manager
  `client_for("otro-tenant")` en lugar de mutar `app.dependency_overrides`.
  No usar `client` dentro del `with client_for(...)`: el override es global y
  ambos apuntarían al mismo tenant mientras dure el contexto.
- El fixture `api_client` no instala ningún override; se usa con los helpers de
  `tests/support/auth.py` (`make_token`, `auth_headers`) para probar el JWT real.
- `parsed_statement` cachea el parseo del extracto de agosto a nivel de sesión.

No se necesita `.env` real ni conexión a internet para la mayoría de las pruebas.

## 4. Cobertura por archivo

| Archivo | Qué cubre |
|---|---|
| `unit/test_seed.py` | Idempotencia del seed, categorías tipadas y no duplicación de categorías del usuario |
| `unit/test_security.py` | Extracción de rol/módulos del JWT, permisos de usuario regular y `SuperAdmin`, y requisito de `tenantId` |
| `unit/test_file_handler.py` | Hash SHA-256, extensión por MIME, rechazo de MIME no soportado y de tamaño excedido |
| `unit/test_batch_processor.py` | Procesamiento de lotes: estados `Completed`, `PartiallyCompleted` y `Failed`, dedup por hash y transacciones `bulk` |
| `unit/test_extraction_mapping.py` | Mapeo determinista de la respuesta de IA: campos genéricos, dirección, categorías, llaves propias, fechas |
| `unit/test_extraction_errors.py` | Falta de proveedor de IA, respuestas inválidas y no persistencia ante errores |
| `unit/test_reconciliation_policy.py` | Política de categorías: concepto, memoria de conceptos, reglas, cuenta propia, PSE, nómina/intereses/traslado y normalización de llaves |
| `unit/test_statement_parser.py` | Parser del extracto de Banco Caja Social: encabezado, saldos, totales, movimientos, subtipos y formatos de junio/agosto |
| `api/test_health_auth.py` | `GET /ping` público y `GET /api/secure-ping` con JWT real: firma inválida, módulo, claims .NET, `tenantId` y token expirado (comportamiento documentado) |
| `api/test_transactions_api.py` | CRUD del Módulo A: creación manual, validaciones, filtros, actualización parcial, confirmación, soft delete y aislamiento por tenant |
| `api/test_debts_api.py` | CRUD de deudas, validación de días 1–31, soft delete y aislamiento por tenant |
| `api/test_fixed_incomes_api.py` | CRUD de ingresos fijos, validación de `payment_day`, soft delete, confirmación de pago con transacción asociada y aislamiento |
| `api/test_catalogos_api.py` | Catálogos globales de cuentas y categorías: listado contra el seed, detalle, `404`, creación y visibilidad multi-tenant |
| `api/test_batch_api.py` | Contrato HTTP del Módulo B: límite de 10 archivos, creación de lote, consulta de estado, `404` y validaciones |
| `api/test_smart_ingest.py` | Dedup por hash y por `source_reference`, éxito con IA mockeada, `422`/`503`, MIME/tamaño inválidos y no persistencia en error |
| `api/test_statements_api.py` | Contrato HTTP del Módulo C: parse, import, reemplazo, filtros, `window_days`, reconcile/reset, match/ignore, soft delete, errores `400`/`404`/`409`/`422` y aislamiento por tenant |
| `integration/test_reconciliation.py` | Importación idempotente y reemplazo, cascada de conciliación, señales por llave/nombre/fecha, ventana personalizada, reset, ignorados, política aplicada y match manual |

Los datos compartidos viven en `tests/support/`:

- `constants.py`: `TEST_TENANT`, rutas de PDFs y bytes de ejemplo.
- `factories.py`: `mask_name`, `build_movement`, `create_transaction`,
  `create_synthetic_screenshots`.
- `api.py`: `upload_statement`, `upload_smart_ingest`.
- `auth.py`: `make_token`, `auth_headers`.

Los fixtures `transaction_factory` y `movement_factory` de `conftest.py` exponen
esas factorías a las pruebas.

## 5. Fixtures y assets

Los archivos de ejemplo viven en [`docs/assets/`](../assets/README.md) y las
pruebas los referencian mediante constantes de `tests/support/constants.py`:

| Archivo | Uso |
|---|---|
| `assets/extractos/Ago 01, 2026.pdf` | Extracto de agosto 2026 (`AGOSTO_PDF`) |
| `assets/extractos/BCS_BOL01_20260630_010_000000007076.PDF` | Extracto de junio 2026 (`JUNIO_PDF`) |
| `assets/capturas/{junio,agosto,octubre}/*.jpeg` | Comprobantes Bre-B para `verify_extraction.py` |

Las pruebas que necesitan el PDF de agosto se **saltan** si el archivo no existe,
sin exigir contraseña. Las de junio se saltan si falta el PDF o
`STATEMENT_PASSWORD`. Para ejecutarlas, configurar la contraseña real del PDF en
`.env`:

```env
STATEMENT_PASSWORD="..."
```

## 6. Verificación del pipeline de extracción

Además de pytest, existe una verificación manual contra las capturas reales:

```powershell
python scripts_db/verify_extraction.py
```

Requiere un proveedor de IA configurado y consume tokens reales.

## 7. Buenas prácticas

1. Toda corrección de bug debe incluir una prueba que lo reproduzca.
2. No usar la base de datos real en pruebas.
3. No hardcodear claves, tenants ni rutas absolutas; usar `tests/support/constants.py`.
4. Mantener los fixtures en `docs/assets/` y referenciarlos de forma relativa al
   repositorio.
5. No limpiar tablas manualmente en las pruebas: el reset autouse de `conftest.py`
   deja la BD lista antes de cada una.
6. Para aislar tenants usar `client_for(...)` y, para probar autenticación real,
   `api_client` con `tests/support/auth.py`; no modificar
   `app.dependency_overrides` directamente.
7. Reutilizar las factorías y helpers de `tests/support/` en lugar de duplicarlos.
8. Asignar el marker correspondiente a cada módulo (`unit`, `api`, `integration`
   y, si usa PDFs reales, `statement`).
9. Usar `ConfigDict` de Pydantic v2 en los schemas; la suite debe ejecutarse sin
   warnings de deprecación.
10. Ejecutar `pytest` antes de cada commit que toque modelos, schemas o servicios.
