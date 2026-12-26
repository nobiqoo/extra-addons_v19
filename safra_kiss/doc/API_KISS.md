# API Odoo 19 ↔ KISS (corte) — guía para el equipo del ERPConnector

**Módulo:** `safra_kiss` (Odoo 19). **Escenario:** Odoo lleva el pedido, la OP, la planta, la calidad, el despacho y la factura. KISS se queda con la optimización y la ejecución del corte.

## 1. Conexión

| | |
|---|---|
| Base URL | `https://<odoo>` (Odoo.sh) |
| Métodos de negocio | `POST /json/2/safra.kiss.api/<metodo>` (API JSON-2 nativa de Odoo 19, documentada en `/doc`) |
| Pedidos (contrato SIRIUS) | `POST /kiss/order/OrderList` con `{"DocNum": [..]}`. Reemplaza `url.sirius` del Orchestrator |
| Salud | `GET /kiss/health` |
| Autenticación | `Authorization: Bearer <API key>` del usuario técnico (grupo *Integración KISS / API*) |
| Formato | `Content-Type: application/json`. El cuerpo lleva los parámetros del método por nombre |

**Códigos de respuesta**

| Código | Significado | Qué hace KISS |
|---|---|---|
| 200 | OK. El cuerpo es el resultado del método | Registrar en TransactionLog |
| 401 | API key inválida o vencida | Alertar a Sistemas (no reintentar) |
| 422 | Error de negocio. `message` empieza por el código: `LOT_NO_STOCK`, `LOT_NOT_FOUND`, `MO_DONE`, `NOT_FOUND`, `VALIDATION`, `AUTH` | **No reintentar**: corregir el dato. Equivale a los -5002 / -1029 / -10 de SAP |
| 5xx / timeout | Odoo no disponible | Encolar en `pendingRequestQueue` (15 / 30 / 60 s → deadQueue) |

**Idempotencia.**
- Toda escritura recibe `request_id`; usar el `U_WUID` / `historicalId` de KISS.
- Si llega dos veces, Odoo devuelve **la misma respuesta** sin repetir el movimiento.
- Cada llamada queda en *Fabricación › Integración KISS › Bitácora*.

**Identificadores**

| Campo | Qué es |
|---|---|
| `DocNum` / `DocEntry` del pedido | `id` del `sale.order` |
| `AbsoluteEntry` / `docentry` de la OF | `id` de la `mrp.production` |
| `U_TipoCorte` | Código único de la pieza (`TE-…`, `TU-…`). Úsenlo como `tipo_corte` al informar consumo |
| Bodegas | Código SAP actual (`10001`, `10004`, `10013-1`…), configurado en cada ubicación de Odoo (campo *Código de bodega SAP / KISS*). Ver «Bodegas y máquinas» |
| Artículos | `ItemCode` = referencia interna |

## 2. Equivalencia con lo que hoy hace KISS contra SAP / SIRIUS

| Hoy (KISS) | Ahora (Odoo) |
|---|---|
| SQL `ORDR+RDR1+OWOR+IntegratedIntoKISS` (ordersSync) | `ordenes_pendientes` |
| `POST {URL_SIRIUS}/order/OrderList` | `POST /kiss/order/OrderList` (mismo contrato) |
| `INSERT IntegratedIntoKISS` | `marcar_integrada` / `reintegrar` |
| SQL `OITM` (21:40) | `articulos` |
| SQL `OIBT/OBTN/OBTQ` | `lotes` |
| SQL `OITW`, `ViewLotesDisponiblesInsumos` | `stock` |
| `@SAFR_RETAZOS_CONFIG` | `config_corte` |
| `InventoryTransferRequests` | `solicitar_traslado` (el bodeguero lo ejecuta en Odoo; Odoo avisa a KISS con `PATCH /logistics/material`) |
| `PATCH ProductionOrders` + `InventoryGenExits` BaseType 202 | `emitir_produccion` |
| `PUT ProductionOrders` (sustitución de tela) | `actualizar_componentes` |
| `InventoryGenExits` sin base (final de rollo, defecto) | `salida_manual` |
| `InventoryGenEntries` + `UPDATE OBTN` (retazo BR / PBR) | `entrada` |
| Avance de etapa CUTTING / PROFILING (nuevo) | `avance_etapa` → OT de corte en Odoo |

## 3. Métodos

### ordenes_pendientes
`POST /json/2/safra.kiss.api/ordenes_pendientes`
```json
{"dias_atras": 15, "limite": 500}
```
→ `[23, 24, 31]`: DocNum de los pedidos con OP pendientes de integrar (entrega desde hace N días o sin fecha).

