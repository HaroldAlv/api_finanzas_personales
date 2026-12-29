# Instrucciones para actualizar el frontend: medio de pago y comercios

> **Dirigido a:** agente que trabaja en `PuntoKontable_finanzass-personales`.
> **Estado del backend:** implementado y probado (2026-12-23).
> **Última revisión:** 2026-12-23

El backend de `api_finanzas_personales` cambió el contrato de transacciones y
cuentas. Hay dos cambios funcionales obligatorios y uno nuevo de catálogo:

1. **`payment_method` (medio de pago) es obligatorio** en las transacciones.
2. **`/accounts` ahora devuelve solo cuentas propias** (`bank`, `digital_wallet`,
   `cash`); los comercios ya no son cuentas.
3. Los comercios/beneficiarios se consultan y crean en **`/payees`**.

No hay cambios de autenticación ni de rutas base. Se mantiene el prefijo actual
del API Gateway (`/api/personal-finances/...` o el configurado en `environment`).

---

## 1. Medio de pago (`payment_method`)

### 1.1 Contrato del backend

Enum exacto:

```ts
export type PaymentMethod =
  | 'cash'
  | 'debit_card'
  | 'credit_card'
  | 'bank_transfer'
  | 'digital_wallet'
  | 'other';
```

Etiquetas sugeridas para la UI:

| Valor | Etiqueta |
|---|---|
| `cash` | Efectivo |
| `debit_card` | Tarjeta débito |
| `credit_card` | Tarjeta crédito |
| `bank_transfer` | Transferencia bancaria |
| `digital_wallet` | Billetera digital |
| `other` | Otro |

Cambios en el contrato:

- `POST /transactions`: `payment_method` es **requerido**. Si falta o no es uno
  de los valores del enum, el backend responde `422`.
- `PATCH /transactions/{id}`: `payment_method` es opcional, pero si se envía no
  puede ser `null` ni un valor inválido.
- Todas las respuestas de transacción (`TransactionResponse`, incluidas
  `GET /transactions`, `GET /transactions/{id}`, `POST /transactions/smart-ingest`
  y `GET /batch/{id}`) incluyen `payment_method`.
- Smart Ingestion (`POST /transactions/smart-ingest`) y la carga masiva extraen
  e infieren `payment_method` automáticamente. En esos flujos, las
  transferencias desde celular (incluidas Nequi/Daviplata) y los casos sin medio
  claro se guardan como `bank_transfer` por defecto.
- La confirmación de ingreso fijo (`POST /fixed-incomes/{id}/confirm-payment`)
  crea la transacción con `payment_method = "bank_transfer"`.

### 1.2 Archivos y cambios requeridos en el frontend

1. **Modelos** (`src/app/models/transaccion.model.ts` y equivalentes):
   - Agregar `PaymentMethod` o el tipo unión correspondiente.
   - Agregar `payment_method: PaymentMethod` a la interfaz de transacción
     (`Transaccion` / `Transaction`).
   - Agregar `payment_method: PaymentMethod` a `CreateTransaccionDto`.
   - Agregar `payment_method?: PaymentMethod` a `UpdateTransaccionDto`.
   - Si existe un modelo de respuesta de Smart Ingestion / lote, verificar que la
     transacción anidada incluya `payment_method`.

2. **Formulario de crear/editar transacción**
   (`src/app/features/transacciones/transacciones-page.ts` y `.html`):
   - Agregar un campo principal **“Medio de pago”** con `select` o control
     equivalente, usando las seis opciones y etiquetas de la tabla anterior.
   - Marcarlo como **obligatorio** en el formulario reactivo y en la validación
     de envío. No debe permitirse crear una transacción sin medio de pago.
   - Valor inicial razonable al crear: `bank_transfer` u `other`, pero el
     usuario debe poder cambiarlo y el payload siempre debe incluirlo.
   - En edición, precargar el valor actual y permitir cambiarlo; enviar
     `payment_method` en el `PATCH`.
   - Enviar `payment_method` en `CreateTransaccionDto` al llamar a
     `POST /transactions`.
   - Mostrar el medio de pago en la tabla/listado/detalle de transacciones con
     su etiqueta legible (no mostrar el valor crudo si se puede evitar).

3. **Revisión de Smart Ingestion / PendingReview**:
   - La transacción extraída ya llega con `payment_method`; mostrar el campo
     precargado y editable.
   - Al confirmar o guardar cambios, enviar `payment_method` por
     `PATCH /transactions/{id}` si el usuario lo modificó.

