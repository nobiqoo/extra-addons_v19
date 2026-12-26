# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


LIKELIHOOD = [
    ('1', 'Rara vez'), ('2', 'Improbable'), ('3', 'Posible'),
    ('4', 'Probable'), ('5', 'Casi seguro'),
]
IMPACT = [
    ('1', 'Insignificante'), ('2', 'Menor'), ('3', 'Moderado'),
    ('4', 'Mayor'), ('5', 'Catastrófico'),
]
RISK_LEVEL = [('low', 'Bajo'), ('medium', 'Medio'), ('high', 'Alto'), ('extreme', 'Extremo')]


def risk_level_from_score(score):
    if score <= 4:
        return 'low'
    if score <= 9:
        return 'medium'
    if score <= 14:
        return 'high'
    return 'extreme'


class SafetyIncident(models.Model):
    _name = 'safety.incident'
    _description = 'Incidente de SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Título', required=True, tracking=True)
    reference = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    date = fields.Datetime('Fecha y hora del evento', required=True, default=fields.Datetime.now,
                           tracking=True)
    description = fields.Html('Descripción de los hechos')

    incident_type = fields.Selection([
        ('near_miss', 'Casi accidente'),
        ('first_aid', 'Primeros auxilios'),
        ('medical_treatment', 'Atención médica sin incapacidad'),
        ('lost_time', 'Con incapacidad'),
        ('fatality', 'Mortal'),
        ('property', 'Daño a la propiedad'),
        ('environmental', 'Ambiental'),
    ], string='Tipo de evento', required=True, default='near_miss', tracking=True)
    severity = fields.Selection([
        ('minor', 'Menor'), ('moderate', 'Moderada'), ('major', 'Mayor'),
        ('critical', 'Crítica'), ('catastrophic', 'Catastrófica'),
    ], string='Severidad', required=True, default='minor', tracking=True)
    likelihood = fields.Selection(LIKELIHOOD, 'Probabilidad de repetición', tracking=True)
    impact = fields.Selection(IMPACT, 'Impacto potencial', tracking=True)
    risk_level = fields.Selection(RISK_LEVEL, 'Nivel de riesgo', compute='_compute_risk_level',
                                  store=True)

    state = fields.Selection([
        ('draft', 'Reportado'),
        ('investigating', 'En investigación'),
        ('action', 'Acciones en curso'),
        ('resolved', 'Resuelto'),
        ('closed', 'Cerrado'),
        ('cancelled', 'Anulado'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    reporter_id = fields.Many2one('res.users', 'Reportado por', required=True,
                                  default=lambda self: self.env.user, tracking=True)
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True, tracking=True)
    location_detail = fields.Char('Lugar exacto')
    department_id = fields.Many2one('hr.department', 'Departamento', tracking=True,
                                    check_company=True)

    injury_involved = fields.Boolean('¿Hubo lesionados?', tracking=True)
    injured_employee_ids = fields.Many2many('hr.employee', 'safety_incident_injured_rel',
                                            'incident_id', 'employee_id', 'Lesionados')
    witness_ids = fields.Many2many('hr.employee', 'safety_incident_witness_rel',
                                   'incident_id', 'employee_id', 'Testigos')
    emergency_team_id = fields.Many2one('safety.emergency.team', 'Brigada que atendió',
                                        check_company=True)
    response_time = fields.Float('Tiempo de respuesta (min)')

    # Investigación
    investigation_lead_id = fields.Many2one('hr.employee', 'Líder de la investigación')
    investigation_team_ids = fields.Many2many('hr.employee', 'safety_incident_investigator_rel',
                                              'incident_id', 'employee_id',
                                              'Equipo investigador')
    investigation_start_date = fields.Datetime('Inicio de investigación', readonly=True, copy=False)
    investigation_end_date = fields.Datetime('Fin de investigación', readonly=True, copy=False)
    investigation_findings = fields.Html('Hallazgos de la investigación')
    root_cause_category = fields.Selection([
        ('human', 'Factor humano'),
        ('equipment', 'Falla de equipo'),
        ('process', 'Falla de proceso'),
        ('environment', 'Condición del entorno'),
        ('external', 'Factor externo'),
    ], string='Categoría de causa raíz')
    corrective_actions = fields.Text('Resumen de acciones correctivas')
    preventive_measures = fields.Text('Medidas preventivas')
    lessons_learned = fields.Text('Lecciones aprendidas')
    action_ids = fields.One2many('safety.action', 'incident_id', 'Acciones')
    open_action_count = fields.Integer('Acciones abiertas', compute='_compute_action_counts')
    action_count = fields.Integer('N.º de acciones', compute='_compute_action_counts')

    # Costos
    currency_id = fields.Many2one(related='company_id.currency_id', string='Moneda')
    equipment_involved = fields.Char('Equipos involucrados')
    repair_cost = fields.Monetary('Costo de reparación')
    production_loss = fields.Monetary('Pérdida de producción')
    other_cost = fields.Monetary('Otros costos')
    total_cost = fields.Monetary('Costo total', compute='_compute_total_cost', store=True)
    downtime_hours = fields.Float('Horas de parada')

    closed_date = fields.Datetime('Fecha de cierre', readonly=True, copy=False)
    days_to_close = fields.Integer('Días para cerrar', compute='_compute_days_to_close', store=True)
    similar_incident_count = fields.Integer('Incidentes similares (12 meses)',
                                            compute='_compute_similar_incidents')
    timeline_ids = fields.One2many('safety.incident.timeline', 'incident_id', 'Línea de tiempo')
    attachment_count = fields.Integer('Adjuntos', compute='_compute_attachment_count')

    SEVERITY_FALLBACK = {
        'minor': 'low', 'moderate': 'medium', 'major': 'high',
        'critical': 'extreme', 'catastrophic': 'extreme',
    }

    @api.depends('likelihood', 'impact', 'severity', 'incident_type')
    def _compute_risk_level(self):
        for rec in self:
            if rec.likelihood and rec.impact:
                level = risk_level_from_score(int(rec.likelihood) * int(rec.impact))
            else:
                level = self.SEVERITY_FALLBACK.get(rec.severity, 'low')
            if rec.incident_type == 'fatality':
                level = 'extreme'
            elif rec.incident_type == 'lost_time' and level in ('low', 'medium'):
                level = 'high'
            rec.risk_level = level

    @api.depends('repair_cost', 'production_loss', 'other_cost')
    def _compute_total_cost(self):
        for rec in self:
            rec.total_cost = rec.repair_cost + rec.production_loss + rec.other_cost

    @api.depends('date', 'closed_date')
    def _compute_days_to_close(self):
        for rec in self:
            rec.days_to_close = (rec.closed_date - rec.date).days if rec.closed_date and rec.date else 0

    @api.depends('action_ids.state')
    def _compute_action_counts(self):
        for rec in self:
            rec.action_count = len(rec.action_ids)
            rec.open_action_count = len(rec.action_ids.filtered(
                lambda a: a.state in ('draft', 'in_progress')))

    def _similar_domain(self):
        self.ensure_one()
        domain = [
            ('id', '!=', self.id or 0),
            ('company_id', '=', self.company_id.id),
            ('state', '!=', 'cancelled'),
            ('date', '>=', fields.Datetime.now() - relativedelta(months=12)),
        ]
        or_terms = []
        if self.location_id:
            or_terms.append([('location_id', '=', self.location_id.id)])
        if self.root_cause_category:
            or_terms.append([('root_cause_category', '=', self.root_cause_category)])
        if not or_terms:
            return False
        if len(or_terms) == 2:
            domain += ['|'] + or_terms[0] + or_terms[1]
        else:
            domain += or_terms[0]
        return domain

    def _compute_similar_incidents(self):
        for rec in self:
            domain = rec._similar_domain() if rec.id else False
            rec.similar_incident_count = self.search_count(domain) if domain else 0

    def _compute_attachment_count(self):
        data = self.env['ir.attachment']._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)],
            ['res_id'], ['__count'])
        counts = {res_id: count for res_id, count in data}
        for rec in self:
            rec.attachment_count = counts.get(rec.id, 0)

    @api.constrains('date')
    def _check_date(self):
        for rec in self:
            if rec.date and rec.date > fields.Datetime.now() + timedelta(hours=1):
                raise ValidationError(_('La fecha del evento no puede estar en el futuro.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', '/') == '/':
                vals['reference'] = self.env['ir.sequence'].next_by_code('safety.incident') or '/'
        records = super().create(vals_list)
        for rec in records:
            rec._add_timeline(_('Evento reportado'))
        return records

    def write(self, vals):
        escalate = vals.get('severity') in ('critical', 'catastrophic') or \
            vals.get('incident_type') == 'fatality'
        to_notify = self.filtered(
            lambda r: escalate and r.severity not in ('critical', 'catastrophic'))
        res = super().write(vals)
        for rec in to_notify:
            rec.message_post(body=_('La severidad del evento fue escalada.'),
                             subtype_xmlid='mail.mt_comment')
        return res

    def _add_timeline(self, action, notes=False):
        Timeline = self.env['safety.incident.timeline']
        for rec in self:
            Timeline.create({'incident_id': rec.id, 'action': action, 'notes': notes})

    def _check_state(self, allowed):
        for rec in self:
            if rec.state not in allowed:
                raise UserError(_('La operación no es válida en el estado actual de %s.',
                                  rec.display_name))

    def action_investigate(self):
        self._check_state(['draft'])
        self.write({'state': 'investigating', 'investigation_start_date': fields.Datetime.now()})
        self._add_timeline(_('Inicia la investigación'))

    def action_require_action(self):
        self._check_state(['investigating'])
        self.write({'state': 'action', 'investigation_end_date': fields.Datetime.now()})
        self._add_timeline(_('Investigación terminada; acciones en curso'))

    def action_resolve(self):
        self._check_state(['action'])
        for rec in self:
            if rec.open_action_count:
                raise UserError(_('Hay %s acciones abiertas en %s.', rec.open_action_count,
                                  rec.display_name))
        self.write({'state': 'resolved'})
        self._add_timeline(_('Marcado como resuelto'))

    def _check_can_close(self):
        """Validaciones de cierre. Las localizaciones agregan las suyas."""
        for rec in self:
            if rec.incident_type != 'near_miss' and not rec.preventive_measures:
                raise UserError(_('Documente las medidas preventivas antes de cerrar %s.',
                                  rec.display_name))

    def action_close(self):
        self._check_state(['resolved', 'draft'])
        for rec in self:
            if rec.state == 'draft' and rec.incident_type != 'near_miss':
                raise UserError(_('Solo los casi accidentes se pueden cerrar sin investigación.'))
        self._check_can_close()
        self.write({'state': 'closed', 'closed_date': fields.Datetime.now()})
        self._add_timeline(_('Evento cerrado'))

    def action_cancel(self):
        self._check_state(['draft', 'investigating', 'action'])
        self.write({'state': 'cancelled'})
        self._add_timeline(_('Evento anulado'))

    def action_reset_draft(self):
        self._check_state(['cancelled'])
        self.write({'state': 'draft'})

    def action_view_similar(self):
        self.ensure_one()
        return {
            'name': _('Incidentes similares'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.incident',
            'view_mode': 'list,form',
            'domain': self._similar_domain() or [('id', '=', 0)],
        }

    def action_view_actions(self):
        self.ensure_one()
        return {
            'name': _('Acciones'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.action',
            'view_mode': 'list,form',
            'domain': [('incident_id', '=', self.id)],
            'context': {'default_incident_id': self.id, 'default_company_id': self.company_id.id},
        }

    def action_view_attachments(self):
        self.ensure_one()
        return {
            'name': _('Adjuntos'),
            'type': 'ir.actions.act_window',
            'res_model': 'ir.attachment',
            'view_mode': 'kanban,list,form',
            'domain': [('res_model', '=', self._name), ('res_id', '=', self.id)],
            'context': {'default_res_model': self._name, 'default_res_id': self.id},
        }

    def action_send_report(self):
        self.ensure_one()
        template = self.env.ref('hseq_colombia.mail_template_safety_incident')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_model': self._name,
                'default_res_ids': self.ids,
                'default_template_id': template.id,
                'default_composition_mode': 'comment',
            },
        }

    @api.model
    def _cron_check_stalled(self):
        """Avisa sobre eventos con más de 7 días sin movimiento en investigación o acciones."""
        limit = fields.Datetime.now() - timedelta(days=7)
        for rec in self.search([('state', 'in', ('investigating', 'action')),
                                ('write_date', '<', limit)]):
            rec.message_post(
                body=_('Este evento lleva más de 7 días sin actualizarse.'),
                subtype_xmlid='mail.mt_note')


class SafetyIncidentTimeline(models.Model):
    _name = 'safety.incident.timeline'
    _description = 'Línea de tiempo del incidente'
    _order = 'date desc, id desc'

    incident_id = fields.Many2one('safety.incident', 'Incidente', required=True,
                                  ondelete='cascade', index=True)
    date = fields.Datetime('Fecha', required=True, default=fields.Datetime.now)
    user_id = fields.Many2one('res.users', 'Usuario', required=True,
                              default=lambda self: self.env.user)
    action = fields.Char('Acción', required=True)
    notes = fields.Text('Notas')
