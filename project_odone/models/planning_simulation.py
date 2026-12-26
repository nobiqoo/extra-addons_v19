# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import UserError


class PlanningAvailabilitySimulationMixin(models.AbstractModel):
    _name = 'planning.availability.simulation.mixin'
    _description = 'Simulación de disponibilidad de consultores'

    planning_process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad requerida',
    )
    planning_date_from = fields.Date(
        string='Inicio estimado',
    )
    planning_date_to = fields.Date(
        string='Fin estimado',
    )
    planning_required_hours = fields.Float(
        string='Horas requeridas',
    )

    def action_simulate_availability(self):
        """Abre la disponibilidad de recursos con los datos de la venta, sin crear turnos."""
        self.ensure_one()
        missing = []
        if not self.planning_process_id:
            missing.append(_('Especialidad requerida'))
        if not self.planning_date_from or not self.planning_date_to:
            missing.append(_('Inicio y fin estimados'))
        if missing:
            raise UserError(_('Para simular la disponibilidad complete: %s.') % ', '.join(missing))
        wizard = self.env['project.resource.availability.wizard'].create({
            'process_id': self.planning_process_id.id,
            'date_from': self.planning_date_from,
            'date_to': self.planning_date_to,
            'required_hours': self.planning_required_hours,
        })
        action = wizard.action_compute()
        action['name'] = _('Simular disponibilidad: %s') % self.display_name
        return action


class CrmLead(models.Model):
    _name = 'crm.lead'
    _inherit = ['crm.lead', 'planning.availability.simulation.mixin']


class SaleOrder(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'planning.availability.simulation.mixin']

    planning_required_hours = fields.Float(
        compute='_compute_planning_required_hours',
        store=True,
        readonly=False,
        help='Por defecto, las horas de los servicios de la cotización vendidos en unidades de tiempo.',
    )

    @api.depends('order_line.product_uom_qty', 'order_line.product_uom_id', 'order_line.product_id')
    def _compute_planning_required_hours(self):
        hour_uom = self.env.ref('uom.product_uom_hour', raise_if_not_found=False)
        for order in self:
            hours = 0.0
            if hour_uom:
                for line in order.order_line.filtered(
                    lambda l: l.product_id.type == 'service' and l.product_uom_id._has_common_reference(hour_uom)
                ):
                    hours += line.product_uom_id._compute_quantity(line.product_uom_qty, hour_uom)
            order.planning_required_hours = hours
