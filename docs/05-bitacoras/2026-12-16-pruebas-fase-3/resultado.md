# Sesión — Estandarización de pruebas (fases 1–2) y cobertura de contrato (fase 3)

> **Estado:** Histórico
> **Última revisión:** 2026-12-16
> **Código relacionado:** `tests/`, `pytest.ini`, `requirements-dev.txt`, `app/api/batch.py`, `app/core/security.py`, `app/schemas/`, `docs/01-guia/pruebas.md`

## Objetivo

Estandarizar `tests/` sin agregar cobertura nueva en una primera etapa (fases 1
y 2) y, posteriormente, añadir pruebas de contrato para los módulos documentados
que no tenían cobertura (fase 3).

## Fases 1 y 2 — Estandarización

- **Configuración:** nuevo `pytest.ini` con `testpaths=tests`, `pythonpath=.`,
  `addopts=-ra --strict-markers --strict-config` y markers `unit`, `api`,
  `integration` y `statement`.
- **Dependencias:** `pytest` se movió de `requirements.txt` a
  `requirements-dev.txt`, junto con `pytest-cov`.
- **Reorganización:**
  - `tests/unit/`: seed, extracción, parser, política de conciliación y
    seguridad.
  - `tests/api/`: contrato HTTP por módulo.
  - `tests/integration/`: importación y conciliación de extractos.
  - `tests/support/`: `constants.py`, `factories.py`, `api.py` y `auth.py`.
- **Aislamiento:** `tests/conftest.py` fija variables de entorno deterministas
  antes de importar la app, crea un SQLite y directorio de subidas temporales,
  aplica `create_all` + seed una vez por sesión y, mediante el fixture autouse
  `_reset_db`, borra todas las tablas de dominio en orden seguro y re-ejecuta
  `run_seed` antes de cada prueba.
- **Fixtures compartidos:** `client` con override de `test-tenant`,
  `client_for(...)` para otros tenants sin dejar overrides sucios, `api_client`
  sin override de autenticación, `parsed_statement` cacheado por sesión,
  `transaction_factory` y `movement_factory`.
- **Warnings de Pydantic:** se reemplazó `class Config` por
  `model_config = ConfigDict(from_attributes=True)` en los schemas de
  `account`, `category`, `transaction`, `batch`, `debt` y `fixed_income`.
- **Skips de extractos:** las pruebas de agosto solo requieren el PDF; las de
  junio requieren además `STATEMENT_PASSWORD`.
- **Documentación:** se actualizaron `docs/01-guia/pruebas.md`,
  `docs/01-guia/instalacion.md`, `docs/assets/README.md` y `README.md`.

## Fase 3 — Pruebas de contrato agregadas

| Área | Archivos nuevos o ampliados |
|---|---|
| Seguridad y salud | `tests/unit/test_security.py`, `tests/api/test_health_auth.py`, `tests/support/auth.py` |
| Transacciones | `tests/api/test_transactions_api.py` |
| Deudas | `tests/api/test_debts_api.py` |
| Ingresos fijos | `tests/api/test_fixed_incomes_api.py` |
| Catálogos | `tests/api/test_catalogos_api.py` |
| Batch | `tests/api/test_batch_api.py`, `tests/unit/test_batch_processor.py` |
| Smart Ingestion y archivos | `tests/api/test_smart_ingest.py`, `tests/unit/test_file_handler.py` |
| Módulo C | `tests/api/test_statements_api.py`, `tests/integration/test_reconciliation.py` |
| Política de conciliación | `tests/unit/test_reconciliation_policy.py` |

Cobertura destacada:

- JWT real con firma inválida, claim de módulo, variantes .NET, `tenantId` y
  token expirado. **Comportamiento documentado:** `verify_jwt` usa
  `verify_exp=False`, por lo que hoy un token expirado se acepta; se dejó una
  prueba explícita que documenta ese comportamiento mientras no se modifique
  seguridad.
- CRUD y aislamiento multi-tenant de transacciones, deudas, ingresos fijos,
  catálogos y lotes.
- Confirmación de pago de ingreso fijo con creación de `Transaction` asociada.
- Ingesta inteligente: éxito con IA mockeada, `422`/`503`, deduplicación por
  hash y por `source_reference`, MIME y tamaño inválidos.
- Módulo C: PDF inválido, `already_imported`, `window_days` fuera de rango,
  `replace`, filtros, `reconcile?reset=true`, ignorados, match manual con
  errores `400`/`404`/`409` y desvinculación en soft delete.
- Conciliación: señales por llave, nombre completo, nombre enmascarado y fecha
  más cercana; ventana personalizada; reset; ignorados; `ConceptMemory` con
  prioridad sobre reglas y categorías deterministas.
- Procesamiento de lotes: estados `Completed`, `PartiallyCompleted` y `Failed`,
  deduplicación por hash y transacciones `bulk`.

## Correcciones de código detectadas

- `GET /batch/{batch_id}` devolvía `BatchIngestion` directamente y fallaba al
  validar contra `BatchStatusResponse` (faltaban `batch_id` y `transactions`).
  Ahora construye la respuesta con el `batch_id` y las transacciones activas del
  lote.
- `_get_modules()` devolvía `None` cuando el claim `modules` era `null`; ahora
  devuelve una lista vacía y valida que el JSON decodificado sea una lista.
- Se añadió validación `1–31` a `cutoff_day`, `due_day` y `payment_day` en los
  schemas de deudas e ingresos fijos para alinearlos con la documentación.
- La clave JWT de pruebas se amplió a más de 32 bytes para eliminar warnings de
  PyJWT.

## Verificación

```text
186 passed in 79.93s
```

Sin warnings de deprecación ni de PyJWT.

Conteo por marker:

| Marker | Pruebas |
|---|---|
| `unit` | 60 |
| `api` | 81 |
| `integration` | 14 |
| `statement` | 71 |
| `not statement` | 115 |

Documentación de pruebas actualizada en
[`docs/01-guia/pruebas.md`](../../01-guia/pruebas.md).

## Decisiones y pendientes

- No se tocó `verify_exp=False` en `app/core/security.py`; queda documentado
  como hallazgo de seguridad para una sesión futura.
- No se hizo commit; los cambios quedaron en el working tree.
