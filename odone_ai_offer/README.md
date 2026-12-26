# Od.One — Agente comercial de proyectos (Odoo 19)

Estudio de ofertas con un agente de IA. Arma, modifica y responde preguntas sobre la propuesta. Genera el PDF con el diseño de la empresa y lo vuelca a la cotización nativa.

## Flujo
1. **Ventas › Ofertas con IA**, o el botón **Oferta con IA** en la oportunidad del CRM o en la cotización.
2. En el **estudio** (chat a la izquierda, vista previa en vivo a la derecha):
   - 📎 Cargue los insumos: RFP, notas de levantamiento, correos o imágenes. Los PDF y las imágenes se envían a la IA en su formato original.
   - 🎤 Dicte por voz (Chrome o Edge, español de Colombia) o escriba.
   - Pregunte ("¿qué falta para cerrar la oferta?") o pida cambios ("pasa nómina a Fase 2", "deja el total en 380 M sin IVA", "agrega una diapositiva de funcionalidad estándar de inventarios").
   - Cada cambio crea una **versión** (v1, v2…) que se puede restaurar.
3. **Agregar a la oferta** escribe en la cotización:
   - Una línea por módulo o servicio, con un producto por tipo (implementación, desarrollo, integración, capacitación, consultoría).
   - Los adicionales en una sección **opcional** nativa de Odoo 19, con cantidad 0, para que el cliente los elija en el portal.
   - Notas de soporte y del plan de pagos.
   - El **PDF de la propuesta como encabezado del Quote Builder**.
   - El valor esperado de la oportunidad en el CRM.
   Si se repite, reemplaza solo las líneas que generó el módulo; las líneas manuales se conservan.

## Agente comercial
Además de construir la oferta, el agente trabaja como asesor comercial:
- **Contexto:** lee la oportunidad del CRM (etapa, probabilidad, ingreso esperado, contacto, actividades pendientes y los últimos mensajes y correos del historial de la oportunidad y de la cotización). También lee las **ofertas anteriores** de la empresa (cliente, sector, estado ganada, enviada o perdida, duración, subtotal y valor por módulo) como referencia de precios.
- **Asesoría:** compara el precio con ofertas similares, sugiere cómo responder objeciones (precio, tiempo, competencia), arma guiones de llamada y propone la estrategia de cierre.
- **Acciones en Odoo**, solo cuando el comercial lo pide. Es una lista cerrada; cualquier otra acción se ignora:
  - agendar una actividad de seguimiento,
  - registrar una nota interna en la oportunidad o en la cotización,
  - actualizar la probabilidad, el ingreso esperado y la prioridad de la oportunidad,
  - redactar el **correo de envío**. Aparece el botón «Revisar y enviar correo», que abre el redactor de Odoo con el contacto, el asunto, el cuerpo y la propuesta en PDF adjunta. **Nunca envía nada solo.**
- **Voz:** 🎤 dictado y 🔈 respuestas leídas en voz alta. Para cambiar el PDF hablando, use el **Modo voz** (ver abajo).

## Agente por voz: cambios sobre el PDF hablando
El botón **🎧 Modo voz** abre una conversación continua: hablas, el agente cambia la propuesta, la vista previa salta a la página modificada y la resalta, el agente confirma en voz qué cambió y vuelve a escuchar.
- **Por número de página:** «en la página 9 cambia el título por…», «en la página 14 sube capacitación a 10 millones». En cada mensaje Odoo le entrega al agente el **mapa del PDF**: qué hay en cada página y la ruta exacta del contenido (la página N del PDF no es la diapositiva N: hay portada, índice, resumen, continuaciones y páginas ocultas).
- **Lo que estás viendo o seleccionaste:** toca una tarjeta, fila o título en la vista previa y di «quita esto» o «cambia este título por…». El estudio también le dice al agente qué página tienes en pantalla.
- **Verificación:** si el comercial nombró una página y el cambio cae en otra, no se aplica: el agente pregunta y se confirma con «sí, aplícalo» (o el botón). Si una ruta no existe, no se crea versión.
- **Confirmación exacta:** el resumen de cambios y los totales nuevos los calcula Odoo comparando las versiones, no la IA.
- **Comandos inmediatos** (sin IA): «deshacer», «ve a la página 5», «siguiente / anterior», «última página», «descarga el PDF», «agrégala a la cotización», «para», «quita la selección», «salir del modo voz».
- **Motor de voz:** sin configuración usa la voz del navegador (Chrome o Edge). En **Ventas › Configuración › Agente por voz** se puede elegir **OpenAI** (gpt-4o-transcribe y gpt-4o-mini-tts) o **Gemini**: el dictado se graba y se transcribe en el servidor (funciona en cualquier navegador, con corte automático al dejar de hablar) y las respuestas se leen con voz natural.

