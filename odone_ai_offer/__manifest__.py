{
    "name": "Od.One - Agente comercial de proyectos",
    "summary": "Estudio de ofertas con agente de IA (chat y voz), diseños base, PDF tipo propuesta y sincronización con la cotización de Odoo",
    "description": """
Estudio de ofertas con IA de Od.One
===================================
* Agente conversacional (texto y voz) que arma, modifica y responde preguntas sobre la oferta.
* Modo voz: cambios sobre el PDF hablando, por número de página o tocando un elemento de la vista previa,
  con mapa de páginas, verificación, resumen exacto de cambios, deshacer y voz en el servidor (OpenAI o Gemini).
* PDF completo: índice, resumen ejecutivo, alcance, condiciones y aceptación, paginado sin cortes.
* Diseños con variantes de estilo (portada, tarjetas, encabezado, títulos, tablas, esquinas), 18 tipografías,
  imágenes extraídas del PDF de referencia y «Rearmar con este diseño» conservando las cifras.
* Diseños base: se cargan ofertas/diseños de referencia (PDF o imágenes); la IA extrae paleta,
  estructura de diapositivas y tono, y construye las nuevas ofertas sobre ellos.
* Contenido por diapositivas con biblioteca de diseños (tarjetas, cifras, pasos, línea de tiempo,
  tablas, roadmap, inversión, plan de pagos, soporte, HTML libre).
* Motor de precios determinístico (IVA, plan de pagos, soporte) — la IA no calcula totales.
* Versionado de cada cambio, vista previa en vivo y PDF.
* Botón "Agregar a la oferta": líneas en la cotización nativa (secciones, opcionales),
  PDF como encabezado del Quote Builder y valor esperado en CRM.
* Agente comercial: contexto del CRM, ofertas anteriores, actividades, notas, correo de envío.
* Seguimientos al cliente por WhatsApp (módulo WhatsApp de Odoo Enterprise) o correo con cadencia configurable,
  horario hábil, envío automático o con aprobación, y detección de respuestas.
* Flujo de venta nativo: cotización con plazo de pago del plan, facturación con «Crear factura» (regular o anticipos)
  y suscripción de soporte nativa.
* Contrato Od.One al confirmar: proyecto con hitos y tareas por fase, entregable y módulo, responsables, posventa
  y resumen de facturación.
* IA multiproveedor: Claude (Anthropic), OpenAI o Gemini.
""",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    # Requiere Odoo Enterprise: WhatsApp y Suscripciones
    "author": "Od.One S.A.S.",
    "website": "https://odone.com.co",
    "license": "OPL-1",
    "depends": ["sale_management", "sale_crm", "sale_project", "sale_pdf_quote_builder", "mail",
                "whatsapp", "sale_subscription"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        "security/ir.model.access.csv",
        "data/product_data.xml",
        "data/native_flow.xml",
        "data/knowledge_data.xml",
        "data/design_data.xml",
        "data/cron_data.xml",
        "data/contract_data.xml",
        "report/offer_report.xml",
        "views/offer_views.xml",
        "views/design_views.xml",
        "views/knowledge_views.xml",
        "views/sale_order_views.xml",
        "views/crm_lead_views.xml",
        "views/res_config_settings_views.xml",
        "views/res_users_views.xml",
        "views/contract_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "odone_ai_offer/static/src/studio/*.js",
            "odone_ai_offer/static/src/studio/*.xml",
            "odone_ai_offer/static/src/studio/*.scss",
        ],
    },
    "installable": True,
    "application": True,
}
