# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

SOURCES = [
    ('sale', 'Pedidos de venta'),
    ('invoice', 'Facturas'),
    ('delivery', 'Entregas'),
]
TREATMENTS = [
    ('exclude', 'Excluido'),
    ('cap', 'Recortado al límite'),
    ('median', 'Reemplazado por la mediana'),
    ('keep', 'Conservado'),
    ('manual', 'Valor manual'),
]


class DemandPlanningHistory(models.Model):
    """Demand of a product × warehouse in a period: the fact table of the planning."""
    _name = 'demand.planning.history'
    _description = 'Historia de demanda depurada'
    _order = 'item_id, date'

    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', required=True, index=True,
                              ondelete='cascade')
    company_id = fields.Many2one(related='item_id.company_id', store=True, index=True)
    product_id = fields.Many2one(related='item_id.product_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='item_id.warehouse_id', store=True)
    categ_id = fields.Many2one(related='item_id.product_id.categ_id', store=True, string='Categoría')
    date = fields.Date('Periodo', required=True, index=True, help='Primer día del periodo.')
    source = fields.Selection(SOURCES, 'Fuente', readonly=True)
    qty_source = fields.Float('Demanda de la fuente', digits='Product Unit', readonly=True)
    qty_imported = fields.Float('Historia importada', digits='Product Unit', readonly=True)
    qty_returns = fields.Float('Devoluciones', digits='Product Unit', readonly=True)
    qty_lost = fields.Float('Venta perdida estimada', digits='Product Unit', readonly=True,
                            help='Demanda que no se atendió por quiebre de stock.')
    stockout_days = fields.Integer('Días en quiebre', readonly=True)
    qty_raw = fields.Float('Demanda original', digits='Product Unit', readonly=True,
                           help='Fuente + importada - devoluciones + venta perdida.')
    qty_clean = fields.Float('Demanda depurada', digits='Product Unit', readonly=True,
                             help='La que usa el pronóstico.')
    value = fields.Monetary('Valor', currency_field='currency_id', readonly=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    is_outlier = fields.Boolean('Atípico', readonly=True, index=True)
    treatment = fields.Selection(TREATMENTS, 'Tratamiento', readonly=True)
    is_manual = fields.Boolean('Ajuste manual', readonly=True,
                               help='El planificador fijó el valor: el recálculo no lo cambia.')
    adjust_reason = fields.Char('Motivo del ajuste', readonly=True)
    adjusted_by = fields.Many2one('res.users', 'Ajustado por', readonly=True)
    adjusted_on = fields.Datetime('Ajustado el', readonly=True)
    peak_ids = fields.One2many('demand.planning.peak', 'history_id', 'Picos')

    _item_date_uniq = models.Constraint('UNIQUE(item_id, date)', 'Un solo registro por periodo.')

    @api.depends('product_id', 'date')
    def _compute_display_name(self):
        for history in self:
            history.display_name = '%s · %s' % (history.product_id.display_name or '', history.date or '')

    def _apply_manual(self, value, reason):
        if not reason:
            raise UserError(_('Indique el motivo del ajuste.'))
        self.sudo().write({
            'qty_clean': value,
            'treatment': 'manual' if value != self.qty_raw else 'keep',
            'is_manual': True,
            'adjust_reason': reason,
            'adjusted_by': self.env.user.id,
            'adjusted_on': fields.Datetime.now(),
        })
        self.item_id.message_post(body=_(
            'Historia %(date)s ajustada de %(raw)s a %(clean)s. Motivo: %(reason)s',
            date=self.date, raw=self.qty_raw, clean=value, reason=reason))

    def action_open_adjust(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Ajustar historia'),
            'res_model': 'demand.planning.history.adjust',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_history_id': self.id, 'default_qty': self.qty_clean},
        }

    def action_reset_adjust(self):
        for history in self:
            history.sudo().write({'is_manual': False, 'adjust_reason': False, 'adjusted_by': False,
                                  'adjusted_on': False})
            history.item_id.message_post(body=_('Se quitó el ajuste manual de la historia %s.', history.date))
            history.item_id._clean_history()


class DemandPlanningHistoryAdjust(models.TransientModel):
    _name = 'demand.planning.history.adjust'
    _description = 'Ajustar historia de demanda'

    history_id = fields.Many2one('demand.planning.history', required=True)
    qty_raw = fields.Float(related='history_id.qty_raw')
    qty = fields.Float('Valor a usar', digits='Product Unit', required=True)
    reason = fields.Char('Motivo', required=True)

    def action_apply(self):
        self.history_id._apply_manual(self.qty, self.reason)
        return {'type': 'ir.actions.act_window_close'}


class DemandPlanningHistoryImport(models.Model):
    """History of a previous system, loaded with the standard import (CSV or Excel)."""
    _name = 'demand.planning.history.import'
    _description = 'Historia de demanda importada'
    _order = 'date desc, id desc'

    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    product_id = fields.Many2one('product.product', 'Producto', required=True, index=True,
                                 domain=[('is_storable', '=', True)])
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén', required=True,
                                   default=lambda self: self.env['stock.warehouse'].search(
                                       [('company_id', '=', self.env.company.id)], limit=1))
    date = fields.Date('Fecha', required=True, help='Cualquier fecha del periodo de la venta.')
    qty = fields.Float('Cantidad', digits='Product Unit', required=True,
                       help='En la unidad de medida del producto. Negativa para devoluciones.')
    value = fields.Monetary('Valor', currency_field='currency_id',
                            help='Valor vendido. Vacío: se usa cantidad × costo para la segmentación ABC.')
    currency_id = fields.Many2one(related='company_id.currency_id')
    note = fields.Char('Nota')

    @api.model
    def get_import_templates(self):
        return [{
            'label': _('Plantilla de historia de demanda'),
            'template': '/mrp_demand_planning/static/xls/historia_demanda.csv',
        }]
