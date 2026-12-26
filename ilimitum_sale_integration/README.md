# Ilimitum - Integración de Clientes y Órdenes de Venta (POS)

Integración REST inbound: el sistema propio de Ilimitum (donde se venden licencias
de conducción, ARL, porte de armas y exámenes médicos de conducción — línea de
negocio "Salud y Movilidad", con datos de paciente en **SOFÍA** y tarifas
liquidadas en **SINCRO**) crea y actualiza clientes en Odoo, y crea Órdenes de
Venta pendientes de recaudo para que un cajero las cobre desde el Punto de Venta.

Odoo nunca llama a Ilimitum/SOFÍA/SINCRO — todo el tráfico es inbound.

## Flujo de negocio

```mermaid
flowchart LR
    A[Sistema Ilimitum] -->|1\. Crea/actualiza cliente| B["POST /customers"]
    A -->|2\. Crea orden de venta| C["POST /sales-orders"]
    C --> D[sale.order en borrador\npos_config_id = Punto de Venta]
    D -->|3\. Cajero abre sesión de POS\ny usa el botón 'Sales Orders'| E[Punto de Venta]
    E -->|4\. Cobra la orden - settle| F[pos.order state=paid\nvinculado por sale_order_line_id]
    F -->|5\. Ilimitum consulta estado| G["GET /sales-orders/{external_reference}"]
    G -->|order_status: paid| A
```

