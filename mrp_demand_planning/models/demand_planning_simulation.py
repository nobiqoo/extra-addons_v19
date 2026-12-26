# -*- coding: utf-8 -*-
"""
Simulated MRP: explodes a demand (a demand plan or a commercial budget) through the bills
of materials, nets it against stock, open receptions and safety stock, applies lot sizes
and lead times, and says what to buy or make, how much, and when to launch it. Nothing is
created in Odoo unless the planner turns selected lines into drafts.
"""
import math
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round


class DemandPlanningSimulation(models.Model):
    _name = 'demand.planning.simulation'
    _description = 'Simulación de abastecimiento (MRP simulado)'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    name = fields.Char('Simulación', required=True, default=lambda self: _('Simulación %s', fields.Date.context_today(self)))
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén', required=True, domain="[('company_id', '=', company_id)]",
                                   default=lambda self: self.env['stock.warehouse'].search(
                                       [('company_id', '=', self.env.company.id)], limit=1))
    source = fields.Selection([('plan', 'Plan de demanda')], 'Demanda a simular', required=True, default='plan')
    run_id = fields.Many2one('demand.planning.run', 'Plan de demanda', domain="[('company_id', '=', company_id)]")
    date_start = fields.Date('Primer mes', required=True,
                             default=lambda self: fields.Date.context_today(self).replace(day=1))
    months = fields.Selection([('3', '3 meses'), ('6', '6 meses'), ('12', '12 meses')], 'Horizonte', required=True,
                              default='3')
    scale_percent = fields.Float('Escenario (% de la demanda)', default=100.0, tracking=True,
                                 help='100 = la demanda tal cual; 115 = optimista (+15 %); 90 = pesimista (−10 %).')
    include_safety_stock = fields.Boolean('Mantener el stock de seguridad', default=True)
    use_open_receipts = fields.Boolean(
        'Descontar compras y fabricaciones abiertas', default=True,
        help='Incluye las atrasadas que vienen en camino: cuentan como entrada del primer mes.')
    state = fields.Selection([('draft', 'Borrador'), ('done', 'Simulada')], 'Estado', default='draft', tracking=True)
    demand_ids = fields.One2many('demand.planning.simulation.demand', 'simulation_id', 'Demanda simulada')
    line_ids = fields.One2many('demand.planning.simulation.line', 'simulation_id', 'Órdenes sugeridas')
    purchase_value = fields.Monetary('Compras simuladas', compute='_compute_totals', currency_field='currency_id')
    line_count = fields.Integer('Órdenes', compute='_compute_totals')
    late_count = fields.Integer('Para lanzar ya', compute='_compute_totals')
    currency_id = fields.Many2one(related='company_id.currency_id')

    @api.depends('line_ids.value', 'line_ids.late')
    def _compute_totals(self):
        for sim in self:
            sim.purchase_value = sum(sim.line_ids.filtered(lambda l: l.kind == 'purchase').mapped('value'))
            sim.line_count = len(sim.line_ids)
            sim.late_count = len(sim.line_ids.filtered('late'))

    # ── Demanda ─────────────────────────────────────────────────────────────

    def _periods(self):
        start = self.date_start.replace(day=1)
        return [start + relativedelta(months=i) for i in range(int(self.months))]

    def _demand_from_source(self):
        """{(product, month start): (qty, origin)} of the finished products."""
        self.ensure_one()
        if self.source != 'plan':
            return {}
        if not self.run_id:
            raise UserError(_('Escoja el plan de demanda a simular.'))
        periods = self._periods()
        demand = defaultdict(float)
        origin = {}
        for line in self.run_id.forecast_ids.filtered(lambda f: f.warehouse_id == self.warehouse_id):
            month = line.date.replace(day=1)
            if month in periods:
                demand[(line.product_id, month)] += line.qty_final
                origin[(line.product_id, month)] = self.run_id.name
        return {key: (qty, origin[key]) for key, qty in demand.items()}

    # ── MRP simulado ────────────────────────────────────────────────────────

    def action_simulate(self):
        for sim in self:
            sim._simulate()
        return True

    def _simulate(self):
        self.ensure_one()
        company = self.company_id
        warehouse = self.warehouse_id
        periods = self._periods()
        today = fields.Date.context_today(self)
        source = self._demand_from_source()
        factor = self.scale_percent / 100
        self.demand_ids.unlink()
        self.line_ids.unlink()
        self.env['demand.planning.simulation.demand'].create([{
            'simulation_id': self.id, 'product_id': product.id, 'date': month, 'qty': qty * factor, 'origin': origin,
        } for (product, month), (qty, origin) in source.items() if qty])

        gross = defaultdict(lambda: [0.0] * len(periods))
        pegging = defaultdict(lambda: [set() for __ in periods])
        for (product, month), (qty, origin) in source.items():
            index = periods.index(month)
            gross[product][index] += qty * factor
            pegging[product][index].add(origin or _('Demanda'))
        Bom = self.env['mrp.bom']
        boms = {}

        def bom_of(product):
            if product not in boms:
                boms[product] = Bom._bom_find(product, company_id=company.id, bom_type='normal').get(product) or Bom
            return boms[product]

        # Low-level code: a component is planned after every product that uses it
        level = {}

        def set_level(product, depth, seen=()):
            if level.get(product, -1) >= depth or product in seen:
                return
            level[product] = depth
            for line in bom_of(product).bom_line_ids:
                if line.product_id.is_storable:
                    set_level(line.product_id, depth + 1, seen + (product,))

        for product in list(gross):
            set_level(product, 0)
        receipts = self._open_receipts(list(level), periods) if self.use_open_receipts else {}
        Item = self.env['demand.planning.item']
        Leadtime = self.env['demand.planning.leadtime']
        lines = []
        for product in sorted(level, key=lambda p: (level[p], p.id)):
            product = product.with_company(company)
            item = Item.search([('product_id', '=', product.id), ('warehouse_id', '=', warehouse.id)], limit=1)
            bom = bom_of(product)
            kind = 'manufacture' if bom else 'purchase'
            seller = product.seller_ids.filtered(lambda s, p=product: not s.product_id or s.product_id == p)[:1]
            lead_days = item.lt_used if item and item.lt_used else Leadtime._theoretical_days(product, kind, seller.partner_id.id or None)
            safety = item.safety_stock if (item and self.include_safety_stock) else 0.0
            minimum = max(item.profile_id.lot_min if item else 0.0, seller.min_qty if kind == 'purchase' else 0.0)
            multiple = product.product_tmpl_id.dp_replenish_multiple
            rounding = product.uom_id.rounding
            available = product.with_context(warehouse_id=warehouse.id).qty_available
            for index, month in enumerate(periods):
                available += receipts.get((product.id, index), 0.0) - gross[product][index]
                if available >= safety - rounding:
                    continue
                net = safety - available
                qty = max(net, minimum)
                if multiple > 0:
                    qty = math.ceil(round(qty / multiple, 6)) * multiple
                qty = float_round(qty, precision_rounding=rounding, rounding_method='UP')
                available += qty
                release = month - timedelta(days=int(math.ceil(lead_days)))
                price = seller.price if kind == 'purchase' and seller else product.standard_price
                lines.append({
                    'simulation_id': self.id, 'product_id': product.id, 'kind': kind,
                    'partner_id': seller.partner_id.id if kind == 'purchase' else False,
                    'bom_id': bom.id if kind == 'manufacture' else False,
                    'date_need': month, 'date_release': release, 'late': release < today,
                    'lead_days': lead_days, 'qty_gross': gross[product][index], 'qty_net': net, 'qty': qty,
                    'safety_stock': safety, 'value': qty * price,
                    'origin': ', '.join(sorted(pegging[product][index])) or False,
                })
                if bom:
                    # The components are needed when the production starts
                    component_index = max(0, min(index, self._period_index(periods, release)))
                    factor_bom = qty / (bom.product_qty or 1.0)
                    for bom_line in bom.bom_line_ids.filtered(lambda l: l.product_id.is_storable):
                        component = bom_line.product_id
                        comp_qty = bom_line.product_uom_id._compute_quantity(bom_line.product_qty * factor_bom,
                                                                             component.uom_id)
                        gross[component][component_index] += comp_qty
                        pegging[component][component_index].add(product.display_name)
        self.env['demand.planning.simulation.line'].create(lines)
        self.state = 'done'
        self.message_post(body=_('Simulación: %(n)s órdenes sugeridas, %(late)s para lanzar ya; compras por %(value)s.',
                                 n=len(lines), late=sum(1 for l in lines if l['late']),
                                 value=round(sum(l['value'] for l in lines if l['kind'] == 'purchase'), 2)))

    @staticmethod
    def _period_index(periods, date):
        index = 0
        for i, month in enumerate(periods):
            if date >= month:
                index = i
        return index if date >= periods[0] else 0

    def _open_receipts(self, products, periods):
        """Pending receptions and productions to the warehouse by month; the late ones count
        in the first month (they are on their way)."""
        moves = self.env['stock.move'].search([
            ('product_id', 'in', [p.id for p in products]), ('state', 'not in', ('done', 'cancel', 'draft')),
            ('location_dest_id', 'child_of', self.warehouse_id.view_location_id.id),
            ('location_id.usage', 'in', ('supplier', 'production', 'transit')),
            ('date', '<', periods[-1] + relativedelta(months=1)),
        ])
        receipts = defaultdict(float)
        for move in moves:
            receipts[(move.product_id.id, self._period_index(periods, move.date.date()))] += move.product_qty
        return receipts

    # ── Borradores ──────────────────────────────────────────────────────────

    def action_create_drafts(self):
        """Turn the selected (or all) suggested orders into drafts: RFQs grouped by vendor and
        manufacturing orders in draft. Nothing is confirmed."""
        self.ensure_one()
        lines = self.line_ids.filtered('selected') or self.line_ids
        lines = lines.filtered(lambda l: not l.purchase_line_id and not l.production_id)
        by_vendor = defaultdict(lambda: self.env['demand.planning.simulation.line'])
        for line in lines.filtered(lambda l: l.kind == 'purchase'):
            if not line.partner_id:
                raise UserError(_('%s no tiene proveedor: asígnelo antes de crear la solicitud.', line.product_id.display_name))
            by_vendor[line.partner_id] |= line
        orders = self.env['purchase.order']
        for vendor, vendor_lines in by_vendor.items():
            order = self.env['purchase.order'].create({
                'partner_id': vendor.id, 'company_id': self.company_id.id,
                'picking_type_id': self.warehouse_id.in_type_id.id, 'origin': self.name,
                'order_line': [(0, 0, {'product_id': l.product_id.id, 'product_qty': l.qty,
                                       'date_planned': fields.Datetime.to_datetime(l.date_need)}) for l in vendor_lines],
            })
            for line, po_line in zip(vendor_lines, order.order_line):
                line.purchase_line_id = po_line
            orders |= order
        productions = self.env['mrp.production']
        for line in lines.filtered(lambda l: l.kind == 'manufacture'):
            production = self.env['mrp.production'].create({
                'product_id': line.product_id.id, 'product_qty': line.qty, 'bom_id': line.bom_id.id,
                'company_id': self.company_id.id, 'origin': self.name,
                'picking_type_id': self.warehouse_id.manu_type_id.id,
                'date_start': fields.Datetime.to_datetime(max(line.date_release, fields.Date.context_today(self))),
            })
            line.production_id = production
            productions |= production
        self.message_post(body=_('Creadas en borrador: %(po)s solicitudes de cotización y %(mo)s órdenes de fabricación.',
                                 po=len(orders), mo=len(productions)))
        return True

    def action_view_lines(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mrp_demand_planning.action_demand_planning_simulation_line')
        action['domain'] = [('simulation_id', '=', self.id)]
        return action


class DemandPlanningSimulationDemand(models.Model):
    _name = 'demand.planning.simulation.demand'
    _description = 'Demanda de la simulación'
    _order = 'date, product_id'

    simulation_id = fields.Many2one('demand.planning.simulation', required=True, ondelete='cascade', index=True)
    product_id = fields.Many2one('product.product', 'Producto', required=True)
    date = fields.Date('Mes', required=True)
    qty = fields.Float('Cantidad', digits='Product Unit')
    origin = fields.Char('Origen')


class DemandPlanningSimulationLine(models.Model):
    _name = 'demand.planning.simulation.line'
    _description = 'Orden sugerida por la simulación'
    _order = 'date_release, product_id'

    simulation_id = fields.Many2one('demand.planning.simulation', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='simulation_id.company_id', store=True)
    currency_id = fields.Many2one(related='simulation_id.currency_id')
    selected = fields.Boolean('Seleccionar')
    product_id = fields.Many2one('product.product', 'Producto', required=True)
    categ_id = fields.Many2one(related='product_id.categ_id', store=True, string='Categoría')
    kind = fields.Selection([('purchase', 'Comprar'), ('manufacture', 'Fabricar')], 'Acción', required=True)
    partner_id = fields.Many2one('res.partner', 'Proveedor')
    bom_id = fields.Many2one('mrp.bom', 'Lista de materiales')
    date_need = fields.Date('Se necesita el')
    date_release = fields.Date('Lanzar a más tardar el')
    late = fields.Boolean('Para lanzar ya', help='La fecha límite de lanzamiento ya pasó o es hoy.')
    lead_days = fields.Float('Lead time (días)', digits=(16, 1))
    qty_gross = fields.Float('Necesidad bruta', digits='Product Unit')
    qty_net = fields.Float('Necesidad neta', digits='Product Unit')
    qty = fields.Float('Cantidad sugerida', digits='Product Unit', help='Con mínimo, múltiplo y redondeo.')
    safety_stock = fields.Float('Stock de seguridad', digits='Product Unit')
    value = fields.Monetary('Valor', currency_field='currency_id')
    origin = fields.Char('Origen de la demanda')
    purchase_line_id = fields.Many2one('purchase.order.line', 'Solicitud creada', readonly=True)
    production_id = fields.Many2one('mrp.production', 'Orden de fabricación creada', readonly=True)
