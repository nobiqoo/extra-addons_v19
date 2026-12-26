# -*- coding: utf-8 -*-

from odoo import api, models

from .res_users import EDIT_INTEGRATION_ORDERS_GROUP


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    @api.model
    def _load_pos_data_read(self, records, config):
        read_records = super()._load_pos_data_read(records, config)
        for record in read_records:
            user = records.browse(record['id']).user_id
            record['_can_edit_integration_orders'] = bool(user) and user.has_group(EDIT_INTEGRATION_ORDERS_GROUP)
        return read_records
