# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

COMMITTEE_TYPES = [
    ('copasst', 'COPASST'),
    ('vigia', 'Vigía de SST'),
    ('convivencia', 'Comité de Convivencia Laboral'),
    ('brigada', 'Brigada de emergencias'),
]


class HseCommittee(models.Model):
    _name = 'hse.committee'
    _description = 'Comité o vigía de SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True)
    committee_type = fields.Selection(COMMITTEE_TYPES, 'Tipo', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True)
    election_date = fields.Date('Fecha de elección')
    date_start = fields.Date('Inicio del periodo', required=True, default=fields.Date.context_today)
    date_end = fields.Date('Fin del periodo', compute='_compute_date_end', store=True, readonly=False)
    constitution_act = fields.Binary('Acta de conformación', attachment=True)
    constitution_act_name = fields.Char('Nombre del acta')
    member_ids = fields.One2many('hse.committee.member', 'committee_id', 'Integrantes')
    meeting_ids = fields.One2many('hse.committee.meeting', 'committee_id', 'Reuniones')
    meeting_count = fields.Integer('N.º de reuniones', compute='_compute_meeting_count')
    last_meeting_date = fields.Date('Última reunión', compute='_compute_meeting_count')
    is_current = fields.Boolean('Vigente', compute='_compute_is_current')
    worker_count = fields.Integer(
        'Trabajadores al conformarlo', default=lambda self: self._default_worker_count(),
        help='Número de trabajadores en la fecha de conformación. La Res. 3461 de 2025 (art. 5, par. 1) no exige '
             'ajustar el comité si cambia durante el periodo.')
    required_per_side = fields.Integer('Representantes exigidos por cada parte', compute='_compute_composition')
    alternates_required = fields.Boolean('Exige suplentes', compute='_compute_composition')
    composition_issues = fields.Text('Problemas de conformación', compute='_compute_composition')
    composition_validated = fields.Boolean('Conformación validada', readonly=True, copy=False, tracking=True)

    @api.model
    def _default_worker_count(self):
        return self.env['hr.employee'].search_count([('company_id', '=', self.env.company.id)])

    @api.model
    def _required_members(self, committee_type, workers):
        """(representantes por cada parte, exige suplentes) según la norma.

        COPASST: Res. 2013 de 1986, art. 2 (10-49: 1; 50-499: 2; 500-999: 3; 1000 o más: 4, con suplentes).
        Vigía: menos de 10 trabajadores (Decreto 1295 de 1994, art. 35; Res. 0312, estándar 1.1.6).
        Convivencia: Res. 3461 de 2025, art. 3 (hasta 5 trabajadores: 1 por parte sin suplentes; más de 5
        y hasta 20: 1 por parte con suplentes; más de 20: 2 por parte con suplentes). Una empresa con
        exactamente 5 trabajadores aplica la primera regla y una con exactamente 20, la segunda.
        """
        if committee_type == 'copasst':
            if workers < 10:
                return 0, False
            for limit, per_side in ((49, 1), (499, 2), (999, 3)):
                if workers <= limit:
                    return per_side, True
            return 4, True
        if committee_type == 'vigia':
            return 1, False
        if committee_type == 'convivencia':
            if workers <= 5:
                return 1, False
            return (1, True) if workers <= 20 else (2, True)
        return 0, False

    def _composition_problems(self):
        self.ensure_one()
        problems = []
        ctype, workers = self.committee_type, self.worker_count
        if ctype not in ('copasst', 'vigia', 'convivencia'):
            return problems
        per_side, alternates = self._required_members(ctype, workers)
        members = self.member_ids
        if ctype == 'copasst' and workers < 10:
            problems.append(_('Con menos de 10 trabajadores corresponde un Vigía de SST, no un COPASST.'))
        if ctype == 'vigia':
            if workers >= 10:
                problems.append(_('Con 10 o más trabajadores corresponde conformar el COPASST.'))
            if len(members.filtered(lambda m: m.member_type == 'principal')) != 1:
                problems.append(_('El Vigía de SST es una sola persona principal.'))
            return problems
        for side, label in (('employer', _('del empleador')), ('workers', _('de los trabajadores'))):
            principals = members.filtered(lambda m: m.representation == side and m.member_type == 'principal')
            subs = members.filtered(lambda m: m.representation == side and m.member_type == 'alternate')
            if len(principals) < per_side:
                problems.append(_('Faltan principales %(side)s: hay %(has)s y se exigen %(need)s.',
                                  side=label, has=len(principals), need=per_side))
            if alternates and len(subs) < len(principals):
                problems.append(_('Cada principal %s debe tener su suplente.', label))
        emp = members.filtered(lambda m: m.representation == 'employer')
        wrk = members.filtered(lambda m: m.representation == 'workers')
        if len(emp.filtered(lambda m: m.member_type == 'principal')) != len(
                wrk.filtered(lambda m: m.member_type == 'principal')) or len(emp) != len(wrk):
            problems.append(_('No hay paridad: debe haber el mismo número de representantes de cada parte.'))
        if members.filtered(lambda m: not m.representation):
            problems.append(_('Indique a quién representa cada integrante.'))
        if ctype == 'convivencia':
            problems += self._harassment_exclusions()
        return problems

    def _harassment_exclusions(self):
        """Res. 3461 de 2025, art. 3: no pueden integrarlo quienes en el año anterior a la conformación
        hayan tenido una queja de acoso laboral formulada en su contra o hayan sido víctimas de acoso."""
        self.ensure_one()
        start = self.date_start
        if not start:
            return []
        complaints = self.env['hse.harassment.complaint'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('filing_date', '>=', start - relativedelta(years=1)), ('filing_date', '<', start)])
        flagged = complaints.mapped('respondent_ids') | complaints.mapped('complainant_id')
        bad = self.member_ids.mapped('employee_id') & flagged
        # No se dice si fue queja en contra o como víctima: es información reservada.
        return [self.env._('%s no puede integrar el comité (Res. 3461 de 2025, art. 3).', e.name) for e in bad]

    @api.depends('member_ids.representation', 'member_ids.member_type', 'member_ids.employee_id',
                 'worker_count', 'committee_type', 'date_start')
    def _compute_composition(self):
        for rec in self:
            per_side, alternates = rec._required_members(rec.committee_type, rec.worker_count)
            rec.required_per_side = per_side
            rec.alternates_required = alternates
            rec.composition_issues = '\n'.join(rec._composition_problems()) or False

    def action_validate_composition(self):
        for rec in self:
            problems = rec._composition_problems()
            if problems:
                raise UserError(_('La conformación de %s no cumple:\n- %s', rec.name, '\n- '.join(problems)))
        self.write({'composition_validated': True})

    @api.onchange('member_ids', 'worker_count', 'committee_type')
    def _onchange_invalidate(self):
        self.composition_validated = False

    @api.depends('date_start', 'committee_type')
    def _compute_date_end(self):
        for rec in self:
            if rec.date_start and rec.committee_type in ('copasst', 'vigia', 'convivencia'):
                rec.date_end = rec.date_start + relativedelta(years=2) - timedelta(days=1)
            elif not rec.date_end:
                rec.date_end = False

    def _compute_meeting_count(self):
        for rec in self:
            done = rec.meeting_ids.filtered(lambda m: m.state == 'done')
            rec.meeting_count = len(rec.meeting_ids)
            rec.last_meeting_date = max(done.mapped('date')) if done else False

    def _compute_is_current(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_current = bool(rec.date_start <= today and (not rec.date_end or rec.date_end >= today))

    @api.constrains('member_ids', 'committee_type')
    def _check_members(self):
        for rec in self:
            employees = rec.member_ids.mapped('employee_id')
            if len(employees) != len(rec.member_ids):
                raise UserError(_('Un trabajador está repetido en %s.', rec.name))

    @api.model
    def _cron_expiry_reminder(self):
        today = fields.Date.context_today(self)
        for rec in self.search([('date_end', '=', today + timedelta(days=60))]):
            rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.date_end,
                                  summary=_('Convocar elección: el periodo de %s termina', rec.name),
                                  user_id=rec.create_uid.id)


