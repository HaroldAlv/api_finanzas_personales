# Base de datos y migraciones

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/db/`, `app/models/`, `alembic.ini`, `scripts_db/`

## 1. Contexto

El proyecto usa **SQLite** como base de datos local y **SQLModel** como ORM. Las
migraciones se gestionan con **Alembic** para mantener el esquema versionado y
permitir una futura migración a otro motor cambiando solo la URL de conexión.

| Componente | Versión declarada |
|---|---|
| SQLite | 3.x (incluido con Python) |
| SQLModel | `>=0.0.48,<0.1.0` |
| Alembic | `>=1.12.0` |

## 2. Ubicación de la base de datos

```text
app/
└── data/
    └── personal_finances.db
```

Configurada en `app/core/config.py`:

```python
DATABASE_URL: str = "sqlite:///./app/data/personal_finances.db"
```

La ruta es relativa al directorio desde donde se ejecuta `uvicorn` (la raíz del
proyecto). La base de datos, sus copias y los archivos subidos están en
`.gitignore`.

## 3. Estructura de migraciones

```text
alembic.ini
app/db/migrations/
├── env.py
├── script.py.mako
├── README
└── versions/
    ├── 46b83890e6eb_initial_schema_v2.py
    ├── 9a019dcffc7e_remove_balance_from_account.py
    ├── c3a7f1b2d4e8_modulo_c_reconciliation_infrastructure.py
    ├── 4d8e2f6a1b9c_bankstatement_source_hash.py
    └── b7c8d9e0f1a2_payment_method_and_merchant_separation.py
```

`app/db/migrations/env.py` importa `app.models` para registrar todas las tablas
en `SQLModel.metadata` y usa `render_as_batch=True` para que las alteraciones de
columnas funcionen en SQLite.

## 4. Historial de migraciones

| Revisión | Descripción |
|---|---|
| `46b83890e6eb` | Esquema inicial V2: cuentas y categorías globales, transacciones con origen/destino, deudas e ingresos fijos |
| `9a019dcffc7e` | Elimina `balance` de `account` |
| `c3a7f1b2d4e8` | Infraestructura del Módulo C: beneficiarios, memoria de conceptos, extractos y movimientos |
| `4d8e2f6a1b9c` | Agrega `source_hash` a `bankstatement` |
| `b7c8d9e0f1a2` | Agrega `payment_method` obligatorio a `transaction` y migra cuentas `merchant` a `payee` |

## 5. Flujo de trabajo

### 5.1 Modificar un modelo

Editar `app/models/financial.py` o `app/models/reconciliation.py`.

### 5.2 Generar migración

```powershell
# Helper del proyecto
python scripts_db/migrate.py new "descripcion del cambio"

