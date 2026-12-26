# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    dp_abc_a_percent = fields.Float(related='company_id.dp_abc_a_percent', readonly=False)
    dp_abc_b_percent = fields.Float(related='company_id.dp_abc_b_percent', readonly=False)
    dp_xyz_x_cv = fields.Float(related='company_id.dp_xyz_x_cv', readonly=False)
    dp_xyz_y_cv = fields.Float(related='company_id.dp_xyz_y_cv', readonly=False)
    dp_segment_months = fields.Integer(related='company_id.dp_segment_months', readonly=False)
    dp_batch_size = fields.Integer(related='company_id.dp_batch_size', readonly=False)
    dp_abc_basis = fields.Selection(related='company_id.dp_abc_basis', readonly=False)
    dp_mps_mo_draft = fields.Boolean(related='company_id.dp_mps_mo_draft', readonly=False)
    dp_mps_late_incoming = fields.Boolean(related='company_id.dp_mps_late_incoming', readonly=False)
    dp_mps_consume_forecast = fields.Boolean(related='company_id.dp_mps_consume_forecast', readonly=False)
