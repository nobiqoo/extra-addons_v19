# -*- coding: utf-8 -*-
"""Política, objetivos, responsabilidades y rendición de cuentas.

Decreto 1072 de 2015, art. 2.2.4.6.5 a 2.2.4.6.8 (política firmada por el
representante legal, comunicada, revisada como mínimo una vez al año;
asignación y comunicación de responsabilidades; rendición de cuentas),
2.2.4.6.18 (objetivos claros, medibles y cuantificables). Res. 0312 de 2019,
estándares 1.1.1, 1.1.2, 2.1.1, 2.2.1 y 2.6.1. La política de seguridad vial
(paso 3 del PESV, Res. 40595 de 2022) se revisa como mínimo cada 3 años; la de
prevención del acoso laboral la exige la Res. 3461 de 2025, art. 12.
"""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

POLICY_TYPES = [
    ('sst', 'Política de SST'),
    ('alcohol', 'Prevención del consumo de alcohol y sustancias psicoactivas'),
    ('road', 'Política de seguridad vial (PESV)'),
    ('harassment', 'Prevención del acoso laboral'),
    ('other', 'Otra'),
]
REVIEW_MONTHS = {'road': 36}
LEVELS = [
    ('top', 'Alta dirección'), ('sst', 'Responsable del SG-SST'), ('middle', 'Jefes y mandos medios'),
    ('workers', 'Trabajadores'), ('copasst', 'COPASST o vigía'), ('convivencia', 'Comité de Convivencia'),
    ('brigade', 'Brigada de emergencias'), ('contractors', 'Contratistas'), ('pesv', 'Líder del PESV'),
]


class HsePolicy(models.Model):
    _name = 'hse.policy'
    _description = 'Política del SG-SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'policy_type, version desc'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, tracking=True)
    policy_type = fields.Selection(POLICY_TYPES, 'Tipo', required=True, default='sst')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    version = fields.Integer('Versión', default=1, required=True)
    content = fields.Html('Texto de la política', required=True)
    legal_rep_id = fields.Many2one('res.partner', 'Representante legal que firma', tracking=True)
    signature = fields.Binary('Firma del representante legal', attachment=True, copy=False)
    signed_document = fields.Binary('Documento firmado (escaneado)', attachment=True, copy=False)
    signed_document_name = fields.Char('Nombre del documento')
    approval_date = fields.Date('Fecha de firma', readonly=True, copy=False, tracking=True)
    review_months = fields.Integer('Revisar cada (meses)', compute='_compute_review_months', store=True,
                                   readonly=False)
    next_review_date = fields.Date('Próxima revisión', compute='_compute_next_review', store=True)
    published_date = fields.Date('Publicada el', readonly=True, copy=False)
    publication_channels = fields.Char('Medios de publicación', help='Cartelera, intranet, inducción, app móvil…')
    copasst_communicated_date = fields.Date('Comunicada al COPASST o vigía')
    objective_ids = fields.One2many('hse.objective', 'policy_id', 'Objetivos')
    acknowledgement_ids = fields.One2many('hse.acknowledgement', 'policy_id', 'Divulgación')
    ack_done = fields.Integer('Trabajadores enterados', compute='_compute_ack')
    ack_total = fields.Integer('Trabajadores convocados', compute='_compute_ack')
    ack_coverage = fields.Float('Cobertura de la divulgación (%)', compute='_compute_ack', digits=(5, 1))
    state = fields.Selection([('draft', 'Borrador'), ('approved', 'Firmada'), ('published', 'Publicada'),
                              ('obsolete', 'Reemplazada')], default='draft', required=True, tracking=True,
                             string='Estado', copy=False)

    @api.depends('policy_type')
    def _compute_review_months(self):
        for rec in self:
            rec.review_months = REVIEW_MONTHS.get(rec.policy_type, 12)

    @api.depends('approval_date', 'review_months')
    def _compute_next_review(self):
        for rec in self:
            rec.next_review_date = (rec.approval_date + relativedelta(months=rec.review_months)
                                    if rec.approval_date and rec.review_months else False)

    @api.depends('acknowledgement_ids.state')
    def _compute_ack(self):
        for rec in self:
            total = len(rec.acknowledgement_ids)
            done = len(rec.acknowledgement_ids.filtered(lambda a: a.state == 'done'))
            rec.ack_total, rec.ack_done = total, done
            rec.ack_coverage = done * 100.0 / total if total else 0.0

    def action_approve(self):
        for rec in self:
            if not rec.legal_rep_id:
                raise UserError(_('Indique el representante legal que firma la política.'))
            if not (rec.signature or rec.signed_document):
                raise UserError(_('Registre la firma del representante legal o adjunte el documento firmado.'))
        self.write({'state': 'approved', 'approval_date': fields.Date.context_today(self)})

    def action_publish(self):
        """Publica la política, reemplaza la anterior del mismo tipo y convoca a todos los trabajadores."""
        Ack = self.env['hse.acknowledgement']
        for rec in self:
            if rec.state != 'approved':
                raise UserError(_('Solo se publican políticas firmadas.'))
            self.search([('policy_type', '=', rec.policy_type), ('company_id', '=', rec.company_id.id),
                         ('state', '=', 'published'), ('id', '!=', rec.id)]).write({'state': 'obsolete'})
            employees = self.env['hr.employee'].search([('company_id', '=', rec.company_id.id)])
            Ack.create([{'policy_id': rec.id, 'employee_id': e.id} for e in employees
                        - rec.acknowledgement_ids.mapped('employee_id')])
            rec.write({'state': 'published', 'published_date': fields.Date.context_today(rec)})

    def action_new_version(self):
        self.ensure_one()
        new = self.copy({'version': self.version + 1})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': new.id, 'view_mode': 'form'}

    def action_reset(self):
        self.write({'state': 'draft', 'approval_date': False})

    @api.model
    def _cron_review_reminder(self):
        limit = fields.Date.context_today(self) + relativedelta(days=30)
        for rec in self.search([('state', '=', 'published'), ('next_review_date', '<=', limit)]):
            if not rec.activity_ids:
                user = rec.company_id.hse_responsible_id.user_id or rec.create_uid
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_review_date,
                                      summary=_('Revisar la política'), user_id=user.id)