### OrderList
`POST /kiss/order/OrderList`
```json
{"DocNum": [23]}
```
Devuelve `OrderDTO[]` con el mismo contrato de SIRIUS: `OrderDTO`, `DocumentLines[]` (campos `U_*`), `productionOrder` y `ProductionOrderLines[]`. Solo trae piezas de corte, con `U_Ancho`, `U_Alto`, `U_TipoCorte`, `U_GrupoProd`, `Warehouse`, `PlannedQuantity` e `IssuedQuantity`. Los campos `U_*` de la persiana salen del cotizador; el mapeo se ajusta por campo en *safra.field › Campo U_ en KISS*.
- `Warehouse` es la bodega de origen de la pieza en la OF, con las reglas de bodega de CORE: tela `10001`, perfilería y tubos `10013-8` (en Odoo la da el campo general de la fórmula de LdM). KISS emite el corte desde la bodega donde corta (`10013-1`, `10013-2`, `10013-11`, `10008`), como hoy.
- `U_GrupoProd` es el *Código KISS / SAP* del grupo de producción del artículo (`06` tela, `01` perfilería, `04` tubos). Si la opción no tiene código, viaja su nombre: hay que llenarlo en cada grupo.
- Van como pieza de corte la tela, la cenefa en tela, el tubo, el perfil (incluida la platina de peso del Sheer Deluxe Nuevo, que se corta en PANEL M2) y el cabezal. Los accesorios, como la varilla interna, salen de la estación del sistema y no viajan a KISS.

Ejemplo de pieza:
```json
{"LineNumber": 105, "ItemNo": "I0504063", "Warehouse": "10001", "PlannedQuantity": 3.94, "IssuedQuantity": 0.0,
 "U_Ancho": 1.15, "U_Alto": 1.97, "U_Cantidad": 1.0, "U_TipoCorte": "TE-23-23-1", "U_GrupoProd": "06",
 "ProductionOrderIssueType": "im_Manual", "DocumentAbsoluteEntry": 22, "DocEntryOrder": "23"}
```

### marcar_integrada / reintegrar
```json
{"docnums": [23], "request_id": "int-23"}
```
→ `{"ok": true, "ops": ["WH/MO/00022"]}`. `reintegrar` recibe `{"docnum": 23, "request_id": "..."}`.

### articulos
```json
{"prefijo": "I", "desde": "2026-12-01 00:00:00"}
```
→ `[{"ItemCode": "I0504063", "ItemName": "...", "U_ModoCorte": "Matic", "U_AnchoTela": 2.5, "U_GrupoProd": "06", "validFor": "Y", "ManBtchNum": "Y", "U_Atravesado": "2", "UomCode": "m", "AvgPrice": 12500.0}]`

### lotes
```json
{"item_code": "I0504063", "bodega": "10004", "solo_disponibles": true}
```
→ `[{"ItemCode": "I0504063", "BatchNum": "R-55871", "WhsCode": "10004", "Quantity": 26.0, "OnHand": 30.0, "Reserved": 4.0, "U_HBT_Ancho": 2.5, "U_HBT_Alto": 0.0, "U_HBT_Ubicacion": "E-01", "EsRetazo": false, "LoteOrigen": "", "Defecto": false}]`

### stock
```json
{"item_codes": ["I0504063"], "bodegas": ["10004"]}
```
→ `[{"ItemCode": "I0504063", "WhsCode": "10004", "OnHand": 30.0, "IsCommited": 4.0, "AvgPrice": 12500.0}]`

### config_corte
`{}` → `[{"Referencia": "SCR5", "MinRetazoAncho": 0.5, "MinRetazoAlto": 0.4, "MinFinalRollo": 1.0, "Atravesable": "si"}]`

### solicitar_traslado
```json
{"origen": "10004", "destino": "10013-1", "maquina": "ROLLER M1", "estante": "E-01", "request_id": "WUID-7741",
 "lineas": [{"item_code": "I0504063", "cantidad": 30, "lote": "R-55871"}]}
```
→ `{"ok": true, "picking_id": 6, "picking": "WH/INT/00006", "estado": "assigned"}`
- Si viene `lote`, reserva **solo ese rollo** (lo que tenga libre) y no lo completa con otros rollos; el bodeguero puede sustituirlo al escanear.
- Las piezas de corte de las OP no se reservan automáticamente en Odoo: el rollo lo elige KISS.
- Al validarlo, Odoo llama a KISS: `PATCH /logistics/material?nameOfMachine=ROLLER M1&batchNum=R-55871&shelfName=E-01`.
- `maquina` es opcional si la ubicación destino tiene una sola máquina (campo *Máquina KISS*: MATIC en `10013-2`, VERTICAL M7 en `10013-11`). En `10013-1` hay varias: KISS debe mandarla.
- **Cambio en KISS:** con Odoo como ERP, ese endpoint no debe volver a registrar el traslado en el ERP.

