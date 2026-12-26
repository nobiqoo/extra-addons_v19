# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

SPECIALTY = [
    ('fire', 'Contra incendios'),
    ('first_aid', 'Primeros auxilios'),
    ('evacuation', 'Evacuación y rescate'),
    ('chemical', 'Derrames químicos'),
    ('general', 'General'),
]


class SafetyEmergencyTeam(models.Model):
    _name = 'safety.emergency.team'
    _description = 'Brigada de emergencias'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, tracking=True)
    active = fields.Boolean(default=True, string='Activo')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    specialty = fields.Selection(SPECIALTY, 'Especialidad', required=True, default='general')
    leader_id = fields.Many2one('hr.employee', 'Líder', required=True, tracking=True,
                                check_company=True)
    member_ids = fields.Many2many('hr.employee', 'safety_emergency_team_member_rel', 'team_id',
                                  'employee_id', 'Integrantes')
    member_count = fields.Integer('N.º de integrantes', compute='_compute_member_count')
    contact_number = fields.Char('Teléfono de contacto')
    available_24_7 = fields.Boolean('Disponible 24/7')
    equipment = fields.Text('Dotación asignada')
    certification_ids = fields.One2many('safety.team.certification', 'team_id', 'Certificaciones')
    expired_certification_count = fields.Integer(compute='_compute_certifications', string='Certificaciones vencidas')
    dispatch_ids = fields.One2many('emergency.dispatch', 'team_id', 'Activaciones')
    response_time_avg = fields.Float('Tiempo de respuesta promedio (min)',
                                     compute='_compute_dispatch_stats')
    dispatch_count = fields.Integer('N.º de activaciones', compute='_compute_dispatch_stats')
    notes = fields.Text('Notas')

    @api.depends('member_ids')
    def _compute_member_count(self):
        for rec in self:
            rec.member_count = len(rec.member_ids)

    @api.depends('certification_ids.expiry_date')
    def _compute_certifications(self):
        for rec in self:
            rec.expired_certification_count = len(
                rec.certification_ids.filtered(lambda c: c.status == 'expired'))

    @api.depends('dispatch_ids.response_time')
    def _compute_dispatch_stats(self):
        for rec in self:
            timed = rec.dispatch_ids.filtered(lambda d: d.response_time > 0)
            rec.dispatch_count = len(rec.dispatch_ids)
            rec.response_time_avg = (sum(timed.mapped('response_time')) / len(timed)) if timed else 0.0

    @api.depends('name', 'specialty')
    def _compute_display_name(self):
        labels = dict(SPECIALTY)
        for rec in self:
            rec.display_name = '%s (%s)' % (rec.name, labels.get(rec.specialty, '')) if rec.name else ''


class SafetyTeamCertification(models.Model):
    _name = 'safety.team.certification'
    _description = 'Certificación de brigada'
    _order = 'expiry_date'

    team_id = fields.Many2one('safety.emergency.team', 'Brigada', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='team_id.company_id', store=True, string='Compañía')
    name = fields.Char('Certificación', required=True)
    issue_date = fields.Date('Expedición')
    expiry_date = fields.Date('Vencimiento')
    attachment = fields.Binary('Soporte', attachment=True)
    attachment_name = fields.Char('Nombre del soporte')
    status = fields.Selection([
        ('valid', 'Vigente'), ('expiring_soon', 'Vence en 30 días'), ('expired', 'Vencida'),
    ], string='Estado', compute='_compute_status', search='_search_status')

    def _compute_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.expiry_date or rec.expiry_date > today + timedelta(days=30):
                rec.status = 'valid'
            elif rec.expiry_date < today:
                rec.status = 'expired'
            else:
                rec.status = 'expiring_soon'

    def _search_status(self, operator, value):
        if operator not in ('=', 'in'):
            raise UserError(_('Operación no soportada.'))
        values = [value] if operator == '=' else list(value)
        today = fields.Date.context_today(self)
        soon = today + timedelta(days=30)
        terms = []
        if 'valid' in values:
            terms.append(['|', ('expiry_date', '=', False), ('expiry_date', '>', soon)])
        if 'expiring_soon' in values:
            terms.append([('expiry_date', '>=', today), ('expiry_date', '<=', soon)])
        if 'expired' in values:
            terms.append([('expiry_date', '<', today)])
        if not terms:
            return [('id', '=', 0)]
        domain = terms[0]
        for term in terms[1:]:
            domain = ['|'] + domain + term
        return domain


