# -*- coding: utf-8 -*-
import math
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDemandPlanning(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.customer = cls.env['res.partner'].create({'name': 'Cliente planeación'})
        cls.vendor = cls.env['res.partner'].create({'name': 'Proveedor planeación'})
        cls.general = cls.env.ref('mrp_demand_planning.profile_general')
        # Isolated assignments: the general profile for the whole company
        cls.env['demand.planning.assignment'].search([('company_id', '=', cls.company.id)]).unlink()
        cls.env['demand.planning.assignment'].create({'company_id': cls.company.id, 'profile_id': cls.general.id})

        cls.product = cls.env['product.product'].create({
            'name': 'Cojín estacional', 'is_storable': True, 'standard_price': 10.0, 'list_price': 25.0,
            'seller_ids': [Command.create({'partner_id': cls.vendor.id, 'delay': 7, 'price': 10.0})],
        })
        cls.component = cls.env['product.product'].create({
            'name': 'Tela', 'is_storable': True,
            'seller_ids': [Command.create({'partner_id': cls.vendor.id, 'delay': 20})],
        })
        cls.manufactured = cls.env['product.product'].create({'name': 'Sofá', 'is_storable': True})
        cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.manufactured.product_tmpl_id.id, 'product_qty': 1, 'produce_delay': 5,
            'bom_line_ids': [Command.create({'product_id': cls.component.id, 'product_qty': 3})],
        })
        cls.orphan = cls.env['product.product'].create({'name': 'Sin proveedor', 'is_storable': True})

        # 36 months of seasonal sales, with a single huge month 10 months ago
        today = fields.Date.context_today(cls.env['res.partner'])
        cls.first_of_month = today.replace(day=1)
        for months_ago in range(36, 0, -1):
            date = cls.first_of_month - relativedelta(months=months_ago) + timedelta(days=9)
            qty = round(100 + 40 * math.sin(2 * math.pi * date.month / 12))
            if months_ago == 10:
                qty *= 6
            cls._sell(cls.product, qty, date)
            if months_ago <= 12:
                cls._sell(cls.manufactured, 5, date)

        # Three purchases that arrive after 15 days while the vendor promises 7
        for days_ago in (90, 60, 30):
            order = cls.env['purchase.order'].create({
                'partner_id': cls.vendor.id,
                'order_line': [Command.create({'product_id': cls.product.id, 'product_qty': 50, 'price_unit': 10})],
            })
            order.button_confirm()
            approve = fields.Datetime.now() - timedelta(days=days_ago)
            order.date_approve = approve
            picking = order.picking_ids
            picking.move_ids.quantity = 50
            picking.button_validate()
            picking.move_ids.write({'date': approve + timedelta(days=15)})

    @classmethod
    def _sell(cls, product, qty, date):
        order = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'warehouse_id': cls.warehouse.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': qty})],
        })
        order.action_confirm()
        order.date_order = fields.Datetime.to_datetime(date)
        return order

    def _run(self, products=None):
        run = self.env['demand.planning.run'].create({
            'warehouse_ids': [Command.set(self.warehouse.ids)],
            'product_ids': [Command.set((products or (self.product | self.manufactured | self.orphan)).ids)],
        })
        run.action_start()
        items = self.env['demand.planning.item'].browse(run.pending_item_ids)
        run._process_items(items)
        run._finish()
        return run, items

    def _item(self, product):
        return self.env['demand.planning.item'].search([
            ('product_id', '=', product.id), ('warehouse_id', '=', self.warehouse.id)])

    def test_cycle(self):
        run, items = self._run()
        self.assertEqual(run.state, 'done')
        self.assertFalse(run.error_log)
        item = self._item(self.product)
        self.assertEqual(item.profile_id, self.general)
        # The class depends on the other products of the database: only check it was computed
        self.assertTrue(item.abc_class and item.xyz_class)

        # History: 36 periods, the huge month flagged, capped, and waiting for the planner
        self.assertEqual(len(item.history_ids), self.general.history_periods)
        peak_month = self.first_of_month - relativedelta(months=10)
        history = item.history_ids.filtered(lambda h: h.date == peak_month)
        self.assertTrue(history.is_outlier)
        self.assertLess(history.qty_clean, history.qty_raw)
        peak = item.peak_ids.filtered(lambda p: p.history_id == history)
        self.assertEqual(peak.state, 'pending')
        self.assertLess(item.demand_mean, 200)

        # Forecast: best method chosen with its ranking, one line per period of the horizon
        self.assertTrue(item.method_used)
        self.assertTrue(item.ranking)
        lines = run.forecast_ids.filtered(lambda f: f.item_id == item)
        self.assertEqual(len(lines), self.general.horizon)
        self.assertTrue(all(line.qty_low <= line.qty_statistical <= line.qty_high for line in lines))

        # Real lead time: 15 days against 7 promised, alert, and used for the safety stock
        leadtime = item.leadtime_id
        self.assertEqual(leadtime.count, 3)
        self.assertAlmostEqual(leadtime.mean_days, 15.0, delta=0.1)
        self.assertTrue(leadtime.alert)
        self.assertAlmostEqual(item.lt_used, 15.0, delta=0.1)
        self.assertEqual(item.lt_theoretical, 7.0)
        self.assertGreater(item.safety_stock, 0)
        self.assertIn('SS = Z', item.calculation)
        self.assertEqual(item.health_state, 'warning')

        # Manufactured: lead time of the BoM plus the slowest purchased component
        sofa = self._item(self.manufactured)
        self.assertEqual(sofa.supply_kind, 'manufacture')
        self.assertEqual(sofa.lt_used, 5.0)
        self.assertEqual(sofa.lt_cumulative, 25.0)

        # Master data health: no vendor and no BoM blocks
        orphan = self._item(self.orphan)
        self.assertEqual(orphan.health_state, 'blocking')

    def test_publish_mps_idempotent(self):
        # The daily consumption changes the current period on purpose: tested on its own
        self.company.dp_mps_consume_forecast = False
        run, __ = self._run(self.product)
        run.action_approve()
        with self.assertRaises(UserError):
            run.forecast_ids[:1].qty_final = 1
        run.action_publish()
        item = self._item(self.product)
        schedule = item.mps_schedule_id
        self.assertTrue(schedule)
        self.assertEqual(schedule.forecast_target_qty, item.safety_stock)
        ours = schedule.forecast_ids.filtered('demand_planning_forecast_id')
        self.assertEqual(len(ours), self.general.horizon)
        self.assertAlmostEqual(sum(ours.mapped('forecast_qty')), sum(run.forecast_ids.mapped('qty_final')), places=2)

        # A new plan publishes over the same records
        run2, __ = self._run(self.product)
        run2.action_approve()
        run2.action_publish()
        self.assertEqual(len(schedule.forecast_ids), len(ours))
        self.assertEqual(schedule.forecast_ids.demand_planning_forecast_id.run_id, run2)

    def test_publish_mps_components(self):
        class_c = self.env.ref('mrp_demand_planning.profile_class_c')
        self.env['demand.planning.assignment'].create({
            'company_id': self.company.id, 'profile_id': class_c.id, 'product_id': self.component.id})
        run, __ = self._run(self.manufactured | self.component)
        run.action_approve()
        run.action_publish()
        component = self.env['mrp.production.schedule'].search([('product_id', '=', self.component.id)])
        self.assertTrue(component.is_indirect, 'The MPS computes the indirect demand of the component')
        self.assertFalse(self._item(self.component).orderpoint_id, 'No min/max rule on top of the MPS')

    def test_publish_orderpoint(self):
        class_c = self.env.ref('mrp_demand_planning.profile_class_c')
        self.env['demand.planning.assignment'].create({
            'company_id': self.company.id, 'profile_id': class_c.id, 'product_id': self.product.id})
        run, __ = self._run(self.product)
        item = self._item(self.product)
        self.assertEqual(item.profile_id, class_c)
        self.assertIn('Producto', item.profile_origin)
        run.action_approve()
        run.action_publish()
        self.assertTrue(item.orderpoint_id)
        self.assertEqual(item.orderpoint_id.product_min_qty, item.min_qty)
        self.assertEqual(item.orderpoint_id.product_max_qty, item.max_qty)
        self.assertFalse(item.mps_schedule_id)

    def test_dynamic_orderpoint(self):
        class_c = self.env.ref('mrp_demand_planning.profile_class_c')
        self.env['demand.planning.assignment'].create({
            'company_id': self.company.id, 'profile_id': class_c.id, 'product_id': self.product.id})
        run, __ = self._run(self.product)
        item = self._item(self.product)
        self.assertEqual(class_c.orderpoint_basis, 'forecast')

        # Minimum = forecast of the lead time window that starts today (prorated by days) + safety stock
        today = fields.Date.context_today(item)
        lead_days = math.ceil(item.lt_used)
        expected = 0.0
        for line in run.forecast_ids.filtered(lambda f: f.item_id == item):
            start, stop = max(line.date, today), min(line.date_stop + timedelta(days=1), today + timedelta(days=lead_days))
            if stop > start:
                expected += line.qty_final * (stop - start).days / ((line.date_stop - line.date).days + 1)
        self.assertAlmostEqual(item.demand_lt_forecast, expected, delta=0.01)
        self.assertAlmostEqual(item.min_qty, item.demand_lt_forecast + item.safety_stock, delta=0.01)
        self.assertGreater(item.max_qty, item.min_qty)
        self.assertIn('Mín/máx dinámico', item.minmax_calculation)

        # Published into the native rule with the trace of the plan
        run.action_approve()
        run.action_publish()
        orderpoint = item.orderpoint_id
        self.assertEqual(orderpoint.product_min_qty, item.min_qty)
        self.assertEqual(orderpoint.dp_item_id, item)
        self.assertEqual(orderpoint.dp_run_id, run)
        self.assertEqual(orderpoint.dp_safety_stock, item.safety_stock)
        self.assertFalse(orderpoint.dp_manual_override)

        # The daily recalculation fixes a rule that drifted from the forecast, and tells the planner
        Change = self.env['demand.planning.minmax.change']
        orderpoint.with_context(demand_planning_system=True).product_min_qty = 1
        messages = self.env['mail.message'].search_count([('subject', '=', 'Mín/máx actualizados por el pronóstico')])
        self.assertEqual(self.env['demand.planning.item']._cron_refresh_orderpoints(), 1)
        self.assertEqual(orderpoint.product_min_qty, item.min_qty)
        applied = Change.search([('orderpoint_id', '=', orderpoint.id), ('origin', '=', 'refresh')])
        self.assertEqual(applied.state, 'applied')
        self.assertEqual((applied.old_min, applied.new_min), (1.0, item.min_qty))
        self.assertEqual(self.env['mail.message'].search_count(
            [('subject', '=', 'Mín/máx actualizados por el pronóstico')]), messages + 1)
        # ... but not when the change is below the threshold
        self.assertEqual(self.env['demand.planning.item']._cron_refresh_orderpoints(), 0)

        # A change by hand is flagged and notified; the recalculation only suggests
        planned_min = orderpoint.product_min_qty
        orderpoint.product_min_qty = planned_min + 50
        self.assertTrue(orderpoint.dp_manual_override)
        self.assertIn('cambió a mano', item.message_ids[0].body)
        self.assertEqual(self.env['demand.planning.item']._cron_refresh_orderpoints(), 0)
        self.assertEqual(orderpoint.product_min_qty, planned_min + 50)
        suggestion = Change.search([('orderpoint_id', '=', orderpoint.id), ('state', '=', 'suggested')])
        self.assertEqual(suggestion.new_min, planned_min)
        self.assertEqual(orderpoint.dp_suggested_min, planned_min)
        self.assertTrue(item.activity_ids.filtered(lambda a: a.summary == 'Sugerencias de cambio de mín/máx'))
        # The same suggestion is not repeated
        self.env['demand.planning.item']._cron_refresh_orderpoints()
        self.assertEqual(Change.search_count([('orderpoint_id', '=', orderpoint.id), ('state', '=', 'suggested')]), 1)
        orderpoint.action_dp_accept_suggestion()
        self.assertEqual(suggestion.state, 'accepted')
        self.assertEqual(orderpoint.product_min_qty, planned_min)
        self.assertFalse(orderpoint.dp_manual_override)
        self.assertFalse(item.activity_ids.filtered(lambda a: a.summary == 'Sugerencias de cambio de mín/máx'))

        # Restore after another manual change
        orderpoint.product_min_qty = planned_min + 10
        orderpoint.action_dp_restore()
        self.assertEqual(orderpoint.product_min_qty, planned_min)
        self.assertFalse(orderpoint.dp_manual_override)

        # Profile in "suggest only": the rule does not move until the planner approves
        class_c.orderpoint_update_mode = 'suggest'
        orderpoint.with_context(demand_planning_system=True).product_min_qty = 1
        self.assertEqual(self.env['demand.planning.item']._cron_refresh_orderpoints(), 0)
        self.assertEqual(orderpoint.product_min_qty, 1)
        suggestion = Change.search([('orderpoint_id', '=', orderpoint.id), ('state', '=', 'suggested')])
        suggestion.action_reject()
        self.assertEqual(suggestion.state, 'rejected')
        self.assertEqual(orderpoint.product_min_qty, 1)

    def test_excel_report(self):
        import base64
        import io
        import openpyxl
        class_c = self.env.ref('mrp_demand_planning.profile_class_c')
        self.env['demand.planning.assignment'].create({
            'company_id': self.company.id, 'profile_id': class_c.id, 'product_id': self.product.id})
        run, __ = self._run(self.product | self.manufactured)
        action = run.action_export_excel()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        workbook = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas)))
        self.assertEqual(workbook.sheetnames[:4], ['Léame', 'Resumen', 'Historia', 'Pronóstico'])
        for name in ('Ranking', 'Validación', 'Lead time', 'Mín-máx', 'Cambios mín-máx', 'Picos', 'Perfiles', 'Metodología'):
            self.assertIn(name, workbook.sheetnames)
        summary = workbook['Resumen']
        headers = [cell.value for cell in summary[1]]
        row = next(r for r in summary.iter_rows(min_row=2) if r[1].value == self.product.display_name)
        self.assertTrue(str(row[headers.index('SS (fórmula)')].value).startswith('=AA'))
        self.assertTrue(str(row[headers.index('d (fórmula)')].value).startswith('=IFERROR(AVERAGEIFS('))
        minmax = workbook['Mín-máx']
        self.assertTrue(str(minmax['I2'].value).startswith('=SUMPRODUCT('))
        self.assertTrue(str(workbook['Lead time']['F2'].value).startswith('=AVERAGE('))
        # From the products as well
        self.assertEqual(self._item(self.product).action_export_excel()['type'], 'ir.actions.act_url')

    def test_analysis_data(self):
        self._run(self.product)
        item = self._item(self.product)
        data = item.get_analysis_data()
        self.assertEqual(data['item']['id'], item.id)
        # Gauss: the bins hold every base period and the curve is centered on the mean
        base = item.history_ids.filtered(lambda h: not h.is_outlier and h.qty_clean)
        self.assertEqual(sum(b['count'] for b in data['gauss']['bins']), len(base))
        peak = max(data['gauss']['curve'], key=lambda p: p['y'])
        self.assertAlmostEqual(peak['x'], item.demand_mean, delta=item.demand_std / 10)
        self.assertAlmostEqual(data['gauss']['moments']['mean'], item.demand_mean, places=2)
        # Demand during the lead time: P(no stockout) at the reorder point = service level of the profile
        lead = data['lead_demand']
        self.assertAlmostEqual(lead['rop'] - lead['mean'], item.safety_stock, places=4)
        self.assertAlmostEqual(lead['service'], self.general.service_level, delta=1.0)
        # Control chart limits and the 13 blocks of the screen
        self.assertAlmostEqual(data['control']['ucl'], item.demand_mean + 3 * item.demand_std, places=4)
        self.assertEqual(len(data['seasonality']['index']), 12)
        self.assertTrue(data['decomposition']['trend'])
        self.assertTrue(data['backtest']['steps'])
        # Monte Carlo: deterministic (seeded) and one row per period of the plan
        mc = data['montecarlo']
        self.assertEqual(len(mc['periods']), self.general.horizon)
        self.assertEqual(mc, item.get_analysis_data()['montecarlo'])
        self.assertTrue(all(p['p10'] <= p['p50'] <= p['p90'] for p in mc['periods']))
        portfolio = self.env['demand.planning.item'].get_portfolio_data()
        self.assertAlmostEqual(portfolio['rows'][-1]['cumulative'], 100.0, places=6)
        self.assertEqual(item.action_open_analysis()['tag'], 'mrp_demand_planning.analysis')

    # ── Observaciones del 30 de noviembre ───────────────────────────────────

    def test_abc_basis_quantity(self):
        self.company.dp_abc_basis = 'qty'
        self.env['demand.planning.segment.history']._segment_company(self.company)
        self.assertEqual(self.product.dp_abc_class, 'A', 'The product sold in the most units is A by quantity')

    def test_special_event(self):
        run1, __ = self._run(self.product)
        item = self._item(self.product)
        std_before = item.demand_std
        next_month = self.first_of_month + relativedelta(months=1)
        self.env['demand.planning.event'].create({
            'name': 'Feria', 'product_id': self.product.id, 'effect_type': 'units', 'effect_qty': 300,
            'date_from': next_month, 'date_to': next_month + relativedelta(months=1, days=-1),
        })
        run2, __ = self._run(self.product)
        line = run2.forecast_ids.filtered(lambda f: f.date == next_month)
        self.assertAlmostEqual(line.qty_event, 300.0)
        self.assertAlmostEqual(line.qty_final, line.qty_statistical + 300.0)
        self.assertEqual(item.demand_std, std_before, 'The event does not change the variability')
        other = run2.forecast_ids.filtered(lambda f: f.date == self.first_of_month)
        self.assertFalse(other.qty_event)

    def _publish_mps(self, products):
        run, __ = self._run(products)
        run.action_approve()
        run.action_publish()
        return run

    def test_mps_rounding_and_late_incoming(self):
        self.product.product_tmpl_id.dp_replenish_multiple = 7
        self._publish_mps(self.product)
        schedule = self._item(self.product).mps_schedule_id
        state = schedule.get_production_schedule_view_state()[0]
        for period in state['forecast_ids']:
            if period['replenish_qty']:
                self.assertAlmostEqual(period['replenish_qty'] % 7, 0.0, places=4)
        incoming_before = state['forecast_ids'][0]['incoming_qty']
        # A confirmed purchase that should have arrived 10 days ago, still on its way
        order = self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_qty': 500, 'price_unit': 10})],
        })
        order.button_confirm()
        order.picking_ids.move_ids.date = fields.Datetime.now() - timedelta(days=10)
        state = schedule.get_production_schedule_view_state()[0]
        self.assertAlmostEqual(state['forecast_ids'][0]['incoming_qty'], incoming_before + 500)
        self._item(self.product)._check_health()
        self.assertIn('atrasadas en camino', self._item(self.product).health_issues)

    def test_mps_manufacturing_orders_in_draft(self):
        self.manufactured.route_ids = [Command.link(self.warehouse.manufacture_pull_id.route_id.id)]
        self._publish_mps(self.manufactured)
        schedule = self._item(self.manufactured).mps_schedule_id
        schedule.action_replenish()
        productions = self.env['mrp.production'].search([('product_id', '=', self.manufactured.id), ('origin', '=', 'MPS')])
        self.assertTrue(productions)
        self.assertEqual(set(productions.mapped('state')), {'draft'})

    def test_mps_forecast_consumption(self):
        self._publish_mps(self.product)
        item = self._item(self.product)
        schedule = item.mps_schedule_id
        date_start, date_stop = self.company._get_date_range()[0]
        # A firm order far above the plan of the month
        self._sell(self.product, 10000, fields.Date.today())
        item._consume_mps_forecast()
        outgoing, done, __, __ = schedule._get_outgoing_qty([(date_start, date_stop)])
        key = ((date_start, date_stop), self.product, self.warehouse)
        forecast = schedule.forecast_ids.filtered(lambda f: date_start <= f.date <= date_stop)
        # sold + the greater of the rest of the plan and the firm orders (here, the firm orders)
        self.assertGreaterEqual(outgoing.get(key, 0.0), 10000)
        self.assertAlmostEqual(sum(forecast.mapped('forecast_qty')), done.get(key, 0.0) + outgoing.get(key, 0.0), delta=1)
        self.assertIn('pedidos', item.mps_consumption)

    def test_simulation_from_plan(self):
        run, __ = self._run(self.manufactured | self.component)
        simulation = self.env['demand.planning.simulation'].create({
            'source': 'plan', 'run_id': run.id, 'warehouse_id': self.warehouse.id, 'months': '3',
            'include_safety_stock': False,
        })
        simulation.action_simulate()
        make = simulation.line_ids.filtered(lambda l: l.product_id == self.manufactured)
        buy = simulation.line_ids.filtered(lambda l: l.product_id == self.component)
        self.assertTrue(make and buy)
        self.assertEqual(set(make.mapped('kind')), {'manufacture'})
        # Three units of fabric per sofa, bought 20 days before the production starts
        self.assertAlmostEqual(sum(buy.mapped('qty_gross')), 3 * sum(make.mapped('qty')), places=2)
        self.assertEqual(buy[0].date_release, buy[0].date_need - timedelta(days=20))
        self.assertFalse(self.env['purchase.order'].search_count([('origin', '=', simulation.name)]),
                         'Simulating creates nothing')
        simulation.action_create_drafts()
        orders = self.env['purchase.order'].search([('origin', '=', simulation.name)])
        self.assertEqual(set(orders.mapped('state')), {'draft'})
        productions = self.env['mrp.production'].search([('origin', '=', simulation.name)])
        self.assertEqual(set(productions.mapped('state')), {'draft'})

    def test_peak_decision_and_order_peak(self):
        self._run(self.product)
        item = self._item(self.product)
        peak = item.peak_ids.filtered(lambda p: p.kind == 'history')[:1]
        peak.action_keep()
        self.assertEqual(peak.history_id.qty_clean, peak.history_id.qty_raw)
        self.assertTrue(peak.history_id.is_manual)

        # A new order ten times the usual demand waits for the planner
        order = self._sell(self.product, item.demand_mean * 10, fields.Date.today())
        order_peak = self.env['demand.planning.peak'].search([('sale_line_id', 'in', order.order_line.ids)])
        self.assertEqual(order_peak.kind, 'order')
        self.assertEqual(order_peak.state, 'pending')

    def test_profile_inheritance(self):
        class_a = self.env.ref('mrp_demand_planning.profile_class_a')
        self.assertIn('service_level', class_a.overridden_fields)
        self.general.write({'service_level': 97.0, 'horizon': 18})
        self.assertEqual(class_a.service_level, 98.0, 'Overridden in the child')
        self.assertEqual(class_a.horizon, 18, 'Inherited from the parent')
        class_a.horizon = 6
        self.assertIn('horizon', class_a.overridden_fields)
        class_a.action_reset_from_parent()
        self.assertEqual(class_a.horizon, 18)
        self.assertEqual(class_a.service_level, 97.0)

    def test_history_import(self):
        new = self.env['product.product'].create({
            'name': 'Producto migrado', 'is_storable': True,
            'seller_ids': [Command.create({'partner_id': self.vendor.id, 'delay': 10})],
        })
        for months_ago in range(1, 25):
            self.env['demand.planning.history.import'].create({
                'product_id': new.id, 'warehouse_id': self.warehouse.id, 'qty': 40,
                'date': self.first_of_month - relativedelta(months=months_ago) + timedelta(days=3),
            })
        run, __ = self._run(new)
        item = self._item(new)
        self.assertAlmostEqual(item.demand_mean, 40.0)
        self.assertAlmostEqual(item.forecast_next, 40.0, delta=1)
        self.assertEqual(sum(item.history_ids.mapped('qty_imported')), 40 * 24)
