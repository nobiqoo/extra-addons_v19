from odoo import fields, models


class HrContractArea(models.Model):
    _name = 'hr.contract.area'
    _description = 'Área de Contrato'
    _order = 'name'

    name = fields.Char(string='Área', required=True)
    _unique_name = models.Constraint('unique(name)', 'El área ya existe.')


class HrContract(models.Model):
    _inherit = 'hr.contract'

    area_id = fields.Many2one(
        'hr.contract.area', string='Área', index=True,
        ondelete='restrict', tracking=True,
    )