## Seguimientos al cliente (WhatsApp o correo)
- Al **Agregar a la oferta**, el agente programa los seguimientos según la cadencia configurada: por defecto días 3, 7 y 14, nunca más allá del máximo de días (14 por defecto). Siempre caen en día hábil a las 10 a.m. El comercial también puede pedirlos en el chat: *"escríbele al cliente en 2 días"*, *"cancela los seguimientos"*.
- Antes de escribir, el agente revisa si el cliente ya respondió (correo, WhatsApp o portal), si la cotización se confirmó o se canceló y si la oportunidad se ganó o se perdió. En cualquiera de esos casos **no escribe** y cancela lo pendiente.
- El agente redacta el mensaje con el contexto del negocio. Si la IA no responde, usa un texto base.
- **Envío automático o con aprobación**, configurable:
  - por comercial: Usuarios › pestaña *Ofertas con IA*;
  - por oferta: «Según el comercial», «Con aprobación» o «Envío automático».

  Con aprobación, el comercial recibe una actividad y lo envía con un clic, desde el estudio («Aprobar y enviar», «Otra redacción», «Cancelar») o desde la pestaña *Seguimientos*.
- Si el cliente responde, el agente cancela lo pendiente, resume la respuesta, sugiere la probabilidad, crea una actividad para el comercial y, si el cliente pidió tiempo, reprograma un seguimiento.
- Solo se envía en horario hábil: lunes a viernes, de 8 a.m. a 6 p.m., configurable. Una tarea programada lo revisa cada 30 minutos.
- **WhatsApp** (módulo WhatsApp de Odoo Enterprise). Para dejarlo listo:
  1. Pulse «Crear plantillas de WhatsApp» en la configuración.
  2. Envíe las 4 plantillas a aprobación de Meta desde WhatsApp › Plantillas.

  Meta solo permite que la empresa inicie conversaciones con plantillas aprobadas. El agente llena el mensaje personalizado ({{3}}) y Odoo pone el nombre, el comercial y el enlace a la propuesta.

## Diseños base
Cada diseño define la **orientación de las páginas**: vertical tamaño carta (por defecto) u horizontal tipo diapositiva 16:9. La diagramación se adapta sola: en vertical hay máximo 3 columnas de tarjetas, más filas por página, portada apilada y pasos en rejilla.

**Ventas › Ofertas con IA › Diseños base**: cargue ofertas reales o diseños de referencia (PDF o imágenes) y pulse **Analizar con IA**. La IA extrae la paleta, la tipografía, las reglas de diseño y tono, y una oferta de ejemplo completa. Desde ese momento las ofertas nuevas se construyen sobre ese diseño. Trae precargado el diseño **Propuesta de Implementación Od.One**, tomado de la oferta S01492 de Industrias Bisonte.

Diseños de diapositiva disponibles: portada, texto_imagen, logos, cifras, tarjetas (claras o azules), pasos, línea de tiempo, dos columnas, tabla, destacado, equipo, metodología, roadmap (Gantt), inversión, opcionales, plan de pagos, soporte, **html libre** (para diapositivas diseñadas por la IA) y cierre.

## PDF de la propuesta
- Encabezado con logo y número de propuesta, pie con sección, versión y «Página X de N», tipografía del diseño incrustada.
- Portada con ficha (cliente, propuesta, fecha, vigencia, inicio, duración, comercial).
- Páginas que Odoo agrega solas si la oferta no las trae: **índice** con números de página reales, **resumen ejecutivo** con las cifras clave y **aceptación** con firmas (`meta.estructura_automatica = false` las desactiva).
- Páginas nuevas: **alcance** (incluye / no incluye) y **condiciones comerciales** (vigencia, moneda, forma de pago y políticas de la base de conocimiento).
- Inversión agrupada por tipo con subtotales y distribución; plan de pagos y soporte con indicadores; Gantt con años, meses y barras por fase.
- La paginación se calcula por la altura del contenido: las tablas y tarjetas largas pasan a una página de continuación y los totales nunca se cortan. La página de logos se omite si no hay logos cargados.
- **Revisión** (botón en el estudio): secciones faltantes, datos [POR CONFIRMAR] con su página, plan de pagos que no suma 100 %, páginas vacías. El agente también la recibe.

## Diseños base: cargar un diseño nuevo y que la propuesta se adapte
1. **Ventas › Ofertas con IA › Diseños base › Nuevo**: cargue el PDF o las imágenes de referencia. El módulo **extrae sus fotos e ilustraciones** (pestaña *Imágenes de la referencia*) y propone la más grande como portada; con un clic se elige otra como portada o como imagen decorativa.
2. **Analizar con IA**: la IA extrae paleta, tipografía del texto y de los títulos (18 familias incluidas, sans y serif), orientación, reglas y tono, una oferta de ejemplo, qué imagen usar en la portada y el **estilo** de la propuesta:
   - Portada: imagen arriba y ficha abajo · imagen a página completa · dividida · minimalista.
   - Tarjetas: línea de color · sólidas · contorno · sombra.
   - Encabezado de página: línea · banda de color · solo texto.
   - Títulos: con barra · con número de sección grande · simples.
   - Tablas: encabezado de color · encabezado claro. Esquinas: suaves · rectas · redondeadas.
   Todo queda editable en la ficha del diseño.
