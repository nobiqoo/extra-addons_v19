# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

WEEKDAY_FIELDS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
MAX_ROUTE_DAYS = 92


class FfRoute(models.Model):
    _name = 'ff.route'
    _description = 'Rutero'
    _inherit = ['mail.thread']
    _order = 'date_from desc, id desc'

    name = fields.Char(string='Rutero', required=True, copy=False, default=lambda self: _('Nuevo'))
    field_user_id = fields.Many2one(
        'ff.field.user', string='Responsable', required=True, tracking=True, ondelete='restrict')
    role = fields.Selection(related='field_user_id.role', string='Rol')
    date_from = fields.Date(string='Desde', required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date(string='Hasta', required=True, default=fields.Date.context_today, tracking=True)
    line_ids = fields.One2many('ff.route.line', 'route_id', string='Puntos de venta', copy=True)
    visit_ids = fields.One2many('ff.visit', 'route_id', string='Visitas')
    visit_count = fields.Integer(string='Cantidad de visitas', compute='_compute_visit_count')
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('confirmed', 'Confirmado'),
        ('cancelled', 'Cancelado'),
    ], string='Estado', default='draft', required=True, copy=False, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)

    @api.depends('visit_ids')
    def _compute_visit_count(self):
        for route in self:
            route.visit_count = len(route.visit_ids)

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for route in self:
            if route.date_to < route.date_from:
                raise ValidationError(_("La fecha final del rutero no puede ser anterior a la inicial."))
            if (route.date_to - route.date_from).days > MAX_ROUTE_DAYS:
                raise ValidationError(_(
                    "Un rutero cubre máximo %s días. Para periodos más largos cree otro rutero.", MAX_ROUTE_DAYS))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('Nuevo'):
                vals['name'] = self.env['ir.sequence'].next_by_code('ff.route') or _('Nuevo')
        return super().create(vals_list)

    def _planned_slots(self):
        """Lista de (fecha, línea) que el rutero programa según los días marcados."""
        self.ensure_one()
        slots = []
        day = self.date_from
        while day <= self.date_to:
            weekday_field = WEEKDAY_FIELDS[day.weekday()]
            for line in self.line_ids:
                if line[weekday_field]:
                    slots.append((day, line))
            day += timedelta(days=1)
        return slots

    def action_confirm(self):
        Visit = self.env['ff.visit']
        for route in self:
            if route.state != 'draft':
                continue
            if not route.line_ids:
                raise UserError(_("Agregue al menos un punto de venta al rutero."))
            without_location = route.line_ids.partner_id.filtered(lambda p: not p.ff_has_location)
            if without_location:
                raise UserError(_(
                    "Estos puntos de venta no tienen ubicación y no se pueden programar: %s",
                    ', '.join(without_location.mapped('display_name'))))
            slots = route._planned_slots()
            if not slots:
                raise UserError(_("Con las fechas y los días marcados el rutero no programa ninguna visita."))

            existing = Visit.search([
                ('field_user_id', '=', route.field_user_id.id),
                ('planned_date', '>=', route.date_from),
                ('planned_date', '<=', route.date_to),
                ('state', '!=', 'cancelled'),
            ])
            per_day = defaultdict(set)
            for visit in existing:
                per_day[visit.planned_date].add(visit.partner_id.id)

            vals_list = []
            for day, line in slots:
                if line.partner_id.id in per_day[day]:
                    continue  # ya está programada para ese día
                per_day[day].add(line.partner_id.id)
                vals_list.append({
                    'route_id': route.id,
                    'field_user_id': route.field_user_id.id,
                    'partner_id': line.partner_id.id,
                    'planned_date': day,
                    'sequence': line.sequence,
                    'company_id': route.company_id.id,
                })
            maximum = route.field_user_id.max_visits_per_day
            exceeded = sorted(day for day, partners in per_day.items() if len(partners) > maximum)
            if exceeded:
                raise UserError(_(
                    "%(user)s puede tener máximo %(max)s visita(s) por día y el rutero lo supera en: %(days)s",
                    user=route.field_user_id.name, max=maximum,
                    days=', '.join(fields.Date.to_string(day) for day in exceeded[:10])))
            Visit.create(vals_list)
            route.state = 'confirmed'
        return True

    def action_cancel(self):
        for route in self:
            pending = route.visit_ids.filtered(lambda v: v.state == 'planned')
            pending.write({'state': 'cancelled'})
            route.state = 'cancelled'
        return True

    def action_draft(self):
        for route in self:
            if route.visit_ids.filtered(lambda v: v.state not in ('planned', 'cancelled')):
                raise UserError(_("El rutero ya tiene visitas registradas y no puede volver a borrador."))
            route.visit_ids.unlink()
            route.state = 'draft'
        return True

    def action_view_visits(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('odone_field_force.action_ff_visit')
        action['domain'] = [('route_id', '=', self.id)]
        action['context'] = {'default_route_id': self.id}
        return action

    @api.ondelete(at_uninstall=False)
    def _unlink_except_registered(self):
        if self.visit_ids.filtered(lambda v: v.state not in ('planned', 'cancelled')):
            raise UserError(_("No se puede eliminar un rutero con visitas registradas. Cancélelo."))


class FfRouteLine(models.Model):
    _name = 'ff.route.line'
    _description = 'Punto de venta del rutero'
    _order = 'sequence, id'

    route_id = fields.Many2one('ff.route', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    partner_id = fields.Many2one(
        'res.partner', string='Punto de venta', required=True, domain="[('ff_is_pos', '=', True)]",
        ondelete='restrict')
    ff_has_location = fields.Boolean(related='partner_id.ff_has_location')
    mon = fields.Boolean(string='Lun', default=True)
    tue = fields.Boolean(string='Mar', default=True)
    wed = fields.Boolean(string='Mié', default=True)
    thu = fields.Boolean(string='Jue', default=True)
    fri = fields.Boolean(string='Vie', default=True)
    sat = fields.Boolean(string='Sáb', default=True)
    sun = fields.Boolean(string='Dom', default=False)
