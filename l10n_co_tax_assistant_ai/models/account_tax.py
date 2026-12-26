# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountTax(models.Model):
    _inherit = 'account.tax'

    l10n_co_tax_concept_id = fields.Many2one(
        'l10n_co.tax.concept', 'Concepto tributario', index='btree_not_null', tracking=True,
        help='Renglón de la declaración al que va el impuesto. Lo usa el asistente de impuestos '
             'para calcular las declaraciones sin depender de las etiquetas fiscales.')
