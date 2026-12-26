# OdOne BI Dashboards

Constructor de tableros para Odoo 19. Permite publicar fuentes de datos controladas y crear indicadores, gráficas y tablas sin escribir código para cada tablero.

Forma parte de la carpeta contenedora `board_baseline`. Puede instalarse por
separado, sin presupuestos ni asistente IA. Para añadir IA, instalar opcionalmente
`odone_bi_dashboard_ai`. Los presupuestos se instalan con `sale_baseline`.

## Funcionalidades

- Fuentes basadas en modelos de Odoo con dominio y campos permitidos.
- Preparación automática, con un clic, de todos los campos útiles del modelo.
- Campos relacionados de primer nivel mediante relaciones muchos-a-uno; por ejemplo,
  **Cliente › País** o **Asesor › Equipo de ventas**.
- Constructor visual de tres paneles inspirado en herramientas BI: datos, lienzo y formato.
- Selección mediante clic o arrastrar y soltar de dimensiones y medidas.
- Previsualización con datos reales antes de guardar cada componente.
- Vista recomendada de campos que oculta ruido técnico; los campos técnicos pueden
  mostrarse cuando se necesiten.
- Etiquetas tomadas dinámicamente del idioma del usuario.
- Relaciones comerciales principales visibles por defecto y relaciones secundarias
  disponibles mediante búsqueda o la opción de campos avanzados.
- Medidas: cantidad, suma, promedio, mínimo y máximo.
- Dimensiones de texto, selección, relación, fecha y valores numéricos.
- KPI, barras, líneas, circular, anillo y tabla.
- Barras horizontales, área, radar y área polar.
- Lienzo libre de 1200 px: posición X/Y, ancho y alto independientes, movimiento por
  encabezado y redimensionado por la esquina. Guarda automáticamente y conserva el
  mismo diseño al consultar el informe. Incluye zoom y ajuste al ancho disponible.
- Familias de gráficas con subtipos. Barras y columnas agrupadas, apiladas y 100 %
  apiladas; campo de serie/leyenda para comparar, por ejemplo, meses y vendedores.
- Segmentadores interactivos con botones, desplegable o lista con casillas; búsqueda
  en todos los valores, paginación y selección única o múltiple. Filtran también las
  fuentes relacionadas por cliente, asesor, producto, país y otras referencias.
- Bloques de texto y botones para actualizar, limpiar filtros o abrir registros.
- Hojas con pestañas, creación, cambio de nombre y duplicación, cada una con su
  propio fondo, cuadrícula y visuales. Los informes existentes se conservan en Hoja 1.
- Fondos, colores de texto, bordes, esquinas, fuente, alineación y título personalizables.
- Cuadrícula de gráfica y líneas continuas, discontinuas o punteadas con grosor configurable.
- Separadores horizontales y verticales para organizar el diseño.
- Botones con icono, colores y navegación a otra hoja o a un enlace web.
- Tablas con encabezados reales, títulos editables y hasta 20 columnas ordenables.
  Modo agrupado con varias dimensiones, sumas, cantidades y promedios, o detalle
  con una fila por registro. Admite campos relacionados y acceso al origen de la fila.
- Filtros globales desde/hasta sobre el campo de fecha de cada fuente.
- Apertura del listado que origina un KPI, una barra, un segmento o una fila.
- **Elementos = 0 / Mostrar todos** para incluir todos los resultados de la consulta;
  tablas largas con navegación de 100 filas por página. Las cantidades positivas
  limitan categorías o filas, no los valores de la leyenda.
- Gráficas con más de 30 series y leyenda desplazable. Los grupos se identifican
  por su valor/ID, para conservar importes cuando existen nombres repetidos.
- Tableros privados o publicados.
- Respeto de ACL, compañías y reglas de registro del usuario.
- Plantilla inicial de ventas confirmadas.
- Tabla de indicadores propios: filas vinculadas a campos y cálculos de cualquier
  fuente, encabezados, totales y resultados destacados, con comparación por fecha.
- Plantillas de rotación de cartera y estado de resultados, con saldos históricos,
  cuentas desplegables y comparación anual. Véase [la guía financiera](docs/TABLEROS_FINANCIEROS.md).
