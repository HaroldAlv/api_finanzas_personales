# PersonalFinances API

Microservicio de finanzas personales desarrollado con **FastAPI**. Gestiona
transacciones, cuentas, categorías, deudas, ingresos fijos, extractos bancarios y
conciliación, con aislamiento multi-tenant y autenticación delegada al API Gateway
del ecosistema Punto Kontable.

## Stack

| Componente | Uso |
|---|---|
| FastAPI | Framework HTTP y OpenAPI automático |
| SQLModel / SQLAlchemy | ORM y acceso a datos |
| SQLite | Base de datos local (`app/data/personal_finances.db`) |
| Alembic | Migraciones de esquema |
| Pydantic v2 | DTOs de request/response |
| OpenAI / NVIDIA NIM / Gemini / Ollama | Extracción de datos con IA |
| MarkItDown + RapidOCR + pdfplumber | Preprocesamiento de PDFs e imágenes (OCR local) |
| pytest / pytest-cov | Pruebas automatizadas y cobertura |

## Requisitos

- Python 3.11+
- SQLite 3 (incluido con Python)
- Acceso al API Gateway para obtener un JWT válido (solo para probar endpoints
  protegidos)

## Inicio rápido

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Crear configuración local a partir de la plantilla
Copy-Item .env.example .env
# Editar .env con las claves reales

# Aplicar migraciones
alembic upgrade head

# Levantar el servicio
uvicorn app.main:app --reload
```

- Health check: <http://localhost:8000/ping> (alias: `/health`)
- Swagger UI: <http://localhost:8000/docs>
- OpenAPI: <http://localhost:8000/openapi.json>

## Autenticación

El microservicio no emite tokens. Recibe un **JWT Bearer** emitido por el Gateway y
valida:

- `tenantId`: identifica el tenant de la petición.
- `role`: `SuperAdmin` tiene acceso total.
- `modules`: debe incluir `personal-finances` para usuarios que no son SuperAdmin.

Todos los endpoints de negocio filtran por `tenant_id` y usan *soft delete*
(`is_active = false`). Ver [seguridad multi-tenant](docs/02-arquitectura/seguridad-multitenant.md).

## Estructura

```text
app/
├── api/          # Routers HTTP
├── core/         # Configuración y seguridad JWT
├── db/           # Engine, seed y migraciones Alembic
├── models/       # Modelos SQLModel
├── schemas/      # DTOs Pydantic
├── services/     # IA, archivos, lotes y conciliación
└── main.py       # Punto de entrada FastAPI
scripts_db/       # Utilidades de migración y consulta de BD
tests/            # Pruebas pytest (unit, api, integration)
docs/             # Documentación del proyecto
```

## Base de datos

El esquema se controla exclusivamente con Alembic. No usar `create_all` en
producción ni modificar tablas a mano.

```powershell
python scripts_db/migrate.py up          # aplicar migraciones
python scripts_db/migrate.py new "msg"   # generar migración
python scripts_db/query_db.py tables     # inspeccionar tablas
```

Ver [guía de base de datos](docs/01-guia/base-de-datos.md).

## Pruebas

```powershell
pip install -r requirements-dev.txt
pytest
```

Las pruebas usan un SQLite temporal y no requieren claves de IA. La suite se
organiza en `unit`, `api` e `integration` con markers de pytest; ver
[guía de pruebas](docs/01-guia/pruebas.md).

## Documentación

El índice completo está en [docs/README.md](docs/README.md). Documentos de entrada
recomendados:

- [Instalación](docs/01-guia/instalacion.md)
- [Configuración](docs/01-guia/configuracion.md)
- [Referencia de API](docs/03-api/README.md)
- [Visión general de arquitectura](docs/02-arquitectura/vision-general.md)

## Convenciones del proyecto

- No se usa borrado físico: todo registro se desactiva con `is_active = false`.
- Las claves foráneas usan `RESTRICT` o `SET NULL`, nunca `CASCADE` salvo en
  relaciones internas de conciliación.
- Las entidades no se exponen directamente: siempre se responde con DTOs.
- `.env`, la base de datos y los archivos subidos no se versionan.
