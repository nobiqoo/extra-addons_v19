# Asistente IA para OdOne BI

Complemento opcional de `odone_bi_dashboard` con selector de proveedores y modelos.
Forma parte de la carpeta contenedora `board_baseline`. Instala automáticamente
el diseñador BI del que depende; no requiere `sale_baseline`.
Utiliza el módulo nativo `ai` de Odoo Enterprise 19.

Incluye un [constructor guiado con datos, cálculos y gráficos propios](docs/CREAR_INFORMES_SIN_CONOCER_ODOO.md).
Conserva la conexión OpenAI del módulo estándar `ai` y añade adaptadores Responses,
Chat Completions, Anthropic y Gemini sin modificar el código estándar ni requerir
el complemento Anthropic. Consulte la [guía de proveedores](docs/PROVEEDORES_IA.md).

## Configuración

1. Instalar **OdOne BI - Asistente IA**.
2. Como administrador, abrir **OdOne BI → Configuración → Asistente IA**.
3. Ingresar la clave API de OpenAI, activar el asistente y elegir el modelo.
   Se reutiliza `ai.openai_key`; también se admite `ODOO_AI_CHATGPT_TOKEN` en el servidor.
4. Añadir definiciones comerciales en **Reglas del negocio** y guardar.
   Para otras IAs, abrir **Configuración → Proveedores IA**, ingresar su clave,
   verificar modelos y capacidades y habilitar las opciones que usarán los usuarios.
5. Abrir un tablero propio y pulsar **Asistente IA**. Describir el informe, revisar
   **Vista previa** y pulsar **Aplicar propuesta**. Los visuales se pueden editar
   posteriormente con el diseñador habitual.
   El selector **IA y modelo** permite cambiar de proveedor conservando el historial
   y los adjuntos; una propuesta pendiente debe generarse de nuevo después del cambio.

La clave debe generarla el titular de la cuenta en la plataforma de OpenAI. La
instalación no crea credenciales ni realiza solicitudes externas automáticamente.

Al proponer cálculos, el asistente recibe un catálogo acotado de las definiciones
existentes. Odoo reutiliza las fórmulas equivalentes de la misma fuente. Si un
código ya existe con otra definición, asigna un código libre y adapta las referencias
de la propuesta sin sobrescribir las medidas anteriores. Se comprueba también al
previsualizar y aplicar, para admitir definiciones creadas después de la propuesta.

## Referencias de diseño: imágenes y PDF

Dentro de **Asistente IA**, pulsar **Adjuntar referencia**, seleccionar una captura
o PDF del informe deseado y escribir, por ejemplo: «Crea una hoja con esta
distribución usando las ventas confirmadas». También se puede pulsar **Enviar**
sin escribir para pedir una propuesta basada en los archivos adjuntos.

Se admiten PNG, JPG, WEBP y PDF sin contraseña: hasta **3 archivos**, **10 MB por
archivo**, **20 MB en total**, **20 páginas por PDF** y 20 millones de píxeles por
imagen. La miniatura o el enlace permite revisar el archivo; **Quitar** lo excluye
de las siguientes consultas. Los archivos se conservan al cerrar el asistente.

El modelo usa las referencias para proponer títulos, tipos de gráfico, colores,
posiciones y tamaños en el lienzo de 1.200 px. **Vista previa** muestra la
distribución y una muestra con datos autorizados de Odoo; **Aplicar propuesta**
guarda el diseño. Las visuales nuevas se agregan debajo del contenido. También se
puede pedir corregir una visual existente: la propuesta la identifica como
**Actualizar existente**, conserva su posición si no se solicita moverla y mantiene
los anchos y formatos de las columnas que conserva. Se puede pedir una hoja nueva
para reproducir una página completa.
Los tamaños y posiciones propuestos se ajustan al ancho del lienzo y al tamaño
mínimo de cada visual. La distribución evita que las visuales nuevas se tapen;
la vista previa y la aplicación usan la misma colocación. Los campos, fórmulas
y permisos conservan sus validaciones.
No se importan como datos las cifras o nombres de las capturas. Los elementos sin
equivalente en el diseñador pueden requerir adaptación. Cada propuesta afecta a
una hoja; para un PDF con varias páginas se puede indicar cuál usar.

La IA conoce la lectura móvil, los filtros de cada visual y columna, la selección
de datos para filtrar otras visuales, los filtros fijos por usuario, las audiencias
y el bloqueo de hojas y la presentación. Puede validar fórmulas mediante el
comprobador nativo antes de devolverlas. Recibe los dominios y las fechas de las
fuentes para distinguir pedidos, facturas y apuntes contables y avisar si falta
configurar el filtro de período. La configuración y las cifras del informe
existente solo cambian cuando el usuario revisa y aplica una propuesta.

