# -*- coding: utf-8 -*-
from odoo import fields, models

ETAPAS = [
    ('corte_tela', 'Corte de tela'),
    ('corte_perfil', 'Corte de perfilería'),
    ('costura', 'Costura / termosellado'),
    ('ensamble', 'Ensamble'),
    ('calidad', 'Calidad'),
    ('empaque', 'Empaque'),
]


class MrpRoutingWorkcenter(models.Model):
    _inherit = 'mrp.routing.workcenter'

    safra_etapa = fields.Selection(
        ETAPAS, string='Etapa Safra',
        help='Etapa de planta de esta operación. Los componentes de la persiana se asignan a la '
             'operación de su etapa (tela → corte de tela; tubo y perfiles → corte de perfilería; '
             'kit y accesorios → ensamble). Costura y ensamble se omiten si la persiana no los lleva.')
