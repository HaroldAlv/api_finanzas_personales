# Seguridad multi-tenant

> **Estado:** Vigente
> **Última revisión:** 2026-12-15
> **Código relacionado:** `app/core/security.py`, `app/core/config.py`, `app/api/`

## 1. Modelo de seguridad

El microservicio **no emite tokens ni gestiona sesiones**. Confía en el JWT
emitido por el API Gateway y lo usa para dos cosas:

1. Autorizar el acceso al módulo.
2. Determinar el `tenant_id` con el que se filtran los datos.

## 2. Validación del JWT

`verify_jwt` (dependencia `HTTPBearer`) decodifica el token con:

- `JWT_SECRET_KEY`: clave compartida con el Gateway.
- `JWT_ALGORITHM`: `HS256` por defecto.

Si la firma es inválida o el token no se puede decodificar, responde `401`.

> **Comportamiento actual:** la decodificación usa `verify_exp=False` y
> `verify_aud=False`. La expiración y la audiencia no se validan en este
> servicio; se asume que el Gateway ya lo hizo. Si el microservicio se expone sin
> Gateway, habilitar ambas validaciones.

## 3. Claims utilizados

| Claim | Uso | Ausencia |
|---|---|---|
| `tenantId` | Filtro de datos | `400` para usuarios regulares; permitido para `SuperAdmin` |
| `role` | Autorización | Se aceptan `role` y las variantes de claim de .NET |
| `modules` | Módulo habilitado | Debe incluir `personal-finances` |

`modules` puede venir como lista o como string JSON; el servicio lo normaliza.

## 4. Cadena de dependencias

```text
verify_jwt
   └── get_current_user   # valida rol o módulo
          └── get_tenant_id  # extrae tenantId y exige tenant a usuarios regulares
```

Todos los routers de negocio dependen de `get_tenant_id`. Las excepciones son
`/ping` (público) y `/api/secure-ping` (solo valida el token).

## 5. Autorización

```python
if role != "SuperAdmin" and "personal-finances" not in modules:
    raise HTTPException(status_code=403)
```

- **SuperAdmin:** acceso total; puede operar sin `tenantId`.
- **Usuario regular:** debe tener `personal-finances` en `modules` y un
  `tenantId` válido.

## 6. Aislamiento de datos

No hay filtro global automático. Cada consulta debe incluir explícitamente:

```python
.where(Transaction.tenant_id == tenant_id)
```

Reglas adicionales:

- Un recurso de otro tenant se trata como inexistente (`404`), no como `403`,
  para no filtrar información.
- Las listas excluyen `is_active = false`.
- Las actualizaciones y borrados verifican `tenant_id` antes de modificar.
- Las tablas globales (`account`, `category`) son catálogos compartidos; no
  contienen datos personales.

## 7. Soft delete

- `DELETE` marca `is_active = false`.
- No se ejecuta `DELETE` físico desde la API.
- `GET /{id}` responde `404` si el registro está inactivo.
- Los reportes y listados deben filtrar por `is_active`.

## 8. CORS

`main.py` configura `allow_origins=["*"]`. Es intencional: el navegador solo
habla con el Gateway, que aplica la política CORS real. Si el microservicio se
expone directamente, restringir los orígenes.

## 9. Archivos y datos sensibles

- Los archivos subidos se guardan en `app/data/uploads/` y no se versionan.
- Las claves de IA y la contraseña de extractos viven en `.env`.
- `password_protected` indica si el PDF requería contraseña.
- No se registran tokens ni claves en logs.

## 10. Riesgos y pendientes

| Riesgo | Recomendación |
|---|---|
| No se valida `exp` | Habilitar `verify_exp` si el servicio puede recibir tráfico directo |
| Filtro de tenant manual | Revisar toda consulta nueva; considerar un repositorio base que lo aplique |
| `allow_origins=["*"]` | Restringir si se expone fuera del Gateway |
| Sin rate limiting | Aplicarlo en el Gateway o con middleware |
| Sin auditoría de accesos | Registrar operaciones sensibles si el producto lo requiere |
