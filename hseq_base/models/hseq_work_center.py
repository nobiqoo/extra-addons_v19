from odoo import api, fields, models


class HseqWorkCenter(models.Model):
    _name = 'hseq.work.center'
    _description = 'Centro de trabajo / sede'
    _inherit = ['mail.thread']
    _order = 'company_id, name'
    _check_company_auto = True

    name = fields.Char(string='Centro de trabajo', required=True, tracking=True)
    code = fields.Char(string='Código')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, index=True,
        default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', string='Dirección', check_company=True)
    city = fields.Char(related='partner_id.city', string='Ciudad')
    risk_class_id = fields.Many2one(
        'hseq.risk.class', string='Clase de riesgo', tracking=True,
        help='Clase de riesgo con la que se afilia a la ARL a los trabajadores del centro.')
    ciiu_code = fields.Char(string='Actividad económica (CIIU)')
    responsible_id = fields.Many2one(
        'res.users', string='Responsable SST', tracking=True,
        domain=[('share', '=', False)])
    supervisor_ids = fields.Many2many(
        'res.users', 'hseq_work_center_supervisor_rel', 'work_center_id', 'user_id',
        string='Supervisores', domain=[('share', '=', False)],
        help='Usuarios que ven y gestionan los registros HSEQ de este centro.')
    employee_ids = fields.One2many('hr.employee', 'hseq_work_center_id', string='Trabajadores')
    employee_count = fields.Integer(string='N.º de trabajadores', compute='_compute_employee_count')
    latitude = fields.Float(string='Latitud', digits=(10, 7))
    longitude = fields.Float(string='Longitud', digits=(10, 7))
    geofence_radius = fields.Integer(
        string='Radio de geocerca (m)',
        help='Distancia máxima a la que se acepta un registro de campo como hecho en la sede.')
    note = fields.Html(string='Notas')

    _code_company_unique = models.Constraint(
        'unique(code, company_id)',
        'El código del centro de trabajo ya existe en la compañía.',
    )

    @api.depends('employee_ids')
    def _compute_employee_count(self):
        data = self.env['hr.employee']._read_group(
            [('hseq_work_center_id', 'in', self.ids)], ['hseq_work_center_id'], ['__count'])
        counts = {center.id: count for center, count in data}
        for center in self:
            center.employee_count = counts.get(center.id, 0)

    def action_view_employees(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('hr.open_view_employee_list_my')
        action['domain'] = [('hseq_work_center_id', '=', self.id)]
        action['context'] = {'default_hseq_work_center_id': self.id}
        return action
