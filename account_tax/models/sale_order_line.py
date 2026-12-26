# -*- coding: utf-8 -*-

from collections import defaultdict
from odoo import api,models,fields


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    city_id = fields.Many2one(
        'res.city',
        string="Ciudad",
        help="Ciudad relacionada con esta línea de pedido."
    )

    # @api.onchange(
    #     'price_subtotal',
    # )
    # def _onchange_base_tax(self):
    #     self.order_id.calculate_base()

    def compute_line_tax(self):
        tax_ids = self.env['account.tax']

        taxes_by_product_company = defaultdict(lambda: self.env['account.tax'])
        lines_by_company = defaultdict(lambda: self.env['sale.order.line'])
        cached_taxes = {}
        for line in self:
            lines_by_company[line.company_id] += line
        for product in self.product_id:
            for tax in product.taxes_id:
                taxes_by_product_company[(product, tax.company_id)] += tax
        for company, lines in lines_by_company.items():
            for line in lines.with_company(company):
                taxes = taxes_by_product_company[(line.product_id, company)]
                if not line.product_id or not taxes:
                    # Nothing to map
                    line.tax_ids = False
                    continue
                fiscal_position = line.order_id.fiscal_position_id
                cache_key = (fiscal_position.id, company.id, tuple(taxes.ids))
                cache_key += line._get_custom_compute_tax_cache_key()
                if cache_key in cached_taxes:
                    result = cached_taxes[cache_key]
                else:
                    result = fiscal_position.map_tax(taxes)
                    cached_taxes[cache_key] = result
                # If company_id is set, always filter taxes by the company
                tax_ids |= result

        return tax_ids
    
    @api.onchange('city_id', 'price_subtotal')
    def _onchange_city_or_subtotal(self):
        order = self.order_id
        if order and not order.company_id.calculate_ica_by_line:
            return 

        if not self.city_id:
            return

        Tax = self.env['account.tax']
        taxes = Tax
        taxes |= self.compute_line_tax()

        # En ventas la tarifa de ReteICA depende del CIIU de la compañía (vendedora), como en v18
        # y en la factura. Se pasa explícito para no tomar el partner_id (cliente) del contexto de la vista.
        applicable_taxes = taxes.calculate_base_single_line(
            line=self,
            city_id=self.city_id,
            partner_id=self.order_id.company_id.partner_id,
        )

        self.tax_ids = applicable_taxes

    @api.depends('city_id')
    def _compute_tax_ids(self):
        """Mantiene el filtro de ICA cuando Odoo recalcula los impuestos de la línea.

        El cálculo estándar deja todos los impuestos del producto (todos los
        ReteICA candidatos). Se dispara por cambios que no son de ciudad ni de
        subtotal (p. ej. al asignar el plan recurrente se recalcula el descuento,
        y account_baseline recalcula impuestos cuando cambia el descuento), así
        que el onchange de ciudad/subtotal no vuelve a correr y los impuestos
        quedaban sin filtrar.
        """
        super()._compute_tax_ids()
        self._apply_ica_taxes()

    def _apply_ica_taxes(self):
        for line in self:
            order = line.order_id
            if (
                line.display_type
                or not line.product_id
                or not order.company_id.calculate_ica_by_line
            ):
                continue
            city = line.city_id or order.city_id
            if not city:
                continue
            amount_untaxed = (
                line.price_unit * line.product_uom_qty * (1 - (line.discount or 0.0) / 100.0))
            if line.currency_id:
                amount_untaxed = line.currency_id.round(amount_untaxed)
            commands = line.tax_ids.calculate_base_single_line(
                line=line,
                city_id=city,
                partner_id=order.company_id.partner_id,
                amount_untaxed=amount_untaxed,
            )
            if commands:
                line.tax_ids = commands

    @api.depends('product_id', 'company_id', 'discount')
    def _compute_tax_ids(self):
        """Con descuento 100 % (obsequio) solo se conservan los impuestos IVA:
        la factura calcula el IVA y el IVA asumido sobre el precio sin descuento."""
        super()._compute_tax_ids()
        if 'dian_tax_type_id' not in self.env['account.tax']._fields:
            return
        for line in self.filtered(lambda l: l.discount == 100):
            iva_taxes = line.tax_ids.filtered(
                lambda tax: (
                    tax.dian_tax_type_id
                    and (
                        tax.dian_tax_type_id.name == 'IVA'
                        or tax.dian_tax_type_id.dian_code == '01'
                    )
                    and not tax.dian_tax_type_id.retention
                )
            )
            # Conservar el "IVA asumido" que agrega account_baseline: es el
            # espejo de tasa negativa de un IVA de la línea (mismo grupo).
            iva_assumed = line.tax_ids.filtered(
                lambda tax: tax not in iva_taxes and any(
                    tax.tax_group_id == iva.tax_group_id and tax.amount == -iva.amount
                    for iva in iva_taxes
                )
            )
            line.tax_ids = iva_taxes | iva_assumed

    @api.onchange('product_id')
    def _onchange_city_id(self):
        self.city_id = self.order_id.city_id

    def _prepare_invoice_line(self, **optional_values):
        invoice_line = super()._prepare_invoice_line(**optional_values)
        invoice_line.update({
            'city_id': self.city_id and self.city_id.id or False
        })
        return invoice_line
