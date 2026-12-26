# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

REQUEST_STATES = [
    ('draft', 'Borrador'),
    ('requested', 'Solicitada'),
    ('approved', 'Aprobada'),
    ('quoting', 'En cotización'),
    ('purchased', 'Comprada'),
    ('modified', 'Modificada'),
    ('cancelled', 'Cancelada'),
    ('used', 'Usada'),
]
TIME_SLOTS = [
    ('early', 'Madrugada (antes de 6 a. m.)'),
    ('morning', 'Mañana (6 a. m. a 12 m.)'),
    ('afternoon', 'Tarde (12 m. a 6 p. m.)'),
    ('night', 'Noche (después de 6 p. m.)'),
]
BUSINESS_LINES = [
    ('persianas', 'Persianas'),
    ('telas', 'Telas'),
    ('comex', 'Comercio Exterior'),
]


class SafraTravelTicketRequest(models.Model):
    _name = 'safra.travel.ticket.request'
    _description = 'Solicitud de tiquetes y hotel'
    _inherit = ['mail.thread.main.attachment', 'mail.activity.mixin', 'safra.travel.approval.mixin']
    _order = 'request_date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Número', required=True, readonly=True, copy=False, default='/')
    state = fields.Selection(
        REQUEST_STATES, string='Estado', required=True, default='draft', tracking=True, copy=False, index=True)
    travel_id = fields.Many2one(
        'safra.travel', string='Viaje', required=True, ondelete='restrict', index=True,
        check_company=True, domain="[('state', 'not in', ('draft', 'cancelled', 'closed'))]")
    company_id = fields.Many2one(related='travel_id.company_id', store=True)
    employee_id = fields.Many2one(related='travel_id.employee_id', string='Viajero', store=True)
    user_id = fields.Many2one(related='travel_id.user_id', store=True)
    authorized_by_id = fields.Many2one(
        related='travel_id.manager_user_id', string='Autoriza', store=True)
    request_date = fields.Date(
        string='Fecha de solicitud', required=True, default=fields.Date.context_today, copy=False)

    # === Pasajero (precargado de la ficha del empleado) === #
    passenger_is_employee = fields.Boolean(string='El pasajero es empleado', default=True)
    passenger_employee_id = fields.Many2one(
        'hr.employee', string='Empleado pasajero', compute='_compute_passenger_employee',
        store=True, readonly=False, precompute=True)
    passenger_name = fields.Char(
        string='Nombre del pasajero', compute='_compute_passenger_data', store=True, readonly=False, precompute=True, required=True)
    passenger_identification = fields.Char(
        string='Cédula', compute='_compute_passenger_data', store=True, readonly=False, precompute=True, required=True)
    passenger_birthday = fields.Date(
        string='Fecha de nacimiento', compute='_compute_passenger_data', store=True, readonly=False, precompute=True)
    passenger_mobile = fields.Char(
        string='Celular', compute='_compute_passenger_data', store=True, readonly=False, precompute=True, required=True)
    passenger_email = fields.Char(
        string='Correo', compute='_compute_passenger_data', store=True, readonly=False, precompute=True, required=True)

    # === Trayecto === #
    ticket_type = fields.Selection(
        [('air', 'Aéreo'), ('land', 'Terrestre')], string='Tipo de tiquete', required=True,
        compute='_compute_ticket_type', store=True, readonly=False, precompute=True)
    origin_city = fields.Char(
        string='Ciudad de origen', required=True, compute='_compute_origin_city', store=True, readonly=False, precompute=True)
    destination_city = fields.Char(string='Ciudad de destino', required=True)
    departure_date = fields.Date(string='Fecha de salida', required=True)
    departure_slot = fields.Selection(TIME_SLOTS, string='Franja de salida', required=True)
    return_date = fields.Date(string='Fecha de regreso')
    return_slot = fields.Selection(TIME_SLOTS, string='Franja de regreso')
    luggage_qty = fields.Integer(string='Equipaje (cantidad)')
    luggage_weight = fields.Float(string='Equipaje (peso kg)')
    hotel_required = fields.Boolean(string='Requiere hotel')
    hotel_suggestion = fields.Char(string='Sugerencia de hotel')
    business_line = fields.Selection(
        BUSINESS_LINES, string='Departamento', required=True,
        compute='_compute_business_line', store=True, readonly=False, precompute=True)

    # === Anticipación === #
    notice_days = fields.Integer(string='Días de anticipación', compute='_compute_is_late', store=True)
    is_late = fields.Boolean(string='Extemporánea', compute='_compute_is_late', store=True)
    late_justification = fields.Text(string='Justificación de extemporaneidad')
    cancel_reason = fields.Text(string='Motivo de cancelación', readonly=True, copy=False)

    @api.depends('passenger_is_employee', 'travel_id')
    def _compute_passenger_employee(self):
        for request in self:
            if request.passenger_is_employee and not request.passenger_employee_id:
                request.passenger_employee_id = request.travel_id.employee_id
            elif not request.passenger_is_employee:
                request.passenger_employee_id = False

    @api.depends('passenger_employee_id')
    def _compute_passenger_data(self):
        for request in self:
            employee = request.passenger_employee_id.sudo()
            if not employee:
                continue
            request.passenger_name = employee.name
            request.passenger_identification = employee.identification_id
            request.passenger_birthday = employee.birthday
            request.passenger_mobile = employee.mobile_phone or employee.private_phone
            request.passenger_email = employee.work_email or employee.private_email

    @api.depends('travel_id.transport')
    def _compute_ticket_type(self):
        for request in self:
            if not request.ticket_type:
                request.ticket_type = 'air' if request.travel_id.transport == 'air' else 'land'

    @api.depends('travel_id.base_city')
    def _compute_origin_city(self):
        for request in self:
            if not request.origin_city:
                request.origin_city = request.travel_id.base_city

    @api.depends('travel_id.team_id', 'travel_id.analytic_account_id')
    def _compute_business_line(self):
        for request in self:
            if request.business_line:
                continue
            text = ' '.join(filter(None, [
                request.travel_id.team_id.name, request.travel_id.analytic_account_id.name])).lower()
            if 'tela' in text:
                request.business_line = 'telas'
            elif 'persiana' in text:
                request.business_line = 'persianas'
            elif 'comercio' in text or 'exterior' in text:
                request.business_line = 'comex'
            else:
                request.business_line = False

    @api.depends('request_date', 'departure_date', 'company_id')
    def _compute_is_late(self):
        Policy = self.env['safra.travel.policy']
        for request in self:
            if request.request_date and request.departure_date:
                request.notice_days = (request.departure_date - request.request_date).days
                limit = Policy._get_policy(request.request_date, request.company_id).ticket_notice_days or 7
                request.is_late = request.notice_days < limit
            else:
                request.notice_days = 0
                request.is_late = False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safra.travel.ticket.request') or '/'
        return super().create(vals_list)

    @api.depends('name', 'passenger_name', 'destination_city')
    def _compute_display_name(self):
        for request in self:
            request.display_name = ' · '.join(filter(None, [
                request.name, request.passenger_name, request.destination_city]))

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(request.state != 'draft' for request in self):
            raise UserError(self.env._(
                'Solo se pueden borrar solicitudes en borrador. Las demás se cancelan con motivo.'))

    # ------------------------------------------------------------------ #
    # Flujo
    # ------------------------------------------------------------------ #
    def action_submit(self):
        for request in self:
            if request.travel_id.state in ('draft', 'cancelled', 'closed'):
                raise UserError(self.env._('Envíe el viaje %s antes de pedir tiquetes y hotel.', request.travel_id.name))
            if request.request_date != fields.Date.context_today(self):
                request.request_date = fields.Date.context_today(self)
            if request.is_late and not (request.late_justification or '').strip():
                raise UserError(self.env._(
                    'La salida es en %s días, menos de la anticipación exigida por la política. '
                    'Escriba la justificación de extemporaneidad: la solicitud pasará también por Financiera.',
                    request.notice_days))
            request.state = 'requested'
            request._log_approval('submit', step='manager')
            request._request_approval('manager', self.env._('Aprobar tiquetes y hotel %s', request.name))
        return True

    def _do_approve(self, comment=False):
        self._check_can_approve()
        for request in self:
            step = request.approval_step
            request._log_approval('approve', comment=comment)
            request._close_approvals(feedback=comment or self.env._('Aprobado'))
            if step == 'manager' and request.is_late:
                request._request_approval(
                    'finance', self.env._('Aprobar tiquetes extemporáneos %s', request.name))
                continue
            request.state = 'approved'
            request._notify_purchase()

    def _notify_purchase(self):
        for request in self:
            for user in request._approver_users('purchase'):
                request.sudo().activity_schedule(
                    'safra_travel.mail_activity_travel_todo', user_id=user.id,
                    summary=self.env._('Comprar tiquetes y hotel %s', request.name),
                    date_deadline=fields.Date.context_today(request))
            request._notify_users(
                request.user_id, self.env._('Solicitud %s aprobada', request.name),
                Markup('<p>%s</p>') % self.env._(
                    'Su solicitud de tiquetes y hotel %s fue aprobada y pasó a Compras.', request.name))

    def _do_reject(self, comment=False):
        self._check_can_approve()
        for request in self:
            request._log_approval('reject', comment=comment)
            request._close_approvals()
            request.state = 'draft'
            request._notify_users(
                request.user_id, self.env._('Solicitud %s devuelta', request.name),
                Markup('<p>%s</p><p>%s</p>') % (
                    self.env._('Su solicitud %s fue devuelta para corrección.', request.name), comment or ''))

    def _do_cancel(self, comment=False):
        for request in self:
            request._log_approval('cancel', step=request.approval_step, comment=comment)
            request._close_approvals()
            todo = self.env.ref('safra_travel.mail_activity_travel_todo')
            request.sudo().activity_ids.filtered(lambda a: a.activity_type_id == todo).unlink()
            request.write({'state': 'cancelled', 'cancel_reason': comment})

    def action_quoting(self):
        self._check_purchase_user()
        self.filtered(lambda r: r.state == 'approved').state = 'quoting'

    def _check_purchase_user(self):
        if not self.env.user.has_group('safra_travel.group_travel_purchase'):
            raise UserError(self.env._('Solo Compras puede cambiar este estado.'))

    def action_print(self):
        return self.env.ref('safra_travel.action_report_ticket_request').report_action(self)
