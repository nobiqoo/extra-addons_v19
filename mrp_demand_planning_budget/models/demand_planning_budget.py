# -*- coding: utf-8 -*-
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class DemandPlanningBudget(models.Model):
    """Sales budget that can be simulated: by month and by salesperson, customer, brand,
    category or product. A confirmed version is frozen; scenarios are copies with a factor."""
    _name = 'demand.planning.budget'
    _description = 'Presupuesto comercial simulable'
    _inherit = ['mail.thread']
    _order = 'date_from desc, id desc'

    name = fields.Char('Presupuesto', required=True, tracking=True)
    version = fields.Char('Versión / escenario', default=lambda self: _('Original'), tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection([('draft', 'Borrador (simulable)'), ('confirmed', 'Confirmado')], 'Estado',
                             default='draft', required=True, tracking=True)
    date_from = fields.Date('Desde el mes', required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date('Hasta el mes', required=True,
                          default=lambda self: fields.Date.context_today(self).replace(day=1) + relativedelta(months=11))
    parent_id = fields.Many2one('demand.planning.budget', 'Copiado de', readonly=True)
    history_months = fields.Integer(
        'Meses de historia para la mezcla', default=12,
        help='Para repartir lo que no viene por producto y para el precio promedio de cada referencia.')
    line_ids = fields.One2many('demand.planning.budget.line', 'budget_id', 'Líneas', copy=True)
    amount_total = fields.Monetary('Total en valor', compute='_compute_totals', currency_field='currency_id')
    qty_total = fields.Float('Total en unidades', compute='_compute_totals')
    simulation_ids = fields.One2many('demand.planning.simulation', 'budget_id', 'Simulaciones')
    simulation_count = fields.Integer(compute='_compute_totals')

    @api.depends('line_ids.amount', 'line_ids.qty', 'simulation_ids')
    def _compute_totals(self):
        for budget in self:
            budget.amount_total = sum(budget.line_ids.mapped('amount'))
            budget.qty_total = sum(budget.line_ids.mapped('qty'))
            budget.simulation_count = len(budget.simulation_ids)

    def write(self, vals):
        if any(b.state == 'confirmed' for b in self) and set(vals) - {'state', 'name', 'version'}:
            raise UserError(_('El presupuesto está confirmado: no se modifica. Cree un escenario para simular cambios.'))
        return super().write(vals)

    def action_confirm(self):
        self.write({'state': 'confirmed'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_copy_scenario(self):
        """Copy the budget as a new scenario; the factor is applied from the wizard."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Crear escenario'), 'res_model': 'demand.planning.budget.scenario',
            'view_mode': 'form', 'target': 'new', 'context': {'default_budget_id': self.id},
        }

    def action_load_sales_budgets(self):
        """Lines from the confirmed (and draft, if asked) commercial budgets of the period:
        salesperson × month × category, in value and in units when the target has them."""
        for budget in self:
            commercial = self.env['sale.budget.monthly'].search([
                ('company_id', '=', budget.company_id.id), ('date_start', '>=', budget.date_from),
                ('date_start', '<=', budget.date_to), ('state', '=', 'confirmed')])
            if not commercial:
                raise UserError(_('No hay presupuestos comerciales confirmados entre %(start)s y %(end)s.',
                                  start=budget.date_from, end=budget.date_to))
            vals_list = []
            for record in commercial:
                for line in record.line_ids:
                    vals_list.append({
                        'budget_id': budget.id, 'date': record.date_start.replace(day=1), 'user_id': record.user_id.id,
                        'categ_id': line.category_id.id, 'amount': line.budget_amount, 'qty': line.quantity_target,
                        'note': record.name,
                    })
                if not record.line_ids and record.amount_total_budget:
                    raise UserError(_('El presupuesto %s es global (sin categorías): no se puede llevar a productos.',
                                      record.name))
            self.env['demand.planning.budget.line'].create(vals_list)
            budget.message_post(body=_('Cargadas %s líneas desde los Presupuestos comerciales.', len(vals_list)))
        return True

    def action_simulate(self):
        self.ensure_one()
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.company_id.id)], limit=1)
        months = (self.date_to.year - self.date_from.year) * 12 + self.date_to.month - self.date_from.month + 1
        simulation = self.env['demand.planning.simulation'].create({
            'name': _('%(budget)s · %(version)s', budget=self.name, version=self.version or ''),
            'company_id': self.company_id.id, 'warehouse_id': warehouse.id, 'source': 'budget', 'budget_id': self.id,
            'date_start': self.date_from, 'months': '3' if months <= 3 else '6' if months <= 6 else '12',
        })
        simulation.action_simulate()
        return {'type': 'ir.actions.act_window', 'res_model': simulation._name, 'res_id': simulation.id,
                'view_mode': 'form'}

    def action_view_simulations(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mrp_demand_planning.action_demand_planning_simulation')
        action['domain'] = [('budget_id', '=', self.id)]
        return action

    # ── De presupuesto a productos ──────────────────────────────────────────

    def _product_demand(self, warehouse=None):
        """{(product, month): (qty, origin)}: product lines as they are; brand, category and
        customer lines spread over products by the sales mix, value turned into units with the
        average net price of each product."""
        self.ensure_one()
        demand = defaultdict(float)
        origin = defaultdict(set)
        mix_cache = {}
        for line in self.line_ids:
            month = line.date.replace(day=1)
            label = line.display_name
            for product, qty in line._split_to_products(mix_cache).items():
                demand[(product, month)] += qty
                origin[(product, month)].add(label)
        return {key: (qty, ', '.join(sorted(origin[key]))[:250]) for key, qty in demand.items() if qty}

    def _sales_mix(self, products, partner=None):
        """{product: (qty, value)} sold in the last months, optionally to a customer."""
        self.ensure_one()
        if not products:
            return {}
        date_from = fields.Date.context_today(self) - relativedelta(months=self.history_months)
        domain = [('order_id.state', '=', 'sale'), ('order_id.company_id', '=', self.company_id.id),
                  ('order_id.date_order', '>=', date_from), ('product_id', 'in', products.ids)]
        if partner:
            domain.append(('order_id.partner_id', 'child_of', partner.commercial_partner_id.id))
        mix = {}
        for line in self.env['sale.order.line'].search(domain):
            qty = line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
            value = line.price_subtotal / (line.order_id.currency_rate or 1.0)
            current = mix.get(line.product_id, (0.0, 0.0))
            mix[line.product_id] = (current[0] + qty, current[1] + value)
        return mix


class DemandPlanningBudgetLine(models.Model):
    _name = 'demand.planning.budget.line'
    _description = 'Línea de presupuesto comercial simulable'
    _order = 'date, user_id, partner_id, id'

    budget_id = fields.Many2one('demand.planning.budget', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='budget_id.company_id', store=True)
    currency_id = fields.Many2one(related='budget_id.currency_id')
    date = fields.Date('Mes', required=True)
    user_id = fields.Many2one('res.users', 'Asesor')
    partner_id = fields.Many2one('res.partner', 'Cliente')
    brand_id = fields.Many2one('product.brand', 'Marca')
    categ_id = fields.Many2one('product.category', 'Categoría')
    product_id = fields.Many2one('product.product', 'Producto', domain=[('sale_ok', '=', True)])
    qty = fields.Float('Unidades', digits='Product Unit')
    amount = fields.Monetary('Valor', currency_field='currency_id')
    level = fields.Selection([('product', 'Producto'), ('brand', 'Marca'), ('category', 'Categoría'),
                              ('customer', 'Cliente'), ('total', 'Total')], 'Nivel', compute='_compute_level', store=True)
    note = fields.Char('Nota')

    @api.depends('product_id', 'brand_id', 'categ_id', 'partner_id')
    def _compute_level(self):
        for line in self:
            line.level = ('product' if line.product_id else 'brand' if line.brand_id else 'category' if line.categ_id
                          else 'customer' if line.partner_id else 'total')

    @api.depends('date', 'product_id', 'brand_id', 'categ_id', 'partner_id', 'user_id')
    def _compute_display_name(self):
        for line in self:
            parts = [line.date and line.date.strftime('%Y-%m'), line.user_id.name, line.partner_id.display_name,
                     line.brand_id.name, line.categ_id.name, line.product_id.display_name]
            line.display_name = ' · '.join(p for p in parts if p)

    @api.constrains('qty', 'amount')
    def _check_quantity(self):
        for line in self:
            if not line.qty and not line.amount:
                raise ValidationError(_('Cada línea del presupuesto lleva unidades o valor.'))

    def _check_editable(self):
        if self.budget_id.filtered(lambda b: b.state == 'confirmed'):
            raise UserError(_('El presupuesto está confirmado: no se modifica. Cree un escenario para simular cambios.'))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._check_editable()
        return lines

    def write(self, vals):
        self._check_editable()
        return super().write(vals)

    def unlink(self):
        self._check_editable()
        return super().unlink()

    def _candidates(self):
        """Products the line can be spread over."""
        self.ensure_one()
        if self.product_id:
            return self.product_id
        domain = [('sale_ok', '=', True), ('is_storable', '=', True),
                  '|', ('company_id', '=', False), ('company_id', '=', self.company_id.id)]
        if self.brand_id:
            domain.append(('product_tmpl_id.product_brand_id', '=', self.brand_id.id))
        if self.categ_id:
            domain.append(('categ_id', 'child_of', self.categ_id.id))
        return self.env['product.product'].search(domain)

    def _split_to_products(self, cache):
        """{product: units} for this line."""
        self.ensure_one()
        products = self._candidates()
        if not products:
            return {}
        key = (tuple(products.ids), self.partner_id.id)
        if key not in cache:
            mix = self.budget_id._sales_mix(products, self.partner_id)
            if not mix and self.partner_id:
                # A customer without history of these products: use the mix of all customers
                mix = self.budget_id._sales_mix(products)
            cache[key] = mix
        mix = cache[key]
        if not mix:
            # No history at all: equal parts, at list price
            mix = {p: (1.0, p.list_price or 1.0) for p in products}
        total_qty = sum(q for q, v in mix.values()) or 1.0
        total_value = sum(v for q, v in mix.values()) or 1.0
        result = {}
        for product, (qty, value) in mix.items():
            if self.qty:
                result[product] = self.qty * qty / total_qty
            else:
                share = self.amount * value / total_value
                price = value / qty if qty else (product.list_price or 1.0)
                result[product] = share / price if price else 0.0
        return result


class DemandPlanningBudgetScenario(models.TransientModel):
    _name = 'demand.planning.budget.scenario'
    _description = 'Crear escenario de presupuesto'

    budget_id = fields.Many2one('demand.planning.budget', required=True)
    version = fields.Char('Nombre del escenario', required=True, default=lambda self: _('Optimista'))
    factor_percent = fields.Float('Ajuste (%)', default=15.0, help='+15 = 15 % más; −10 = 10 % menos.')
    brand_id = fields.Many2one('product.brand', 'Solo la marca', help='Vacío: todo el presupuesto.')
    categ_id = fields.Many2one('product.category', 'Solo la categoría')

    def action_create(self):
        source = self.budget_id
        scenario = source.copy({'version': self.version, 'parent_id': source.id, 'state': 'draft',
                                'name': source.name})
        factor = 1 + self.factor_percent / 100
        for line in scenario.line_ids:
            if self.brand_id and line.brand_id != self.brand_id and line.product_id.product_brand_id != self.brand_id:
                continue
            if self.categ_id and not (line.categ_id or line.product_id.categ_id).parent_path.startswith(
                    self.categ_id.parent_path):
                continue
            line.write({'qty': line.qty * factor, 'amount': line.amount * factor})
        scenario.message_post(body=_('Escenario «%(version)s» copiado de %(source)s con ajuste de %(pct)s %%.',
                                     version=self.version, source=source.display_name, pct=self.factor_percent))
        return {'type': 'ir.actions.act_window', 'res_model': scenario._name, 'res_id': scenario.id, 'view_mode': 'form'}
