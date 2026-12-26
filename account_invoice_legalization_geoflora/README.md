# Legalización de FACTURAS — Geoflora

Módulo para Odoo 19. Convierte FACTURAS provisionales en una factura acumulada, con o sin FE, por
cliente, moneda, posición fiscal e Incoterm. Publica y concilia una reversión por
factura y conserva una cuota de cartera por origen.

## Manual para el usuario

- [Manual de usuario (PDF)](docs/Manual_usuario_Geoflora.pdf)
- [Manual de usuario (Markdown)](docs/MANUAL_USUARIO.md)

## Instalación y configuración

1. Incluir este directorio de complementos en `addons_path`, actualizar la lista
   de aplicaciones e instalar **Geoflora - Legalización de FACTURAS**. Requiere
   `sale_geoflora` y `l10n_co_bloodo` con sus dependencias.
2. En **Contabilidad → Configuración → Diarios**, configurar el campo
   **Uso en legalización Geoflora**:

   | Diario | Tipo | Facturación electrónica | Uso |
   |---|---|---|---|
   | FACTURAS | Venta | Desactivada | FACTURAS, reversión y acumulación (sin FE) |
   | Reversión | Venta | Desactivada | Reversión de FACTURAS |
   | FE exportación | Venta | Activada | FE de legalización (exportación) |

   El mismo diario FACTURAS puede registrar originales, reversiones y la nueva
   factura acumulada sin FE. Se propone automáticamente cuando todos los originales
   comparten diario. No genera XML ni envío DIAN, incluso si la compañía tiene
   habilitado el conector. Cada diario debe
   tener las secuencias de factura y nota crédito necesarias. El diario FE debe
   tener resolución, numeración y configuración DIAN válidas en el conector.
3. Configurar moneda de compañía, tasas de cambio, cuentas de cartera conciliables,
   impuestos y sus cuentas de devolución. La reversión debe neutralizar las
   mismas cuentas del original; se bloquea si la configuración produce diferencias.
4. Para la opción electrónica, las facturas deben tener Incoterm y se genera la FE
   con `fe_type = '02'` (exportación). La acumulación sin FE no exige Incoterm.
   Los diarios y todas las facturas de una selección deben pertenecer
   a una misma compañía.
5. Los operadores requieren permisos de **Facturación**. La configuración DIAN
   de pruebas debe mantenerse en ambiente de habilitación.

## Operación

1. En la lista de facturas de cliente, aplicar **FACTURAS pendientes de reversar**.
2. Seleccionar documentos y ejecutar **Acción → Reversar FACTURAS**.
3. Elegir fecha y diario. Se validan todos los documentos antes de comenzar:
   publicados, sin reversión previa, sin pagos ni otros movimientos conciliados,
   misma compañía y fecha permitida.
4. Se crea y publica cada reversión con la TRM original; la factura y su reversión
   quedan conciliados. El estado funcional del original pasa a **Por legalizar**.
   Su estado contable continúa siendo publicado.
5. Aplicar **FACTURAS por legalizar**, seleccionar documentos y ejecutar
   **Acción → Generar factura acumulada**.
6. Indicar fecha, diario y vencimiento. **Según la factura** conserva su fecha
   `invoice_date_due`; **Según el plazo de la factura acumulada** utiliza el vencimiento calculado
   del plazo seleccionado. Esta entrega mantiene exactamente una cuota por origen;
   si hay varios vencimientos se toma el último, sin expandirlos en subcuotas.
7. La factura acumulada se crea **en borrador**, con todas las líneas de producto sin agrupar,
   sus descuentos, impuestos, unidad, analítica y relación con pedidos. Cada cuota
   mantiene la historia de la factura y su referencia WebFlor.
8. En el diario no electrónico, **Publicar factura acumulada** publica el asiento
   sin generar ni enviar FE. Si no se marca, revisar y publicar el borrador después.
   En el diario electrónico, la opción **Publicar y enviar a la DIAN**, desmarcada por
   defecto, usa el envío del conector existente. Si se creó en borrador, queda
   marcado el envío diferido; publicar y usar después la acción de envío del conector.

