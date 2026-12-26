# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase


class SafraPersianaCommon(TransactionCase):
    """Arma un sistema del cotizador con producto terminado fabricable (MTO + Fabricar), LdM plantilla con
    operaciones por etapa, una tela en metros y una cotización de una persiana."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.warehouse = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1)
        mto = env.ref('stock.route_warehouse0_mto', raise_if_not_found=False) or \
            env['stock.route'].with_context(active_test=False).search([('name', 'ilike', 'MTO')], limit=1)
        mto.active = True
        manufacture = cls.warehouse.manufacture_pull_id.route_id
        cls.uom_m = env.ref('uom.product_uom_meter')
        cls.tela = env['product.product'].create({
            'name': 'Screen 5% Blanco', 'default_code': 'ZT0504063', 'is_storable': True,
            'uom_id': cls.uom_m.id, 'tracking': 'lot', 'safra_u_ancho': 2.5})
        cls.producto_sistema = env['product.product'].create({
            'name': 'Persiana Enrollable', 'default_code': 'ZTP00001', 'is_storable': True,
            'route_ids': [(6, 0, (mto | manufacture).ids)]})
        wc = env['mrp.workcenter'].create({'name': 'Corte tela'})
        wc2 = env['mrp.workcenter'].create({'name': 'Ensamble'})
        wc3 = env['mrp.workcenter'].create({'name': 'Costura'})
        cls.bom = env['mrp.bom'].create({
            'product_tmpl_id': cls.producto_sistema.product_tmpl_id.id, 'product_qty': 1, 'type': 'normal',
            'operation_ids': [
                (0, 0, {'name': 'Corte tela', 'workcenter_id': wc.id, 'safra_etapa': 'corte_tela', 'time_cycle_manual': 5}),
                (0, 0, {'name': 'Costura', 'workcenter_id': wc3.id, 'safra_etapa': 'costura', 'time_cycle_manual': 5}),
                (0, 0, {'name': 'Ensamble', 'workcenter_id': wc2.id, 'safra_etapa': 'ensamble', 'time_cycle_manual': 5}),
            ]})
        cls.sistema = env['safra.system'].create({
            'name': 'Enrollable prueba', 'code': 'ZZT1', 'product_tmpl_id': cls.producto_sistema.product_tmpl_id.id,
            'safra_lleva_costura': False, 'safra_lleva_ensamble': True})
        cls.fabric = env['safra.fabric'].create({'name': 'Screen 5%', 'code': 'ZTSCR5'})
        cls.color = env['safra.fabric.color'].create({
            'fabric_id': cls.fabric.id, 'name': 'Blanco', 'code': 'BL',
            'product_tmpl_id': cls.tela.product_tmpl_id.id})
        cls.cliente = env['res.partner'].create({'name': 'Decoraciones XYZ', 'vat': '900123456'})

    @classmethod
    def _cotizacion(cls, ancho=1.5, alto=2.0, cantidad=2):
        quote = cls.env['safra.quote'].create({'partner_id': cls.cliente.id})
        cls.env['safra.quote.line'].create({
            'quote_id': quote.id, 'system_id': cls.sistema.id, 'width': ancho, 'height': alto,
            'quantity': cantidad, 'fabric_id': cls.fabric.id, 'color_id': cls.color.id})
        return quote

    @classmethod
    def _pedido_confirmado(cls, quote):
        """Pedido como lo crea website_quotes_safra (una línea por persiana, sin vínculo) y confirmado."""
        line = quote.line_ids
        order = cls.env['sale.order'].create({
            'partner_id': cls.cliente.id, 'safra_quote_id': quote.id, 'origin': quote.name,
            'order_line': [(0, 0, {'product_id': cls.producto_sistema.id, 'product_uom_qty': line.quantity,
                                   'price_unit': 100000, 'name': 'Persiana %sx%s' % (line.width, line.height)})]})
        order.action_confirm()
        return order
