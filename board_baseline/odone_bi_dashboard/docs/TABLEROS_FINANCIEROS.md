# Plantillas financieras para Odoo 19

La actualización de `odone_bi_dashboard` carga dos tableros mediante
`data/bi_finance_dashboards.xml`. Son datos del módulo con XML ID estables y
`noupdate="1"`: las actualizaciones posteriores conservan las personalizaciones.
No se crean facturas, pagos ni asientos ficticios en la compañía.
Los encabezados son genéricos: **Rotación de cartera** y **Estado de resultados**.
El nombre y la moneda de la compañía que corresponden al informe se obtienen de
la configuración de la base; no se utiliza una marca fija en las plantillas.

Abrir **OdOne BI → Tableros** y seleccionar:

- **Cartera · Indicadores de rotación**: siete indicadores, evolución mensual,
  antigüedad y detalle de pendientes al corte.
- **Finanzas · Estado de resultados**: informe con secciones grises, subtotales,
  cuentas desplegables y negativos en rojo. **Comparar años** abre otra hoja con
  el mismo período del año anterior; incluye el detalle de cuentas de ambos períodos.

Las plantillas pertenecen al administrador, están sin publicar y corresponden a
la compañía principal. Puede duplicarlas, asignar compañía/propietario, revisar
los filtros y publicar las copias para los usuarios autorizados. El acceso BI
no concede permisos contables: se aplican los permisos y reglas de Odoo al consultar
y abrir el detalle. No se usa `sudo()` para leer saldos ni conciliaciones.

## Período y rotación

**Desde/Hasta** cambia todos los indicadores financieros. Sin fechas, el período
es del 1 de enero hasta hoy. Los saldos usan fecha contable; la antigüedad usa
fecha de vencimiento. Todos los importes son en moneda de una sola compañía.

| Indicador | Cálculo |
| --- | --- |
| Ventas netas a crédito | Ingresos de facturas de cliente registradas con vencimiento posterior a la fecha de factura, menos notas de crédito. Para una nota vinculada se consideran las condiciones de la factura original. |
| Cartera inicial | Saldo de cuentas por cobrar de asientos registrados anteriores a Desde. |
| Cartera final | Saldo de cuentas por cobrar de asientos registrados hasta Hasta, inclusive. |
| Cartera promedio | (Cartera inicial + cartera final) / 2. |
| Rotación | Ventas netas a crédito / cartera promedio, en veces durante el período. |
| Días de cartera | Días calendario inclusivos del período / rotación. |
| Cartera vencida | Saldos positivos pendientes cuyo vencimiento es anterior al corte. |

La rotación muestra **—** cuando las ventas o la cartera promedio no son positivas.
La gráfica mensual calcula cada mes, sin anualizar; un mes incompleto usa sus días
seleccionados. Para mantener una consulta manejable admite hasta cinco años.

El criterio inicial identifica crédito por condiciones/vencimiento, **no** por
el estado de pago actual. Una factura ya cobrada sigue siendo venta a crédito del
período en que se registró. Se toma la venta completa de una factura con plazo,
incluidos plazos mixtos, no una proporción por cuota. Las ventas excluyen impuestos;
la cartera contable puede incluirlos. Revise este criterio con Contabilidad si
necesita una base comercial diferente.

Antigüedad y detalle reconstruyen el saldo a la fecha a partir de los débitos,
créditos y conciliaciones parciales hasta el corte. Un pago posterior no modifica
la fotografía anterior. Las cuotas aparecen por vencimiento; créditos y anticipos
sin aplicar no se descuentan de las facturas de otros clientes. Por eso la suma
de pendientes positivos puede diferir de la cartera final neta.

## Estado de resultados

El nuevo visual **Elementos del informe → Estado de resultados** requiere una
fuente de **Apuntes contables (`account.move.line`)**. No requiere crear medidas
ni columnas artificiales. **Comparación financiera** permite ver solo el período
seleccionado o el mismo intervalo del año anterior. Pulse una flecha para desplegar
cuentas y un saldo de cuenta para abrir sus apuntes del período correspondiente.

Los ingresos se muestran con signo comercial (crédito menos débito) y los gastos
con débito menos crédito. El resultado antes de impuestos resta gastos y costos
y suma ganancias/pérdidas; el resultado neto resta el impuesto. No se suman cuentas
patrimoniales ni asientos en borrador.

La clasificación inicial usa los tipos de cuenta de Odoo y estos prefijos PUC:
51 administración, 52 ventas, 53 no operacionales, 54 renta, 7 producción, 47/57
ganancias/pérdidas. Los costos directos restantes van a costos de ventas, las
depreciaciones a su categoría y los gastos sin prefijo reconocido a otros gastos
operacionales. **Cada cuenta se incluye una sola vez.**

El administrador BI puede ajustar **Prefijos de clasificación contable** en el
formulario del componente (configuración avanzada). El objeto conserva las claves
`administration`, `selling`, `nonoperating`, `tax`, `production`, `gains`, cada una
con una lista de prefijos numéricos. Revise la clasificación frente al estado
contable de su compañía antes de usarla como informe oficial; no replica formatos
legales o fiscales personalizados de la localización.

El asistente IA conoce ambos tipos de informe y usa las mismas validaciones,
vista previa y confirmación de aplicación. No necesita consumir una API para
consultar los tableros precargados.

Referencias de cálculo: [rotación de cartera, Dun & Bradstreet](https://www.dnb.com/en-us/resources/financial-risk/accounts-receivable-turnover.html)
y [reportes de Odoo 19](https://www.odoo.com/documentation/19.0/applications/finance/accounting/reporting.html).
