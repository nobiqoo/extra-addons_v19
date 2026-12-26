# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrContract(models.Model):
    _inherit = 'hr.contract'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición de origen',
        readonly=True, copy=False, index='btree_not_null')

    @api.model_create_multi
    def create(self, vals_list):
        contracts = super().create(vals_list)
        contracts.requisition_id._update_final_start_date()
        return contracts

    def write(self, vals):
        res = super().write(vals)
        if 'date_start' in vals or 'requisition_id' in vals:
            self.requisition_id._update_final_start_date()
        return res