class EmergencyDispatch(models.Model):
    _name = 'emergency.dispatch'
    _description = 'Activación de emergencia'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    date = fields.Datetime('Fecha y hora', required=True, default=fields.Datetime.now, tracking=True)
    is_drill = fields.Boolean('Es simulacro', tracking=True)
    emergency_type = fields.Selection([
        ('fire', 'Incendio'), ('medical', 'Emergencia médica'), ('earthquake', 'Sismo'),
        ('chemical', 'Derrame / fuga química'), ('flood', 'Inundación'),
        ('security', 'Seguridad / orden público'), ('other', 'Otra'),
    ], string='Tipo de emergencia', required=True, tracking=True)
    level = fields.Selection([
        ('red', 'Código rojo – crítica'), ('orange', 'Código naranja – mayor'),
        ('yellow', 'Código amarillo – menor'), ('green', 'Código verde – controlada'),
    ], string='Nivel', required=True, default='yellow', tracking=True)
    description = fields.Text('Descripción', required=True)
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True)
    team_id = fields.Many2one('safety.emergency.team', 'Brigada', required=True, check_company=True)
    team_leader_id = fields.Many2one(related='team_id.leader_id', string='Líder')
    responder_ids = fields.Many2many('hr.employee', string='Brigadistas que atendieron')
    incident_id = fields.Many2one('safety.incident', 'Incidente relacionado', check_company=True)
    evacuated_people = fields.Integer('Personas evacuadas')
    evacuation_minutes = fields.Float('Tiempo de evacuación (min)')
    dispatch_time = fields.Datetime('Activación', readonly=True, copy=False)
    arrival_time = fields.Datetime('Llegada al sitio', readonly=True, copy=False)
    resolution_time = fields.Datetime('Control de la emergencia', readonly=True, copy=False)
    response_time = fields.Float('Tiempo de respuesta (min)', compute='_compute_times', store=True,
                                 aggregator='avg')
    total_time = fields.Float('Duración total (min)', compute='_compute_times', store=True,
                              aggregator='avg')
    lessons_learned = fields.Text('Lecciones aprendidas')
    state = fields.Selection([
        ('draft', 'Nueva'), ('dispatched', 'Brigada activada'), ('on_site', 'En el sitio'),
        ('resolved', 'Controlada'), ('closed', 'Cerrada'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    @api.depends('dispatch_time', 'arrival_time', 'resolution_time')
    def _compute_times(self):
        for rec in self:
            rec.response_time = ((rec.arrival_time - rec.dispatch_time).total_seconds() / 60.0
                                 if rec.dispatch_time and rec.arrival_time else 0.0)
            rec.total_time = ((rec.resolution_time - rec.dispatch_time).total_seconds() / 60.0
                              if rec.dispatch_time and rec.resolution_time else 0.0)

    @api.constrains('evacuated_people', 'evacuation_minutes')
    def _check_positive(self):
        for rec in self:
            if rec.evacuated_people < 0 or rec.evacuation_minutes < 0:
                raise ValidationError(_('Los valores de evacuación no pueden ser negativos.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('emergency.dispatch') or '/'
        return super().create(vals_list)

    def _move(self, from_state, to_state, extra=None):
        for rec in self:
            if rec.state != from_state:
                raise UserError(_('Operación no válida en el estado actual de %s.', rec.name))
        vals = {'state': to_state}
        vals.update(extra or {})
        self.write(vals)

    def action_dispatch(self):
        self._move('draft', 'dispatched', {'dispatch_time': fields.Datetime.now()})

    def action_arrive(self):
        self._move('dispatched', 'on_site', {'arrival_time': fields.Datetime.now()})

    def action_resolve(self):
        self._move('on_site', 'resolved', {'resolution_time': fields.Datetime.now()})

    def action_close(self):
        self._move('resolved', 'closed')
