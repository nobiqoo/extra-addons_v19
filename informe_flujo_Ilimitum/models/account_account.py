# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountAccount(models.Model):
    _inherit = 'account.account'

    concept_type_id = fields.Many2one(
        'account.concept.type',
        string='Tipo de Concepto',
        help='Clasificación presupuestal de la cuenta, utilizada para '
             'agrupar la información en el Informe de Flujo de Caja '
             'Presupuestal. Este campo no es obligatorio.')