class HseCommitteeMember(models.Model):
    _name = 'hse.committee.member'
    _description = 'Integrante de comité'
    _order = 'committee_id, role, member_type'

    committee_id = fields.Many2one('hse.committee', required=True, ondelete='cascade', index=True, string='Comité')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True)
    role = fields.Selection([
        ('president', 'Presidente'), ('secretary', 'Secretario'), ('member', 'Integrante'),
        ('vigia', 'Vigía'), ('leader', 'Líder de brigada'), ('brigadista', 'Brigadista'),
    ], string='Rol', required=True, default='member')
    representation = fields.Selection([('employer', 'Del empleador'), ('workers', 'De los trabajadores')],
                                      string='Representa')
    member_type = fields.Selection([('principal', 'Principal'), ('alternate', 'Suplente')],
                                   string='Calidad', default='principal')
    training_done = fields.Boolean('Capacitado para sus funciones')


class HseCommitteeMeeting(models.Model):
    _name = 'hse.committee.meeting'
    _description = 'Reunión de comité'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    name = fields.Char('Asunto', required=True, default=lambda self: _('Reunión ordinaria'))
    committee_id = fields.Many2one('hse.committee', 'Comité', required=True, ondelete='cascade', index=True)
    committee_type = fields.Selection(related='committee_id.committee_type', store=True)
    company_id = fields.Many2one(related='committee_id.company_id', store=True, string='Compañía')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    meeting_kind = fields.Selection([('ordinary', 'Ordinaria'), ('extraordinary', 'Extraordinaria')],
                                    default='ordinary', required=True, string='Clase')
    attendee_ids = fields.Many2many('hr.employee', string='Asistentes')
    agenda = fields.Text('Orden del día')
    minutes = fields.Html('Acta')
    action_ids = fields.One2many('safety.action', 'hse_meeting_id', 'Compromisos')
    state = fields.Selection([('draft', 'Programada'), ('done', 'Realizada')], default='draft', required=True, string='Estado')

    def action_done(self):
        for rec in self:
            if not rec.attendee_ids or not rec.minutes:
                raise UserError(_('Registre los asistentes y el acta de la reunión.'))
        self.write({'state': 'done'})


