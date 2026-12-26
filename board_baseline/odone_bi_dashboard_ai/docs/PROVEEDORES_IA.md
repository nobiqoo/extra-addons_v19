# Elegir la IA para crear tableros

El asistente admite conexiones con **OpenAI, Anthropic/Claude, Google/Gemini,
DeepSeek, Mistral, Groq, xAI/Grok, OpenRouter, Azure OpenAI, Ollama y otras APIs
compatibles**. El catálogo es ampliable: el administrador puede añadir modelos
sin cambiar el código del módulo.

## Para el usuario

1. Abra su tablero y pulse **Asistente IA**.
2. En **IA y modelo**, elija una opción.
3. Revise las capacidades indicadas: **Texto**, **Imágenes** y **PDF**.
4. Escriba su solicitud, revise **Vista previa** y pulse **Aplicar propuesta**.

Los modelos sin clave o URL muestran **Sin configurar**. El administrador debe
completar su conexión antes de que se puedan enviar solicitudes. La selección se
recuerda para cada usuario y tablero.

Cambiar de modelo conserva el historial, los adjuntos y el texto que esté escribiendo.
La propuesta pendiente y su vista previa se invalidan para generar otra con la IA
elegida. Las respuestas nuevas indican qué proveedor y modelo las produjo.

Si hay un archivo incompatible, el asistente explica qué ocurre y bloquea el envío
hasta que elija un modelo compatible o quite el archivo. No descarta referencias
silenciosamente.

## Configuración del administrador

Abra **OdOne BI → Configuración → Proveedores IA**.

1. Seleccione un proveedor predefinido o cree una conexión.
2. Ingrese su **clave API**. OpenAI, Gemini y Claude pueden reutilizar la clave
   que ya esté configurada en Odoo; una clave específica en esta conexión prevalece.
3. Complete la **URL base** cuando corresponda, especialmente en Azure o servidores propios.
4. En **Modelos**, revise el identificador, su nombre y las capacidades reales.
5. Active **Ofrecer al usuario** para los modelos que quiera poner a disposición.

**Consultar modelos del proveedor** lee su catálogo e incorpora hasta 500 entradas
válidas por consulta, sin duplicar las ya registradas. Los modelos importados quedan
deshabilitados para que el administrador elija los apropiados. Puede agregar otros
identificadores manualmente. Un modelo para este asistente debe admitir llamadas a
herramientas y producir texto; audio, embeddings y generación de imágenes no son
modelos de conversación para crear estos tableros.

En **Configuración → Asistente IA**, active el asistente y, opcionalmente, elija
**Modelo inicial para nuevas conversaciones**. Las conversaciones existentes
conservan su selección. **Modelo OpenAI** continúa controlando la opción original
**OpenAI · Configuración actual**.

Cada conexión permite ajustar la espera del catálogo de modelos y el límite de
tokens. El asistente espera la respuesta del proveedor durante la generación.
El servidor Odoo y el proveedor pueden aplicar sus propios límites de tiempo.
Cada turno admite hasta seis llamadas al proveedor y diez consultas a herramientas.

## Particularidades de las conexiones

| Proveedor | Conexión predefinida | Qué completar |
| --- | --- | --- |
| OpenAI | Responses API | Clave propia o la existente en Odoo. |
| Claude | Anthropic Messages | Clave Anthropic o la existente en Odoo. |
| Gemini | API nativa Gemini | Clave Google/Gemini o la existente en Odoo. |
| DeepSeek, Mistral, Groq | Chat Completions | Clave del proveedor y un modelo habilitado en su cuenta. |
| Grok | Responses API | Clave xAI y modelo habilitado. |
| OpenRouter | Chat Completions | Clave OpenRouter e identificador completo del modelo. |
| Azure OpenAI | Responses API v1 | URL del recurso, clave y nombre de su despliegue. |
| Ollama | Chat Completions local | URL de Ollama y nombre exacto de un modelo instalado con soporte de herramientas. |
| Otra API compatible | Formato elegido por el administrador | URL base, autenticación y modelo de la API. |