- Mapamundi por países: áreas coloreadas o burbujas, zoom, selección y detalle de registros.
- Editor de columnas y medidas calculadas con vista previa, referencias entre
  cálculos y funciones de agregación, lógica, fechas y texto inspiradas en DAX.
- **Gestión comercial 360**: plantilla instalada con nueve hojas de ventas,
  clientes, cartera e inventario, adaptada de un informe de Power BI y reutilizable
  por cualquier empresa.

La guía de fórmulas, equivalencias y limitaciones del informe está en
[docs/ULTIMO_CAMBIOS.md](docs/ULTIMO_CAMBIOS.md).

## Uso

1. Asigne **OdOne BI / Administrador** al usuario que configurará fuentes.
2. Abra **OdOne BI > Configuración > Fuentes de datos**.
3. Cree una fuente, seleccione el modelo y, opcionalmente, un dominio y campo de fecha.
4. Active **Incluir campos relacionados** y pulse **Preparar todos los campos**. No es
   necesario agregar los campos uno por uno.
5. Abra **OdOne BI > Diseñador**, cree o abra un tablero y pulse
   **Diseñar visualmente**.
6. Seleccione la fuente y el tipo de visual. Arrastre una dimensión y una medida al
   lienzo, o selecciónelas con un clic, y guarde la visualización.
7. Publique el tablero para que los usuarios BI puedan consultarlo.

Use **Nueva hoja** en las pestañas para crear otra página. En **Formato → Hoja del
informe** puede cambiar el nombre, fondo y cuadrícula, duplicarla o eliminarla. Las
opciones de hoja se guardan automáticamente; al eliminar una hoja también se eliminan
sus visuales, previa confirmación, y siempre debe conservarse al menos una.

En **Apariencia del visual** ajuste fondo, texto, borde, esquinas, letra y alineación.
En **Líneas y cuadrícula** configure el trazo y las guías de la gráfica. La vista previa
refleja la selección; pulse **Actualizar visual** o **Agregar al tablero** para guardarla.
Los elementos **Línea / separador** pueden ser horizontales o verticales.

Para un botón de navegación, seleccione **Botón → Acción → Ir a una hoja** y elija
la hoja destino. Para un enlace, use **Abrir enlace** con una dirección HTTP/HTTPS.
Puede personalizar el icono y color de texto desde **Estilo del botón**. Las acciones
se ejecutan en **Ver tablero**; en el diseñador el botón se selecciona y configura.

Para un segmentador, abra la familia **Filtros** y elija **Botones**, **Selector
desplegable** o **Lista con casillas**. Asigne una dimensión, active **Permitir varios
valores** y guarde. En consulta, puede buscar valores que no están en la primera
página, marcar varias opciones y usar **Todos** para limpiar solo ese filtro.
Las opciones del mismo segmentador se combinan con O; distintos segmentadores
se combinan con Y. El segmentador conserva sus opciones al seleccionar un valor.
En **Aplicar filtro a → Fuentes relacionadas** un cliente de `sale.order.partner_id`
filtra `sale.report.partner_id` y el propio contacto de `res.partner` por ID, sin
confundir contactos con el mismo nombre. Se mantienen los dominios de cada fuente
y los permisos del usuario. **Solo esta fuente** limita el alcance a la fuente elegida.
La propagación utiliza relaciones muchos-a-uno reconocidas; no convierte estados
con significados distintos ni crea relaciones por coincidencias de texto.

Para mover un visual guardado, arrastre su encabezado por el lienzo. Para cambiar
su tamaño, arrastre la esquina inferior derecha. También puede editar sus coordenadas
y dimensiones exactas en **Formato → Posición y tamaño en el lienzo**. Los otros
visuales permanecen en su lugar y los cambios se guardan al soltar.

En **Barras y columnas**, seleccione orientación y subtipo. Use **Dimensión** para el
eje, **Medida** para el valor y **Serie / leyenda** para el desglose. Las variantes
100 % muestran la proporción de cada serie dentro de cada categoría y conservan el
valor original en la información emergente. Las consultas con series relacionadas
admiten hasta 50.000 registros; use el filtro de fecha para conjuntos mayores.