Las facturas quedan asociadas desde que se crea la factura acumulada en borrador, para impedir una
segunda acumulación. **Factura acumulada generada** significa que existe el vínculo; no significa
aceptación DIAN. Consultar la respuesta electrónica en la pestaña del conector.
Entre la reversión y la publicación de la factura acumulada existe un pendiente de legalización:
el borrador todavía no reconoce cartera contable.

## Trazabilidad y controles

- En **Otra información → Legalización FACTURAS**: reversión, factura acumulada destino y FACTURAS
  de origen, con navegación hacia los documentos.
- En los apuntes: columna opcional **Facturas de origen** para cada cuota.
- Filtros: pendientes de reversar, por legalizar, reversiones y facturas acumuladas de legalización.
- Las facturas reversadas y sus reversiones no se pueden restablecer a borrador,
  cancelar, volver a reversar ni desconciliar mediante la operación estándar.
- El bloqueo de registros y la relación de origen impiden acumular dos veces una
  selección. Una restricción SQL impide dos reversiones de legalización del mismo origen.
- Las cuotas no se fusionan cuando comparten vencimiento. Se ajusta el redondeo
  en la última cuota; una discrepancia superior a la unidad de redondeo de la moneda
  entre la FE y la suma de sus FACTURAS bloquea la operación/publicación.
- La factura acumulada utiliza su tasa propia. En el modo electrónico, para la conversión se toma la TRM de
  la FE, a dos decimales como en el conector, sin promediar las tasas implícitas de
  productos. Se verifica que el total de cartera en moneda de compañía coincida
  con la conversión del total a esa tasa.

La recuperación especial de FE rechazada y la selección de cuota en el registro
de pagos quedan para otra etapa, según el alcance acordado. No se modifica el
proceso estándar del conector para esos casos. Tampoco se retira WebFlor.

## Pruebas

Ejecutar en una base de pruebas con la configuración del entorno:

```bash
odoo-bin -c /ruta/pruebas.conf -d BASE_PRUEBAS \
  -u account_invoice_legalization_geoflora \
  --test-enable --test-tags /account_invoice_legalization_geoflora --stop-after-init
```

Las pruebas verifican reversión y conciliación, cuotas con vencimiento idéntico,
tasas históricas frente a tasa FE, USD y COP, impuestos, detalle y analítica,
cantidad neta del pedido, bloqueo por pago parcial, períodos bloqueados,
agrupación por cliente, ejecución repetida y protección de documentos.
Las pruebas del envío sustituyen el transporte DIAN; no transmiten documentos reales.

Antes de usarlo en operación, ejecutar el periodo completo del cliente en su
ambiente de pruebas y contrastar el XML generado y la respuesta DIAN con la
contabilidad. La instalación local aislada no sustituye esa validación de datos.

## Compatibilidad de datos

Los identificadores técnicos `is_legalization_fe`, `fe_legalizacion_id` y los métodos
existentes se conservan para no romper enlaces de documentos anteriores. El campo
`legalization_document_type` distingue la acumulación interna de la FE de exportación;
los documentos preexistentes mantienen el modo electrónico. Una acumulación interna
no se ofrece como provisional para una nueva reversión. El diario no electrónico
puede seleccionarse también cuando los originales se reversaron en otro diario autorizado.

## Corrección de conversión de FE — 19.0.1.1.1

Al acumular documentos en moneda extranjera con impuestos, Odoo puede convertir
bases e impuestos sin redondear en moneda extranjera. La suma resultante en COP
puede diferir de la conversión del total redondeado en USD que utiliza la FE.

La acumulación electrónica alinea los saldos de productos e impuestos con sus
importes en moneda extranjera y la TRM enviada al conector. Distribuye el residuo
contable en la última línea de producto y el residuo de cartera en la última cuota.
No cambia cantidades, precios, impuestos aplicados ni importes en USD. La operación
se ejecuta al crear la FE y antes de publicarla, también si se modificó la tasa del
borrador. Conserva las verificaciones de balance y de total contra los originales;
las diferencias fuera del margen calculado de conversión/redondeo se bloquean.

