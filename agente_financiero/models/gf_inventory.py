# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

SIGNALS = [
    ('comprar_ya', 'Comprar ya'),
    ('comprar_justo', 'Comprar lo justo'),
    ('subir_precio', 'Subir precio'),
    ('vender', 'Vender o liquidar'),
    ('mantener', 'Mantener'),
]


class GfInventoryLine(models.Model):
    _name = 'gf.inventory.line'
    _description = 'Análisis de inventario y TRM'
    _order = 'signal_sequence, value desc'

    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    product_id = fields.Many2one('product.product', string='Producto', required=True, ondelete='cascade')
    categ_id = fields.Many2one(related='product_id.categ_id', store=True, string='Categoría')
    qty = fields.Float(string='Existencias')
    value = fields.Monetary(string='Valor en inventario')
    cost = fields.Monetary(string='Costo promedio')
    daily = fields.Float(string='Demanda diaria', digits=(16, 3))
    consumption = fields.Float(string='Consumo 12 meses')
    sales_value = fields.Monetary(string='Ventas 12 meses')
    abc = fields.Selection([('A', 'A'), ('B', 'B'), ('C', 'C')], string='ABC')
    xyz = fields.Selection([('X', 'X'), ('Y', 'Y'), ('Z', 'Z')], string='XYZ')
    abc_xyz = fields.Char(string='ABC-XYZ', compute='_compute_abc_xyz', store=True)
    coverage = fields.Float(string='Cobertura (días)')
    rotation = fields.Float(string='Rotación (veces al año)')
    days_inventory = fields.Float(string='Días de inventario')
    idle_days = fields.Integer(string='Días sin movimiento')
    lead = fields.Integer(string='Tiempo de entrega (días)')
    safety = fields.Float(string='Stock de seguridad')
    reorder = fields.Float(string='Punto de reorden')
    incoming = fields.Float(string='Por recibir')
    suggested = fields.Float(string='Cantidad sugerida a comprar')
    foreign = fields.Boolean(string='Importado / en moneda extranjera')
    foreign_currency = fields.Char(string='Moneda del proveedor')
    foreign_price = fields.Float(string='Precio del proveedor')
    replacement = fields.Monetary(string='Costo de reposición')
    sale_price = fields.Monetary(string='Precio de venta')
    margin_current = fields.Float(string='Margen actual (%)')
    margin_replacement = fields.Float(string='Margen con reposición (%)')
    signal = fields.Selection(SIGNALS, string='Señal')
    signal_sequence = fields.Integer(compute='_compute_signal_sequence', store=True)
    reason = fields.Text(string='Razón')
    warehouse_data = fields.Json(string='Por bodega')

    @api.depends('abc', 'xyz')
    def _compute_abc_xyz(self):
        for line in self:
            line.abc_xyz = f"{line.abc or ''}{line.xyz or ''}"

    @api.depends('signal')
    def _compute_signal_sequence(self):
        order = [s for s, _l in SIGNALS]
        for line in self:
            line.signal_sequence = order.index(line.signal) if line.signal in order else 99

    @api.model
    def _refresh(self, company):
        rows = self.env['gf.engine'].with_context(gf_cache={})._inventory_rows(company)
        self.sudo().search([('company_id', '=', company.id)]).unlink()
        fields_list = [f for f in self._fields if f not in ('id', 'company_id', 'abc_xyz', 'signal_sequence')]
        vals = []
        for row in rows:
            v = {k: row[k] for k in fields_list if k in row and k != 'warehouses'}
            v.update({'company_id': company.id, 'warehouse_data': row.get('warehouses') or {}})
            for key in ('coverage', 'rotation', 'days_inventory', 'margin_current', 'margin_replacement', 'foreign_price'):
                v[key] = v.get(key) or 0.0
            v['idle_days'] = row.get('idle_days') or 0
            vals.append(v)
        return self.sudo().create(vals)

    @api.model
    def action_refresh_company(self, company_id=None):
        company = self.env['gf.engine']._get_company(company_id)
        self._refresh(company)
        return True

    @api.model
    def _cron_refresh(self):
        if 'stock.quant' not in self.env:
            return
        for company in self.env['res.company'].search([]):
            self.with_company(company)._refresh(company)

    def action_ask(self):
        self.ensure_one()
        return self.env['gf.engine'].action_ask(
            _("¿Qué me recomiendas hacer con el producto %(p)s? Señal: %(s)s. %(r)s",
              p=self.product_id.display_name, s=dict(SIGNALS).get(self.signal), r=self.reason or ''),
            self.company_id.id)

    def action_open_product(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'product.product', 'res_id': self.product_id.id,
                'view_mode': 'form'}
