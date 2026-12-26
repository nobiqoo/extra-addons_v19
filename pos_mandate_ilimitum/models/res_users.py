# -*- coding: utf-8 -*-

from odoo import api, models

EDIT_INTEGRATION_ORDERS_GROUP = 'pos_mandate_ilimitum.group_pos_edit_integration_orders'


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model
    def _load_pos_data_read(self, records, config):
        read_records = super()._load_pos_data_read(records, config)
        for record in read_records:
            record['_can_edit_integration_orders'] = records.browse(record['id']).has_group(EDIT_INTEGRATION_ORDERS_GROUP)
        return read_records