Los campos que muestran el icono de vínculo proceden de otro modelo relacionado. El
buscador permite localizar campos tanto por su etiqueta como por su nombre técnico.
El interruptor **Mostrar campos técnicos** habilita campos de auditoría, mensajería,
actividades y contadores internos que se ocultan por defecto.
El interruptor **Mostrar campos relacionados avanzados** habilita integraciones y
relaciones secundarias. Una búsqueda también consulta esos campos sin necesidad de
activar el catálogo completo.

Los usuarios solo ven los registros que les permiten los permisos del modelo original.

## Mapamundi

En **Detalle geográfico → Ciudades y municipios de Colombia**, seleccione
**Ciudad del cliente**, preferentemente `city_id` (municipio maestro con código
DANE) o `city` / **Cliente › Ciudad**. La vista se acerca a Colombia, muestra
marcadores y nombres de ciudades y añade un buscador y listado de municipios.
Pulse una ciudad para filtrar tabla e indicadores de su fuente; pulse otra vez
para quitar la selección. **Ver países** vuelve al mapa mundial; seleccionar
Colombia permite entrar al detalle cuando la fuente tiene Ciudad preparada.
El nivel configurado se guarda con **Actualizar visual**; los cambios durante
la consulta son temporales. Mientras se consulta el detalle de ciudades, los
indicadores de esa fuente se limitan a Colombia.

Las coordenadas son referencias de municipios, no domicilios de clientes. Se usa
primero el código DANE; los nombres se normalizan con su departamento. Un nombre
ambiguo sin departamento suficiente queda sin ubicar. Valores vacíos, «0» y no
identificables se conservan en **Sin ubicación en el mapa**. No se modifican ni
completan las fichas del cliente automáticamente.

