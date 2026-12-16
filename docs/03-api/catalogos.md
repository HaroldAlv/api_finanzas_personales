# Cuentas y categorías

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/api/accounts.py`, `app/api/categories.py`, `app/schemas/account.py`, `app/schemas/category.py`

Catálogos **globales** compartidos por todos los tenants. No tienen `tenant_id`
ni `is_active` y no usan soft delete. Cualquier usuario autenticado puede
consultarlos y crear nuevos registros.

## 1. Cuentas

### 1.1 Listar cuentas

- **Método:** `GET`
- **Ruta:** `/accounts`
- **Respuesta:**

```json
[
  { "id": 1, "name": "Banco Caja Social", "type": "bank" },
  { "id": 6, "name": "Nequi", "type": "digital_wallet" }
]
```

### 1.2 Obtener cuenta

- **Método:** `GET`
- **Ruta:** `/accounts/{account_id}`
- `404` si no existe.

### 1.3 Crear cuenta

- **Método:** `POST`
- **Ruta:** `/accounts`
- **Body:**

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `name` | string | Sí | Nombre de la cuenta |
| `type` | string | No | `bank` (default), `digital_wallet`, `cash`, `merchant` |

```json
{ "name": "Banco Falabella", "type": "bank" }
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

En el primer arranque, si las tablas están vacías, `app/db/seed.py` inserta:

- 17 cuentas colombianas (`Banco Caja Social`, `Bancolombia`, `Nequi`, `D1`,
  `Éxito`, etc.).
- 9 categorías genéricas (`Alimentación`, `Transporte`, `Vivienda`, `Servicios`,
  `Ocio y Entretenimiento`, `Salud`, `Educación`, `Ropa y Calzado`, `Otros`).

El seed es idempotente y no duplica categorías creadas por el usuario.

## 4. Limitaciones actuales

- No existen `PATCH` ni `DELETE` para cuentas o categorías.
- Al ser globales, una cuenta o categoría creada por un tenant es visible para
  todos. Si el producto requiere catálogos por tenant, hay que rediseñar el
  modelo.