### emitir_produccion
```json
{"docentry": 22, "etapa": "CUTTING", "request_id": "CUT-8f2c1e",
 "lineas": [{"tipo_corte": "TE-23-23-1", "lote": "R-55871", "cantidad": 4.04, "bodega": "10013-1"}]}
```
→ `{"ok": true, "op": "WH/MO/00022", "lineas": [{"move_line_id": 37, "tipo_corte": "TE-23-23-1", "consumido": 4.04, "planeado": 3.94}]}`
- Consume con el lote real y reemplaza la reserva automática.
- Si el lote no tiene metros, responde 422 `LOT_NO_STOCK`.

### actualizar_componentes
```json
{"docentry": 22, "request_id": "SUS-1", "lineas": [{"tipo_corte": "TE-23-23-1", "nuevo_item_code": "I0504064"}]}
```

### salida_manual
```json
{"concepto": "25", "docentry": 22, "request_id": "EXIT-1",
 "lineas": [{"item_code": "I0504063", "bodega": "10013-1", "lote": "R-55871", "cantidad": 0.35}]}
```
→ Crea un `stock.scrap`.

### entrada
```json
{"tipo": "retazo", "request_id": "WUID-7742",
 "lineas": [{"item_code": "I0504063", "bodega": "10008", "lote": "BR-55871-1", "lote_origen": "R-55871",
             "cantidad": 1.1, "ancho": 2.5, "alto": 1.1}]}
```
- `tipo`: `retazo` (BR de tela), `pbr` (barra de perfil) o `final` (final de rollo).
- Crea el lote con dimensiones y lo ingresa al inventario.

### avance_etapa
```json
{"docentry": 22, "etapa": "CUTTING", "terminado": true, "empleado": "EMP-014", "maquina": "ROLLER M1",
 "inicio": "2026-12-08T08:00:00", "fin": "2026-12-08T08:12:00", "request_id": "AV-1"}
```
- `etapa`: `CUTTING` (corte de tela) o `PROFILING` (perfilería).
- Registra el tiempo en la OT de la etapa y, con `terminado=true`, la termina. La máquina queda en la descripción del tiempo; la OT es la de la operación de la etapa, no una por máquina.
- Al terminar las dos OT de corte, la OP queda en estado KISS «cortada» y Planta habilita costura o ensamble.

## 4. Bodegas y máquinas

Las ubicaciones de Odoo llevan el código de bodega de SAP. Las que usa el flujo de persianas:

| Bodega | Uso | Máquinas KISS |
|---|---|---|
| `10001` PRINCIPAL TELAS | Bodega de la tela en la OF | — |
| `10004` ALMACEN TELAS MANUAL | Rollos listos para cortar (origen de los traslados) | — |
| `10005` CORTE MAQUINA TELAS | Fin de rollo | — |
| `10008` RETAZOS PRODUCCION / `10009` BODEGA RETAZOS | Retazo recién cortado / guardado | — |
| `10013-1` 1 PROD CORTE MANUAL | Corte manual de tela | ROLLER M1, ROLLER M2, KOREANA M3, KOREANA M4, KOREANA M6, VINTAGE M8 |
| `10013-2` 2 PLANTA PRODUCCION 2 | Corte automático (screen, blackout, trasluz) | MATIC |
| `10013-11` VERTICALES | Verticales; accesorios de Vertical, Hannas y Vintage | VERTICAL M7 |
| `10013-8` PERFILERIA | Perfiles, tubos y platina | TOPE AUTOMATICO M1, PANEL M2, PISTONES CHINA M3, STRONG BULL |
| `10013-4` / `-5` / `-6` / `-7` / `-15` | Accesorios por sistema (Enrollable / Sheer / Premium y 2en1 / Panel y Romanas / motorizadas) | — |
| `10013-10` EMPAQUE | Empaque | — |
| `10014` DESPACHOS | Recibo del producto terminado | — |

El recibo de producción a `10014` se configura en Odoo como ubicación destino del tipo de operación de fabricación.

## 5. Ejemplo con curl
```bash
curl -s https://<odoo>/json/2/safra.kiss.api/emitir_produccion \
  -H "Authorization: Bearer $ODOO_API_KEY" -H "Content-Type: application/json" \
  -d '{"docentry":22,"etapa":"CUTTING","request_id":"CUT-1","lineas":[{"tipo_corte":"TE-23-23-1","lote":"R-55871","cantidad":4.04,"bodega":"10013-1"}]}'
```

## 6. Configuración del lado de KISS (variables)

| Variable | Valor |
|---|---|
| `URL_SIRIUS` (Orchestrator) | `https://<odoo>/kiss` (el Orchestrator agrega `/order/OrderList`) + header `Authorization: Bearer` |
| `ODOO_URL`, `ODOO_API_KEY` (ERPConnector-Odoo) | URL de Odoo y API key del usuario técnico |
| Cola de reintentos | Sin cambios; tratar 422 como definitivo |
