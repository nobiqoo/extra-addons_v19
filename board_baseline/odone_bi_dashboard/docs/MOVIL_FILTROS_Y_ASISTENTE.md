# Consultar y filtrar el informe desde el teléfono

En el teléfono, el tablero se abre en **Lectura móvil**. Las tarjetas se ordenan
de arriba hacia abajo según su posición en el informe. Las letras conservan un
tamaño legible. Las tablas con varias columnas se desplazan horizontalmente dentro
de su tarjeta; la página completa permanece dentro del ancho de la pantalla.

**Vista original** muestra la composición del escritorio. El botón de ajustes
junto al nombre del tablero despliega las fechas, el diseñador, los datos manuales,
los filtros fijos, la administración de hojas, la presentación y el asistente IA,
según los permisos del usuario. La lectura móvil también funciona en orientación
horizontal en dispositivos táctiles de hasta 1024 píxeles de ancho.

## Filtrar sin crear otra visual

- Pulse el **embudo** en la cabecera de una tabla, gráfica, mapa o indicador.
- Busque el campo; se ofrecen los recomendados y la búsqueda incluye relacionados.
- Agregue condiciones con sus operadores y valores. Puede exigir **Todas las
  condiciones** (Y) o **Cualquiera de las condiciones** (O).
- Pulse **Aplicar filtro**. Cambian los datos de esa visual y su detalle.
- Para una columna de tabla, su propio embudo abre el mismo diálogo con el campo
  preseleccionado. Si ya hay condiciones, agrega una nueva sobre esa columna.

Los clientes, asesores y otros registros relacionados se buscan entre las filas
permitidas de la fuente. Hay búsqueda y carga de más opciones. Los identificadores
se conservan: dos clientes con el mismo nombre no se confunden.

El filtro es temporal. El propietario o administrador BI puede marcar **Guardar
como filtro inicial de esta visual**, si la hoja permite editar su diseño.
El filtro inicial se recupera al volver a abrir el informe. El botón de quitar
de la tarjeta lo retira temporalmente; para eliminarlo de la configuración, abra
el embudo, marque guardar y pulse **Quitar filtro**.

Estos filtros se suman a los dominios originales y a los permisos. Los **Filtros
fijos por usuario** siguen siendo la restricción obligatoria aplicada por el
servidor; un filtro visual guardado es una opción de consulta que el lector puede
modificar. El bloqueo de una hoja impide guardar cambios de diseño y permite
continuar consultando y filtrando temporalmente.

## Filtrar el resto del informe tocando sus datos

Toque una barra, punto, sector o fila de tabla. Las otras visuales relacionadas
se filtran por esa selección. La visual que origina la selección conserva sus
categorías para permitir cambiarla. Toque de nuevo el mismo dato para quitarla,
o use la etiqueta de selección que aparece encima del informe. **Quitar todos**
retira las selecciones del informe.

Los embudos de cada visual se conservan independientemente de estas selecciones.
**Abrir detalle**, en la cabecera, sigue abriendo los registros de Odoo.
Si no existe una relación compatible entre fuentes, se muestra un aviso en la
visual que no puede recibir la selección.

Las fuentes deben tener un campo de fecha configurado para responder a **Desde /
Hasta**. Cuando falta, la visual muestra un aviso en vez de aparentar que aplicó
el período. En tablas manuales se utiliza la columna de fecha elegida.

## Cambios del asistente IA

El asistente recibe las capacidades actuales del diseñador, los dominios y las
fechas de las fuentes y la configuración de las visuales existentes. Puede proponer
**Actualizar existente** sin duplicarla, conservar posiciones y tamaños, y mantener
los anchos y formatos de las columnas que conserva. La propuesta indica qué crea
y qué actualiza. Primero se abre **Vista previa** y luego **Aplicar propuesta**.

También puede validar fórmulas antes de presentarlas. Sus instrucciones distinguen
pedidos, facturas, líneas de factura y apuntes contables; definen el ranking por
venta acumulada y evitan sustituir un estado de resultados por sumas de documentos
o débitos y créditos brutos. Explica filtros fijos, visibilidad de hojas, bloqueo,
presentación y lectura móvil de acuerdo con sus capacidades actuales.

No envía filas de clientes ni importes al modelo para este contexto. La vista previa
consulta los datos en Odoo con los permisos del usuario. Las imágenes o PDF que el
usuario adjunta mantienen el funcionamiento documentado del envío de referencias.

## Revisión de las conversaciones de Facturación

La revisión del informe **Facturacion**, sin modificar sus cifras ni su historial,
identificó estas definiciones que deben revisarse antes de usarlo como informe contable:

| Hallazgo | Ajuste necesario |
| --- | --- |
| La fuente `Facturacion` (`account.move`) tiene dominio vacío. | Distinguir facturas de cliente, notas crédito, proveedores, borradores y asientos; definir impuestos y moneda. |
| Las fuentes `Facturacion` y `Lineas de facturacion` no tienen campo de fecha configurado. | Configurar `invoice_date` para facturación y `date` para contabilidad, según la definición del informe. |
| Los indicadores de mayor cliente y vendedor usaban `MAX(amount_total)`. | Agrupar por cliente o vendedor y sumar; mostrar el primer resultado con su nombre en tabla o barras. |
| Las categorías y productos procedían de cantidades de `sale.report`. | Usar líneas de factura cuando se solicite lo facturado, con tipos de documento, publicación y signo adecuados. |
| Los ingresos se calculaban solo con créditos y los gastos solo con débitos. | Usar el saldo neto `balance`, tipos de cuenta y apuntes publicados. |
| La evolución contable utilizaba `move_id.date_aux`. | Revisar y utilizar la fecha contable `date` cuando se solicite un estado de resultados. |

Las definiciones del estado de resultados se contrastaron con el reporte estándar
de la versión 19 instalada: ingresos y otros ingresos con signo invertido del saldo;
costos, gastos y otros gastos con el signo del saldo. No se ha realizado una
conciliación de cifras del informe existente contra Contabilidad.

Se actualizaron las instrucciones y validaciones del asistente. Las propuestas
ya aplicadas mantienen sus datos y configuración hasta que el usuario revise y
aplique una corrección. Ejemplo de solicitud:

> Revisa las visuales actuales de Facturacion. Corrige los rankings de cliente y
> vendedor por suma acumulada, distingue pedidos de facturas y prepara un estado
> de resultados con apuntes publicados, fecha contable, balance y tipos de cuenta.
> Ajusta las visuales existentes cuando corresponda. Explica primero las fechas o
> fuentes que debo configurar y conserva los filtros que ya tengan sentido.

## Comprobaciones visuales

Las capturas usan clientes y valores ficticios en una base aislada:

- [Lectura móvil](pruebas/telefono-tablero.png)
- [Filtro de columna en teléfono](pruebas/telefono-filtros.png)
- [Tabla en teléfono](pruebas/telefono-tabla.png)
- [Asistente en teléfono](pruebas/telefono-asistente.png)
- [Vista de escritorio](pruebas/escritorio-filtros.png)

Se comprobaron pantallas táctiles de 390 × 844, 320 × 740 y 844 × 390, y escritorio
de 1440 × 1000, con Chromium. Estas comprobaciones simulan el teléfono; conviene
validar también el dispositivo físico y su navegador habitual.