4. **Otros lugares que creen transacciones**:
   - Revisar cualquier otro flujo del frontend que llame a `POST /transactions`
     o construya un `CreateTransaccionDto` y agregarle `payment_method`.
   - Si hay mocks/fixtures/tests de transacciones, agregarles `payment_method`
     válido.

---

## 2. Cuentas propias vs. comercios/beneficiarios

### 2.1 Cambio de contrato: `/accounts`

- `GET /accounts` devuelve **solo cuentas propias**: `type` es únicamente
  `bank`, `digital_wallet` o `cash`.
- Los comercios (`Éxito`, `Carulla`, `Alkosto`, `Mercado Libre`, `Falabella`,
  `Homecenter`, `Olímpica`, `D1`, `Ara`, etc.) **ya no aparecen** en
  `/accounts`.
- `POST /accounts` con `type: "merchant"` responde `422`.
- `GET /accounts/{id}` de una cuenta que no sea propia responde `404`.

Impacto en el frontend:

- Revisar el tipo de cuenta (`AccountType` en `src/app/models/...` o
  `account.service.ts`): quitar `'merchant'` de los tipos válidos de cuenta propia.
- Revisar etiquetas/íconos/filtros que asumían que una cuenta podía ser un
  comercio y eliminarlos de la UI de cuentas.
- Todos los selectores que usan `/accounts` deben seguir usando `/accounts` y
  asumir que el resultado ya viene filtrado a cuentas propias:
  - **Cuenta Origen** en el formulario de transacción.
  - **Cuenta Destino** en el formulario de transacción (solo para
    transferencias entre cuentas propias).
  - **Cuenta de origen del lote** en la carga masiva.
  - **Cuenta del extracto** en extractos bancarios.
- Si hay algún filtro manual en frontend que descarte cuentas por `type`, debe
  aceptar solo `bank`, `digital_wallet`, `cash`; no debe existir la opción
  `merchant`.

### 2.2 Nuevo catálogo `/payees`

Los comercios/beneficiarios ahora son `Payee` por tenant. Endpoints:

#### `GET /payees?kind=merchant`

Lista los comercios activos del tenant actual. En la primera consulta el backend
siembra automáticamente los comercios base, así que la lista no debería venir
vacía para un tenant nuevo.

Respuesta:

```json
[
  {
    "id": 1,
    "name": "Alkosto",
    "kind": "merchant",
    "is_loan": false,
    "default_category_id": null,
    "default_auto": false,
    "notes": null
  }
]
```

`kind` es opcional. Valores posibles: `person`, `merchant`, `own`.

#### `POST /payees`

Crea un comercio o beneficiario del tenant.

Body:

```json
{
  "name": "Tienda Nueva",
  "kind": "merchant",
  "notes": "Frecuente"
}
```

Campos: `name` obligatorio; `kind` opcional (default `merchant`); `is_loan`,
`default_category_id`, `default_auto`, `notes` opcionales.

Respuesta: `PayeeResponse` (`id`, `name`, `kind`, `is_loan`,
`default_category_id`, `default_auto`, `notes`).

#### `GET /payees/{payee_id}`

Obtiene un beneficiario del tenant. `404` si no existe, está inactivo o es de
otro tenant.

### 2.3 Cambios requeridos en el frontend para comercios

1. **Modelo y servicio de payees** (nuevo, o dentro de `transaccion.service.ts` /
   `account.service.ts` según la organización existente):
   - Interfaz `Payee` / `Comercio` con los campos de la respuesta.
   - Método `listarComercios()` → `GET /payees?kind=merchant`.
   - Método `crearComercio(payload)` → `POST /payees`.
   - Si se necesita, `obtenerPayee(id)` → `GET /payees/{id}`.
   - Mantener el formato de respuesta/errores del `HttpClient` y los
     interceptores existentes.

2. **Formulario de transacción** (`transacciones-page.ts` / `.html`):
   - **Cuenta Destino** debe usar exclusivamente `/accounts` (cuentas propias).
     Su uso principal es transferencias entre cuentas propias.
   - Agregar un campo **“Comercio / Destino”** (o “Comercio destino”) que use
     `GET /payees?kind=merchant` para sugerir comercios existentes.
   - Debe permitir **texto libre** si el comercio no existe en el catálogo.
     Opcionalmente ofrecer un botón/acción para “Crear comercio” con
     `POST /payees` usando el texto ingresado, y seleccionarlo.
   - Al enviar una transacción a un comercio/tercero:
     - enviar `name_destination` con el nombre del comercio (texto libre o
       `payee.name`);
     - enviar `payee_id` cuando el usuario haya elegido/creado un `Payee`;
     - dejar `id_destination_account` en `null` (o no enviarlo).
   - Cuando sea una transferencia entre cuentas propias:
     - enviar `id_destination_account` con la cuenta propia;
     - mantener `name_destination` con el nombre de la cuenta destino;
     - no es necesario enviar `payee_id` (puede ser `null`).
   - Si el usuario elige un comercio del catálogo, actualizar también
     `name_destination` con `payee.name` para mantener consistencia.
   - El selector de **Cuenta Origen** sigue usando `/accounts` y solo cuentas
     propias.

