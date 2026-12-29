# Modelos de datos

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/models/financial.py`, `app/models/reconciliation.py`, `app/models/base.py`

## 1. Base común

`TenantBaseModel` (`app/models/base.py`) aporta a las tablas de negocio:

| Campo | Tipo | Propósito |
|---|---|---|
| `tenant_id` | string | Aislamiento lógico por tenant |
| `is_active` | boolean | Soft delete (`true` por defecto) |

`Account` y `Category` son **globales**: heredan directamente de `SQLModel` y no
tienen `tenant_id` ni `is_active`.

## 2. Dominio financiero

### 2.1 Account (global)

Catálogo de **cuentas propias** del usuario: bancos, billeteras digitales y
efectivo. Los comercios y demás beneficiarios viven en `Payee`.

| Campo | Tipo | Notas |
|---|---|---|
| `id` | integer | PK |
| `name` | string | Indexado |
| `type` | string | `bank`, `digital_wallet`, `cash` |

### 2.2 Category (global)

Catálogo de categorías compartido.

| Campo | Tipo | Notas |
|---|---|---|
| `id` | integer | PK |
| `name` | string | Indexado |
| `description` | string\|null | Contexto para el prompt de IA |
| `type` | string | `expense`, `income`, `transfer` |

### 2.3 Transaction (tenant)

Entidad central. Registra un movimiento entre un origen y un destino.

| Campo | Tipo | Notas |
|---|---|---|
| `id` | integer | PK |
| `amount` | float | Monto |
| `date` | datetime | Fecha del movimiento |
| `description` | string | Requerido |
| `transaction_type` | string | `expense`, `income`, `transfer` |
| `payment_method` | string | Requerido: `cash`, `debit_card`, `credit_card`, `bank_transfer`, `digital_wallet`, `other` |
| `name_from` | string | Origen en texto libre |
| `name_destination` | string | Destino en texto libre |
| `source` | string | `manual`, `smart_ingestion`, `bulk` |
| `status` | string | `Confirmed`, `PendingReview`, `ExtractionFailed` |
| `original_file_path` | string\|null | Archivo fuente |
| `concept_raw` | string\|null | Concepto original del usuario |
| `destination_key` | string\|null | Llave/NIT/alias/cuenta destino |
| `destination_entity` | string\|null | Banco o billetera destino |
| `cost` | float\|null | Costo o comisión |
| `source_platform` | string\|null | `bre_b`, `nequi`, `bancolombia`, `manual` |
| `source_reference` | string\|null | ID visible del comprobante |
| `source_hash` | string\|null | SHA-256 del archivo (dedup) |
| `payee_id` | integer\|null | FK lógica a `payee` (validada por tenant en la API) |
| `extraction_confidence` | float\|null | Confianza de la IA |
| `raw_extraction` | JSON\|null | Respuesta cruda del modelo |
| `reconciliation_status` | string | `unmatched`, `matched`, `manual`, `ignored` |
| `batch_id` | integer\|null | FK a `batchingestion` |
| `id_from_account` | integer\|null | FK opcional a `account` (solo cuentas propias) |
| `id_destination_account` | integer\|null | FK opcional a `account` (solo cuentas propias) |
| `category_id` | integer\|null | FK opcional a `category` |
| `tenant_id`, `is_active` | — | Base multi-tenant |

Índices compuestos: `(tenant_id, date)` y `(tenant_id, id_from_account)`.

**Regla de origen/destino:** `name_from` y `name_destination` son la fuente de
verdad textual. Las FKs son referencias opcionales; una transacción puede tener
ambas, una o ninguna.

### 2.4 BatchIngestion (tenant)

| Campo | Tipo | Notas |
|---|---|---|
| `id` | integer | PK |
| `status` | string | `Processing`, `Completed`, `PartiallyCompleted`, `Failed` |
| `file_count` | integer | Archivos enviados |
| `total_processed` | integer | Procesados (incluye duplicados) |
| `total_failed` | integer | Fallidos |
| `created_at`, `completed_at` | datetime | Trazabilidad |

### 2.5 Debt (tenant)

Deuda u obligación con fechas de corte y pago.

| Campo | Tipo |
|---|---|
| `name`, `description` | string |
| `total_amount`, `minimum_payment`, `interest_rate` | float\|null |
| `cutoff_day`, `due_day` | integer (1-31) |

### 2.6 FixedIncome y FixedIncomePayment (tenant)

`FixedIncome` configura un ingreso recurrente (`weekly`, `biweekly`, `monthly`,
`yearly`) con `payment_day` y `id_destination_account`.

`FixedIncomePayment` registra cada pago confirmado y lo vincula a la
`Transaction` generada (`id_transaction`).

## 3. Conciliación bancaria (Módulo C)

### 3.1 Payee, PayeeKey y PayeeRule (tenant)

- `Payee`: persona, comercio o cuenta propia (`kind`: `person`, `merchant`,
  `own`). Los comercios/destinos del usuario viven aquí y no en `Account`.
  `is_loan` marca transferencias que se tratan como préstamo.
- `PayeeKey`: una o varias llaves por beneficiario (celular, NIT, alias,
  cuenta). Única por `(tenant_id, value)`.
- `PayeeRule`: regla beneficiario + rango de monto → categoría, con prioridad.

### 3.2 ConceptMemory y CategorizationRule (tenant)

- `ConceptMemory`: concepto ya clasificado y reutilizable. Único por
  `(tenant_id, concept_normalized)`.
- `CategorizationRule`: palabra clave → categoría, con prioridad.

### 3.3 BankStatement (tenant)

Extracto cargado y validado.

| Campo | Tipo | Notas |
|---|---|---|
| `account_id` | integer | FK a `account` |
| `period_start`, `period_end` | datetime | Periodo |
| `opening_balance`, `closing_balance` | float | Saldos |
| `total_debits`, `total_credits`, `interest_amount` | float | Totales del encabezado |
| `account_number_masked` | string\|null | Número enmascarado |
| `source_format` | string | `pdf_bcs` |
| `source_hash` | string\|null | SHA-256 del PDF (idempotencia) |
| `password_protected` | boolean | PDF con contraseña |
| `status` | string | `Parsed`, `Imported`, `Failed` |
| `movement_count` | integer | Movimientos detectados |

### 3.4 BankMovement (tenant)

Una fila del extracto.

| Campo | Tipo | Notas |
|---|---|---|
| `statement_id` | integer | FK a `bankstatement` |
| `movement_date` | datetime | Indexado |
| `description` | string | Descripción del banco |
| `amount` | float | Monto |
| `direction` | string | `debit`, `credit` |
| `payee_key`, `payee_name`, `entity` | string\|null | Datos del destinatario |
| `subtype` | string | `p2p`, `qr`, `card`, `pse`, `internal`, `payroll`, `interest`, `other` |
| `match_status` | string | `unmatched`, `suggested`, `matched`, `ignored` |
| `matched_transaction_id` | integer\|null | FK a `transaction` |
| `match_score` | float\|null | Score de la cascada |
| `match_signals` | JSON\|null | Señales usadas en el match |

## 4. Relaciones principales

```text
Account 1 ── N Transaction (id_from_account)
Account 1 ── N Transaction (id_destination_account)
Category 1 ── N Transaction
BatchIngestion 1 ── N Transaction
FixedIncome 1 ── N FixedIncomePayment
FixedIncomePayment 1 ── 1 Transaction
Payee 1 ── N PayeeKey
Payee 1 ── N PayeeRule
BankStatement 1 ── N BankMovement
BankMovement 1 ── 0..1 Transaction
```

## 5. Reglas de integridad

- Las FKs usan `ondelete="RESTRICT"` o `SET NULL`.
- `CASCADE` se reserva para relaciones internas de conciliación
  (`BankStatement → BankMovement`, `Payee → PayeeKey/PayeeRule`).
- Los catálogos son globales; los datos financieros son por tenant.
- Los estados son strings controlados por la aplicación, no enums de base de
  datos.