Si se produjo el error de conversión al generar la acumulada, actualizar el módulo
y volver a seleccionar las originales **Por legalizar**. No repetir sus reversiones.
Si ya existe una acumulada en borrador, revisar y publicar ese mismo documento.
La corrección no modifica facturas publicadas ni el flujo interno sin FE.

## Acciones separadas por tipo de acumulación

- **Generar FE acumulada**: solo diarios activos de ventas, electrónicos, de la compañía y con uso FE de legalización. No propone el diario INVOICE.
- **Generar acumulada interna (sin FE)**: conserva el flujo del mismo diario no electrónico.

La selección se valida también al ejecutar el asistente. Esta entrega requiere actualizar el módulo por el nuevo campo del asistente y las acciones/vistas XML, sin cambiar la versión del manifest.

## Estado de cuenta del cliente: ocultar originales compensadas

El Estado de cuenta del cliente omite las líneas completamente conciliadas de
FACTURAS originales y reversiones realizadas por este módulo cuando su conciliación
ya es efectiva a la fecha de corte. Las cuotas pendientes de la acumulada permanecen
visibles. No se eliminan asientos ni se alteran conciliaciones.

El filtro se aplica a consultas, saldos iniciales, totales y exportaciones del mismo
reporte. Los cortes anteriores a la conciliación conservan la deuda histórica y el
Libro mayor de empresa/cliente y los demás reportes mantienen su comportamiento.
Las facturas pagadas ajenas a este proceso no se ocultan por este ajuste.

El motor Enterprise `account_reports` es opcional: la extensión usa el modelo base
`account.report` y actúa únicamente cuando existe el reporte Estado de cuenta del
cliente. Este ajuste agrega lógica Python, sin campos ni vistas nuevas y sin cambio
de versión del manifest; se necesita cargar el código mediante reinicio/despliegue.

## Reversiones con redondeo histórico de impuestos

Cuando Odoo recalcula impuestos de una nota crédito con otra fecha, puede cambiar
el saldo en moneda de compañía aun conservando la TRM original. La legalización
restaura los importes históricos por cuenta, moneda, tipo de línea e impuesto,
con signo inverso. Solo ajusta diferencias dentro del margen de conversión y
redondeo; se mantienen bloqueadas las diferencias materiales y los cambios de
cuenta/impuesto de devolución. No modifica las facturas originales ni aplica este
ajuste a notas crédito ajenas a la acción Reversar FACTURAS.

Este cambio es de lógica Python: requiere despliegue/reinicio, no añade campos ni
vistas y no cambia la versión del manifest.

### Fecha Invoice WebFlor y notas crédito

En la orden de venta, pestaña WebFlor, diligencie **Fecha Invoice WebFlor**
con la fecha real del despacho. Es un campo de fecha; su presentación en el
formulario sigue el idioma del usuario. Las etiquetas de cartera muestran
siempre `Fecha WF: DD/MM/YYYY`. Si una factura reúne varias órdenes con
fechas distintas, conserva todas las fechas, sin escoger una arbitrariamente.

La fecha se transfiere mientras la factura está en borrador. Las cuotas de la
acumulada conservan la información de su factura de origen. Las notas crédito
incluyen la orden, el INVOICE de origen, el número WebFlor y su fecha; en notas
parciales de acumuladas se utilizan las líneas de venta que permanecen en la nota
para identificar los orígenes. Sin enlaces de venta se conserva la referencia
a todos los orígenes, sin inferir una asignación por importe.

Esta información aparece en los informes que muestran la etiqueta del apunte.
No cambia la fecha contable, el vencimiento ni los rangos de antigüedad del
informe. No se inventan fechas para documentos anteriores ni se reescriben
apuntes publicados de forma masiva.

Despliegue: actualizar **sale_geoflora** y
**account_invoice_legalization_geoflora** para crear el campo y cargar la vista.
Las versiones de los manifest permanecen sin cambios.
