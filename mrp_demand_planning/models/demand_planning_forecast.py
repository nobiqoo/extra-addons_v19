# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..tools import forecast_engine


class DemandPlanningForecast(models.Model):
    _name = 'demand.planning.forecast'
    _description = 'Pronóstico de demanda por periodo'
    _order = 'run_id desc, item_id, date'

    run_id = fields.Many2one('demand.planning.run', 'Plan de demanda', required=True, index=True, ondelete='cascade')
    run_state = fields.Selection(related='run_id.state', string='Estado del plan')
    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', required=True, index=True,
                              ondelete='cascade')
    company_id = fields.Many2one(related='item_id.company_id', store=True, index=True)
    product_id = fields.Many2one(related='item_id.product_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='item_id.warehouse_id', store=True)
    categ_id = fields.Many2one(related='item_id.product_id.categ_id', store=True, string='Categoría')
    abc_class = fields.Selection(related='item_id.abc_class', store=True)
    xyz_class = fields.Selection(related='item_id.xyz_class', store=True)
    uom_id = fields.Many2one(related='item_id.uom_id')
    date = fields.Date('Periodo', required=True)
    date_stop = fields.Date('Fin del periodo', required=True)
    method = fields.Selection(lambda self: forecast_engine.method_selection(), 'Método')
    qty_statistical = fields.Float('Estadístico', digits='Product Unit', readonly=True)
    qty_low = fields.Float('Bajo', digits='Product Unit', readonly=True)
    qty_high = fields.Float('Alto', digits='Product Unit', readonly=True)
    qty_event = fields.Float('Eventos', digits='Product Unit', readonly=True,
                             help='Demanda adicional de eventos especiales del periodo; no cambia la variabilidad.')
    qty_final = fields.Float('Plan', digits='Product Unit',
                             help='Cantidad que se publica. Editable mientras el plan no esté aprobado.')
    is_manual = fields.Boolean('Ajustado', readonly=True)
    adjust_reason = fields.Char('Motivo del ajuste')
    published = fields.Boolean('Publicado', readonly=True)

    def write(self, vals):
        if not self.env.context.get('demand_planning_system') and self.filtered(
                lambda f: f.run_id.state in ('approved', 'published')):
            raise UserError(_('El plan está aprobado: no se modifica. Cree una revisión del plan.'))
        if 'qty_final' in vals and not self.env.context.get('demand_planning_system'):
            vals = dict(vals, is_manual=True)
        result = super().write(vals)
        if 'qty_final' in vals:
            for line in self:
                line.run_id.message_post(body=_(
                    '%(product)s %(date)s: plan ajustado a %(qty)s (estadístico %(stat)s). Motivo: %(reason)s',
                    product=line.product_id.display_name, date=line.date, qty=line.qty_final,
                    stat=line.qty_statistical, reason=line.adjust_reason or _('sin motivo')))
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_if_not_frozen(self):
        if not self.env.context.get('demand_planning_system') and self.filtered(
                lambda f: f.run_id.state in ('approved', 'published')):
            raise UserError(_('El plan está aprobado: sus pronósticos no se borran.'))
