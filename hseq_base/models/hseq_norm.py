from odoo import _, api, fields, models


class HseqNorm(models.Model):
    _name = 'hseq.norm'
    _description = 'Norma'
    _inherit = ['mail.thread']
    _order = 'norm_type, code'
    _rec_names_search = ['code', 'name']

    code = fields.Char(string='Norma', required=True, help='Ej.: Decreto 1072 de 2015')
    name = fields.Char(string='Tema', required=True)
    norm_type = fields.Selection([
        ('law', 'Ley'),
        ('decree', 'Decreto'),
        ('resolution', 'Resolución'),
        ('circular', 'Circular'),
        ('cst', 'Código Sustantivo del Trabajo'),
        ('iso', 'Norma ISO'),
        ('ntc', 'Norma técnica / guía (NTC, GTC)'),
        ('other', 'Otra'),
    ], string='Tipo', required=True, default='resolution')
    issuer = fields.Char(string='Entidad que la expide')
    issue_date = fields.Date(string='Fecha de expedición')
    state = fields.Selection([
        ('in_force', 'Vigente'),
        ('derogated', 'Derogada'),
    ], string='Estado', required=True, default='in_force', tracking=True)
    derogated_by_id = fields.Many2one('hseq.norm', string='Derogada por', tracking=True)
    derogation_date = fields.Date(string='Fecha de derogatoria')
    url = fields.Char(string='Enlace al texto')
    summary = fields.Html(string='Qué exige')
    active = fields.Boolean(default=True)
    clause_ids = fields.One2many('hseq.norm.clause', 'norm_id', string='Numerales / artículos')
    requirement_ids = fields.One2many('hseq.legal.requirement', 'norm_id', string='Requisitos')
    requirement_count = fields.Integer(compute='_compute_requirement_count', string='N.º de requisitos')

    def _compute_display_name(self):
        for norm in self:
            norm.display_name = norm.code

    def _compute_requirement_count(self):
        data = self.env['hseq.legal.requirement']._read_group(
            [('norm_id', 'in', self.ids)], ['norm_id'], ['__count'])
        counts = {norm.id: count for norm, count in data}
        for norm in self:
            norm.requirement_count = counts.get(norm.id, 0)

    def write(self, vals):
        derogated = self.env['hseq.norm']
        if vals.get('state') == 'derogated':
            derogated = self.filtered(lambda n: n.state != 'derogated')
        res = super().write(vals)
        if derogated:
            derogated._hseq_notify_derogation()
        return res

    def _hseq_notify_derogation(self):
        """Avisa a los responsables de la matriz legal que la norma se derogó."""
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        for norm in self:
            requirements = self.env['hseq.legal.requirement'].sudo().search([('norm_id', '=', norm.id)])
            replacement = norm.derogated_by_id.code or _('sin norma de reemplazo registrada')
            for requirement in requirements:
                user = requirement.responsible_id or requirement.create_uid
                requirement.activity_schedule(
                    activity_type_id=activity_type.id if activity_type else False,
                    summary=_('Norma derogada: %s', norm.code),
                    note=_('La norma %(norm)s se marcó como derogada (%(replacement)s). '
                           'Revise el requisito y actualice la matriz legal.',
                           norm=norm.code, replacement=replacement),
                    user_id=user.id,
                )
            norm.message_post(body=_(
                'Norma marcada como derogada. Se avisó a los responsables de %s requisitos.',
                len(requirements)))

    def action_view_requirements(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Requisitos legales'),
            'res_model': 'hseq.legal.requirement',
            'view_mode': 'list,form',
            'domain': [('norm_id', '=', self.id)],
            'context': {'default_norm_id': self.id},
        }


class HseqNormClause(models.Model):
    _name = 'hseq.norm.clause'
    _description = 'Numeral o artículo de una norma'
    _order = 'norm_id, sequence, code'
    _rec_names_search = ['code', 'name', 'norm_id']

    sequence = fields.Integer(default=10)
    norm_id = fields.Many2one('hseq.norm', string='Norma', required=True, ondelete='cascade', index=True)
    code = fields.Char(string='Numeral / artículo', required=True)
    name = fields.Char(string='Título')
    parent_id = fields.Many2one(
        'hseq.norm.clause', string='Numeral padre', domain="[('norm_id', '=', norm_id)]")
    text = fields.Text(string='Texto')

    @api.depends('norm_id.code', 'code', 'name')
    def _compute_display_name(self):
        for clause in self:
            label = f'{clause.norm_id.code} · {clause.code}'
            clause.display_name = f'{label} {clause.name}' if clause.name else label
