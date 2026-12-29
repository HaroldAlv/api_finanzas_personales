# Módulos A y B — Transacciones y procesamiento por lotes

> **Estado:** Vigente
> **Última revisión:** 2026-12-23
> **Código relacionado:** `app/api/transactions.py`, `app/api/batch.py`, `app/schemas/transaction.py`, `app/schemas/batch.py`

Referencia para el frontend de los módulos de **Canal de Entrada Híbrido** (A) y
**Procesamiento por Lotes** (B). Todas las rutas usan las convenciones descritas
en [Convenciones de API](README.md): JWT Bearer, multi-tenant y soft delete.

## 1. Módulo A — Canal de Entrada Híbrido

### 1.1 Registro manual de transacción

Crea una transacción directamente en estado `Confirmed` con origen `manual`.

- **Método:** `POST`
- **Ruta:** `/transactions`
- **Body (JSON):**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `amount` | number | Sí | Monto de la transacción |
| `date` | datetime | Sí | Fecha del movimiento (ISO 8601) |
| `description` | string | Sí | Descripción o concepto |
| `transaction_type` | string | No | `expense` (default), `income`, `transfer` |
| `payment_method` | string | Sí | `cash`, `debit_card`, `credit_card`, `bank_transfer`, `digital_wallet`, `other` |
| `name_from` | string | Sí | Quien envía o paga |
| `name_destination` | string | Sí | Quien recibe o cobra |
| `id_from_account` | integer | No | FK opcional a una cuenta propia (`bank`, `digital_wallet`, `cash`) |
| `id_destination_account` | integer | No | FK opcional a una cuenta propia; solo para transferencias entre cuentas propias |
| `category_id` | integer | No | FK opcional a `categories` |
| `concept_raw` | string | No | Concepto tal como lo escribió el usuario |
| `destination_key` | string | No | Llave, NIT, alias o cuenta destino |
| `destination_entity` | string | No | Banco o billetera destino |
| `cost` | number | No | Comisión o costo del movimiento |
| `source_platform` | string | No | `bre_b`, `nequi`, `bancolombia`, `manual`, etc. |
| `source_reference` | string | No | ID visible del comprobante |
| `payee_id` | integer | No | FK lógica a un beneficiario/comercio del tenant (`/payees`) |

```json
{
  "amount": 150.50,
  "date": "2026-06-24T00:00:00",
  "description": "Compra semanal",
  "transaction_type": "expense",
  "payment_method": "debit_card",
  "name_from": "Usuario Ejemplo",
  "name_destination": "Supermercado X",
  "id_from_account": 1,
  "payee_id": 3,
  "category_id": 5
}
```

- **Errores `400`:** `id_from_account`/`id_destination_account` no es una cuenta
  propia, o `payee_id` no pertenece al tenant.
- **Respuesta `200 OK`:** `TransactionResponse` (ver sección 3).

### 1.2 Smart Ingestion (extracción con IA)

Sube un archivo y la IA extrae los datos. La transacción se guarda en estado
`PendingReview` para revisión del usuario.

- **Método:** `POST`
- **Ruta:** `/transactions/smart-ingest`
- **Content-Type:** `multipart/form-data`
- **Form Data:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `file` | archivo | Sí | PNG, JPEG o PDF, máximo 10 MB |
| `platform` | string | No | Perfil de extracción (`auto` por defecto) |

- **Respuesta `200 OK`:**

```json
{
  "transaction": {
    "id": 2,
    "amount": 45.0,
    "date": "2026-06-23T00:00:00",
    "description": "Almuerzo",
    "transaction_type": "expense",
    "payment_method": "bank_transfer",
    "name_from": "Usuario Ejemplo",
    "name_destination": "Restaurante Y",
    "status": "PendingReview",
    "source": "smart_ingestion",
    "id_from_account": 1,
    "id_destination_account": null,
    "category_id": 1,
    "batch_id": null,
    "is_active": true
  },
  "ai_confidence": 0.95,
  "raw_extraction": {},
  "message": "Archivo procesado correctamente.",
  "deduplicated": false
}
```

La IA también infiere `payment_method` (`cash`, `debit_card`, `credit_card`,
`bank_transfer`, `digital_wallet`, `other`) y el backend lo valida antes de
guardarlo. En Smart Ingestion y carga masiva, las transferencias desde celular
(incluidas Nequi/Daviplata) se guardan como `bank_transfer`; si el medio no es
claro o el modelo devuelve `digital_wallet`/`other`, también se usa
`bank_transfer` como valor por defecto. El usuario puede ajustarlo luego en
revisión/edición.

**Deduplicación:** si el mismo archivo ya fue procesado (hash SHA-256) o si la
referencia del comprobante (`source_reference`) ya existe para el tenant, se
devuelve la transacción existente con `deduplicated: true` y no se llama de nuevo
a la IA.

**Errores:**

| Código | Caso |
|---|---|
| `422` | El archivo no se pudo procesar o la extracción falló |
| `503` | No hay proveedor de IA configurado |

### 1.3 Listar transacciones

