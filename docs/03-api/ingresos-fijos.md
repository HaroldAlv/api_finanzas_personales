# Ingresos fijos

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/api/fixed_incomes.py`, `app/schemas/fixed_income.py`, `app/models/financial.py`

Configura ingresos recurrentes (salario, arriendo, etc.) y registra cada pago
confirmado. Cada confirmación crea una `Transaction` de tipo `income` y un
`FixedIncomePayment` asociado. Todas las operaciones son por tenant y usan soft
delete.

## 1. Crear ingreso fijo

- **Método:** `POST`
- **Ruta:** `/fixed-incomes`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre del ingreso |
| `amount` | number | Sí | Monto esperado |
| `frequency` | string | No | `weekly`, `biweekly`, `monthly` (default), `yearly` |
| `payment_day` | integer | No | Día del mes (1-31) |
| `id_destination_account` | integer | Sí | Cuenta donde se recibe |

```json
{
  "name": "Salario",
  "amount": 4500000,
  "frequency": "monthly",
  "payment_day": 30,
  "id_destination_account": 2
}
```

- **Respuesta `200 OK`:** `FixedIncomeResponse`.

## 2. Listar ingresos fijos

- **Método:** `GET`
- **Ruta:** `/fixed-incomes`
- Devuelve los ingresos activos del tenant.

## 3. Obtener ingreso fijo

- **Método:** `GET`
- **Ruta:** `/fixed-incomes/{income_id}`
- `404` si no existe, está inactivo o pertenece a otro tenant.

## 4. Actualizar ingreso fijo

- **Método:** `PATCH`
- **Ruta:** `/fixed-incomes/{income_id}`
- **Body:** cualquier subconjunto de los campos de creación.

## 5. Eliminar ingreso fijo (soft delete)

- **Método:** `DELETE`
- **Ruta:** `/fixed-incomes/{income_id}`

```json
{ "message": "Ingreso fijo eliminado" }
```

## 6. Confirmar pago

- **Método:** `POST`
- **Ruta:** `/fixed-incomes/{income_id}/confirm-payment`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `amount` | number | Sí | Monto recibido |
| `date` | datetime | No | Fecha del pago; por defecto `now` |
| `id_from_account` | integer | No | Cuenta de origen del pago |

```json
{
  "amount": 4500000,
  "date": "2026-06-30T00:00:00",
  "id_from_account": 1
}
```

**Efecto:** crea una `Transaction` con:

- `transaction_type = "income"`
- `payment_method = "bank_transfer"` (valor por defecto para ingresos fijos)
- `description = "Pago de ingreso fijo: <name>"`
- `name_from = No especificado` (valor neutro por defecto)
- `name_destination = <name>`
- `id_destination_account = <cuenta del ingreso>`
- `status = "Confirmed"`

y un `FixedIncomePayment` con `confirmed = true` vinculado a esa transacción.

- **Respuesta `200 OK`:** `FixedIncomePaymentResponse`.

## 7. Esquemas

### `FixedIncomeResponse`

| Campo | Tipo |
|---|---|
| `id` | integer |
| `name` | string |
| `amount` | number |
| `frequency` | string |
| `payment_day` | integer\|null |
| `id_destination_account` | integer |
| `is_active` | boolean |

### `FixedIncomePaymentResponse`

| Campo | Tipo |
|---|---|
| `id` | integer |
| `id_fixed_income` | integer |
| `amount` | number |
| `date` | datetime |
| `confirmed` | boolean |
| `id_transaction` | integer\|null |
| `is_active` | boolean |
