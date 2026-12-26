from odoo import models, fields, api
from odoo.exceptions import ValidationError


class ResPartnerBudgetLine(models.Model):
    _name = 'res.partner.budget.line'
    _description = 'Presupuesto por Mes/Año'
    _order = 'year, month'

    partner_id = fields.Many2one(
        'res.partner',
        string='Contacto',
        required=True,
        ondelete='cascade'
    )
    year = fields.Integer(
        string='Año',
        required=True,
        default=lambda self: fields.Date.today().year
    )
    month = fields.Selection(
        [
            ('01', 'Enero'),
            ('02', 'Febrero'),
            ('03', 'Marzo'),
            ('04', 'Abril'),
            ('05', 'Mayo'),
            ('06', 'Junio'),
            ('07', 'Julio'),
            ('08', 'Agosto'),
            ('09', 'Septiembre'),
            ('10', 'Octubre'),
            ('11', 'Noviembre'),
            ('12', 'Diciembre'),
        ],
        string='Mes'
    )
    budget_amount = fields.Float(
        string='Presupuesto Venta',
        required=True
    )
    budget_amount_utilities = fields.Float(
        string='Presupuesto Utilidades',
        required=True
    )

    _unique_partner_month_year = models.Constraint(
        'unique(partner_id, month, year)',
        'Ya existe un presupuesto para este contacto en ese mes y año.'
    )
