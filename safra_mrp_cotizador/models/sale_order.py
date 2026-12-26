# -*- coding: utf-8 -*-
from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    safra_quote_line_id = fields.Many2one(
        'safra.quote.line', string='Persiana (cotizador)', copy=False, index='btree_not_null',
        help='Línea del cotizador de la que salió esta línea de venta; la OP toma de ahí sus componentes.')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _safra_enlazar_lineas_cotizacion(self):
        """Enlaza cada línea de venta con su persiana del cotizador.

        website_quotes_safra crea las líneas en el orden de las persianas (sequence) y omite las que no
        tienen producto terminado; se reconstruye el mismo orden y se emparejan por posición.
        Debe correr antes de confirmar: la OP se crea durante la confirmación y lee este vínculo.
        """
        for order in self.filtered('safra_quote_id'):
            lineas = order.order_line.filtered(lambda l: not l.display_type).sorted('id')
            if not lineas or all(l.safra_quote_line_id for l in lineas):
                continue
            persianas = order.safra_quote_id.line_ids.sorted('sequence').filtered(
                lambda q: q.system_id.product_tmpl_id.product_variant_id)
            if len(persianas) != len(lineas):
                continue
            for venta, persiana in zip(lineas, persianas):
                if not venta.safra_quote_line_id and venta.product_id.product_tmpl_id == persiana.system_id.product_tmpl_id:
                    venta.safra_quote_line_id = persiana

    def action_confirm(self):
        self._safra_enlazar_lineas_cotizacion()
        return super().action_confirm()