3. En el estudio, el selector de diseño cambia colores, letras y estilo al instante. El botón **✨ (Rearmar con este diseño)** le pide al agente reorganizar la propuesta con el orden de secciones, los tipos de página y el tono del diseño, como una versión nueva que se puede deshacer. Los valores, las fases, el alcance, el plan de pagos, el soporte y los datos del cliente **no cambian**: Odoo los conserva aunque la IA los reescriba.
4. Por oferta (también por voz): «pon las tarjetas solo con contorno», «portada con la imagen completa», «títulos con número»… El agente lo guarda en `/meta/estilo` solo para esa oferta.

## Precios
La IA **no calcula totales**. Odoo aplica el IVA, el plan de pagos (anticipo más cuotas, o hitos; la última cuota absorbe el redondeo) y el soporte. Los valores se editan también a mano en la pestaña *Valores* de la oferta.

## Configuración
**Ventas › Configuración › Ofertas con IA**: proveedor (Claude, OpenAI o Gemini), API key, modelo, IVA, tarifa hora y máximo de tokens.
Administre también la **Base de conocimiento** (quiénes somos, políticas, catálogo) y los **Logos de clientes**.

## Notas técnicas
- Dependencias: `sale_management`, `sale_crm`, `sale_project`, `sale_pdf_quote_builder`, `mail` y, de Odoo Enterprise, `whatsapp` y `sale_subscription`. Un solo módulo: solo se instala en bases Enterprise.
- Pendiente de validar en Enterprise 19: el envío por WhatsApp (`whatsapp.composer`) y la creación de suscripciones se probaron con una simulación de esas APIs.
- PDF vertical (carta 216 x 279 mm) u horizontal (16:9, 338 x 190 mm), según el diseño, con wkhtmltopdf. En Odoo.sh (wkhtmltopdf con *patched qt*) la escala es 1:1. En servidores con wkhtmltopdf sin parche, el módulo compensa con un zoom CSS automático (parámetro `odone_ai_offer.unpatched_zoom`, 1.30 por defecto).

## Flujo de venta nativo de Odoo
La oferta es el punto de partida; desde la cotización todo sigue la venta normal de Odoo:
1. **Agregar a la oferta** crea o actualiza la cotización nativa (`sale.order`): líneas por módulo, adicionales opcionales, notas, vigencia, el PDF como encabezado y el **plazo de pago nativo** con el plan de la oferta (p. ej. «Anticipo 30% + 11 cuotas mensuales»; se crea en Contabilidad › Configuración › Plazos de pago si no existe).
2. Se envía y se confirma como cualquier cotización (portal, firma, «Confirmar»). La oferta pasa a **Venta confirmada** y muestra botones a la cotización y a sus facturas.
3. **Facturación:** la venta queda «Para facturar» (los servicios se facturan sobre lo pedido) y se factura con el botón nativo **Crear factura**: factura regular, o anticipo por porcentaje o monto fijo; la factura final descuenta los anticipos. Nada se factura solo.
4. **Suscripción:** el soporte queda como **cotización de suscripción nativa** (Suscripciones) ligada al contrato y al proyecto, con una actividad para el gerente de proyecto; al confirmarla en la salida en vivo, Suscripciones factura cada periodo.

## Contrato Od.One (al confirmar la cotización)
- Crea el **contrato** (CTR/año/consecutivo) con el cliente, la oferta de origen, el comercial, el gerente de proyecto y los contactos del cliente con su rol.
- Crea el **proyecto** ligado a la venta, con un hito por cada fase de la oferta y el **plan de trabajo**:
  - etapas Por hacer, En curso, En validación del cliente y Terminada (si el proyecto no tiene);
  - una tarea por **fase**, con su hito, fecha de inicio y fin según los meses de la fase, y una subtarea por cada **entregable**;
  - una tarea por **módulo o servicio** de la inversión, en su fase (la que indica la oferta en `fase` o, si falta, la que más se parece por nombre), ligada a su línea de venta y con horas estimadas (las horas de la oferta o valor ÷ tarifa hora). La gerencia de proyecto va transversal a todo el proyecto;
  - todo asignado al gerente de proyecto. Si se vuelve a ejecutar no duplica, y las ventas posventa del contrato agregan sus tareas al mismo proyecto.
- **Posventa:** desde el contrato se crean ofertas con IA o cotizaciones que quedan ligadas al mismo contrato.
- **Qué hay que facturar:** el contrato resume, desde las ventas y facturas nativas, las facturas por validar, el saldo de cada venta y el soporte.
- **Inicio del soporte**, por oferta: fecha fija, estimada (duración del proyecto + 1 mes) o sin fecha.
- Deja en **Suscripciones** la cotización de **soporte** (con la fecha de inicio según la opción elegida), al contacto de facturación y ligada al proyecto; se confirma al salir en vivo.
