# -*- coding: utf-8 -*-
{
    'name': "Planeación de la demanda: agente de IA",

    'summary': "Claude investiga los picos de demanda, propone su tratamiento y explica el pronóstico",

    'description': """
Agente de planeación con IA
===========================

El pronóstico numérico sigue siendo estadístico y medible; el agente trabaja encima:
investiga, explica y propone, y una persona decide.

- Investiga cada pico de demanda (atípico de la historia o pedido no recurrente): revisa
  el pedido, el cliente, sus compras anteriores, las notas, el CRM, las promociones y el
  inventario del periodo, propone la causa y el tratamiento citando los documentos, y
  alerta al planificador y al vendedor con una actividad que se escala si nadie la atiende.
- Explica en lenguaje de negocio el pronóstico, el método elegido y el stock de seguridad
  de un producto.
- Gobierno: solo lee y propone (nunca decide un pico, escribe el plan ni confirma
  órdenes), todo queda en el chatter con los datos usados, tope mensual de tokens y
  encendido por compañía; se mide la tasa de aceptación de sus propuestas.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Supply Chain/Manufacturing',
    'version': '19.0.1.0.0',

    'depends': [
        'mrp_demand_planning',
        'ai_anthropic',
    ],

    'data': [
        'security/demand_planning_ai_security.xml',
        'security/ir.model.access.csv',

        'data/ai_agent_data.xml',
        'data/ir_cron_data.xml',
        'views/demand_planning_peak_views.xml',
        'views/demand_planning_item_views.xml',
        'views/res_config_settings_views.xml',
        'views/demand_planning_ai_call_views.xml',
    ],

    'license': 'LGPL-3',
}