Véase la [guía de móvil, filtros y revisión del asistente](../odone_bi_dashboard/docs/MOVIL_FILTROS_Y_ASISTENTE.md).

Los documentos son privados por usuario y conversación, almacenados en la base
de datos con control de acceso, sin enlaces públicos. Se envía su contenido a
OpenAI al pulsar **Enviar**, junto con la consulta; **Limpiar conversación** elimina
también los documentos. Adjuntar o quitar un archivo invalida la propuesta
pendiente para que se genere y previsualice otra con las referencias actuales.
Usar un modelo de OpenAI compatible con visión y PDF (por defecto `gpt-4.1-mini`).

## Contexto y funciones

Las instrucciones del módulo están en `data/instructions.txt`. En cada consulta se
añaden las fuentes accesibles, la hoja actual, los visuales existentes, fecha,
compañía, moneda y reglas del negocio configuradas por el administrador. El modelo
consulta rutas, etiquetas, tipos, valores de selecciones y fórmulas mediante una
herramienta de búsqueda paginada. No se envían filas de clientes o facturas ni se
envía la clave dentro del contexto. El texto que escribe el usuario y el contenido
de las referencias que adjunte sí se envían.

Historial privado por usuario y tablero, limitado a 20 mensajes. Se conserva en
Odoo; las solicitudes usan `store=false`. Los archivos no se duplican en el
historial JSON ni en los metadatos. **Limpiar conversación** elimina el historial,
la propuesta y los archivos de esa conversación.

Se pueden proponer hasta 12 visuales y 6 cálculos por mensaje, hojas nuevas,
filtros con selección múltiple, tablas de hasta 20 columnas, gráficos, mapas,
colores y unidades. Usa las mismas fórmulas y validaciones del diseñador.

Cada visual incluye `limit`: **0** muestra todos los resultados; un número positivo
incluye esa cantidad de categorías o filas. Si se piden 30, la propuesta y el visual
guardado usan 30; si se pide mantenerlo general, usan 0. Las propuestas antiguas
que no incluían esta propiedad conservan su cantidad anterior (10 por defecto).
La cantidad del eje no limita las series de la leyenda. El asistente conoce esta
diferencia y utiliza producto en el eje al solicitar ventas por producto.

## API de Odoo

Operaciones mediante el RPC autenticado de Odoo, con los permisos del usuario:

- `bi.dashboard.get_ai_assistant(dashboard_id)`: estado y conversación propia.
- `bi.ai.session.ask([session_id], message, page_id)`: explicación o propuesta.
- `bi.ai.session.upload_references([session_id], files)`: carga atómica de una
  lista de `{name, data}` con contenido base64; valida los límites y el contenido
  real. Devuelve metadatos y enlaces autenticados, nunca los bytes del documento.
- `bi.ai.session.remove_reference([session_id], reference_id)`: quita un archivo
  de la conversación propia e invalida la propuesta anterior.
- `bi.ai.session.preview_plan([session_id], token)`: prueba la propuesta con los
  datos autorizados y revierte las escrituras temporales antes de responder.
- `bi.ai.session.apply_plan([session_id], token)`: aplica una propuesta previamente
  previsualizada, en una sola transacción. El token queda invalidado al aplicarse.
- `bi.ai.session.clear_history([session_id])`: elimina historial y propuesta.

Las propuestas solo permiten operaciones declaradas: crear hojas, crear o ajustar
visuales de la hoja original y crear cálculos BI. No ejecutan código de la IA, SQL ni cambios de permisos. Cada campo,
fuente, fórmula, dominio y visual se valida en Odoo. La vista previa no envía sus
resultados al proveedor y tampoco deja guardados los registros temporales.

La conexión original OpenAI usa Responses API con salida JSON estricta. Las otras
conexiones normalizan sus mensajes y herramientas y usan la misma validación local
del plan. Máximo 4 solicitudes y 8 llamadas a herramientas por mensaje; límite
predeterminado de 6.000 tokens de salida por solicitud, configurable por conexión.
No hay modo demo automático ni respuestas
simuladas en producción. Las pruebas automatizadas sustituyen el transporte.

Referencias de OpenAI Docs:

- [Function calling](https://developers.openai.com/api/docs/guides/function-calling)
- [Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [API keys](https://developers.openai.com/api/docs/guides/api-keys)
- [PDF inputs](https://developers.openai.com/api/docs/guides/file-inputs)
- [Image inputs](https://developers.openai.com/api/docs/guides/images-vision?api-mode=responses)