Las referencias proceden de [DANE/DIVIPOLA](https://www.datos.gov.co/d/gdxc-w37w),
con corte a diciembre de 2024, bajo CC BY-SA 4.0; véase
[la atribución y licencia](static/src/data/COLOMBIA_DATA_LICENSE.md).
`tools/enable_customer_cities.py` activa el detalle en la hoja de ejemplo, prepara
campos compatibles y conserva las posiciones y formatos existentes.

En **Diseñar visualmente → Mapas** seleccione **Mapa por países** o **Mapa de
burbujas**. Use una fuente de clientes, pedidos o facturas. En **Ubicación / País**
seleccione `country_id` o **Cliente › País**; también se aceptan columnas de texto
con código ISO de dos letras (CO, US, ES) o nombre del país en el idioma activo,
inglés y español de Colombia cuando esos idiomas estén instalados.

Con **Cantidad** el mapa cuenta registros de la fuente; para contar clientes
distintos desde ventas use una medida `DISTINCTCOUNT([partner_id])`, o seleccione
una medida de ventas con Suma. Cambie color, unidades y decimales desde Formato.
El mapa incluye todos los países con datos; no aplica el límite de elementos de
las gráficas. Las dimensiones/medidas relacionadas o calculadas admiten hasta
100.000 registros; las agrupaciones directas por país usan consultas agregadas.

En **Ver tablero**, pulse un país para filtrar los componentes de esa misma fuente;
pulse de nuevo para quitar ese filtro. El mapa conserva los demás países como
contexto. **Ver registros** en el encabezado del mapa abre el listado del país.
Los controles +, − y mundo permiten acercar, alejar y restablecer; arrastre con
zoom para desplazar la vista. En el diseñador puede previsualizar y cambiar el
estilo entre áreas y burbujas.

Los países sin datos son grises. Los valores negativos se muestran en naranja;
el tamaño de las burbujas utiliza la magnitud y el valor conserva su signo.
**Sin ubicación en el mapa** conserva los grupos sin país, textos no reconocidos
y países sin geometría disponible; desde allí también se puede filtrar el detalle.
No se adivina un país a partir de una dirección o ciudad. Se utiliza el país actual
de la ficha; no se reconstruye la ubicación histórica del cliente.

`tools/build_customer_map.py`, ejecutado desde un shell Odoo, crea una hoja de
ejemplo **Mapa de clientes** con datos reales y prepara País en las fuentes de
ventas/facturas compatibles. Es optativo e idempotente mediante XML ID propios;
al volver a ejecutarlo restablece sus visuales. No modifica las fichas de clientes.

La geometría está incluida localmente; no se necesitan claves de mapas ni servicios
de geocodificación y los datos de clientes no se envían a un proveedor cartográfico.
La base es [Natural Earth 1:50m, Admin 0 Countries](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_countries.geojson),
de [dominio público](https://www.naturalearthdata.com/about/terms-of-use/).
`tools/build_world_map.py` reproduce el recurso SVG simplificado a partir del
GeoJSON original; su SHA-256 se conserva en el JSON generado. El mapa es para
análisis comercial por país y municipio de Colombia, sin puntos de dirección exacta.

## Tablas y columnas

En **Formato → Tamaño y ajuste de tabla** puede reducir la letra (8–32 px), el
espaciado de filas y activar texto en varias líneas. **Ajustar columnas al ancho**
distribuye todas las columnas dentro del visual. Desactive el ajuste para utilizar
anchos en píxeles y desplazamiento horizontal. Cada columna tiene un ancho base;
0 utiliza el reparto automático. Con el ajuste activo los anchos son proporcionales.

Arrastre el borde derecho de un encabezado en el diseñador para cambiar su ancho.
En el lienzo el cambio se guarda al soltar; en la vista previa se incorpora al
formulario y se guarda con **Actualizar visual**. El modo ajustado compensa el
ancho con la columna vecina para conservar el ancho total de la tabla.

En **Formato → Formato de números** seleccione Sin abreviar, Automático, Miles,
Millones, Miles de millones o Billones (10¹²), y hasta seis decimales. Por ejemplo,
7.533.520.941 se presenta como **7,53 mil M** o **7.533,52 M**. El formato afecta a
KPI, valores y ejes de gráficas y celdas numéricas. Cada columna puede heredar el
formato o elegir unidades y decimales distintos (por ejemplo, pedidos sin abreviar
y ventas en millones). El valor original se conserva en los datos, filtros y
detalle; se muestra al pasar el cursor sobre una tarjeta o celda. Automático usa
una escala común para cada visual o columna. Las tarjetas ajustan la letra al ancho
disponible para evitar recortar cifras largas.

Seleccione **Elementos del informe → Tabla**. En **Formato → Modo de tabla** elija
**Agrupada / resumen** para combinar campos de agrupación con medidas, o
**Registros / detalle** para mostrar valores individuales.

Agregue columnas desde **Agregar columna**, pulsando campos en Datos o arrastrándolos
a la zona de columnas. Cada columna permite editar el título, subir, bajar o quitar.
En modo agrupado, seleccione **Agrupar**, **Suma**, **Promedio**, **Mínimo**, **Máximo**
o **Cantidad** según el tipo del campo. Puede usar el mismo campo en varias columnas
con cálculos distintos. El orden y los títulos se conservan al guardar.

Los encabezados aparecen en la vista previa, el lienzo y el informe, incluso en tablas
ya existentes. La tabla respeta el límite de filas configurado y permite desplazarse
horizontalmente cuando contiene muchas columnas. Pulsar una fila del informe abre
los registros que la originan, respetando permisos y filtros.

## Metas manuales y filtros fijos

En el tablero, **Datos manuales** permite registrar metas y otras referencias
con columnas propias, sin agregar campos a los modelos comerciales de Odoo.
**Filtros fijos** permite asignar a los lectores reglas por asesor u otros valores.
Las metas pueden utilizarse en medidas con `REFSUM` y `REFVALUE`.

Consulte la [guía de tablas manuales y filtros por usuario](docs/TABLAS_MANUALES_Y_FILTROS.md)
para configurar el período, los cruces y los permisos.

## Hojas y reuniones

**Administrar hojas** permite ocultar pestañas, elegir sus lectores y bloquear
el diseño. **Presentación** muestra las hojas permitidas con navegación manual
o avance automático. Consulte la [guía de hojas y presentación](docs/HOJAS_Y_PRESENTACION.md).
