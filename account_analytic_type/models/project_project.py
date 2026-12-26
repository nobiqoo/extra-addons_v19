
from odoo import fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    code = fields.Char(
        string='Referencia',
    )

    def default_get(self, fields):
        res = super().default_get(fields)
        if 'allow_timesheets' in fields:
             res['allow_timesheets'] = False
        return res
