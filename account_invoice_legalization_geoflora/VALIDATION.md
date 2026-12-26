# Validación realizada

Fecha: 3 de noviembre de 2026.

- Instalación completa en **Odoo 19.0 Community**, con los complementos reales
  de la rama `develop_geoflora`, incluidas las dependencias de ventas y del conector.
- Base local aislada: `geoflora_legalization_test_20261103`.
- Resultado: **14 pruebas, 0 fallos, 0 errores**.
- Vistas XML cargadas por Odoo y sintaxis Python/XML verificada.
- La base del cliente no fue modificada. No se hicieron envíos reales a la DIAN.

Casos comprobados:

1. Reversión publicada y conciliada; tres cuotas independientes con igual vencimiento.
2. Conservación de la tasa original de la reversión y residual cero en ambas monedas.
3. Facturas en moneda de compañía con impuestos.
4. Bloqueo de una selección con pago parcial antes de crear reversiones.
5. Bloqueo de borrador, cancelación, segunda reversión y desconciliación estándar.
6. Agrupación por cliente y bloqueo de una segunda generación de FE.
7. Cantidad facturada neta de pedidos: FACTURAS − reversión + FE.
8. Fecha bloqueada y diario no autorizado.
9. Vencimiento según plazo FE y suma exacta de cuotas/redondeos.
10. Creación en borrador sin llamada de envío.
11. Bloqueo de publicación cuando el total difiere materialmente del origen.
12. Compañía COP: FACTURAS USD con TRM 3.100/3.150/3.300 y FE a 3.200;
    USD 600 → COP 1.920.000. También FACTURAS/FE en COP.
13. Opción publicar/enviar: una única llamada al conector, con transporte sustituido.
14. Conservación de producto, cantidad, precio, descuento, analítica y línea de origen.

Pendiente de validación con los datos del cliente: periodo completo, XML con la
configuración fiscal real y respuesta del ambiente DIAN de habilitación. Los
casos aplazados por el usuario no forman parte de esta entrega.

## Revalidación del 5 de noviembre de 2026

- Odoo 19 local, base de regresión limpia `geoflora_legalization_regression_20261105`: **14 pruebas, 0 fallos, 0 errores**.
- Corrección: después de crear las cuotas de origen se recalcula `invoice_date_due`; el encabezado de la FE refleja el último vencimiento y el conector determina correctamente la forma de pago. Se añadieron aserciones al caso de vencimiento común y al caso de plazo de FE.
- Prueba persistente en la compañía existente GEOFLORA SAS de la base `geoflora`: QFE0001 USD 600 y QFE0002 COP 400.000. Ver `PRUEBAS_BD.md` y el PDF adjunto a QFE0001.
- Publicación contable comprobada con transporte DIAN aislado; no se acredita validación electrónica.

## Acumulación en el mismo diario sin FE — 19.0.1.1.0

- 18 pruebas automáticas: 0 fallos y 0 errores. Incluyen los 14 casos anteriores y cuatro casos nuevos: flujo completo en el mismo diario con DIAN habilitado en la compañía, borrador interno y rechazo de envío electrónico, rechazo de publicación interna en diario electrónico, y USD en compañía COP.
- Se verificó que ni el generador XML ni el método de envío DIAN se invocan al publicar originales, reversiones y acumulación en el diario no electrónico.
- Actualizado el módulo en la base `geoflora`. Diario existente INVOICE (USD), ID 756, compañía GEOFLORA SAS, configurado con uso `invoice`: FACTURAS, reversión y acumulación (sin FE). Mantiene desactivada la facturación electrónica y sus secuencias existentes.
- Prueba transaccional sobre ese diario: dos originales USD 10 y USD 20, reversiones conciliadas y acumulación publicada USD 30 con dos cuotas. Se revirtieron exclusivamente los datos temporales de prueba mediante savepoint; se conservó la configuración del diario.
- Las FE anteriores QFE0001 y QFE0002 conservan el tipo electrónico y pasan la validación del módulo actualizado.

## Corrección de redondeo en FE — 19.0.1.1.1 (5 de noviembre de 2026)

- Reproducido el error de conversión con cinco documentos USD e IVA 19 %, bases 2.911,18; 42; 86; 4.356 y 163,20, al generar FE con TRM 3.209,78. El escenario fallaba en `_legalization_validate_fe` antes de la corrección.
- Se alinean saldos en COP de productos e impuestos con sus importes USD redondeados y la TRM electrónica. El residuo queda en la última línea de producto y en la última cuota. Se conservan los controles ORM de balance y el límite de discrepancia contra los documentos originales.
- La prueba verifica cinco cuotas, saldo de cartera igual al total convertido, asiento balanceado, conversión del impuesto y estabilidad al repetir el ajuste. También cambia la tasa a 3.210,137 antes de publicar y comprueba conversión electrónica a 3.210,14 sin modificar importes USD.
- Una segunda prueba altera el balance contable en COP 1.000 y comprueba que la publicación siga bloqueada. La corrección no es una desactivación de la validación.
- Resultado: **20 pruebas, 0 fallos, 0 errores**, en Odoo 19, base aislada `geoflora_legalization_regression_20261105`. No se transmitieron documentos DIAN ni se modificaron datos del ambiente remoto.
- El checkout principal de Odoo estaba en versión 18; la regresión se ejecutó desde un worktree aislado de Odoo 19 sin cambiar esa rama de trabajo.

