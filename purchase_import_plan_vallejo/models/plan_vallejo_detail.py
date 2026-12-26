# -*- coding: utf-8 -*-
from odoo import fields, models


class PlanVallejoDetail(models.Model):
    _name = 'plan.vallejo.detail'
    _description = 'Detalle Plan Vallejo'
    _order = 'id desc'
    _rec_name = 'document_origin'

    allocation_id = fields.Many2one(
        'plan.vallejo.allocation', string='Asignación Plan Vallejo',
        required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True)
    company_currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', string='Moneda de la compañía')
    allocation_currency_id = fields.Many2one(
        'res.currency', related='allocation_id.currency_id', string='Moneda de la asignación',
        store=True)

    affectation_type = fields.Selection(
        [('committed', 'Comprometido'), ('used', 'Utilizado')],
        string='Tipo de afectación', required=True, index=True)
    movement_type = fields.Selection(
        [('purchase', 'Orden de compra'), ('import', 'Importación')],
        string='Tipo de movimiento', required=True)
    amount_affected = fields.Monetary(
        string='Valor afectado Plan Vallejo', currency_field='allocation_currency_id')

    import_id = fields.Many2one(
        'purchase.import', string='Importación', index=True, ondelete='cascade')
    import_line_id = fields.Many2one(
        'purchase.import.line', string='Línea de importación', ondelete='cascade')
    purchase_id = fields.Many2one('purchase.order', string='Orden de compra', index=True)
    purchase_line_id = fields.Many2one(
        'purchase.order.line', string='Línea de compra', index=True, ondelete='cascade')
    product_id = fields.Many2one('product.product', string='Producto', index=True)
    product_code = fields.Char(string='Código', related='product_id.default_code', store=True)
    partner_id = fields.Many2one('res.partner', string='Proveedor')
    project_name = fields.Char(string='Proyecto')
    document_origin = fields.Char(string='Documento origen')
    levante_date = fields.Date(string='Fecha de levante')

    quantity = fields.Float(string='Cantidad', digits='Product Unit')
    uom_id = fields.Many2one('uom.uom', string='Unidad de medida')
    weight = fields.Float(string='Peso', digits='Stock Weight')
    volume = fields.Float(string='Volumen', digits='Volume')

    # Valores en la moneda de la importación / compra
    currency_id = fields.Many2one('res.currency', string='Moneda')
    price_unit = fields.Monetary(string='Precio', currency_field='currency_id')
    price_cost = fields.Monetary(string='Costo', currency_field='currency_id')
    price_insurance = fields.Monetary(string='Seguro', currency_field='currency_id')
    price_freight = fields.Monetary(string='Flete', currency_field='currency_id')
    price_cif = fields.Monetary(string='CIF', currency_field='currency_id')
    price_tariff = fields.Monetary(string='Arancel', currency_field='currency_id')
    price_import_tax = fields.Monetary(string='Impuestos', currency_field='currency_id')
    price_expense = fields.Monetary(string='Gasto', currency_field='currency_id')
    price_subtotal = fields.Monetary(string='Subtotal', currency_field='currency_id')
    price_total = fields.Monetary(string='Total', currency_field='currency_id')
    price_total_unit = fields.Monetary(string='Total unitario', currency_field='currency_id')

    # Los mismos valores, tal como los presenta Importaciones en las columnas
    # "... en moneda" (moneda de la compañía)
    price_unit_currency = fields.Monetary(
        string='Precio en moneda', currency_field='company_currency_id')
    price_cost_currency = fields.Monetary(
        string='Costo en moneda', currency_field='company_currency_id')
    price_insurance_currency = fields.Monetary(
        string='Seguro en moneda', currency_field='company_currency_id')
    price_freight_currency = fields.Monetary(
        string='Flete en moneda', currency_field='company_currency_id')
    price_cif_currency = fields.Monetary(
        string='CIF en moneda', currency_field='company_currency_id')
    price_tariff_currency = fields.Monetary(
        string='Arancel en moneda', currency_field='company_currency_id')
    price_import_tax_currency = fields.Monetary(
        string='Impuestos en moneda', currency_field='company_currency_id')
    price_expense_currency = fields.Monetary(
        string='Gasto en moneda', currency_field='company_currency_id')
    price_subtotal_currency = fields.Monetary(
        string='Subtotal en moneda', currency_field='company_currency_id')
    price_total_currency = fields.Monetary(
        string='Total en moneda', currency_field='company_currency_id')
    price_total_unit_currency = fields.Monetary(
        string='Total unitario en moneda', currency_field='company_currency_id')