- **Método:** `GET`
- **Ruta:** `/transactions`
- **Query params:**
  - `status` (opcional): `PendingReview`, `Confirmed`, `ExtractionFailed`.

Devuelve solo transacciones activas del tenant.

### 1.3.1 Buscar candidatos para conciliación manual

- **Método:** `GET`
- **Ruta:** `/transactions/candidates`
- **Query params:**
  - `transaction_type` (obligatorio): `expense` o `income` (según la dirección del movimiento).
  - `amount_min`, `amount_max` (opcionales): rango de monto en COP. `400` si `amount_min > amount_max`.
  - `date_from`, `date_to` (opcionales): rango de fechas calendario `YYYY-MM-DD`, inclusivo por día. `400` si `date_from > date_to`.
  - `q` (opcional): búsqueda textual insensible a mayúsculas en descripción, origen, destino, concepto, llave y entidad destino.
  - `limit` (opcional, por defecto `10`, máximo `50`) y `offset` (opcional, por defecto `0`): paginación.
- **Respuesta:**

```json
{
  "items": [],
  "total": 0,
  "limit": 10,
  "offset": 0
}
```

Solo incluye transacciones activas del tenant. Ordena por fecha descendente y luego por ID descendente.

### 1.4 Obtener transacción

- **Método:** `GET`
- **Ruta:** `/transactions/{tx_id}`
- Responde `404` si no existe, está inactiva o pertenece a otro tenant.

### 1.5 Actualizar transacción

- **Método:** `PATCH`
- **Ruta:** `/transactions/{tx_id}`
- **Body:** cualquier subconjunto de los campos de `TransactionCreate` más
  `reconciliation_status`.

Solo se actualizan los campos enviados.

### 1.6 Confirmar transacción

Cambia el estado de `PendingReview` a `Confirmed`.

- **Método:** `PATCH`
- **Ruta:** `/transactions/{tx_id}/confirm`

### 1.7 Eliminar transacción (soft delete)

- **Método:** `DELETE`
- **Ruta:** `/transactions/{tx_id}`
- Marca `is_active = false`. No borra físicamente.

## 2. Módulo B — Procesamiento por lotes

### 2.1 Carga masiva

Envía hasta 10 archivos para procesamiento asíncrono y devuelve un `batch_id`
inmediatamente.

- **Método:** `POST`
- **Ruta:** `/batch/ingest`
- **Content-Type:** `multipart/form-data`
- **Form Data:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `id_from_account` | integer | Sí | Cuenta propia de origen por defecto |
| `files` | archivos | Sí | Hasta 10 archivos PNG, JPEG o PDF (máx. 10 MB cada uno) |

- **Respuesta `200 OK`:**

```json
{
  "batch_id": 1,
  "file_count": 5,
  "status": "Processing",
  "message": "Lote en procesamiento."
}
```

- **Error `400`:** más de 10 archivos.

### 2.2 Consultar estado del lote

- **Método:** `GET`
- **Ruta:** `/batch/{batch_id}`

```json
{
  "batch_id": 1,
  "status": "Completed",
  "file_count": 5,
  "total_processed": 5,
  "total_failed": 0,
  "created_at": "2026-06-24T10:00:00",
  "completed_at": "2026-06-24T10:01:00",
  "transactions": []
}
```

Estados posibles: `Processing`, `Completed`, `PartiallyCompleted`, `Failed`.

Las transacciones creadas por el lote quedan en `PendingReview` con
`source = "bulk"` y `batch_id` asociado. Los archivos duplicados no generan una
nueva transacción y cuentan como procesados.

## 3. Esquema `TransactionResponse`

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | integer | Identificador |
| `amount` | number | Monto |
| `date` | datetime | Fecha |
| `description` | string | Descripción |
| `transaction_type` | string | `expense`, `income`, `transfer` |
| `payment_method` | string | `cash`, `debit_card`, `credit_card`, `bank_transfer`, `digital_wallet`, `other` |
| `name_from` | string | Origen (texto) |
| `name_destination` | string | Destino (texto) |
| `status` | string | `PendingReview`, `Confirmed`, `ExtractionFailed` |
| `source` | string | `manual`, `smart_ingestion`, `bulk` |
| `id_from_account` | integer\|null | FK origen (cuenta propia) |
| `id_destination_account` | integer\|null | FK destino (cuenta propia; solo transferencias internas) |
| `category_id` | integer\|null | FK categoría |
| `batch_id` | integer\|null | Lote asociado |
| `is_active` | boolean | Soft delete |
| `concept_raw` | string\|null | Concepto original |
| `destination_key` | string\|null | Llave destino |
| `destination_entity` | string\|null | Entidad destino |
| `cost` | number\|null | Costo o comisión |
| `source_platform` | string\|null | Plataforma de origen |
| `source_reference` | string\|null | Referencia del comprobante |
| `payee_id` | integer\|null | Beneficiario/comercio (`/payees`) |
| `extraction_confidence` | number\|null | Confianza de la IA |
| `reconciliation_status` | string\|null | `unmatched`, `matched`, `manual`, `ignored` |
