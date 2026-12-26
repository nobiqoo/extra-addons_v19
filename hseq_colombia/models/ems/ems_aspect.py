# -*- coding: utf-8 -*-
"""Aspectos e impactos ambientales con perspectiva de ciclo de vida (ISO 14001:2015, 6.1.2 y 8.1)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

IMPACT_TYPES = [
    ('air', 'Contaminación del aire / emisiones'), ('water', 'Contaminación del agua / vertimientos'),
    ('soil', 'Contaminación del suelo'), ('resource_water', 'Agotamiento del recurso hídrico'),
    ('resource_energy', 'Agotamiento de recursos energéticos'), ('resource_material', 'Agotamiento de materias primas'),
    ('waste', 'Generación de residuos'), ('hazardous_waste', 'Generación de residuos peligrosos'),
    ('noise', 'Ruido'), ('biodiversity', 'Afectación de flora, fauna o paisaje'),
    ('climate', 'Gases de efecto invernadero'), ('community', 'Afectación a la comunidad'),
    ('positive', 'Impacto positivo'),
]
LIFE_CYCLE = [
    ('raw_material', 'Adquisición de materias primas'), ('design', 'Diseño'), ('production', 'Producción / operación'),
    ('transport', 'Transporte y entrega'), ('use', 'Uso del producto o servicio'),
    ('end_of_life', 'Tratamiento al final de la vida útil'), ('disposal', 'Disposición final'),
]
SCALE5 = [('1', '1'), ('2', '2'), ('3', '3'), ('4', '4'), ('5', '5')]


class EmsAspect(models.Model):
    _name = 'ems.aspect'
    _description = 'Aspecto ambiental'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'significant desc, score desc, id'
    _check_company_auto = True

    name = fields.Char('Aspecto ambiental', required=True, tracking=True,
                       help='Elemento de la actividad que interactúa con el ambiente. Ej.: consumo de energía, '
                            'generación de aceites usados, vertimiento de aguas de lavado.')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True, index=True)
    activity = fields.Char('Actividad, producto o servicio', required=True)
    location_id = fields.Many2one('safety.location', 'Sede / área', check_company=True)
    life_cycle_stage = fields.Selection(LIFE_CYCLE, 'Etapa del ciclo de vida', required=True, default='production')
    condition = fields.Selection([('normal', 'Normal'), ('abnormal', 'Anormal'), ('emergency', 'Emergencia')],
                                 'Condición de operación', required=True, default='normal')
    temporality = fields.Selection([('past', 'Pasada'), ('current', 'Actual'), ('planned', 'Planificada')],
                                   'Temporalidad', default='current', required=True)
    control_type = fields.Selection([('control', 'Controla'), ('influence', 'Puede influir (proveedores, '
                                                                            'contratistas, clientes)')],
                                    'Control', default='control', required=True)
    impact_type = fields.Selection(IMPACT_TYPES, 'Impacto ambiental', required=True)
    impact_description = fields.Text('Descripción del impacto')
    nature = fields.Selection([('negative', 'Negativo'), ('positive', 'Positivo')], 'Naturaleza',
                              compute='_compute_nature', store=True, readonly=False)
    frequency = fields.Selection(SCALE5, 'Frecuencia (1–5)', required=True, default='3',
                                 help='1 = rara vez (anual o menos) … 5 = permanente (diaria).')
    severity = fields.Selection(SCALE5, 'Severidad (1–5)', required=True, default='3',
                                help='1 = insignificante y reversible … 5 = grave, irreversible o sobre recursos '
                                     'protegidos.')
    extent = fields.Selection([('1', '1 – Puntual'), ('2', '2 – Local'), ('3', '3 – Regional o mayor')],
                              'Alcance', required=True, default='1')
    score = fields.Integer('Puntaje', compute='_compute_significance', store=True)
    legal_requirement = fields.Boolean('Tiene requisito legal u obligación de cumplimiento')
    stakeholder_concern = fields.Boolean('Hay quejas o interés de partes interesadas')
    significant = fields.Boolean('Significativo', compute='_compute_significance', store=True, tracking=True)
    regulation_ids = fields.Many2many('safety.regulation', string='Obligaciones de cumplimiento',
                                      domain=[('category', '=', 'environment')])
    operational_control = fields.Text('Control operacional existente (8.1)')
    supplier_requirements = fields.Text('Requisitos ambientales para proveedores y contratistas (8.1 c, d)')
    document_ids = fields.Many2many('qms.document', string='Procedimientos o instructivos de control')
    risk_ids = fields.One2many('risk.assessment', 'aspect_id', 'Riesgos y oportunidades')
    action_ids = fields.One2many('safety.action', 'aspect_id', 'Acciones')
    responsible_id = fields.Many2one('res.users', 'Responsable')
    review_date = fields.Date('Fecha de identificación', default=fields.Date.context_today)
    next_review_date = fields.Date('Próxima revisión',
                                   default=lambda self: fields.Date.context_today(self) + relativedelta(years=1))
    state = fields.Selection([('draft', 'Borrador'), ('approved', 'Aprobado')], 'Estado', default='draft',
                             required=True, tracking=True)

    @api.depends('impact_type')
    def _compute_nature(self):
        for rec in self:
            rec.nature = 'positive' if rec.impact_type == 'positive' else 'negative'

    @api.depends('frequency', 'severity', 'extent', 'legal_requirement', 'stakeholder_concern', 'nature',
                 'company_id.ems_significance_threshold')
    def _compute_significance(self):
        for rec in self:
            rec.score = int(rec.frequency or 0) * int(rec.severity or 0) * int(rec.extent or 0)
            threshold = (rec.company_id or self.env.company).ems_significance_threshold or 30
            rec.significant = bool(rec.nature == 'negative' and (
                rec.score >= threshold or rec.legal_requirement or rec.stakeholder_concern))

    def action_approve(self):
        for rec in self:
            if rec.significant and not rec.operational_control and not rec.action_ids:
                raise UserError(_('El aspecto significativo "%s" necesita un control operacional o una acción '
                                  'planificada (6.1.4).', rec.name))
        self.write({'state': 'approved'})

    def action_reset(self):
        self.write({'state': 'draft'})

    def action_create_risk(self):
        Risk = self.env['risk.assessment']
        for rec in self.filtered(lambda r: not r.risk_ids):
            Risk.create({
                'title': _('%(aspect)s: %(impact)s', aspect=rec.name, impact=dict(
                    self._fields['impact_type']._description_selection(self.env))[rec.impact_type]),
                'management_system': 'environment', 'record_type': 'risk', 'aspect_id': rec.id,
                'process_id': rec.process_id.id, 'company_id': rec.company_id.id,
                'likelihood': rec.frequency, 'impact': rec.severity,
            })
        return True

    def action_create_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'safety.action', 'view_mode': 'form',
            'context': {'default_aspect_id': self.id, 'default_management_system': 'environment',
                        'default_process_id': self.process_id.id, 'default_action_type': 'preventive',
                        'default_name': _('Control del aspecto: %s', self.name)},
        }

    @api.model
    def _cron_review_reminder(self):
        limit = fields.Date.context_today(self) + relativedelta(days=15)
        for rec in self.search([('state', '=', 'approved'), ('next_review_date', '<=', limit)]):
            summary = _('Revisar aspecto ambiental')
            user = rec.responsible_id or rec.company_id.ems_manager_id
            if user and not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_review_date,
                                      summary=summary, user_id=user.id)
