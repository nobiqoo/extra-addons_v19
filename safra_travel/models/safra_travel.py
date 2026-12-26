# -*- coding: utf-8 -*-
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

TRAVEL_STATES = [
    ('draft', 'Borrador'),
    ('submitted', 'Enviado'),
    ('approved', 'Aprobado'),
    ('in_progress', 'En curso'),
    ('to_legalize', 'Por legalizar'),
    ('legalization_review', 'Legalización en revisión'),
    ('to_settle', 'Por liquidar saldo'),
    ('closed', 'Cerrado'),
    ('cancelled', 'Cancelado'),
]
TRAVEL_REASONS = [
    ('current_clients', 'Clientes actuales'),
    ('new_clients', 'Clientes nuevos'),
    ('zone_recognition', 'Reconocimiento de zona'),
]
TRANSPORTS = [
    ('air', 'Aéreo'),
    ('bus', 'Terrestre en bus'),
    ('own_car', 'Carro propio'),
]


class SafraTravel(models.Model):
    _name = 'safra.travel'
    _description = 'Viaje'
    _inherit = ['mail.thread.main.attachment', 'mail.activity.mixin', 'safra.travel.approval.mixin']
    _order = 'date_start desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Número', required=True, readonly=True, copy=False, default='/')
    state = fields.Selection(
        TRAVEL_STATES, string='Estado', required=True, default='draft',
        tracking=True, copy=False, index=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')

    # === Viajero y organización (tomados de la ficha del empleado) === #
    employee_id = fields.Many2one(
        'hr.employee', string='Empleado', required=True, tracking=True, index=True,
        default=lambda self: self.env.user.employee_id, check_company=True)
    user_id = fields.Many2one(related='employee_id.user_id', string='Usuario', store=True, index=True)
    job_id = fields.Many2one(
        'hr.job', string='Cargo', compute='_compute_organization', store=True, readonly=False)
    team_id = fields.Many2one(
        'crm.team', string='Equipo de ventas', compute='_compute_organization', store=True, readonly=False)
    department_id = fields.Many2one(
        'hr.department', string='Departamento', compute='_compute_organization', store=True, readonly=False)
    manager_user_id = fields.Many2one(
        'res.users', string='Jefe directo', compute='_compute_organization', store=True,
        readonly=False, tracking=True, index=True)
    substitute_user_id = fields.Many2one(
        'res.users', string='Suplente del jefe', compute='_compute_organization', store=True,
        readonly=False, index=True)
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Centro de costo', compute='_compute_organization',
        store=True, readonly=False, tracking=True, check_company=True)

    # === Datos del viaje === #
    date_start = fields.Date(string='Fecha de inicio', required=True, tracking=True)
    date_end = fields.Date(string='Fecha de regreso', required=True, tracking=True)
    days = fields.Integer(string='Días', compute='_compute_days', store=True)
    nights = fields.Integer(string='Noches', compute='_compute_days', store=True)
    base_city = fields.Char(string='Ciudad base', required=True, tracking=True)
    destination_cities = fields.Char(string='Ciudades a visitar', required=True, tracking=True)
    reason = fields.Selection(TRAVEL_REASONS, string='Motivo', required=True, tracking=True)
    transport = fields.Selection(TRANSPORTS, string='Medio de transporte', required=True, tracking=True)
    description = fields.Text(string='Observaciones')
    itinerary_ids = fields.One2many(
        'safra.travel.itinerary', 'travel_id', string='Itinerario', copy=True)
    opportunity_ids = fields.Many2many(
        'crm.lead', string='Oportunidades CRM',
        help='Preparado para enlazar las citas con oportunidades cuando se use el CRM.')

    correria_file = fields.Binary(string='Plan de correría', attachment=True, copy=False)
    correria_filename = fields.Char(copy=False)
    goal_met = fields.Selection(
        [('yes', 'Sí'), ('no', 'No')], string='¿Cumplió la meta del mes anterior?', tracking=True)
    goal_exception_file = fields.Binary(string='Excepción aprobada', attachment=True, copy=False)
    goal_exception_filename = fields.Char(copy=False)

    # === Alertas === #
    has_overdue_legalizations = fields.Boolean(
        string='Tiene legalizaciones vencidas', compute='_compute_has_overdue_legalizations')
    billing_info = fields.Html(string='Datos de facturación', compute='_compute_billing_info')
    cancel_reason = fields.Text(string='Motivo de cancelación', readonly=True, copy=False)

    # === Documentos del viaje === #
    ticket_request_ids = fields.One2many(
        'safra.travel.ticket.request', 'travel_id', string='Solicitudes de tiquetes y hotel')
    ticket_request_count = fields.Integer(compute='_compute_counts')
    approval_ids = fields.One2many(
        'safra.travel.approval', 'travel_id', string='Aprobaciones', readonly=True)

    @api.depends('employee_id')
    def _compute_organization(self):
        for travel in self:
            employee = travel.employee_id.sudo()
            team = employee.user_id.sale_team_id
            if team.user_id and team.user_id != employee.user_id:
                manager = team.user_id
            else:
                manager = employee.parent_id.user_id
            travel.job_id = employee.job_id
            travel.team_id = team
            travel.department_id = employee.department_id
            travel.manager_user_id = manager
            travel.substitute_user_id = (
                team.travel_substitute_user_id if team else employee.department_id.travel_substitute_user_id)
            travel.analytic_account_id = (
                employee.travel_analytic_account_id or team.travel_analytic_account_id
                or employee.department_id.travel_analytic_account_id)

    @api.depends('date_start', 'date_end')
    def _compute_days(self):
        for travel in self:
            if travel.date_start and travel.date_end and travel.date_end >= travel.date_start:
                travel.days = (travel.date_end - travel.date_start).days + 1
                travel.nights = travel.days - 1
            else:
                travel.days = travel.nights = 0

    @api.depends('employee_id')
    def _compute_has_overdue_legalizations(self):
        today = fields.Date.context_today(self)
        Advance = self.env['hr.expense.advance'].sudo()
        for travel in self:
            travel.has_overdue_legalizations = bool(travel.employee_id) and bool(Advance.search_count([
                ('employee_id', '=', travel.employee_id.id),
                ('state', 'in', ('pending_legalization', 'expired')),
                ('due_date', '<', today),
            ], limit=1))

    @api.depends('date_start', 'company_id')
    def _compute_billing_info(self):
        Policy = self.env['safra.travel.policy']
        for travel in self:
            travel.billing_info = Policy._get_policy(travel.date_start, travel.company_id).billing_info

    @api.depends('ticket_request_ids')
    def _compute_counts(self):
        for travel in self:
            travel.ticket_request_count = len(travel.ticket_request_ids)

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for travel in self:
            if travel.date_end < travel.date_start:
                raise ValidationError(self.env._('La fecha de regreso no puede ser anterior a la de inicio.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safra.travel') or '/'
        return super().create(vals_list)

    def _get_travel(self):
        return self

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(travel.state != 'draft' for travel in self):
            raise UserError(self.env._(
                'Solo se pueden borrar viajes en borrador. Un viaje enviado se cancela con motivo.'))

    # ------------------------------------------------------------------ #
    # Flujo
    # ------------------------------------------------------------------ #
    def _check_ready_to_submit(self):
        for travel in self:
            errors = []
            if not travel.correria_file:
                errors.append(self.env._('Adjunte el plan de correría.'))
            if not travel.goal_met:
                errors.append(self.env._('Indique si cumplió la meta del mes anterior.'))
            elif travel.goal_met == 'no' and not travel.goal_exception_file:
                errors.append(self.env._('No cumplió la meta: adjunte la excepción aprobada.'))
            if not travel.itinerary_ids:
                errors.append(self.env._('Registre el itinerario (una línea por visita).'))
            outside = travel.itinerary_ids.filtered(
                lambda l: l.date and not (travel.date_start <= l.date <= travel.date_end))
            if outside:
                errors.append(self.env._(
                    'Hay visitas del itinerario fuera de las fechas del viaje: %s.',
                    ', '.join(str(d) for d in outside.mapped('date'))))
            if errors:
                raise UserError(self.env._('No se puede enviar %s:\n', travel.name) + '\n'.join(
                    '• ' + e for e in errors))

    def action_submit(self):
        self._check_ready_to_submit()
        for travel in self:
            travel.state = 'submitted'
            travel._log_approval('submit', step='manager')
            travel._request_approval('manager', self.env._('Aprobar viaje %s', travel.name))
        return True

    def _do_approve(self, comment=False):
        self._check_can_approve()
        for travel in self:
            travel._log_approval('approve', comment=comment)
            travel._close_approvals(feedback=comment or self.env._('Aprobado'))
            travel.state = 'approved'
            travel._notify_users(
                travel.user_id, self.env._('Viaje %s aprobado', travel.name),
                Markup('<p>%s</p>') % self.env._(
                    'Su viaje %s fue aprobado. Ya puede pedir tiquetes, hotel y anticipo.', travel.name))
        self._update_progress_state()

    def _do_reject(self, comment=False):
        self._check_can_approve()
        for travel in self:
            travel._log_approval('reject', comment=comment)
            travel._close_approvals()
            travel.state = 'draft'
            travel._notify_users(
                travel.user_id, self.env._('Viaje %s devuelto', travel.name),
                Markup('<p>%s</p><p>%s</p>') % (
                    self.env._('Su viaje %s fue devuelto para corrección.', travel.name), comment or ''))

    def _do_cancel(self, comment=False):
        for travel in self:
            if travel.state in ('closed', 'cancelled'):
                raise UserError(self.env._('El viaje %s ya está cerrado o cancelado.', travel.name))
            travel._log_approval('cancel', step=travel.approval_step, comment=comment)
            travel._close_approvals()
            travel.write({'state': 'cancelled', 'cancel_reason': comment})
            travel.ticket_request_ids.filtered(
                lambda r: r.state not in ('cancelled', 'used'))._do_cancel(
                    self.env._('Viaje cancelado: %s', comment))

    def _update_progress_state(self):
        """Aprobado → En curso al iniciar; → Por legalizar el día siguiente al regreso."""
        today = fields.Date.context_today(self)
        for travel in self:
            if travel.state in ('approved', 'in_progress') and travel.date_end < today:
                travel.state = 'to_legalize'
            elif travel.state == 'approved' and travel.date_start <= today:
                travel.state = 'in_progress'

    @api.model
    def _cron_update_states(self):
        today = fields.Date.context_today(self)
        self.search([
            ('state', 'in', ('approved', 'in_progress')),
            '|', ('date_start', '<=', today), ('date_end', '<', today),
        ])._update_progress_state()

    def _check_can_request_advance(self):
        """Usado por los anticipos (fase 2): se bloquean con legalizaciones vencidas."""
        for travel in self:
            if travel.has_overdue_legalizations:
                raise UserError(self.env._(
                    '%s tiene legalizaciones vencidas: no puede pedir nuevos anticipos hasta legalizarlas.',
                    travel.employee_id.name))

    # ------------------------------------------------------------------ #
    # Navegación
    # ------------------------------------------------------------------ #
    def action_view_ticket_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('safra_travel.action_safra_travel_ticket_request')
        action['domain'] = [('travel_id', '=', self.id)]
        action['context'] = {'default_travel_id': self.id}
        if self.ticket_request_count == 1:
            action.update(view_mode='form', views=[(False, 'form')], res_id=self.ticket_request_ids.id)
        return action

    def action_new_ticket_request(self):
        self.ensure_one()
        if self.state in ('draft', 'cancelled', 'closed'):
            raise UserError(self.env._('Envíe el viaje antes de pedir tiquetes y hotel.'))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'safra.travel.ticket.request',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'context': {'default_travel_id': self.id},
        }


class SafraTravelItinerary(models.Model):
    _name = 'safra.travel.itinerary'
    _description = 'Visita del itinerario de viaje'
    _order = 'travel_id, date, sequence, id'

    travel_id = fields.Many2one('safra.travel', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    date = fields.Date(string='Fecha', required=True)
    city = fields.Char(string='Ciudad', required=True)
    partner_id = fields.Many2one('res.partner', string='Cliente')
    client_name = fields.Char(string='Cliente (si no está creado)')
    client_type = fields.Selection(
        [('current', 'Actual'), ('new', 'Nuevo')], string='Tipo de cliente', required=True, default='current')
    confirmed = fields.Boolean(string='Cita confirmada')
    note = fields.Char(string='Nota')