class HseHarassmentComplaint(models.Model):
    """Queja por presunto acoso laboral (Res. 3461 de 2025). Confidencial."""
    _name = 'hse.harassment.complaint'
    _description = 'Queja de convivencia laboral'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'filing_date desc, id desc'

    name = fields.Char('Radicado', readonly=True, copy=False, default='/')
    committee_id = fields.Many2one('hse.committee', 'Comité', required=True,
                                   domain=[('committee_type', '=', 'convivencia')])
    company_id = fields.Many2one(related='committee_id.company_id', store=True, string='Compañía')
    filing_date = fields.Date('Fecha de radicación', required=True, default=fields.Date.context_today)
    deadline = fields.Date('Plazo del procedimiento', compute='_compute_deadline', store=True,
                           help='65 días calendario desde la radicación (Res. 3461 de 2025).')
    days_left = fields.Integer('Días restantes', compute='_compute_days_left')
    complainant_id = fields.Many2one('hr.employee', 'Quien presenta la queja', required=True)
    respondent_ids = fields.Many2many('hr.employee', 'hse_complaint_respondent_rel', 'complaint_id',
                                      'employee_id', 'Personas señaladas')
    facts = fields.Html('Hechos')
    hearing_ids = fields.One2many('hse.harassment.hearing', 'complaint_id', 'Sesiones')
    agreements = fields.Text('Compromisos acordados')
    outcome = fields.Text('Resultado')
    closing_date = fields.Date('Fecha de cierre', readonly=True)
    state = fields.Selection([
        ('filed', 'Radicada'), ('in_process', 'En trámite'), ('agreement', 'Con acuerdo'),
        ('follow_up', 'En seguimiento'), ('closed', 'Cerrada'), ('referred', 'Remitida'),
    ], string='Estado', default='filed', required=True, tracking=True)

    @api.depends('filing_date')
    def _compute_deadline(self):
        for rec in self:
            rec.deadline = rec.filing_date + timedelta(days=65) if rec.filing_date else False

    def _compute_days_left(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.days_left = (rec.deadline - today).days if rec.deadline and rec.state not in (
                'closed', 'referred') else 0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.harassment.complaint') or '/'
        return super().create(vals_list)

    def action_process(self):
        self.write({'state': 'in_process'})

    def action_agreement(self):
        for rec in self:
            if not rec.agreements:
                raise UserError(_('Registre los compromisos acordados.'))
        self.write({'state': 'agreement'})

    def action_follow_up(self):
        self.write({'state': 'follow_up'})

    def action_close(self):
        self.write({'state': 'closed', 'closing_date': fields.Date.context_today(self)})

    def action_refer(self):
        for rec in self:
            if not rec.outcome:
                raise UserError(_('Indique en "Resultado" a quién se remite y por qué.'))
        self.write({'state': 'referred', 'closing_date': fields.Date.context_today(self)})


class HseHarassmentHearing(models.Model):
    _name = 'hse.harassment.hearing'
    _description = 'Sesión de queja de convivencia'
    _order = 'date'

    complaint_id = fields.Many2one('hse.harassment.complaint', required=True, ondelete='cascade', string='Queja')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    kind = fields.Selection([('hearing', 'Escucha de las partes'), ('dialogue', 'Espacio de diálogo'),
                             ('follow_up', 'Seguimiento')], string='Tipo', required=True, default='hearing')
    notes = fields.Text('Desarrollo')