La URL de Ollama se interpreta **desde el servidor de Odoo**. Si Ollama está en
otra máquina, use su dirección accesible desde ese servidor. Este módulo no
descarga modelos ni arranca un motor de IA en el equipo. El modelo de ejemplo
local viene deshabilitado hasta que el administrador prepare el servidor.

Para Azure, use una URL como `https://RECURSO.openai.azure.com/openai/v1` y el nombre
real de su despliegue. Los catálogos generales de Azure no sustituyen ese nombre.

Los formatos Responses, Anthropic y Gemini admiten referencias PDF cuando el modelo
elegido las soporta. La conexión Chat Completions del módulo admite texto e imágenes;
para un PDF, elija uno de los formatos con soporte nativo o adjunte capturas.

Los identificadores predefinidos son ejemplos verificables en la documentación
consultada el 17 de noviembre de 2026. La disponibilidad depende del proveedor y
de la cuenta. Actualice su catálogo si un proveedor retira o cambia un modelo.

## Permisos y funcionamiento

- Solo los administradores configuran conexiones, claves y modelos.
- El catálogo que recibe el usuario contiene nombres, capacidades y estado de
  configuración; no contiene claves ni direcciones internas de los servidores.
- Se conservan los permisos del tablero, las hojas, las fuentes y los filtros fijos.
- Todas las propuestas pasan por las mismas comprobaciones de campos, fórmulas,
  filtros y diseño de Odoo, independientemente de la IA elegida.
- La IA propone cambios. **Vista previa** los comprueba y revierte sus escrituras
  temporales; **Aplicar propuesta** los guarda después de la revisión del usuario.
- El contexto contiene metadatos permitidos, instrucciones e historial. Las filas
  e importes de la vista previa no se envían al proveedor. Los documentos que el
  usuario adjunta sí se envían al modelo elegido al pulsar **Enviar**.
- Para retirar un modelo en uso, desactive **Ofrecer al usuario** o su conexión.
  El usuario deberá elegir otra IA; su conversación no cambia silenciosamente a OpenAI.

La clave de una API corresponde a su servicio de API. Los planes de las aplicaciones
de chat y los permisos de modelos de cada cuenta se gestionan con el proveedor.
Las solicitudes del asistente utilizan la cuenta configurada por el administrador.

## Verificación

Se probaron los cuatro protocolos con respuestas controladas, incluido el recorrido
de herramientas y la conservación de firmas de razonamiento. También se comprobaron
los permisos sobre claves, referencias compatibles, modelos deshabilitados,
cambio de modelo, invalidación de propuestas y flujo de vista previa/aplicación.

La prueba de navegador utilizó una API local simulada para recorrer el envío, la
consulta de campos y la aplicación de un indicador. Se verificó escritorio y teléfono.
Estas pruebas no acreditan saldo, permisos o disponibilidad de cuentas externas;
la configuración real se confirma con una solicitud del usuario al modelo elegido.

- [Selector en escritorio](pruebas/selector-ia-escritorio.png)
- [Selector en teléfono](pruebas/selector-ia-telefono.png)
- [Configuración de conexión](pruebas/configuracion-proveedor.png)

## Documentación de los protocolos

- [OpenAI: salidas estructuradas](https://developers.openai.com/api/docs/guides/structured-outputs).
- [Claude: API y autenticación](https://platform.claude.com/docs/en/api/overview),
  [herramientas](https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools).
- [Gemini: llamadas a funciones](https://ai.google.dev/gemini-api/docs/function-calling).
- [DeepSeek: llamadas a herramientas](https://api-docs.deepseek.com/guides/tool_calls/).
- [Mistral: Chat Completions](https://docs.mistral.ai/inference/conversations/chat-completion).
- [Groq: compatibilidad OpenAI](https://console.groq.com/docs/openai).
- [Grok: API REST](https://docs.x.ai/developers/rest-api-reference/inference).
- [OpenRouter: API](https://openrouter.ai/docs/api/reference/overview).
- [Azure: Responses API](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/responses?view=foundry-classic).
- [Ollama: compatibilidad OpenAI](https://docs.ollama.com/api/openai-compatibility).
