# Gestión comercial 360 y cálculos del diseñador

La plantilla se basa en el informe de referencia «Ultimo cambios.pbix»: contiene nueve páginas,
60 medidas DAX y un modelo con ventas, pagos, presupuestos, inventario y tablas
auxiliares. El archivo original no se modifica. No se importan sus credenciales,
conexiones ni filas de clientes a Odoo.

## Abrir la adaptación

En **OdOne BI → Tableros**, seleccionar **Gestión comercial 360**.
Se instala y actualiza mediante `data/bi_commercial_dashboard.xml`; no hace falta
ejecutar un script ni disponer del archivo PBIX en el servidor.
El informe es privado del administrador al crearlo. Este puede publicarlo desde su
ficha; cada lector sigue necesitando permisos sobre los modelos de origen.

Es una adaptación funcional con datos de Odoo, no una reproducción exacta del PBIX.
Conserva las nueve hojas y sus temas, con fondo claro, encabezado azul, tarjetas,
tablas, gráficas, filtros y botones de navegación editables.

| Hoja original | Contenido adaptado | Diferencias relevantes |
| --- | --- | --- |
| Análisis ventas | Ventas, clientes, pedidos, conversión, ventas por asesor y mes; detalle comercial | No se presentan costos ni margen sin disponer del costo histórico de venta. |
| Indicadores por comercial | Segmentador de asesor, ventas, clientes, pedidos facturados/por facturar y categorías; metas del presupuesto si está instalado | Las metas provienen de presupuestos confirmados; los filtros de fuentes distintas son independientes. |
| Detalle Análisis ventas | Pedido, cliente, asesor, producto, estado comercial, facturación, ventas y entregas | Fecha de pedido en lugar de una fecha de factura mezclada con cotizaciones. |
| Tooltip NC | Tabla de notas crédito contabilizadas | Es una hoja navegable; no un tooltip de página al pasar el cursor. |
| Comparativo | Meses y asesores, con detalle por producto y mes | Un rango global; no dos períodos independientes ni parámetros desconectados. |
| Operativo Producto | Pedidos facturados, por facturar y abiertos; cantidades pedidas, entregadas y facturadas por producto | Las cotizaciones incluyen borrador y enviado; los pedidos distintos usan la referencia del pedido. |
| Operativo cliente | Seguimiento por cliente; actividad actual si existen los campos de Arthome | Actividad actual no equivale a cohortes históricas de nuevos, perdidos y reactivados. |
| Cartera | Saldo pendiente, vencido hoy, total y cantidad de facturas pagadas; estado de pago, clientes y facturas | Ver reglas de cartera más abajo. |
| Inventario | A mano, reservado, disponible, costo actual, categoría y producto/ubicación | Inventario actual, no histórico; cantidad total puede mezclar unidades. |

## Fuentes y reglas de los indicadores

Las fuentes se crean con un catálogo reducido de campos útiles y etiquetas en el
idioma del usuario. Un administrador puede agregar más campos con **Preparar todos
los campos**. Cada fuente queda limitada a la compañía del informe.

- **Ventas y cotizaciones:** `sale.report`, por `date`. Ventas = suma de
  `price_subtotal` con `state = "sale"`, sin impuestos y en moneda de compañía.
  Pedidos = `DISTINCTCOUNT([name])`, no cantidad de filas de productos. Clientes
  = clientes distintos de pedidos confirmados; conversión = clientes con venta /
  clientes con cotización o pedido en el mismo contexto. No descuenta notas crédito.
- **Presupuestos comerciales:** `sale.budget.monthly`, si existe, solo confirmados,
  por `date_start`. Meta, venta real y recaudo usan los campos existentes de ese
  módulo. Cumplimiento = suma de venta real / suma de meta × 100.
- **Facturas y cartera:** facturas de cliente contabilizadas (`out_invoice`).
  El rango Desde/Hasta filtra **vencimiento**. Cartera = saldo residual actual;
  vencida = saldo positivo con vencimiento anterior a hoy. Total pagadas = total
  en moneda de compañía de facturas cuyo estado sea `paid`. No es un flujo de caja
  por fecha de pago, no incluye pagos parciales en ese total ni reconstruye un corte
  histórico. Para recaudo del presupuesto use el indicador del módulo de presupuestos.
  El PBIX denomina «Cartera vencida» a pagos marcados NO; aquí se utiliza la fecha
  real de vencimiento y por eso las cifras no necesariamente coinciden.
