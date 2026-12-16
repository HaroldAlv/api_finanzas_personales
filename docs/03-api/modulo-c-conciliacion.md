# Módulo C — Conciliación bancaria

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/api/statements.py`, `app/services/reconciliation.py`, `app/services/statement_parser.py`

Cruza los movimientos de un extracto de Banco Caja Social (Cuentamiga) contra
las transacciones capturadas desde comprobantes Bre-B (Módulos A/B).

Todas las rutas requieren JWT y operan de forma multi-tenant. Las rutas de este
documento son **internas del microservicio**; a través del Gateway se publican
bajo el prefijo `/api/personal-finances` (ver
[Convenciones de API](README.md#rutas)).

---

## 1. Flujo recomendado

1. `POST /statements/parse` para validar el PDF y ver una vista previa sin
   persistir el extracto.
2. `POST /statements/import` para guardar el extracto y conciliarlo.
3. `GET /statements/{id}` para revisar los movimientos.
4. `POST /statements/{id}/movements/{movement_id}/match` o `.../ignore` para
   resolver los casos ambiguos o sin comprobante.

La importación es **idempotente**:

- por `source_hash` (SHA-256 del PDF): el mismo archivo no se duplica;
- por cuenta + periodo: volver a subir el extracto devuelve el existente.

`replace=true` en la importación vuelve a cargar los movimientos y desvincula
las transacciones previamente conciliadas.

---

## 2. Endpoints

### 2.1 Vista previa del extracto

- **Método:** `POST`
- **Ruta:** `/statements/parse`
- **Content-Type:** `multipart/form-data`
- **Form Data:**
  - `file` (PDF del extracto, máximo 10MB)
  - `password` (opcional; si se omite se usa `STATEMENT_PASSWORD`)
  - `account_id` (opcional)

Valida el periodo, el saldo corrido y los totales del encabezado. Si algo no
cuadra responde `422` con el detalle.

Respuesta (fragmento):

```json
{
  "period_start": "2026-08-01T00:00:00",
  "period_end": "2026-08-31T00:00:00",
  "opening_balance": 4211389.99,
  "closing_balance": 3128559.74,
  "total_debits": 7336916.66,
  "total_credits": 6254086.41,
  "account_number_masked": "241**0*3*5**5*7076",
  "source_format": "pdf_bcs",
  "password_protected": false,
  "movement_count": 136,
  "already_imported": false,
  "existing_statement_id": null,
  "movements": [
    {
      "movement_date": "2026-08-01T00:00:00",
      "description": "ENVIO DE DINERO BRE-B",
      "amount": 40000.0,
      "direction": "debit",
      "payee_key": "3012910683",
      "payee_name": "ANDRES FELIPE ALVIS BERNA",
      "entity": "Nequi",
      "subtype": "p2p"
    }
  ]
}
```

### 2.2 Importar extracto

- **Método:** `POST`
- **Ruta:** `/statements/import`
- **Content-Type:** `multipart/form-data`
- **Form Data:**
  - `file` (PDF)
  - `password` (opcional)
  - `account_id` (opcional; por defecto busca la cuenta de Banco Caja Social)
  - `replace` (`true`/`false`, default `false`)
  - `reconcile` (`true`/`false`, default `true`)
  - `window_days` (default `3`, entre 0 y 31)

Respuesta:

```json
{
  "statement": {
    "id": 1,
    "account_id": 1,
    "period_start": "2026-08-01T00:00:00",
    "period_end": "2026-08-31T00:00:00",
    "movement_count": 136,
    "status": "Imported",
    "source_hash": "..."
  },
  "imported": true,
  "replaced": false,
  "movements_created": 136,
  "reconciliation": {
    "statement_id": 1,
    "total_movements": 136,
    "matched": 115,
    "matched_by_key": 115,
    "matched_by_name": 0,
    "matched_by_date": 0,
    "suggested": 2,
    "unmatched": 19,
    "already_matched": 0,
    "categories_updated": 115,
    "unmatched_movement_ids": []
  },
  "message": "Extracto importado correctamente."
}
```

### 2.3 Listar extractos

- **Método:** `GET`
- **Ruta:** `/statements`
- **Query:** `status` (opcional: `Parsed`, `Imported`, `Failed`)

### 2.4 Detalle del extracto

- **Método:** `GET`
- **Ruta:** `/statements/{statement_id}`
- **Query:**
  - `match_status` (opcional: `unmatched`, `suggested`, `matched`, `ignored`)
  - `subtype` (opcional: `p2p`, `qr`, `card`, `pse`, `internal`, `payroll`, `interest`, `other`)

Devuelve el extracto con sus movimientos y las señales de conciliación:

```json
{
  "id": 1,
  "movements": [
    {
      "id": 1,
      "movement_date": "2026-08-01T00:00:00",
      "description": "ENVIO DE DINERO BRE-B",
      "amount": 40000.0,
      "direction": "debit",
      "payee_key": "3012910683",
      "match_status": "matched",
      "matched_transaction_id": 17,
      "match_score": 1.0,
      "match_signals": {
        "reason": "key",
        "date_diff_days": 0.0
      }
    }
  ]
}
```

### 2.5 Re-ejecutar conciliación

- **Método:** `POST`
- **Ruta:** `/statements/{statement_id}/reconcile`
- **Query:**
  - `reset` (default `false`): desvincula todo y vuelve a empezar.
  - `window_days` (default `3`)

Es útil después de cargar nuevos comprobantes. Sin `reset`, los movimientos ya
conciliados se respetan y solo se intentan los pendientes.

### 2.6 Conciliar manualmente

- **Método:** `POST`
- **Ruta:** `/statements/{statement_id}/movements/{movement_id}/match`
- **Body:**

```json
{ "transaction_id": 17 }
```

Valida que la transacción exista y pertenezca al tenant, que tenga el mismo tipo
(`expense` para débitos, `income` para créditos) y el mismo monto (tolerancia de
0.01). Responde `409` si la transacción ya está vinculada a otro movimiento.

| Código | Caso |
|---|---|
| `400` | Tipo o monto de la transacción no coincide con el movimiento |
| `404` | Extracto, movimiento o transacción no encontrados |
| `409` | La transacción ya está vinculada a otro movimiento |

### 2.7 Ignorar movimiento

- **Método:** `POST`
- **Ruta:** `/statements/{statement_id}/movements/{movement_id}/ignore`

El movimiento no se vuelve a intentar conciliar.

### 2.8 Eliminar extracto (soft delete)

- **Método:** `DELETE`
- **Ruta:** `/statements/{statement_id}`

Desvincula sus transacciones y oculta el extracto. Los datos no se borran
físicamente.

---

## 3. Cascada de conciliación

Solo se intentan los movimientos **Bre-B** (`subtype` `p2p` o `qr`). Los
consumos con tarjeta, PSE, nómina, intereses y traslados internos no generan
comprobante Bre-B, por lo que no se emparejan automáticamente (se pueden
conciliar a mano).

Dentro de una ventana de ±3 días y con el mismo monto:

| Paso | Señal | Score | Resultado |
|------|-------|-------|-----------|
| 1 | `destination_key` normalizada (celular, NIT, alias, cuenta) | 1.0 | `matched` |
| 2 | nombre del comprobante vs. nombre del extracto (admite `*`) | 0.85–0.9 | `matched` |
| 3 | fecha más cercana sin otra señal | 0.6 | `matched` |
| 4 | dos o más candidatos empatados | 0.4 | `suggested` |

Si no hay candidatos, queda `unmatched`. En agosto 2026 el resultado real es
**115/117 movimientos Bre-B conciliados** y 2 ambiguos (dos envíos iguales el
mismo día a la misma llave).

---

## 4. Política de categorías

El **concepto escrito por el usuario** es el dato más importante:

1. Si el concepto aporta información (no es `tr`, vacío, `pago`, etc.), se
   resuelve por `ConceptMemory` → `CategorizationRule` → categoría sugerida por
   la IA. La transacción se confirma.
2. Cuenta propia (`OWN_ACCOUNT_KEYS`, por defecto `3222450443` y `@HAB909`) →
   `Otros` + `PendingReview`.
3. Transferencia Bre-B a un tercero sin concepto útil → `Préstamos`.
4. Nómina → `Salario`; intereses → `Intereses`; traslados internos →
   `Transferencias internas`; PSE de deuda (Nu, Addi, tarjeta) → `Deudas`.
5. Resto (tarjeta, QR sin concepto útil) → `Otros` + `PendingReview`.

Configuración relevante en `.env`:

```env
STATEMENT_PASSWORD="..."
OWN_ACCOUNT_KEYS="3222450443,@HAB909"
```
