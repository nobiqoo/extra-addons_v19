from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class HseqLegalRequirement(models.Model):
    _name = 'hseq.legal.requirement'
    _description = 'Requisito legal (matriz legal)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'company_id, norm_id, article'
    _check_company_auto = True

    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, index=True,
        default=lambda self: self.env.company)
    active = fields.Boolean(default=True)
    norm_id = fields.Many2one('hseq.norm', string='Norma', required=True, tracking=True, index=True)
    norm_state = fields.Selection(related='norm_id.state', string='Estado de la norma')
    clause_id = fields.Many2one(
        'hseq.norm.clause', string='Numeral', domain="[('norm_id', '=', norm_id)]")
    article = fields.Char(string='Artículo')
    requirement = fields.Text(string='Requisito', required=True)
    process_ids = fields.Many2many('hseq.process', string='Procesos', check_company=True)
    work_center_ids = fields.Many2many('hseq.work.center', string='Centros de trabajo', check_company=True)
    responsible_id = fields.Many2one(
        'res.users', string='Responsable', tracking=True, domain=[('share', '=', False)])
    evidence = fields.Text(string='Evidencia de cumplimiento')
    compliance = fields.Selection([
        ('pending', 'Sin evaluar'),
        ('compliant', 'Cumple'),
        ('partial', 'Cumple parcialmente'),
        ('non_compliant', 'No cumple'),
        ('not_applicable', 'No aplica'),
    ], string='Cumplimiento', required=True, default='pending', tracking=True)
    evaluation_date = fields.Date(string='Última evaluación', tracking=True)
    evaluation_frequency = fields.Integer(string='Evaluar cada (meses)', default=12)
    next_evaluation_date = fields.Date(
        string='Próxima evaluación', compute='_compute_next_evaluation_date', store=True)
    action_count = fields.Integer(compute='_compute_action_count', string='N.º de acciones')

    @api.depends('evaluation_date', 'evaluation_frequency')
    def _compute_next_evaluation_date(self):
        for requirement in self:
            if requirement.evaluation_date and requirement.evaluation_frequency > 0:
                requirement.next_evaluation_date = (
                    requirement.evaluation_date + relativedelta(months=requirement.evaluation_frequency))
            else:
                requirement.next_evaluation_date = False

    def _compute_action_count(self):
        data = self.env['hseq.action']._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)], ['res_id'], ['__count'])
        counts = dict(data)
        for requirement in self:
            requirement.action_count = counts.get(requirement.id, 0)

    @api.depends('norm_id.code', 'article', 'clause_id.code')
    def _compute_display_name(self):
        for requirement in self:
            detail = requirement.article or requirement.clause_id.code
            requirement.display_name = (
                f'{requirement.norm_id.code} - {detail}' if detail else requirement.norm_id.code)

    @api.onchange('compliance')
    def _onchange_compliance(self):
        if self.compliance != 'pending':
            self.evaluation_date = fields.Date.context_today(self)

    def action_create_action(self):
        """Abre una acción correctiva con este requisito como origen."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Nueva acción'),
            'res_model': 'hseq.action',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_res_model': self._name,
                'default_res_id': self.id,
                'default_origin_type': 'legal',
                'default_action_type': 'corrective',
                'default_company_id': self.company_id.id,
                'default_responsible_id': self.responsible_id.id,
                'default_process_id': self.process_ids[:1].id,
                'default_name': _('Cumplir %s', self.display_name),
            },
        }

    def action_view_actions(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Acciones'),
            'res_model': 'hseq.action',
            'view_mode': 'list,form',
            'domain': [('res_model', '=', self._name), ('res_id', '=', self.id)],
            'context': {'default_res_model': self._name, 'default_res_id': self.id,
                        'default_origin_type': 'legal'},
        }
