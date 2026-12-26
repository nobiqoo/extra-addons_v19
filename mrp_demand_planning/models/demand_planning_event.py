# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class DemandPlanningEvent(models.Model):
    """A punctual event (fair, promotion, tender, season) that needs more stock in a given
    period. It adds to the plan of that period only: it does not change the average nor the
    variability, so the safety stock of the other periods stays the same."""
    _name = 'demand.planning.event'
    _description = 'Evento especial de demanda'
    _inherit = ['mail.thread']
    _order = 'date_from desc, id desc'

    name = fields.Char('Evento', required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    kind = fields.Selection([('promotion', 'Promoción'), ('fair', 'Feria o evento'), ('tender', 'Licitación o proyecto'),
                             ('season', 'Temporada'), ('launch', 'Lanzamiento'), ('other', 'Otro')],
                            'Tipo', required=True, default='fair')
    date_from = fields.Date('Desde', required=True, tracking=True)
    date_to = fields.Date('Hasta', required=True, tracking=True)
    product_id = fields.Many2one('product.product', 'Producto', domain=[('is_storable', '=', True)],
                                 help='Vacío: aplica a todos los productos de la categoría.')
    categ_id = fields.Many2one('product.category', 'Categoría', help='Incluye sus subcategorías.')
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén', help='Vacío: todos los almacenes.')
    effect_type = fields.Selection([('units', 'Unidades adicionales'), ('percent', '% sobre el pronóstico')],
                                   'Efecto', required=True, default='units', tracking=True)
    effect_qty = fields.Float('Unidades adicionales', digits='Product Unit', tracking=True,
                              help='Total del evento; si abarca varios periodos se reparte por días.')
    effect_percent = fields.Float('% adicional', tracking=True)
    note = fields.Text('Notas')

    @api.constrains('date_from', 'date_to', 'product_id', 'categ_id')
    def _check_event(self):
        for event in self:
            if event.date_to < event.date_from:
                raise ValidationError(_('La fecha final del evento es anterior a la inicial.'))
            if not event.product_id and not event.categ_id:
                raise ValidationError(_('Indique el producto o la categoría del evento.'))

    @api.model
    def _for_item(self, item):
        events = self.search([('company_id', '=', item.company_id.id),
                              '|', ('warehouse_id', '=', False), ('warehouse_id', '=', item.warehouse_id.id)])
        product = item.product_id
        return events.filtered(lambda e: e.product_id == product or (
            not e.product_id and e.categ_id and product.categ_id.parent_path.startswith(e.categ_id.parent_path)))

    def _qty_between(self, date_start, date_stop, base_qty):
        """Extra demand of the events in [date_start, date_stop], prorated by days."""
        total = 0.0
        for event in self:
            overlap = (min(event.date_to, date_stop) - max(event.date_from, date_start)).days + 1
            if overlap <= 0:
                continue
            if event.effect_type == 'percent':
                period_days = (date_stop - date_start).days + 1
                total += base_qty * event.effect_percent / 100 * overlap / period_days
            else:
                event_days = (event.date_to - event.date_from).days + 1
                total += event.effect_qty * overlap / event_days
        return total