## Selección de diario y comprobación de cartera — 5 de noviembre de 2026

- Separadas las acciones **Generar FE acumulada** y **Generar acumulada interna (sin FE)**. La primera solo propone diarios activos electrónicos de la compañía configurados para legalización FE; se valida también en servidor. La segunda mantiene la acumulación interna solicitada previamente.
- **22 pruebas, 0 fallos, 0 errores.** La nueva prueba de cartera calcula el pendiente a fecha de corte mediante los importes conciliados y `account.partial.reconcile.max_date`, criterio usado por el informe de cartera vencida: originales 300 antes; originales y reversiones 0 después; solo cuotas de la acumulada por 300 tras publicar. Un corte anterior a la reversión conserva correctamente la deuda histórica.
- Verificación adicional de solo lectura en GEOFLORA local: 10 líneas de cartera de originales/reversiones de legalización; todas conciliadas, residuales en ambas monedas iguales a cero.
- No se ha reproducido ni corregido una anomalía específica del informe remoto. Hace falta el documento y las fechas del caso remoto para contrastar su conciliación y corte; no se excluyen documentos por estado actual para ocultar saldos históricos.
- El manifest no fue modificado. Se requiere actualizar el módulo por el campo nuevo del asistente y las acciones/vistas XML.

## Ocultar movimientos compensados en Estado de cuenta — 6 de noviembre de 2026

- Añadida extensión de `account.report` en el mismo módulo, sin modificar versión ni dependencias del manifest. Solo actúa cuando el reporte seleccionado es Estado de cuenta del cliente.
- Omite líneas conciliadas de originales/reversiones de legalización si no tienen conciliaciones posteriores al corte. No elimina movimientos ni modifica saldos o conciliaciones. No oculta otros documentos pagados ni las cuotas pendientes de acumulaciones.
- Verificación mediante el motor nativo y `_get_lines` sobre la base GEOFLORA actualizada, FM GROUP BV: periodo 2026 de 18 a 8 filas, permanecen cinco cuotas de INVO00031, saldo final COP 28.870.257,88 inalterado.
- Verificado periodo noviembre (saldo inicial): 9 a 8 filas, mismo cierre. Corte 30/10: 8 filas históricas inalteradas; corte 31/10: originales y reversiones desaparecen y saldo cero. Opciones de exportación producen las mismas líneas; Libro mayor sin cambios.
- Regresión: 22 pruebas anteriores aprobadas en Community; caso nuevo omitido allí por motor opcional. Instalado `account_reports` solo en la base de regresión y ejecutado el caso nuevo: 1 prueba aprobada, cero fallos/errores. Las pruebas fijan explícitamente la variante de reporte para evitar seleccionar otro informe por defecto.
- Sesiones de comprobación sobre GEOFLORA cerradas con rollback. No se alteraron documentos reales. Resultados detallados locales: `.codex-backups/geoflora-statement-20261106/verification.json`.
- Aplicación del cambio: despliegue/reinicio de Odoo. No agrega campos ni XML y no requiere actualización del módulo desde Aplicaciones por este cambio aislado.

## Reversión histórica de impuestos — base actualizada, 6 de noviembre de 2026

- Reproducido sobre la INVO00035 real de la copia local (USD 1.215,54, TRM 3.219,87): reversión nativa deja COP -10,33 en IVA 24080203 y +10,33 en cartera 13051001, sin diferencia USD. INVO00034 e INVO00036 no presentan esa discrepancia.
- Corregida la reversión de legalización para recuperar los importes históricos por cuenta/moneda/tipo/impuesto, con signo inverso y un límite de redondeo. Si cambia una cuenta/impuesto o la diferencia es material, no corrige artificialmente y se conserva la validación de neutralización.
- Prueba de los tres documentos reales: publicación y conciliación correctas, TRM original conservada, saldo de original y reversión cero, diferencias por cuenta y moneda cero. Todas esas pruebas cerraron con rollback: originales reales permanecen sin reversar y no se guardaron movimientos ni se enviaron documentos DIAN.
- 25 pruebas generales aprobadas y 1 prueba adicional de diferencia material aprobada (26 casos en total, cero fallos/errores). Incluyen bases con IVA fraccionario y tasa histórica, bloqueo por cuenta de devolución diferente y bloqueo por una alteración de importe de 1.000.
- Evidencia local: `.codex-backups/geoflora-reversal-fix-20261106/before.json` y `after.json`.
- No se modificó ningún manifest. Aplicación mediante despliegue/reinicio de Odoo; no hay campos ni vistas nuevas.
