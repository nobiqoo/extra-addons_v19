# Manual de usuario · Legalización de FACTURAS

GEOFLORA · Odoo 19 · Módulo 19.0.1.1.0 · 5 de noviembre de 2026

## 1. Qué permite hacer

Reversar varias FACTURAS provisionales y reunirlas en una nueva factura acumulada. La nueva factura conserva una cuota de cartera por cada documento original.

En el flujo del mismo diario, los tres documentos usan **INVOICE (USD)**: factura original, reversión y factura acumulada. **No se genera XML ni se envía una FE a la DIAN.** La acumulación interna no equivale a una factura electrónica validada por la DIAN.

El módulo también admite el flujo con un diario electrónico de exportación. Ese flujo se explica al final de este manual.

**Recorrido:** seleccionar FACTURAS → reversar y conciliar → seleccionar las originales Por legalizar → generar factura acumulada → revisar y publicar.

## 2. Preparación

1. Ingrese a Odoo con permisos de Facturación y seleccione la compañía **GEOFLORA SAS**.
2. Abra **Contabilidad → Configuración → Diarios** y consulte **INVOICE (USD)**.
3. Compruebe que el tipo sea **Ventas** y que **Fac. electrónica** esté desmarcada.
4. En **Uso en legalización Geoflora**, seleccione **FACTURAS, reversión y acumulación (sin FE)** y guarde.

El diario debe tener sus secuencias de factura y nota crédito configuradas. En la base local geoflora, el diario INVOICE (USD) ya quedó habilitado para este flujo.

Esta configuración habilita documentos existentes y nuevos; no reversa ni acumula documentos automáticamente. Si una factura antigua ya fue legalizada manualmente fuera de este módulo, revise esa relación antes de seleccionarla: el módulo no identifica automáticamente ese antecedente.

---

## 3. Seleccionar y reversar las FACTURAS

1. Abra **Contabilidad → Clientes → Facturas** en vista de lista.
2. Aplique el filtro **FACTURAS pendientes de reversar**. Puede filtrar además por diario, cliente o fecha del corte.
3. Seleccione las FACTURAS originales que desea procesar.
4. En **Acciones**, elija **Reversar FACTURAS**.
5. Indique la **Fecha de reversión** y el **Diario de reversión**. Para el flujo de un solo diario, utilice **INVOICE (USD)**.
6. Confirme con **Reversar FACTURAS**.

Cuando las originales comparten diario, el asistente lo propone automáticamente. Si seleccionó documentos de varios diarios, revise el diario elegido antes de confirmar.

### Condiciones para continuar

Las FACTURAS deben estar publicadas, pertenecer a la misma compañía y a un diario provisional habilitado. No pueden tener pagos ni otros movimientos conciliados, reversiones previas ni una acumulación ya vinculada. La fecha debe estar en un periodo permitido.

### Resultado de la reversión

Se publica una reversión por FACTURA, conservando su TRM original. El sistema concilia la cartera de cada original con su reversión; ambas quedan con saldo pendiente cero. El ingreso provisional también se compensa con la reversión.

La factura original queda en estado de legalización **Por legalizar** y mantiene su estado contable publicado. No debe confundirse saldo cero por reversión con un cobro recibido del cliente.

Las originales reversadas y sus reversiones quedan protegidas: no se pueden restablecer a borrador, cancelar, volver a reversar ni desconciliar mediante las operaciones estándar.

---

## 4. Generar la nueva factura en el mismo diario

1. Regrese a la lista de facturas de cliente.
2. Aplique **FACTURAS por legalizar** y seleccione las FACTURAS originales; no seleccione las notas de reversión.
3. Abra **Acciones → Generar acumulada interna (sin FE)**.
4. Complete la **Fecha de factura**.
5. En **Diario de la factura acumulada**, seleccione **INVOICE (USD)**.
6. Elija el **Vencimiento de las cuotas** según las opciones descritas abajo.
7. Deje **Publicar factura acumulada** desmarcado para revisar el borrador. Márquelo únicamente si desea publicar la acumulación al confirmar.
8. Pulse **Generar factura acumulada**.

En un diario no electrónico, este asistente no ofrece la opción de envío DIAN. La nueva factura queda en el mismo diario y usa su numeración habitual.

### Elegir el vencimiento

**Según la factura:** cada cuota conserva el vencimiento de su FACTURA original.

**Según el plazo de la factura acumulada:** seleccione el plazo de pago. Cada origen conserva una sola cuota, con el vencimiento final calculado para ese plazo. Si el plazo tiene varios vencimientos, esta versión utiliza el último; no divide cada origen en varias subcuotas.

### Cuántas facturas se generan

Se genera una factura acumulada por combinación de **cliente, moneda, posición fiscal e Incoterm**. Una selección con combinaciones distintas puede generar varios documentos. En el flujo sin FE no se exige Incoterm.

Desde la creación del borrador, las originales quedan vinculadas y pasan a **Factura acumulada generada**. No se puede generar otra acumulación para esas mismas originales.

---

## 5. Revisar y publicar

Abra la nueva factura y compruebe cliente, moneda, fecha, diario, total y vencimiento.

### Líneas de factura

Se copian las líneas de cada original sin agrupar productos. Se conservan cantidad, precio, descuentos, impuestos, analítica y enlaces con los pedidos de venta.

### Apuntes contables

Revise las líneas de cartera, normalmente de la cuenta 13. Debe existir **una cuota por FACTURA original**, incluso si varias vencen el mismo día. Active la columna opcional **Factura de origen** desde el selector de columnas si no aparece.

