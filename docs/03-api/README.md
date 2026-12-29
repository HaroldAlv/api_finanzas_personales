# Referencia de API

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/main.py`, `app/api/`

Convenciones comunes a todos los endpoints del microservicio. El contrato exacto
y actualizado está disponible en Swagger UI (`/docs`) y en `/openapi.json` con el
servicio en ejecución.

## Rutas

El microservicio expone sus routers **sin** el prefijo `/api`:

| Recurso | Ruta interna |
|---|---|
| Transacciones | `/transactions` |
| Lotes | `/batch` |
| Extractos | `/statements` |
| Deudas | `/debts` |
| Ingresos fijos | `/fixed-incomes` |
| Cuentas propias | `/accounts` |
| Beneficiarios/comercios | `/payees` |
| Categorías | `/categories` |
| Health check | `/ping` |
| Health check autenticado | `/api/secure-ping` |

A través del API Gateway, el tráfico se publica bajo el prefijo del módulo. Para
este servicio el prefijo acordado es:

```text
/api/personal-finances/<ruta-interna>
```

Ejemplo: `POST /api/personal-finances/transactions`.

> **Nota:** la correspondencia exacta del prefijo la define la configuración de
> YARP en el repositorio del API Gateway. Si cambia allí, actualizar esta sección.

## Autenticación

Todas las rutas de negocio requieren:

```http
Authorization: Bearer <JWT>
```

El JWT lo emite el Gateway. El microservicio valida la firma con
`JWT_SECRET_KEY` y extrae:

| Claim | Uso |
|---|---|
| `tenantId` | Aislamiento de datos. Obligatorio salvo para `SuperAdmin` |
| `role` | `SuperAdmin` omite el filtro de tenant |
| `modules` | Debe contener `personal-finances` para usuarios regulares |

Si el token falta o es inválido: `401`. Si el usuario no tiene permisos: `403`.
Si un usuario regular no trae `tenantId`: `400`.

## Multi-tenant y soft delete

- Toda consulta de negocio filtra por `tenant_id`.
- Un recurso de otro tenant responde `404` (no se revela su existencia).
- `DELETE` nunca borra físicamente: marca `is_active = false`.
- Las listas excluyen registros inactivos.

## Códigos de error

| Código | Significado |
|---|---|
| `400` | Parámetro inválido o regla de negocio incumplida |
| `401` | Token ausente, inválido o expirado |
| `403` | Token válido sin permisos para el módulo |
| `404` | Recurso inexistente, inactivo o de otro tenant |
| `409` | Conflicto (por ejemplo, transacción ya vinculada) |
| `422` | Archivo o contenido no procesable (PDF inválido, extracción fallida) |
| `503` | Proveedor de IA no configurado |

Formato de error estándar de FastAPI:

```json
{ "detail": "Descripción del error" }
```

## Fechas y montos

- Fechas en ISO 8601 (`2026-08-01T00:00:00`).
- Montos en pesos colombianos como número decimal (`40000.0`); no se envían
  formateados con separadores de miles.
- Los filtros de fecha usan el formato ISO.

## Documentos por módulo

| Documento | Contenido |
|---|---|
| [Módulos A y B](modulos-a-b.md) | Transacciones manuales, Smart Ingestion y carga masiva |
| [Módulo C](modulo-c-conciliacion.md) | Extractos, movimientos y conciliación bancaria |
| [Deudas](deudas.md) | CRUD de deudas y obligaciones |
| [Ingresos fijos](ingresos-fijos.md) | Configuración y confirmación de pagos |
| [Cuentas, beneficiarios y categorías](catalogos.md) | Cuentas propias, comercios (`/payees`) y categorías |
| [Instrucciones frontend](instrucciones-frontend-medio-pago-y-comercios.md) | Cambios requeridos en el frontend para medio de pago y comercios |
