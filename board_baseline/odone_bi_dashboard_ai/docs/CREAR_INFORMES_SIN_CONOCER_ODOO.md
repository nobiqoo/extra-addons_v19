# Crear informes usando tus datos e indicadores

El asistente puede partir de los cálculos y gráficos que ya creaste. No necesitas
escribir nombres internos de modelos, rutas de campos ni fórmulas para pedir un
informe. Las instrucciones al proveedor usan metadatos autorizados, no filas de
clientes, facturas o pedidos.

## Con el asistente IA

1. Abre un tablero que puedas editar y pulsa **Asistente IA**.
2. Abre **Preparar mi informe**. En **Datos del informe**, elige la fuente que
   contiene tus indicadores.
3. Marca los indicadores deseados. **Cálculo existente** identifica una fórmula
   ya preparada. Puedes buscar por su nombre, como «Margen» o «Cumplimiento».
4. Opcionalmente, abre **Reutilizar mis gráficos** y marca los que quieras copiar
   desde otros informes propios. La copia conserva sus medidas y filtros; el
   gráfico original no cambia.
5. Elige **Ejecutivo**, **Financiero**, **Compacto** o **Conservar estilo**.
   Los estilos ajustan tamaños, tipografía, espaciado y guías. La IA recibe una
   paleta coherente y respeta los colores que pidas expresamente. Conservar estilo
   mantiene los colores y la tipografía del gráfico reutilizado.
6. Describe tu objetivo, por ejemplo:

   «Con mis indicadores de ingresos, gastos y resultado, arma una tabla como la
   referencia. Agrega arriba indicadores destacados y debajo mis gráficos.
   Usa las fórmulas que ya tengo, sin reemplazarlas por el informe contable fijo».

   También puedes pulsar **Enviar** sin escribir después de elegir tus datos.
7. Abre **Vista previa** y, cuando te sirva la propuesta, pulsa **Aplicar propuesta**.

Cambiar la selección o el estilo conserva la conversación y los archivos, e
invalida la propuesta pendiente para que la siguiente revisión use la selección
actual. Elegir datos, buscar y preparar fuentes no consume la API generativa;
se consulta al proveedor al pulsar **Enviar**.

En el teléfono, abre **Mostrar opciones del tablero** para acceder al asistente.

## Datos de otra área

Un administrador de BI puede abrir **Agregar datos de otra área**, seleccionar
**Ventas confirmadas**, **Facturas de clientes**, **Compras confirmadas**,
**Clientes**, **Apuntes contables**, **Oportunidades** o **Entregas realizadas**,
y pulsar **Preparar datos**. Solo aparecen las áreas instaladas y que su usuario
puede leer.

Se prepara una fuente BI con pocos campos claros, una fecha adecuada y un filtro
comercial inicial. No hace falta buscar el modelo técnico ni preparar miles de
campos. Para pedidos, se incluyen importes calculados en moneda de la compañía
mediante la tasa del pedido. Esos cálculos pertenecen a BI; no agregan columnas
al modelo de ventas o compras. Los datos transaccionales se acotan a la compañía
del tablero; los contactos conservan las reglas de visibilidad de Odoo.

La IA también puede encontrar datos por palabras del negocio y preparar estas
fuentes si el usuario tiene permisos de configuración. Los demás diseñadores
pueden usar fuentes preparadas. No se amplían permisos contables, comerciales
ni de configuración.

## Tabla de mis indicadores, sin IA

En **Diseñar visualmente → Elementos del informe → Tabla de mis indicadores**:

1. Elige tus datos y pulsa **Agregar mis cálculos**, o agrega indicadores uno a uno.
2. En cada fila, selecciona un indicador existente. Una medida usa **Valor del
   cálculo**; una columna calculada o un importe usa **Suma**, **Promedio**, etc.
3. Añade **Encabezados**, cambia los títulos y ordena las filas con las flechas.
4. Usa **Total** o **Resultado destacado** para destacar una medida. Cada fila
   conserva su cálculo: no se suman automáticamente porcentajes o ratios de otras filas.
5. Opcionalmente, elige **Fecha para esta visual** y **Mismo período del año
   anterior**. La fecha se aplica solo a esta tabla, sin cambiar la fuente que
   utilizan los demás informes. Los filtros Desde/Hasta y los filtros protegidos
   siguen aplicándose.
6. Revisa la vista previa y guarda. Puedes cambiar fondo, letra, bordes, unidades
   y tamaño desde el diseñador habitual.

Esta tabla funciona con cualquier fuente compatible, no solo con Contabilidad.
El visual **Estado de resultados** sigue disponible para el informe contable
predefinido; **Tabla de mis indicadores** permite construir tu propia estructura
con tus fórmulas, incluso para metas, ventas, compras o indicadores operativos.

## Límites prácticos

Una selección guiada admite hasta 12 indicadores y 8 gráficos; una propuesta,
hasta 12 visuales y 6 cálculos nuevos; una tabla de indicadores, hasta 40 filas.
Los gráficos reutilizables son propios y accesibles con sus datos y campos actuales.
La búsqueda permite encontrar gráficos anteriores sin cargar todos a la vez.
Las relaciones y filtros usan las capacidades existentes de BI; no se ejecuta
código ni se crean modelos de negocio desde una respuesta de IA.
