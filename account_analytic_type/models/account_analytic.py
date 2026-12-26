
from odoo import fields, models


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'

    hr_account_type = fields.Selection(
        selection=[
            ('adm', 'Administrativo'),
            ('ope', 'Operativa'),
            ('com', 'Comercial'),
            ('pro', 'Producción'),
        ],
        string='Tipo Nómina',
    )
    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyecto',
    )
    project_code = fields.Char(
        string='Centro de costo',
        related='project_id.code'
    )