# O directamente con Alembic
alembic revision --autogenerate -m "descripcion del cambio"
```

Revisar siempre el archivo generado antes de aplicarlo: la autogeneración no
detecta con precisión cambios de `nullable`, tipos o renombres.

### 5.3 Aplicar migración

```powershell
python scripts_db/migrate.py up
# o
alembic upgrade head
```

### 5.4 Revertir migración

```powershell
python scripts_db/migrate.py down
# o
alembic downgrade -1
```

### 5.5 Consultar estado

```powershell
python scripts_db/migrate.py current
python scripts_db/migrate.py history
```

## 6. Scripts de base de datos

### 6.1 `scripts_db/migrate.py`

| Comando | Descripción |
|---|---|
| `python scripts_db/migrate.py new "mensaje"` | Crear migración autogenerada |
| `python scripts_db/migrate.py up` | Aplicar migraciones pendientes |
| `python scripts_db/migrate.py up <revision>` | Migrar a una revisión específica |
| `python scripts_db/migrate.py down` | Revertir la última migración |
| `python scripts_db/migrate.py current` | Ver la revisión actual |
| `python scripts_db/migrate.py history` | Ver el historial |
| `python scripts_db/migrate.py sql` | Generar SQL sin aplicarlo |

### 6.2 `scripts_db/query_db.py`

| Comando | Resultado |
|---|---|
| `python scripts_db/query_db.py tables` | Tablas con conteo de registros |
| `python scripts_db/query_db.py txs` | Últimas 20 transacciones |
| `python scripts_db/query_db.py txs --status PendingReview` | Transacciones filtradas por estado |
| `python scripts_db/query_db.py accounts` | Cuentas con su tipo |
| `python scripts_db/query_db.py categories` | Categorías con conteo de transacciones |
| `python scripts_db/query_db.py batches` | Lotes con estado y conteo |
| `python scripts_db/query_db.py schema` | Esquema de todas las tablas |
| `python scripts_db/query_db.py schema --table transaction` | Esquema de una tabla |
| `python scripts_db/query_db.py query --sql "SELECT * FROM account"` | SQL libre |

También existe `scripts_db/query_db.ps1` para el mismo uso desde PowerShell.

### 6.3 `scripts_db/verify_extraction.py`

Verifica el pipeline de extracción contra los fixtures de
[`docs/assets/`](../assets/README.md):

```powershell
python scripts_db/verify_extraction.py
```

Requiere un proveedor de IA configurado en `.env`.

## 7. Tablas actuales

| Tabla | Ámbito | Columnas clave |
|---|---|---|
| `account` | Global | `id`, `name`, `type` (`bank`, `digital_wallet`, `cash`) |
| `category` | Global | `id`, `name`, `description`, `type` |
| `transaction` | Tenant | `id`, `amount`, `date`, `description`, `transaction_type`, `payment_method`, `name_from`, `name_destination`, `source`, `status`, `id_from_account`, `id_destination_account`, `payee_id`, `category_id`, `batch_id`, `tenant_id`, `is_active` |
| `batchingestion` | Tenant | `id`, `status`, `file_count`, `total_processed`, `total_failed`, `tenant_id`, `is_active` |
| `debt` | Tenant | `id`, `name`, `cutoff_day`, `due_day`, `tenant_id`, `is_active` |
| `fixedincome` | Tenant | `id`, `name`, `amount`, `frequency`, `payment_day`, `id_destination_account`, `tenant_id`, `is_active` |
| `fixedincomepayment` | Tenant | `id`, `id_fixed_income`, `amount`, `date`, `confirmed`, `id_transaction`, `tenant_id`, `is_active` |
| `payee` | Tenant | `id`, `name`, `kind`, `is_loan`, `default_category_id`, `tenant_id`, `is_active` |
| `payeekey` | Tenant | `id`, `payee_id`, `value`, `kind`, `tenant_id`, `is_active` |
| `payeerule` | Tenant | `id`, `payee_id`, `category_id`, `amount_min`, `amount_max`, `priority`, `tenant_id`, `is_active` |
| `conceptmemory` | Tenant | `id`, `concept_normalized`, `category_id`, `times_used`, `last_used`, `tenant_id`, `is_active` |
| `categorizationrule` | Tenant | `id`, `keyword`, `category_id`, `priority`, `tenant_id`, `is_active` |
| `bankstatement` | Tenant | `id`, `account_id`, `period_start`, `period_end`, `source_hash`, `status`, `tenant_id`, `is_active` |
| `bankmovement` | Tenant | `id`, `statement_id`, `movement_date`, `amount`, `direction`, `match_status`, `matched_transaction_id`, `tenant_id`, `is_active` |
| `alembic_version` | Interno | `version_num` |

## 8. Reglas de integridad

- **Soft delete:** todas las tablas de tenant tienen `is_active`; nunca se usa
  `DELETE` físico en la API.
- **Multi-tenant:** las tablas de tenant tienen `tenant_id` y toda consulta
  filtra por él.
- **Tablas globales:** `account` y `category` son catálogos compartidos, sin
  `tenant_id` ni `is_active`.
- **Borrado restrictivo:** las FKs usan `ondelete="RESTRICT"` o `SET NULL`; solo
  las relaciones internas de conciliación usan `CASCADE`.

## 9. Migración a otro motor (futuro)

Alembic es independiente del motor. Para migrar a MySQL basta con cambiar la URL:

```python
# De:
DATABASE_URL: str = "sqlite:///./app/data/personal_finances.db"

# A:
DATABASE_URL: str = "mysql+pymysql://usuario:password@host:3306/personal_finances"
```

Consideraciones de portabilidad:

| Aspecto | SQLite | MySQL |
|---|---|---|
| Auto-incremento | `INTEGER PRIMARY KEY` | `INT AUTO_INCREMENT` |
| Booleanos | 0/1 | `TINYINT(1)` |
| Fechas | Sin zona horaria | Sin zona horaria |
| JSON | No nativo | `JSON` nativo |
| Foreign keys | Se habilitan con `PRAGMA` | Nativas |
| `VARCHAR` | Sin límite real | Con límite |

## 10. Referencia rápida

```powershell
# Después de modificar un modelo:
python scripts_db/migrate.py new "agrega campo X a Y"   # 1. Generar
python scripts_db/migrate.py up                          # 2. Aplicar
python scripts_db/query_db.py schema                     # 3. Verificar
```
