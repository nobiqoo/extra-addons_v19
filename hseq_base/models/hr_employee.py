from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

SIZES = [
    ('xs', 'XS'), ('s', 'S'), ('m', 'M'), ('l', 'L'),
    ('xl', 'XL'), ('xxl', 'XXL'), ('xxxl', 'XXXL'),
]


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    hseq_work_center_id = fields.Many2one(
        'hseq.work.center', string='Centro de trabajo SST', tracking=True,
        domain="[('company_id', '=', company_id)]")
    hseq_risk_class_id = fields.Many2one(
        'hseq.risk.class', string='Clase de riesgo ARL', tracking=True,
        compute='_compute_hseq_risk_class_id', store=True, readonly=False,
        help='Se propone desde el cargo o, si el cargo no la tiene, desde el centro de trabajo.')
    hseq_link_type = fields.Selection([
        ('employee', 'Trabajador dependiente'),
        ('apprentice', 'Aprendiz SENA'),
        ('intern', 'Estudiante en práctica'),
        ('mission', 'Trabajador en misión'),
        ('contractor', 'Contratista independiente'),
    ], string='Tipo de vinculación', default='employee')
    hseq_shirt_size = fields.Selection(SIZES, string='Talla de camisa')
    hseq_pants_size = fields.Char(string='Talla de pantalón')
    hseq_shoe_size = fields.Char(string='Talla de calzado')
    hseq_is_minor = fields.Boolean(
        string='Adolescente trabajador', compute='_compute_hseq_is_minor',
        groups='hr.group_hr_user',
        help='Menor de 18 años según la fecha de nacimiento (Res. 1796 de 2018).')

    @api.depends('job_id.hseq_risk_class_id', 'hseq_work_center_id.risk_class_id')
    def _compute_hseq_risk_class_id(self):
        for employee in self:
            employee.hseq_risk_class_id = (
                employee.job_id.hseq_risk_class_id or employee.hseq_work_center_id.risk_class_id
                or employee.hseq_risk_class_id)

    @api.depends('birthday')
    def _compute_hseq_is_minor(self):
        limit = fields.Date.context_today(self) - relativedelta(years=18)
        for employee in self:
            employee.hseq_is_minor = bool(employee.birthday and employee.birthday > limit)
