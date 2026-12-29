# Cuentas, beneficiarios y categorías

> **Estado:** Vigente
> **Última revisión:** 2026-12-23
> **Código relacionado:** `app/api/accounts.py`, `app/api/payees.py`, `app/api/categories.py`, `app/schemas/account.py`, `app/schemas/payee.py`, `app/schemas/category.py`

`Account` y `Category` son catálogos **globales** compartidos por todos los
tenants. No tienen `tenant_id` ni `is_active` y no usan soft delete.
`Payee` (comercios/beneficiarios) es un catálogo **por tenant**.

## 1. Cuentas propias

### 1.1 Listar cuentas

- **Método:** `GET`
- **Ruta:** `/accounts`
- Devuelve únicamente cuentas propias (`bank`, `digital_wallet`, `cash`). Los
  comercios **no** se devuelven aquí; usar `/payees`.
- **Respuesta:**

```json
[
  { "id": 1, "name": "Banco Caja Social", "type": "bank" },
  { "id": 6, "name": "Nequi", "type": "digital_wallet" },
  { "id": 8, "name": "Efectivo", "type": "cash" }
]
```

### 1.2 Obtener cuenta

- **Método:** `GET`
- **Ruta:** `/accounts/{account_id}`
- `404` si no existe o no es una cuenta propia.

### 1.3 Crear cuenta

- **Método:** `POST`
- **Ruta:** `/accounts`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre de la cuenta |
| `type` | string | No | `bank` (default), `digital_wallet`, `cash` |

```json
{ "name": "Banco Falabella", "type": "bank" }
```

`type = "merchant"` se rechaza con `422`.

## 1.4 Beneficiarios / comercios (`Payee`)

### Listar beneficiarios

- **Método:** `GET`
- **Ruta:** `/payees`
- **Query params:** `kind` (opcional): `person`, `merchant`, `own`.
- Devuelve solo los beneficiarios activos del tenant. En la primera consulta
  de un tenant se siembran los comercios base (`Éxito`, `Carulla`, `Alkosto`,
  `Mercado Libre`, `Falabella`, `Homecenter`, `Olímpica`, `D1`, `Ara`).
- **Respuesta:**

```json
[
  { "id": 1, "name": "Alkosto", "kind": "merchant", "is_loan": false,
    "default_category_id": null, "default_auto": false, "notes": null }
]
```

### Obtener beneficiario

- **Método:** `GET`
- **Ruta:** `/payees/{payee_id}`
- `404` si no existe, está inactivo o pertenece a otro tenant.

### Crear beneficiario

- **Método:** `POST`
- **Ruta:** `/payees`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre del comercio o persona |
| `kind` | string | No | `merchant` (default), `person`, `own` |
| `is_loan` | boolean | No | Tratar transferencias como préstamo |
| `default_category_id` | integer | No | Categoría sugerida por defecto |
| `default_auto` | boolean | No | Asignar categoría sin revisión |
| `notes` | string | No | Notas |

```json
{ "name": "Tienda Nueva", "kind": "merchant" }
```

## 2. Categorías

### 2.1 Listar categorías

- **Método:** `GET`
- **Ruta:** `/categories`
- **Respuesta:**

```json
[
  { "id": 1, "name": "Alimentación", "description": "...", "type": "expense" }
]
```

### 2.2 Obtener categoría

- **Método:** `GET`
- **Ruta:** `/categories/{category_id}`
- `404` si no existe.

### 2.3 Crear categoría

- **Método:** `POST`
- **Ruta:** `/categories`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre |
| `description` | string | No | Contexto usado por el prompt de IA |
| `type` | string | No | `expense` (default), `income`, `transfer` |

```json
{
  "name": "Mascotas",
  "description": "Gastos de alimentación y veterinaria",
  "type": "expense"
}
```

## 3. Datos iniciales (seed)

En el primer arranque, `app/db/seed.py` inserta de forma idempotente:

- 8 cuentas propias colombianas: `Banco Caja Social`, `Bancolombia`,
  `Davivienda`, `Banco de Bogotá`, `BBVA`, `Nequi`, `Daviplata` y `Efectivo`.
- 17 categorías tipadas (`Alimentación`, `Transporte`, `Vivienda`,
  `Transferencias internas`, etc.).
- Los comercios base por tenant en `payee` (`Éxito`, `Carulla`, `Alkosto`,
  `Mercado Libre`, `Falabella`, `Homecenter`, `Olímpica`, `D1`, `Ara`).

## 4. Limitaciones actuales

- No existen `PATCH` ni `DELETE` para cuentas o categorías.
- Al ser globales, una cuenta o categoría creada por un tenant es visible para
  todos. Si el producto requiere catálogos por tenant, hay que rediseñar el
  modelo.
