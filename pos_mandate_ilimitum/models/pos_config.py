# -*- coding: utf-8 -*-

from odoo import fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    pin_purchase_journal_id = fields.Many2one(
        comodel_name='account.journal',
        string='Pin Purchase Journal',
        domain="[('company_id', '=', company_id), ('type', 'in', ('bank', 'cash', 'credit'))]",
        check_company=True,
        help='Journal used for the Mandate Invoicing collection entry generated at session '
             'close (the pin purchase). The Transitory Account of this journal is the one '
             'credited in that entry.',
    )
