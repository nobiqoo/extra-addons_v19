# -*- coding: utf-8 -*-
"""Contexto de la organización (4.1) y partes interesadas (4.2)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .qms_common import MANAGEMENT_SYSTEMS

DOFA = [('strength', 'Fortaleza'), ('weakness', 'Debilidad'), ('opportunity', 'Oportunidad'), ('threat', 'Amenaza')]
PESTEL = [('political', 'Político'), ('economic', 'Económico'), ('social', 'Social'),
          ('technological', 'Tecnológico'), ('ecological', 'Ecológico / ambiental'), ('legal', 'Legal')]
REVIEW_MONTHS = {'semiannual': 6, 'annual': 12}


class QmsContextAnalysis(models.Model):
    _name = 'qms.context.analysis'
    _description = 'Análisis de contexto (DOFA / PESTEL)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=lambda self: self.env.context.get('default_management_system')
                                         or 'quality')
    analysis_type = fields.Selection([('dofa', 'DOFA'), ('pestel', 'PESTEL')], 'Metodología', required=True,
                                     default='dofa', tracking=True)
    date = fields.Date('Fecha del análisis', required=True, default=fields.Date.context_today)
    review_frequency = fields.Selection([('semiannual', 'Semestral'), ('annual', 'Anual')], 'Revisión',
                                        required=True, default='annual')
    next_review_date = fields.Date('Próxima revisión', compute='_compute_next_review', store=True, readonly=False,
                                   tracking=True)
    responsible_id = fields.Many2one('res.users', 'Responsable', default=lambda self: self.env.user)
    process_ids = fields.Many2many('qms.process', string='Procesos analizados')
    line_ids = fields.One2many('qms.context.line', 'analysis_id', 'Factores', copy=True)
    risk_ids = fields.One2many('risk.assessment', 'context_analysis_id', 'Riesgos y oportunidades')
    action_ids = fields.One2many('safety.action', 'context_analysis_id', 'Acciones')
    conclusions = fields.Html('Conclusiones y estrategias (FO, DO, FA, DA)')
    state = fields.Selection([('draft', 'Borrador'), ('approved', 'Aprobado'), ('obsolete', 'Reemplazado')],
                             'Estado', default='draft', required=True, tracking=True, copy=False)
    pending_lines = fields.Integer('Debilidades/amenazas sin riesgo', compute='_compute_pending')

    @api.depends('date', 'review_frequency')
    def _compute_next_review(self):
        for rec in self:
            rec.next_review_date = rec.date and rec.date + relativedelta(months=REVIEW_MONTHS[rec.review_frequency])

    @api.depends('line_ids.risk_id', 'line_ids.category')
    def _compute_pending(self):
        for rec in self:
            rec.pending_lines = len(rec.line_ids.filtered(lambda l: l.needs_risk and not l.risk_id))

    def action_generate_risks(self):
        lines = self.line_ids.filtered(lambda l: l.needs_risk and not l.risk_id)
        if not lines:
            raise UserError(_('Todos los factores que lo requieren ya tienen su riesgo u oportunidad.'))
        lines.action_create_risk()
        return self.action_open_risks()

    def action_open_risks(self):
        self.ensure_one()
        return {
            'name': _('Riesgos y oportunidades'), 'type': 'ir.actions.act_window', 'res_model': 'risk.assessment',
            'view_mode': 'list,form', 'domain': [('context_analysis_id', '=', self.id)],
            'views': [(self.env.ref('hseq_colombia.view_qms_risk_list').id, 'list'),
                      (self.env.ref('hseq_colombia.view_qms_risk_form').id, 'form')],
            'context': {'default_management_system': self.management_system,
                        'default_context_analysis_id': self.id},
        }

    def action_approve(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('Registre los factores del análisis %s antes de aprobarlo.', rec.name))
            previous = self.search([('company_id', '=', rec.company_id.id), ('analysis_type', '=', rec.analysis_type),
                                    ('management_system', '=', rec.management_system),
                                    ('state', '=', 'approved'), ('id', '!=', rec.id)])
            previous.write({'state': 'obsolete'})
        self.write({'state': 'approved'})

    def action_reset(self):
        self.write({'state': 'draft'})

    def action_new_version(self):
        self.ensure_one()
        new = self.copy({'name': self.name, 'date': fields.Date.context_today(self)})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': new.id, 'view_mode': 'form'}

    @api.model
    def _cron_review_reminder(self):
        """Actividad para revisar el contexto 15 días antes de la fecha de revisión."""
        limit = fields.Date.context_today(self) + relativedelta(days=15)
        summary = _('Revisar análisis de contexto')
        for rec in self.search([('state', '=', 'approved'), ('next_review_date', '<=', limit)]):
            if not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_review_date,
                                      summary=summary,
                                      user_id=(rec.responsible_id or rec.create_uid).id)


class QmsContextLine(models.Model):
    _name = 'qms.context.line'
    _description = 'Factor del análisis de contexto'
    _order = 'category, sequence, id'

    analysis_id = fields.Many2one('qms.context.analysis', 'Análisis', required=True, ondelete='cascade', index=True)
    analysis_type = fields.Selection(related='analysis_id.analysis_type')
    company_id = fields.Many2one(related='analysis_id.company_id', store=True)
    sequence = fields.Integer('Secuencia', default=10)
    category = fields.Selection(DOFA + PESTEL, 'Factor', required=True)
    origin = fields.Selection([('internal', 'Interno'), ('external', 'Externo')], 'Origen',
                              compute='_compute_origin', store=True, readonly=False)
    pestel_effect = fields.Selection([('positive', 'Oportunidad'), ('negative', 'Amenaza')], 'Efecto',
                                     help='En PESTEL, si el factor externo es una oportunidad o una amenaza.')
    name = fields.Char('Descripción', required=True)
    impact = fields.Selection([('1', 'Bajo'), ('2', 'Medio'), ('3', 'Alto')], 'Impacto', default='2')
    process_id = fields.Many2one('qms.process', 'Proceso afectado')
    needs_risk = fields.Boolean('Genera riesgo u oportunidad', compute='_compute_needs_risk', store=True)
    risk_id = fields.Many2one('risk.assessment', 'Riesgo / oportunidad', readonly=True, copy=False)

    @api.depends('category')
    def _compute_origin(self):
        for rec in self:
            rec.origin = 'internal' if rec.category in ('strength', 'weakness') else 'external'

    @api.depends('category', 'pestel_effect')
    def _compute_needs_risk(self):
        for rec in self:
            rec.needs_risk = rec.category in ('weakness', 'threat', 'opportunity', 'strength') or bool(rec.pestel_effect)

    def _record_type(self):
        self.ensure_one()
        if self.category in ('weakness', 'threat') or self.pestel_effect == 'negative':
            return 'risk'
        return 'opportunity'

    def action_create_risk(self):
        Risk = self.env['risk.assessment']
        for rec in self.filtered(lambda l: not l.risk_id):
            label = dict(self._fields['category']._description_selection(self.env))[rec.category]
            rec.risk_id = Risk.create({
                'title': rec.name,
                'management_system': rec.analysis_id.management_system,
                'record_type': rec._record_type(),
                'process_id': rec.process_id.id,
                'context_analysis_id': rec.analysis_id.id,
                'company_id': rec.analysis_id.company_id.id,
                'description': _('<p>Origen: %(type)s %(analysis)s — %(factor)s.</p>',
                                 type=rec.analysis_id.analysis_type.upper(), analysis=rec.analysis_id.name,
                                 factor=label),
                'impact': {'1': '2', '2': '3', '3': '4'}.get(rec.impact, '3'),
            })
        return True


class QmsStakeholder(models.Model):
    _name = 'qms.stakeholder'
    _description = 'Parte interesada'
    _inherit = ['mail.thread']
    _order = 'stakeholder_type, name'
    _check_company_auto = True

    name = fields.Char('Parte interesada', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=lambda self: self.env.context.get('default_management_system')
                                         or 'quality')
    active = fields.Boolean('Activo', default=True)
    stakeholder_type = fields.Selection([
        ('customer', 'Clientes'), ('supplier', 'Proveedores'), ('shareholder', 'Accionistas / socios'),
        ('regulator', 'Entes reguladores'), ('employee', 'Trabajadores'), ('community', 'Comunidad'),
        ('other', 'Otra'),
    ], 'Tipo', required=True, default='customer')
    partner_category_id = fields.Many2one('res.partner.category', 'Etiqueta de contactos')
    partner_ids = fields.Many2many('res.partner', string='Contactos')
    relevance = fields.Selection([('high', 'Alta'), ('medium', 'Media'), ('low', 'Baja')], 'Pertinencia',
                                 default='high')
    followup_frequency = fields.Selection([('monthly', 'Mensual'), ('quarterly', 'Trimestral'),
                                           ('semiannual', 'Semestral'), ('annual', 'Anual')],
                                          'Frecuencia de seguimiento', default='annual')
    communication_method = fields.Char('Cómo se comunica')
    process_ids = fields.Many2many('qms.process', string='Procesos relacionados')
    requirement_ids = fields.One2many('qms.stakeholder.requirement', 'stakeholder_id', 'Necesidades y expectativas')
    last_review_date = fields.Date('Último seguimiento')
    compliance_status = fields.Selection([('compliant', 'Cumple'), ('partial', 'Cumple parcialmente'),
                                          ('non_compliant', 'No cumple'), ('pending', 'Sin evaluar')],
                                         'Estado de cumplimiento', compute='_compute_compliance', store=True)

    @api.depends('requirement_ids.status')
    def _compute_compliance(self):
        for rec in self:
            statuses = set(rec.requirement_ids.mapped('status'))
            if not statuses or statuses == {'pending'}:
                rec.compliance_status = 'pending'
            elif 'non_compliant' in statuses:
                rec.compliance_status = 'non_compliant'
            elif statuses <= {'compliant'}:
                rec.compliance_status = 'compliant'
            else:
                rec.compliance_status = 'partial'


class QmsStakeholderRequirement(models.Model):
    _name = 'qms.stakeholder.requirement'
    _description = 'Requisito de parte interesada'
    _order = 'stakeholder_id, sequence, id'

    stakeholder_id = fields.Many2one('qms.stakeholder', 'Parte interesada', required=True, ondelete='cascade',
                                     index=True)
    company_id = fields.Many2one(related='stakeholder_id.company_id', store=True)
    sequence = fields.Integer('Secuencia', default=10)
    name = fields.Char('Necesidad o expectativa', required=True)
    requirement_type = fields.Selection([('legal', 'Legal / reglamentario'), ('contractual', 'Contractual'),
                                         ('voluntary', 'Voluntario')], 'Tipo', default='contractual')
    is_qms_requirement = fields.Boolean('Se convierte en requisito del sistema', default=True)
    is_compliance_obligation = fields.Boolean('Obligación de cumplimiento (ISO 14001, 6.1.3)')
    regulation_id = fields.Many2one('safety.regulation', 'Norma relacionada')
    how_addressed = fields.Text('Cómo se atiende')
    process_id = fields.Many2one('qms.process', 'Proceso responsable')
    status = fields.Selection([('compliant', 'Cumple'), ('partial', 'Cumple parcialmente'),
                               ('non_compliant', 'No cumple'), ('pending', 'Sin evaluar')], 'Cumplimiento',
                              default='pending', required=True)
    evidence = fields.Text('Evidencia')
