# Instalación

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `requirements.txt`, `requirements-dev.txt`, `app/main.py`, `alembic.ini`

## 1. Requisitos

- Python 3.11 o superior.
- SQLite 3 (incluido con Python).
- PowerShell o una terminal equivalente.
- Acceso al API Gateway si se van a probar endpoints protegidos con un JWT real.

## 2. Clonar e instalar dependencias

```powershell
git clone <url-del-repositorio>
cd api_finanzas_personales

python -m venv .venv
.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Para ejecutar pruebas o medir cobertura, instalar también las dependencias de
desarrollo (incluye `pytest` y `pytest-cov`):

```powershell
pip install -r requirements-dev.txt
```

En macOS/Linux el entorno se activa con:

```bash
source .venv/bin/activate
```

## 3. Configurar variables de entorno

```powershell
Copy-Item .env.example .env
```

Editar `.env` con los valores reales. Como mínimo para arrancar sin IA:

```env
JWT_SECRET_KEY="<clave-compartida-con-el-gateway>"
DATABASE_URL="sqlite:///./app/data/personal_finances.db"
AI_PROVIDER="openai"
```

El detalle de cada variable está en [Configuración](configuracion.md). El archivo
`.env` no se versiona.

## 4. Aplicar migraciones

```powershell
alembic upgrade head
```

Esto crea `app/data/personal_finances.db` con el esquema actual. En el primer
arranque, `run_seed()` inserta las cuentas y categorías base si las tablas están
vacías.

También se puede usar el helper:

```powershell
python scripts_db/migrate.py up
```

## 5. Arrancar el servicio

```powershell
uvicorn app.main:app --reload
```

Verificar:

| Recurso | URL |
|---|---|
| Health check | <http://localhost:8000/ping> |
| Swagger UI | <http://localhost:8000/docs> |
| OpenAPI JSON | <http://localhost:8000/openapi.json> |

`GET /ping` debe responder:

```json
{ "status": "ok", "message": "PersonalFinances Microservice is running." }
```

## 6. Verificar la instalación

```powershell
# 1. Imports de modelos
python -c "import app.models; print('models ok')"

# 2. Estado de la base de datos
python scripts_db/query_db.py tables

# 3. Pruebas
pytest
```

## 7. Problemas frecuentes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `401 Invalid or expired token` | `JWT_SECRET_KEY` distinto al del Gateway | Igualar la clave en `.env` |
| `403 Not enough permissions` | El JWT no incluye `personal-finances` en `modules` | Usar SuperAdmin o un usuario con el módulo habilitado |
| `400 Tenant ID is required` | Token de usuario regular sin claim `tenantId` | Revisar la emisión del token en el Gateway |
| `503` en Smart Ingestion | Sin proveedor de IA configurado | Configurar `OPENAI_API_KEY`, `GEMINI_API_KEY` u Ollama |
| No aparecen cuentas/categorías | Seed no ejecutado o tablas vacías | Reiniciar la app; el seed corre en el `lifespan` |
| Error de columnas al migrar | BD desactualizada | `alembic upgrade head` |

## 8. Siguientes pasos

- [Configuración](configuracion.md)
- [Base de datos](base-de-datos.md)
- [Pruebas](pruebas.md)
