# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    co_loan_id = fields.Many2one(
        'account.loan', string='Préstamo', index='btree_not_null', copy=False, readonly=True,
        help='Préstamo bancario que generó este asiento.')
    loan_move_kind = fields.Selection(
        [
            ('disbursement', 'Desembolso'),
            ('installment', 'Cuota'),
            ('reclassification', 'Reclasificación LP - CP'),
            ('prepayment', 'Abono extraordinario'),
            ('settlement', 'Liquidación anticipada'),
            ('restructuring', 'Reestructuración'),
        ],
        string='Tipo de asiento de préstamo', copy=False, readonly=True)
