# Deudas y obligaciones

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/api/debts.py`, `app/schemas/debt.py`, `app/models/financial.py`

CRUD de deudas con fecha de corte y fecha de pago. Todas las operaciones son por
tenant y usan soft delete. Ver [convenciones de API](README.md).

## 1. Crear deuda

- **Método:** `POST`
- **Ruta:** `/debts`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre de la deuda |
| `description` | string | No | Detalle |
| `total_amount` | number | No | Monto total |
| `minimum_payment` | number | No | Pago mínimo |
| `cutoff_day` | integer | Sí | Día de corte (1-31) |
| `due_day` | integer | Sí | Día de pago (1-31) |
| `interest_rate` | number | No | Tasa de interés |

```json
{
  "name": "Tarjeta Nu",
  "description": "Compra de electrodomésticos",
  "total_amount": 2500000,
  "minimum_payment": 120000,
  "cutoff_day": 15,
  "due_day": 5,
  "interest_rate": 2.1
}
```

- **Respuesta `200 OK`:** `DebtResponse` con `id` e `is_active`.

## 2. Listar deudas

- **Método:** `GET`
- **Ruta:** `/debts`
- Devuelve las deudas activas del tenant.

## 3. Obtener deuda

- **Método:** `GET`
- **Ruta:** `/debts/{debt_id}`
- `404` si no existe, está inactiva o pertenece a otro tenant.

## 4. Actualizar deuda

- **Método:** `PATCH`
- **Ruta:** `/debts/{debt_id}`
- **Body:** cualquier subconjunto de los campos de creación.
- Solo se actualizan los campos enviados.

## 5. Eliminar deuda (soft delete)

- **Método:** `DELETE`
- **Ruta:** `/debts/{debt_id}`
- Marca `is_active = false` y responde:

```json
{ "message": "Deuda eliminada" }
```

## 6. Esquema `DebtResponse`

| Campo | Tipo |
|---|---|
| `id` | integer |
| `name` | string |
| `description` | string\|null |
| `total_amount` | number\|null |
| `minimum_payment` | number\|null |
| `cutoff_day` | integer |
| `due_day` | integer |
| `interest_rate` | number\|null |
| `is_active` | boolean |
