# Visión general

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/main.py`, `app/api/`, `app/services/`

## 1. Qué es

**PersonalFinances** es un microservicio de finanzas personales que se integra
como módulo del ecosistema **Punto Kontable**. No gestiona login ni sesiones:
recibe peticiones autenticadas por el API Gateway con un JWT Bearer.

El servicio cubre cuatro capacidades:

| Módulo | Estado | Descripción |
|---|---|---|
| A — Canal de Entrada Híbrido | Implementado | Registro manual de transacciones y extracción con IA desde imágenes o PDFs |
| B — Procesamiento por Lotes | Implementado | Carga asíncrona de hasta 10 archivos por lote |
| C — Conciliación Bancaria | Implementado | Parseo e importación de extractos, cruce contra transacciones Bre-B |
| D — Insights | Pendiente | Agregaciones analíticas en JSON para el frontend Angular |

## 2. Contexto de despliegue

```text
Angular shell
     │
     ▼
API Gateway (.NET 9 + YARP)
     │  JWT Bearer + prefijo /api/personal-finances
     ▼
PersonalFinances (FastAPI)
     │
     ├── SQLite (app/data/personal_finances.db)
     ├── OpenAI / Gemini / Ollama
     └── app/data/uploads/
```

El Gateway es el único punto de entrada del ecosistema y el responsable del CORS
real. El microservicio permite CORS abierto porque no se expone directamente.

## 3. Flujo de una petición

1. El Gateway valida la sesión y reenvía el JWT.
2. `get_tenant_id` valida la firma, el rol y el módulo, y extrae `tenantId`.
3. El router correspondiente consulta la base de datos filtrando por tenant.
4. Se responde con un DTO de Pydantic, nunca con la entidad directa.
5. Los borrados marcan `is_active = false`.

## 4. Estructura del código

```text
app/
├── api/          # Routers: transactions, batch, statements, debts, fixed_incomes, accounts, categories
├── core/         # config.py (settings) y security.py (JWT)
├── db/           # database.py, seed.py, migrations/
├── models/       # financial.py (dominio) y reconciliation.py (Módulo C)
├── schemas/      # DTOs Pydantic por recurso
├── services/     # ai_extraction, batch_processor, file_handler, statement_parser, statement_import, reconciliation
└── main.py       # App FastAPI, routers, lifespan y health checks
```

## 5. Principios de diseño

1. **Aislamiento multi-tenant** por `tenant_id` en todas las tablas de negocio.
2. **Soft delete** en toda la API.
3. **Separación modelo/DTO**: los schemas de Pydantic son el contrato público.
4. **Migraciones versionadas** con Alembic; el esquema no se crea con
   `create_all` en producción.
5. **Procesamiento asíncrono** de lotes con `BackgroundTasks`, sin bloquear la
   petición.
6. **Deduplicación** de comprobantes por hash de archivo y por referencia visible.

## 6. Decisiones relevantes

| Decisión | Motivo |
|---|---|
| SQLite | Entorno local sin servidor de base de datos; migración futura a MySQL solo cambiando la URL |
| FastAPI | OpenAPI automático, rendimiento asíncrono y ecosistema Python para IA |
| MarkItDown | Reducir tokens enviando texto en lugar de imágenes completas |
| Columnas genéricas en `transaction` | Soportar Bre-B, Nequi, Bancolombia y otros sin columnas específicas por banco |
| Datos específicos en `raw_extraction` | Conservar el JSON original sin ensuciar el esquema |

## 7. Documentos relacionados

- [Modelos de datos](modelos-de-datos.md)
- [Seguridad multi-tenant](seguridad-multitenant.md)
- [Convenciones de API](../03-api/README.md)
- [Contexto del ecosistema](../00-contexto/sistema-punto-kontable.md)