- **Notas crédito:** `out_refund` contabilizadas, por fecha de factura y con importe
  firmado. No se presentan como facturas de venta ni se restan automáticamente de
  la medida Ventas basada en pedidos.
- **Inventario:** `stock.quant`, ubicaciones internas, cantidad a mano distinta de
  cero. Disponible = campo actual de Odoo; valor a costo actual = cantidad ×
  `product_id.standard_price`. No es valoración contable histórica. No tiene fecha
  global porque no existe una fotografía histórica en esta fuente.
- **Actividad de clientes:** campos `x_last_sale_date` y
  `x_customer_activity_status`, si están disponibles. Sin filtro global de fecha:
  muestran el estado actual según el parámetro de inactividad configurado.

Los segmentadores y clics en gráficas filtran visuales de la misma fuente y de
**fuentes relacionadas** mediante identificadores de cliente, asesor, país,
producto y otras relaciones muchos-a-uno reconocidas. Por ejemplo, un cliente
seleccionado desde pedidos filtra también el análisis de ventas y la tabla de
actividad del contacto. Se puede restringir el segmentador a **Solo esta fuente**.
No hay un editor general de relaciones ni propagación arbitraria como en Power BI;
los estados de modelos distintos no se relacionan por coincidencias de texto.
Los filtros ofrecen botones, desplegable o lista, búsqueda y selección múltiple.
Las tablas admiten hasta 20 columnas y muestran
las filas/grupos indicados en **Elementos**. **0 = Todos** incluye todos los resultados
de la consulta; las tablas largas se recorren en páginas de 100 filas. Se conservan
los filtros de la fuente y los permisos del usuario.

## Crear un campo o medida

1. Abrir **Diseñar visualmente**, elegir la fuente y pulsar **Nuevo cálculo**.
2. Escribir nombre, código de referencia y tipo de resultado.
3. Elegir **Columna** para calcular cada registro o **Medida** para agregar según
   los registros que dejan los filtros y la agrupación de la visual.
4. Escribir la fórmula. Pulsar campos en Datos inserta `[ruta_del_campo]` en el
   cursor. Los botones de funciones insertan ejemplos que se deben completar.
5. Pulsar **Probar fórmula**. Se muestra el resultado agregado o cinco ejemplos de
   columna. Los errores aparecen antes de guardar.
6. Pulsar **Guardar cálculo** y utilizarlo en KPI, gráfica o tabla. Las medidas
   usan la agregación **Valor de medida calculada**; una columna numérica puede
   sumarse o promediarse. Las medidas de texto se muestran en KPI o tabla.

Para editar, usar el lápiz junto al cálculo en Datos. El código permanece estable;
se puede cambiar el nombre y la fórmula. Los cálculos se comparten entre los
informes que usan esa fuente. Solo su autor o un administrador BI puede editarlos.
No se crean columnas físicas en los modelos de negocio ni campos de Studio.

Ejemplos para una fuente de pedidos con esos campos preparados:

```text
Columna · Importe con ajuste:
[amount_untaxed] * 1.05

Medida · Venta confirmada:
CALCULATE(SUM([amount_untaxed]), [state] = "sale")

Medida · Ticket promedio:
DIVIDE(SUM([amount_total]), COUNTROWS(), 0)

Medida · Clientes distintos:
DISTINCTCOUNT([partner_id])

Medida · Participación dentro de la visual (%):
DIVIDE(SUM([amount_untaxed]), TOTAL(SUM([amount_untaxed])), 0) * 100

Columna · Clasificación:
IF([amount_total] >= 1000000, "Mayor", "Menor")
```

Los códigos no necesitan comenzar con `x_`. Una referencia también acepta una
etiqueta si es única, pero se recomiendan códigos para evitar ambigüedades.

## Sintaxis y alcance del motor

Es un intérprete limitado, inspirado en DAX. **No ejecuta DAX completo** ni Python,
SQL, JavaScript o código arbitrario. Las fórmulas del PBIX deben mapearse a campos
Odoo y escribirse con `[campo]`; no se acepta `Tabla[campo]` ni se importa un modelo
PBIX automáticamente.

Funciones disponibles:

- Agregación: `SUM`, `AVERAGE`, `MIN`, `MAX`, `COUNT`, `DISTINCTCOUNT`,
  `COUNTROWS()`, `SELECTEDVALUE`, `HASONEVALUE`.