class HseObjective(models.Model):
    _name = 'hse.objective'
    _description = 'Objetivo del SG-SST'
    _inherit = ['mail.thread']
    _order = 'year desc, sequence, id'
    _check_company_auto = True

    name = fields.Char('Objetivo', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    policy_id = fields.Many2one('hse.policy', 'Política', check_company=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    indicator = fields.Char('Indicador', required=True)
    formula = fields.Text('Fórmula')
    comparison = fields.Selection([('ge', 'Mayor o igual que'), ('le', 'Menor o igual que')], 'La meta es',
                                  required=True, default='ge')
    target_value = fields.Float('Meta', required=True)
    unit = fields.Char('Unidad', default='%')
    frequency = fields.Selection([('monthly', 'Mensual'), ('quarterly', 'Trimestral'), ('semiannual', 'Semestral'),
                                  ('annual', 'Anual')], 'Medición', default='quarterly')
    responsible_id = fields.Many2one('res.users', 'Responsable')
    measurement_ids = fields.One2many('hse.objective.measurement', 'objective_id', 'Mediciones')
    last_value = fields.Float('Último resultado', compute='_compute_result')
    achieved = fields.Boolean('Meta cumplida', compute='_compute_result')

    @api.depends('measurement_ids.value', 'measurement_ids.date', 'target_value', 'comparison')
    def _compute_result(self):
        for rec in self:
            last = rec.measurement_ids.sorted('date')[-1:] if rec.measurement_ids else False
            rec.last_value = last.value if last else 0.0
            rec.achieved = bool(last) and (last.value >= rec.target_value if rec.comparison == 'ge'
                                           else last.value <= rec.target_value)


class HseObjectiveMeasurement(models.Model):
    _name = 'hse.objective.measurement'
    _description = 'Medición de objetivo'
    _order = 'date desc'

    objective_id = fields.Many2one('hse.objective', required=True, ondelete='cascade', string='Objetivo')
    date = fields.Date('Corte', required=True, default=fields.Date.context_today)
    value = fields.Float('Resultado', required=True)
    analysis = fields.Text('Análisis')


class HseJobResponsibility(models.Model):
    _name = 'hse.job.responsibility'
    _description = 'Responsabilidades en SST por cargo o nivel'
    _inherit = ['mail.thread']
    _order = 'level, job_id'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    level = fields.Selection(LEVELS, 'Nivel', required=True)
    job_id = fields.Many2one('hr.job', 'Cargo', check_company=True,
                             help='Vacío: aplica a todo el nivel (por ejemplo, todos los trabajadores).')
    responsibilities = fields.Html('Responsabilidades', required=True)
    authority = fields.Text('Autoridad y recursos asignados')
    accountability = fields.Text('Cómo rinde cuentas')
    acknowledgement_ids = fields.One2many('hse.acknowledgement', 'responsibility_id', 'Comunicación')

    @api.depends('level', 'job_id')
    def _compute_name(self):
        labels = dict(LEVELS)
        for rec in self:
            rec.name = ' – '.join(filter(None, [labels.get(rec.level), rec.job_id.name]))

    def _target_employees(self):
        self.ensure_one()
        domain = [('company_id', '=', self.company_id.id)]
        if self.job_id:
            domain.append(('job_id', '=', self.job_id.id))
        elif self.level == 'copasst':
            members = self.env['hse.committee.member'].search([
                ('committee_id.committee_type', 'in', ('copasst', 'vigia')), ('committee_id.company_id', '=',
                                                                              self.company_id.id)])
            domain.append(('id', 'in', members.mapped('employee_id').ids))
        elif self.level == 'sst':
            domain.append(('id', '=', self.company_id.hse_responsible_id.id))
        elif self.level != 'workers':
            raise UserError(_('Indique el cargo para comunicar las responsabilidades de este nivel.'))
        return self.env['hr.employee'].search(domain)

    def action_communicate(self):
        Ack = self.env['hse.acknowledgement']
        for rec in self:
            employees = rec._target_employees() - rec.acknowledgement_ids.mapped('employee_id')
            Ack.create([{'responsibility_id': rec.id, 'employee_id': e.id} for e in employees])


class HseAcknowledgement(models.Model):
    """Constancia de divulgación: el trabajador conoce la política o sus responsabilidades."""
    _name = 'hse.acknowledgement'
    _description = 'Constancia de divulgación'
    _order = 'state, date desc'

    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    policy_id = fields.Many2one('hse.policy', 'Política', index=True, ondelete='cascade')
    responsibility_id = fields.Many2one('hse.job.responsibility', 'Responsabilidades', index=True,
                                        ondelete='cascade')
    subject = fields.Char('Tema', compute='_compute_subject')
    date = fields.Datetime('Fecha', readonly=True)
    method = fields.Selection([('presential', 'Socialización presencial'), ('email', 'Correo'),
                               ('mobile', 'App móvil'), ('induction', 'Inducción'), ('other', 'Otro')],
                              'Medio', default='presential')
    signature = fields.Binary('Firma', attachment=True)
    registered_by = fields.Many2one('res.users', 'Registró', readonly=True)
    state = fields.Selection([('pending', 'Pendiente'), ('done', 'Enterado')], default='pending', required=True,
                             string='Estado')

    @api.constrains('policy_id', 'responsibility_id')
    def _check_subject(self):
        for rec in self:
            if bool(rec.policy_id) == bool(rec.responsibility_id):
                raise UserError(_('La constancia es de una política o de unas responsabilidades.'))

    @api.depends('policy_id', 'responsibility_id')
    def _compute_subject(self):
        for rec in self:
            rec.subject = (rec.policy_id or rec.responsibility_id).display_name

    def action_acknowledge(self, method='presential', signature=False):
        vals = {'state': 'done', 'date': fields.Datetime.now(), 'method': method,
                'registered_by': self.env.user.id}
        if signature:
            vals['signature'] = signature
        self.write(vals)


class HseAccountability(models.Model):
    """Rendición de cuentas anual de todos los niveles (Decreto 1072, art. 2.2.4.6.8, num. 3)."""
    _name = 'hse.accountability'
    _description = 'Rendición de cuentas del SG-SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    date = fields.Date('Fecha', default=fields.Date.context_today)
    mechanism = fields.Selection([('meeting', 'Reunión'), ('report', 'Informe escrito'),
                                  ('evaluation', 'Evaluación de desempeño'), ('mixed', 'Mixto')], 'Mecanismo',
                                 default='meeting')
    line_ids = fields.One2many('hse.accountability.line', 'accountability_id', 'Rendición por persona')
    average = fields.Float('Cumplimiento promedio (%)', compute='_compute_average', digits=(5, 1))
    conclusions = fields.Html('Conclusiones')
    state = fields.Selection([('draft', 'En curso'), ('done', 'Cerrada')], default='draft', required=True,
                             tracking=True, string='Estado')

    _year_uniq = models.Constraint('unique(company_id, year)', 'Ya existe la rendición de cuentas de ese año.')

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Rendición de cuentas %s', rec.year)

    @api.depends('line_ids.compliance')
    def _compute_average(self):
        for rec in self:
            lines = rec.line_ids
            rec.average = sum(lines.mapped('compliance')) / len(lines) if lines else 0.0

    def action_load(self):
        """Una línea por trabajador al que se le comunicaron responsabilidades."""
        for rec in self:
            existing = rec.line_ids.mapped(lambda l: (l.employee_id.id, l.responsibility_id.id))
            resp = self.env['hse.job.responsibility'].search([('company_id', '=', rec.company_id.id)])
            vals = []
            for r in resp:
                for ack in r.acknowledgement_ids:
                    if (ack.employee_id.id, r.id) not in existing:
                        vals.append({'employee_id': ack.employee_id.id, 'responsibility_id': r.id})
            rec.line_ids = [(0, 0, v) for v in vals]

    def action_done(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('No hay personas que rindan cuentas.'))
            missing = rec.line_ids.filtered(lambda l: not l.evidence)
            if missing:
                raise UserError(_('Registre la evidencia de: %s', ', '.join(missing.mapped('employee_id.name'))))
        self.write({'state': 'done'})


class HseAccountabilityLine(models.Model):
    _name = 'hse.accountability.line'
    _description = 'Rendición de cuentas de una persona'
    _order = 'responsibility_id, employee_id'

    accountability_id = fields.Many2one('hse.accountability', required=True, ondelete='cascade',
                                        string='Rendición')
    employee_id = fields.Many2one('hr.employee', 'Quién rinde cuentas', required=True)
    responsibility_id = fields.Many2one('hse.job.responsibility', 'Responsabilidades')
    level = fields.Selection(related='responsibility_id.level', store=True)
    reviewer_id = fields.Many2one('hr.employee', 'Ante quién')
    compliance = fields.Float('Cumplimiento (%)', digits=(5, 1))
    evidence = fields.Text('Evidencia')
    commitments = fields.Text('Compromisos')