3. **Carga masiva**:
   - El selector de cuenta de origen debe usar `/accounts` (ya vendrá solo con
     cuentas propias).
   - Verificar que no haya listas hardcodeadas de cuentas/comercios ni filtros
     que esperen `type = "merchant"`.

4. **Extractos bancarios**:
   - El selector de cuenta del extracto debe usar `/accounts` (cuentas propias).
   - No debe mostrar comercios.

5. **Pantallas de cuentas**:
   - Si existe una pantalla de administración de cuentas, quitar la opción de
     crear cuentas de tipo comercio.
   - Los comercios deben gestionarse desde `/payees` (o desde el selector de
     comercio en transacciones), no desde cuentas.

---

## 3. Ejemplos de payloads

### Crear transacción manual (gasto en comercio)

```json
{
  "amount": 150.5,
  "date": "2026-06-24T00:00:00",
  "description": "Compra semanal",
  "transaction_type": "expense",
  "payment_method": "debit_card",
  "name_from": "Usuario Ejemplo",
  "name_destination": "Alkosto",
  "id_from_account": 1,
  "payee_id": 3,
  "category_id": 5
}
```

### Crear transacción manual (transferencia entre cuentas propias)

```json
{
  "amount": 200000,
  "date": "2026-06-24T00:00:00",
  "description": "Ahorro Nequi",
  "transaction_type": "transfer",
  "payment_method": "bank_transfer",
  "name_from": "Usuario Ejemplo",
  "name_destination": "Nequi",
  "id_from_account": 1,
  "id_destination_account": 6
}
```

### Actualizar medio de pago / comercio

```json
{
  "payment_method": "credit_card",
  "payee_id": 3,
  "name_destination": "Alkosto"
}
```

### Errores esperados

| Código | Caso |
|---|---|
| `400` | `id_from_account` o `id_destination_account` no es una cuenta propia; `payee_id` no pertenece al tenant |
| `422` | Falta `payment_method` o es inválido; `payment_method` enviado como `null` en `PATCH`; `POST /accounts` con `type = "merchant"` |
| `404` | Cuenta no propia o payee de otro tenant/inexistente |

---

## 4. Lista de verificación (acceptance criteria)

- [ ] El modelo/DTO de transacción incluye `payment_method` y el enum tiene los
      seis valores exactos.
- [ ] El formulario de crear transacción muestra **Medio de pago** como campo
      obligatorio y bloquea el envío si está vacío.
- [ ] `POST /transactions` enviado por el frontend siempre incluye
      `payment_method`.
- [ ] El formulario de edición permite cambiar `payment_method` y lo envía por
      `PATCH`.
- [ ] La UI muestra el medio de pago con etiquetas en español.
- [ ] Los selects de Cuenta Origen, Cuenta Destino, lote y extracto usan solo
      `/accounts` y no muestran comercios.
- [ ] No queda `'merchant'` como tipo válido de cuenta en modelos/formularios
      de cuentas del frontend.
- [ ] Existe un selector/autocomplete de **Comercio / Destino** alimentado por
      `GET /payees?kind=merchant`, con opción de texto libre y envío de
      `payee_id` + `name_destination`.
- [ ] Se puede crear un comercio nuevo con `POST /payees` desde la UI (o al
      menos el flujo permite guardar el texto libre y asociarlo después).
- [ ] Smart Ingestion y revisión de pendientes muestran `payment_method`
      precargado y editable.
- [ ] Tests del frontend actualizados con `payment_method` y sin asumir que
      `/accounts` devuelve comercios.

## 5. Verificación rápida contra el backend

Con el backend levantado y un JWT válido del tenant:

```powershell
# Cuentas propias (no deben aparecer comercios)
Invoke-RestMethod "http://localhost:8000/accounts" -Headers @{ Authorization = "Bearer $env:TOKEN" }

# Comercios del tenant (incluye los base sembrados)
Invoke-RestMethod "http://localhost:8000/payees?kind=merchant" -Headers @{ Authorization = "Bearer $env:TOKEN" }
```

Y un `POST /transactions` sin `payment_method` debe devolver `422`; con
`payment_method: "debit_card"` debe devolver `200` y el campo en la respuesta.