La etiqueta de la cuota conserva las referencias del documento original y de WebFlor cuando están disponibles. Si existe una diferencia de redondeo, se ajusta en la última cuota.

### Otra información

En **Legalización FACTURAS**, consulte las originales vinculadas y el tipo **Factura acumulada sin FE**. Desde cada original puede abrir la reversión y la factura acumulada asociada.

### Publicación

Si la acumulación está en borrador y la revisión es correcta, use el botón estándar para confirmar o publicar la factura. Después debe aparecer como **Registrado**. En el diario no electrónico, esta publicación crea el asiento contable sin generar ni enviar XML a la DIAN.

Entre la reversión y la publicación de la acumulada, las originales ya están compensadas y la nueva factura todavía no reconoce cartera contable. Complete la revisión y publicación para terminar el flujo.

### Ejemplo ilustrativo

Tres FACTURAS del mismo cliente por USD 100, USD 200 y USD 300 se reversan y acumulan en una factura por USD 600. La nueva cartera conserva tres cuotas: USD 100, USD 200 y USD 300. Las originales y sus reversiones tienen efecto neto cero.

Las reversiones usan las TRM originales; la nueva factura usa su propia tasa. Por eso el valor en COP de la acumulada puede diferir de la suma de los valores históricos en COP de las originales.

---

## 6. Consultas y mensajes frecuentes

### Filtros disponibles

- **FACTURAS pendientes de reversar:** originales publicadas del diario habilitado que aún no entraron al flujo. El filtro no garantiza que estén libres de pagos; esa condición se valida al ejecutar la acción.
- **FACTURAS por legalizar:** originales con reversión realizada y sin acumulación vinculada.
- **Reversiones de legalización:** documentos que compensan las originales.
- **Facturas acumuladas de legalización:** resultados del proceso, tanto internos como electrónicos. Revise el tipo de acumulación y el estado contable de cada documento.

### Tiene pagos o movimientos conciliados

La reversión se bloquea. Revise los pagos y las conciliaciones con el responsable contable. No elimine pagos para forzar la operación.

### Ya tiene una reversión o ya está asociada

Consulte **Otra información → Legalización FACTURAS** y abra los documentos vinculados. Continúe revisando la acumulación existente en vez de intentar crear otra.

### Fecha en periodo bloqueado

Use una fecha permitida conforme al corte autorizado. Si corresponde otra fecha, solicite revisión al responsable contable.

### Diario no autorizado

Revise compañía, tipo Ventas y uso en legalización. Para el flujo sin FE, use **FACTURAS, reversión y acumulación (sin FE)** y mantenga desactivada **Fac. electrónica**.

### Falta una secuencia

El responsable de configuración debe revisar las secuencias de facturas y notas crédito del diario. Reintente después de corregir la configuración.

### No neutraliza los importes o difiere el total

Revise TRM, impuestos, cuentas de devolución, cantidades, precios y descuentos con el responsable contable. No altere los importes de la acumulación para omitir la validación.

### No aparecen los cambios

Recargue la página de Odoo y verifique que está trabajando en GEOFLORA SAS. Si las acciones siguen sin aparecer, revise permisos y versión instalada con el administrador.

---

## 7. Alternativa: generar una FE de exportación

La reversión de las originales sigue siendo no electrónica. Use **Acciones → Generar FE acumulada**. El asistente solo ofrece diarios activos electrónicos de la compañía, configurados para FE de legalización. Seleccione un diario con uso **FE de legalización (exportación)** y facturación electrónica activa, en lugar de INVOICE (USD).

Para esa alternativa se requieren Incoterm en los documentos de origen y la configuración de exportación, numeración y DIAN del diario electrónico.

Con ese diario aparece **Publicar y enviar a la DIAN**. Si se marca, el sistema publica y usa el conector electrónico. Si no se marca, crea un borrador con envío diferido; su publicación sigue el comportamiento del conector y el envío puede gestionarse después según la configuración existente.

**Registrado** o **Factura acumulada generada** no significan aceptación DIAN. Revise la respuesta electrónica en la pestaña del conector.

El manejo especial de una FE rechazada y la aplicación dirigida de un pago a una cuota específica no forman parte de esta ampliación. Ante un rechazo, revise la factura existente antes de iniciar cualquier otro documento.

## 8. Comprobación al cerrar el proceso

1. Cada FACTURA seleccionada tiene su reversión publicada y conciliada, con saldo cero.
2. Cada original está vinculada a una única factura acumulada.
3. La acumulada está publicada y su total corresponde a las originales.
4. La cartera tiene una cuota por documento de origen, con sus referencias y vencimientos.
5. Los pedidos conservan la cantidad facturada correcta en neto.
6. En el flujo del mismo diario no electrónico, no hay FE ni transmisión DIAN.

Este manual describe la operación de la versión 19.0.1.1.0. El PDF anterior de pantallazos documenta la demostración del flujo electrónico; para la alternativa del mismo diario, utilice los pasos de este manual.

## Consulta de cartera vencida

Use una fecha de corte igual o posterior a la fecha contable de la reversión. Antes de reversar, el informe muestra la deuda original; después de reversar y conciliar, los originales y las reversiones deben tener saldo cero. Tras publicar la acumulada, la deuda corresponde a sus cuotas. Un corte anterior a la reversión conserva la deuda histórica: no se deben ocultar esas líneas por su estado actual.
