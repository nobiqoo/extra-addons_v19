# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class DemandPlanningSimulation(models.Model):
    _inherit = 'demand.planning.simulation'

    source = fields.Selection(selection_add=[('budget', 'Presupuesto comercial')], ondelete={'budget': 'set default'})
    budget_id = fields.Many2one('demand.planning.budget', 'Presupuesto', domain="[('company_id', '=', company_id)]")

    def _demand_from_source(self):
        self.ensure_one()
        if self.source != 'budget':
            return super()._demand_from_source()
        if not self.budget_id:
            raise UserError(_('Escoja el presupuesto a simular.'))
        periods = self._periods()
        return {(product, month): value for (product, month), value in self.budget_id._product_demand().items()
                if month in periods}
