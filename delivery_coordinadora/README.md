# Coordinadora (transportista)

Conector de Coordinadora para Odoo 19, integrado a las entregas y al rutero (lotes de traslado).

| Función | SOAP (servicio actual de Safra) | Suite REST |
|---|---|---|
| Guía + rótulo | `Guias_generarGuia` + `Guias_imprimirRotulos` | `POST /suite/guias` + `POST /etiquetas/imprimir` |
| Cotización | — | `POST /cotizador/nacional` |
| Anulación | `Guias_anularGuia` | JSON-RPC `Guias_reportarNovedad` (novedad 3) |
| Seguimiento | JSON-RPC `Seguimiento.simple` + webhook | Igual |

- **Webhook:** `POST /coordinadora/push/tracking?token=<secreto>`. El secreto se genera en el método de envío y Coordinadora envía Pub/Sub con el JSON en base64.
- **Ciudad:** `res.city.dian_code` + `000` (código de 8 dígitos).
- **Una guía por grupo de entregas:** `stock.picking._coordinadora_grupo()` devuelve las entregas que viajan juntas (por defecto, solo la entrega; el cotizador de Safra agrupa las del mismo lío). El valor declarado es la suma del precio antes de IVA de lo que va en las entregas.
- **Rechazo y reintento:** si Coordinadora rechaza una guía, el motivo queda en la entrega y se usa «Reintentar guía». «Anular guía» pide el motivo.
- **Guías anuladas:** la acción planificada «Coordinadora: revisar guías anuladas» corre todos los días a las 6:30 a. m. (Colombia) y consulta las guías de los últimos 30 días sin entregar. Mientras Coordinadora no confirme su catálogo de estados, una guía cuenta como anulada si la respuesta de `Seguimiento.simple` dice «anul».
- **Pendientes de la Suite con Coordinadora:** forma de la respuesta de guías y etiquetas, anulación por REST y catálogo de estados. Por eso se recomienda SOAP para la salida en vivo.
