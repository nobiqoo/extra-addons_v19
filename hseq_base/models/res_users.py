from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    hseq_work_center_ids = fields.Many2many(
        'hseq.work.center', 'hseq_work_center_supervisor_rel', 'user_id', 'work_center_id',
        string='Centros de trabajo supervisados')