- Contexto: `CALCULATE(expresión, condición, ...)` y `TOTAL(expresión)`.
- Lógica: `IF`, `SWITCH`, `COALESCE`, `AND`, `OR`, `NOT`, `TRUE()`, `FALSE()`,
  `BLANK()`, `ISBLANK`.
- Números: `DIVIDE`, `ROUND`, `ABS`, `INT`.
- Fechas: `DATE`, `TODAY()`, `YEAR`, `MONTH`, `DAY`, `DATEDIFF` con DAY/MONTH/YEAR.
- Texto: `UPPER`, `LOWER`, `TRIM`, `LEN`, `CONCATENATE` y operador `&`.
- Operadores: `+ - * / %`, comparaciones `= <> < <= > >=`, `&&` y `||`.
  Coma o punto y coma separan argumentos; el separador decimal es punto.

`CALCULATE` **intersecta** condiciones con el contexto actual; no implementa el
reemplazo de filtros, relaciones ni todas las reglas de transición de contexto de
DAX. `TOTAL` conserva el rango y los filtros del usuario y elimina solamente el
subgrupo de la visual. Una medida puede referenciar otra directamente, pero no
envolverla en SUM; las agregaciones necesitan columnas o expresiones por registro.
`MIN` y `MAX` reciben un solo argumento agregado; no son funciones escalares de
dos argumentos. `DATEDIFF` MONTH/YEAR cuenta límites del calendario.

Límites: fórmula de 3.000 caracteres, complejidad y operaciones acotadas, hasta
100.000 registros para cálculos/columnas relacionadas y 50.000 para series
relacionadas. Al excederlos se pide filtrar; no se devuelve un subtotal truncado.
Se mantienen las reglas de acceso y compañías del usuario durante el cálculo.

## Pendientes respecto al PBIX

- Costos y margen históricos de venta, meta de utilidad y cumplimiento de utilidad:
  esta base no tiene `sale_margin` ni los campos históricos usados por el archivo.
  El costo actual de inventario no sustituye el costo histórico de las ventas.
- Cohortes de clientes/productos nuevos, perdidos, reactivados y sin facturar tres
  meses; requieren acordar períodos y relaciones históricas. La medida original
  llamada «Clientes perdidos» es una razón entre períodos, no un conteo de clientes.
- Fecha efectiva de pago, días de pago por factura y promedio por cliente.
- `VAR`, `ALL`, `ALLEXCEPT`, `VALUES`, `EXCEPT`, `DATESINPERIOD`, `EDATE`, tablas
  calculadas, parámetros desconectados, inteligencia temporal y medidas entre fuentes.
- Gauges específicos, títulos basados en selecciones, bookmarks, tooltips de página
  y relaciones entre fuentes que no tengan referencias reconocidas. Algunos se
  adaptaron a tarjetas, pestañas o botones.

## Recrear la plantilla en otra base

La instalación del módulo crea la plantilla automáticamente para la compañía
activa, con su moneda y datos autorizados. Sus títulos no incluyen una empresa
fija. Las integraciones con actividad de clientes, presupuestos e inventario se
añaden al crear la plantilla si están disponibles sus modelos y campos; las otras
hojas siguen funcionando sin esos módulos personalizados.

Las actualizaciones conservan fórmulas, filtros, posiciones, colores, hojas y
visuales que el usuario haya personalizado o eliminado. Si existe la adaptación
anterior, se reutiliza el mismo tablero y se cambia únicamente el nombre y los
títulos predefinidos que conservaban la marca anterior. Los títulos personalizados
permanecen intactos, al igual que los bloqueos de hojas. Los XML ID `ultimo_*`
existentes siguen siendo válidos; la referencia nueva del tablero es
`odone_bi_dashboard.commercial360_dashboard`.

El acceso antiguo `tools/build_ultimo_report.py` sigue disponible como alternativa
compatible para un administrador, y utiliza el mismo cargador de datos:

```python
exec(open('/ruta/odone_bi_dashboard/tools/build_ultimo_report.py').read())
env.cr.commit()
```

Ejecutarlo de nuevo no restablece el diseño ni duplica el informe. Los registros
nuevos usan XML ID `commercial360_*` estables, sin números de registro en sus
nombres. No modifica pedidos, facturas, clientes, pagos ni existencias. No exige
instalar pbixray en Odoo: la lectura del archivo fue una inspección independiente.