Pasos 3 y 4 los ejecuta el cajero **dentro del Punto de Venta**, usando
funcionalidad que ya existía antes de este módulo (ver
[¿Cómo llega la orden al cajero?](#cómo-llega-la-orden-al-cajero) más abajo).
Este módulo solo construye los pasos 1, 2 y 5.

## Autenticación

Header HTTP en cada solicitud:

```
X-API-Key: <clave configurada en la compañía>
```

La clave se genera desde **Ajustes → Compañías → [compañía] → pestaña
"Integración Ilimitum" → Generar nueva API Key** (campo `res.company.ilimitum_api_key`,
ver [`models/res_company.py`](models/res_company.py)).

La clave determina la compañía de la solicitud. El `point_of_sale` enviado en
una orden debe pertenecer a esa misma compañía, o la solicitud se rechaza
(`422`) — evita que la clave de una compañía cree órdenes en el Punto de Venta
de otra.

**Nota para pruebas desde un navegador**: el header `X-API-Key` también se
acepta como query string (`?api_key=...`). Esto existe únicamente porque un
header HTTP personalizado dispara un preflight CORS que Odoo rechaza (ver
`odoo/http.py`, la lista de `Access-Control-Allow-Headers` es fija y no
incluye headers custom), lo que rompe cualquier consola de pruebas basada en
`fetch()` desde el navegador. El sistema real de Ilimitum llama
servidor-a-servidor y no le afecta CORS — debe seguir usando el header
documentado. **No usar el query string en producción**: una URL con la clave
queda expuesta en logs de acceso y de proxies.

## Endpoint 1 — Crear/actualizar cliente

`POST /api/v1/ilimitum/customers`

Identifica al cliente de forma única por **tipo + número de documento**
(`identification_type` + `identification_number`), nunca por nombre o correo.

| Campo | Obligatorio | Notas |
|---|---|---|
| `identification_type` | Sí | `cedula_ciudadania`, `cedula_extranjeria`, `pasaporte`, `nit` |
| `identification_number` | Sí | Se normaliza quitando puntos/espacios/guiones |
| `customer_type` | Sí | `natural_person` o `company` |
| `verification_digit` | Solo si `identification_type=nit` | Validado contra el algoritmo DIAN (mod 11) — se rechaza si no coincide |
| `full_name` / `legal_name` | Solo si el cliente no existe | Persona natural / empresa |
| `email`, `phone` | No | |
| `address` | No | Objeto `{street, city, state, country}`; `country` es código ISO-2 |
| `external_reference` | No | Se guarda en `res.partner.ilimitum_external_reference` para trazabilidad |

**Comportamiento**: si ya existe un contacto con ese tipo+número, se
**actualiza** (solo los campos presentes en el payload — un campo ausente
nunca borra un valor existente); si no existe, se **crea**. Nunca se generan
duplicados para la misma llave.

Ver [`models/res_partner.py`](models/res_partner.py) →
`_ilimitum_find_or_create_partner()`.

Respuesta: `201` (`action: created`) o `200` (`action: updated`).

## Endpoint 2 — Crear Orden de Venta

`POST /api/v1/ilimitum/sales-orders`

| Campo | Obligatorio | Notas |
|---|---|---|
| `external_reference` | Sí | Idempotencia — ver abajo |
| `order_date` | Sí | `YYYY-MM-DD` |
| `point_of_sale` | Sí | Id del `pos.config` destino; define la compañía de la orden |
| `customer.identification_type` / `.identification_number` | Sí | El cliente **debe existir ya** (no se crea aquí) |
| `notes` | No | → `sale.order.note` |
| `lines[].product_code` | Sí, si no se envía `product_id` | → `product.product.default_code` |
| `lines[].product_id` | Sí, si no se envía `product_code` | → `product.product.id` (entero). Si se envían ambos, manda `product_id` y `product_code` debe coincidir con el `default_code` de ese producto, o se responde `202` |
| `lines[].quantity` | Sí | |
| `lines[].unit_price` | No | Si no viene, se usa el precio de lista del producto; si viene, se respeta tal cual |
| `lines[].discount` | No | Porcentaje, campo estándar `sale.order.line.discount` |
| `lines[].analytic_distribution` | No | Lista de `{analytic_account_id \| analytic_account_code, percentage}` → `sale.order.line.analytic_distribution`. La cuenta se identifica por id (`account.analytic.account.id`) o por código (`code`); si llegan ambos, manda el id y el código debe coincidir. `percentage` > 0 y ≤ 100. La cuenta debe ser de la compañía de la orden o sin compañía. Si no se envía, Odoo aplica la distribución por defecto (reglas analíticas) |

**Idempotencia**: si `external_reference` ya existe, la respuesta es `200`
con los datos de **esa misma orden** — no se crea una segunda ni se
considera un error. Distinto al patrón típico de "409/422 en duplicado" de
otras integraciones de este repo (SGFA): aquí el contrato ya acordado con el
cliente pide devolver la orden existente.

**Precio sin recomputar** (el detalle técnico no trivial): cuando llega
`unit_price`, la línea se crea fijando también
`technical_price_unit: -1.0` (un valor que nunca coincide con una tarifa
real). `sale.order.line._compute_price_unit` en Odoo 19 solo recalcula el
precio cuando `price_unit == technical_price_unit`; al forzarlos distintos
desde el alta, el precio queda "pineado" y sobrevive a ediciones posteriores
de la orden. Si no llega `unit_price`, ninguno de los dos campos se
establece y Odoo calcula el precio de lista normalmente.

Ver [`controllers/ilimitum_integration.py`](controllers/ilimitum_integration.py)
→ `create_sales_order()`.

Respuesta: `201` (orden nueva) o `200` (reintento idempotente).

**Errores de validación (`422`)**: la respuesta incluye `code_error` (texto)
para que Ilimitum identifique el caso sin interpretar el mensaje. La lista
`errors` sigue trayendo **todos** los errores encontrados; `code_error` reporta
uno solo, el de mayor prioridad presente:

| Prioridad | `code_error` | Caso |
|---|---|---|
| 1 | `"201"` | El cliente (`customer`) no existe en Odoo |
| 2 | `"202"` | Algún producto de `lines[]` no existe (por `product_id` o `product_code`), o ambos se envían y no corresponden al mismo producto |
| 3 | `"203"` | `point_of_sale` no existe o no pertenece a la compañía de la API Key |
| 4 | `"204"` | Alguna cuenta de `lines[].analytic_distribution` no existe (por id o código), o ambos se envían y no corresponden a la misma cuenta |
| — | `"200"` | Cualquier otro error de validación (campos obligatorios, formatos, tipo de documento) |

Ejemplo de línea con distribución analítica (60 % / 40 %):

```json
{
  "product_code": "15614",
  "quantity": 1,
  "unit_price": 257000,
  "analytic_distribution": [
    {"analytic_account_code": "PEREIRA", "percentage": 60},
    {"analytic_account_id": 12, "percentage": 40}
  ]
}
```

Si el `point_of_sale` es inválido no se validan los productos (se buscan dentro
de la compañía del Punto de Venta), así que en ese caso no aparece `202`.

```json
{
  "status": "error",
  "code_error": "201",
  "message": "Se encontraron errores de validación. No se creó la orden.",
  "errors": [
    "No existe un cliente con identificación '1087654321'. Cree el cliente antes de enviar la orden."
  ]
}
```

## Endpoint 3 — Consultar estado de una orden

`GET /api/v1/ilimitum/sales-orders/<external_reference>`

Pensado para *polling*: el cobro en el Punto de Venta puede tardar minutos u
horas, así que Ilimitum consulta este endpoint en vez de esperar una
notificación activa de Odoo.

`order_status` se calcula así:
- `cancelled` si la orden de venta está cancelada.
- `paid` si existe un `pos.order.line` cuyo `sale_order_line_id` apunta a
  alguna línea de esta orden, y el `pos.order` asociado está en estado
  `paid` o `done`.
- `pending_payment` en cualquier otro caso.

Si no existe una orden con ese `external_reference`, o existe pero
pertenece a una compañía distinta a la de la API key usada, responde `404`
(no se distingue un caso del otro, para no confirmar la existencia de datos
de otra compañía).

## ¿Cómo llega la orden al cajero?

Este módulo **no** agrega nada a la interfaz del Punto de Venta — reutiliza
lo que ya existe:

1. `pos_sale` (core de Odoo) ya sabe cargar una `sale.order` dentro de una
   sesión de POS y "settle-arla" (crear las líneas de `pos.order`
   correspondientes, vinculadas a la línea de origen vía
   `sale_order_line_id`).
2. `pos_mandate_ilimitum` ya agrega el campo `sale.order.pos_config_id` y un
   botón **"Sales Orders"** en el navbar del POS que busca órdenes con ese
   `pos_config_id` igual al de la sesión activa.

Este módulo solo necesita poblar `pos_config_id` al crear la orden (con el
`point_of_sale` recibido) para que el botón la encuentre — de ahí la
dependencia de `pos_mandate_ilimitum` en el manifest.

## Dependencias

`sale`, `point_of_sale`, `pos_sale`, `pos_mandate_ilimitum`, `l10n_co`,
`l10n_co_data_bloodo` (algoritmo de dígito de verificación del NIT,
reutilizado desde `res.partner._get_verification_code()`).

## Historial

Este módulo reemplaza a un `sofia_sale_integration` construido inicialmente
a partir de una HU más angosta (solo exámenes de conducción, tarifa siempre
obligatoria, sin Punto de Venta). Se confirmó que SOFÍA/SINCRO y "el sistema
propio de Ilimitum" son el mismo sistema externo, así que ese módulo se
retiró en favor de este, que cubre el contrato completo ya compartido con el
cliente (`integracion_pos_clientes_ordenes.md`).

## Pendiente de confirmar con el cliente

- Códigos exactos que Ilimitum enviará en `identification_type` (hoy:
  `cedula_ciudadania`, `cedula_extranjeria`, `pasaporte`, `nit`).
- Si algún producto vendido por esta integración (p. ej. examen médico de
  conducción) ya está marcado `mandate_invoicing=True` en
  `pos_mandate_ilimitum` — de ser así, hace falta además poblar
  `sale.order.line.partner_id` por línea, o el cajero quedará bloqueado al
  cobrar.
- Si la orden debe crearse confirmada (`state='sale'`) en vez de borrador.
