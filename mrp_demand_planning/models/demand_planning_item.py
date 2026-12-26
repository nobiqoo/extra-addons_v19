# -*- coding: utf-8 -*-
import logging
import math
import statistics
from collections import defaultdict
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.tools import date_utils, float_round

from ..tools import forecast_engine
from .demand_planning_assignment import LEVELS
from .demand_planning_minmax_change import OVERRIDE_SUMMARY

_logger = logging.getLogger(__name__)

PERIOD_STEP = {'day': {'days': 1}, 'week': {'weeks': 1}, 'month': {'months': 1}}
HEALTH = [('ok', 'Correcto'), ('warning', 'Advertencia'), ('blocking', 'Bloqueante')]


def period_start(date, period):
    return date_utils.start_of(date, period)


def period_range(start, count, period):
    """List of (start, stop) of count periods from start."""
    result = []
    for __ in range(count):
        stop = date_utils.add(start, **PERIOD_STEP[period]) - timedelta(days=1)
        result.append((start, stop))
        start = stop + timedelta(days=1)
    return result


class DemandPlanningItem(models.Model):
    """A product in a warehouse: what the planning decides about it."""
    _name = 'demand.planning.item'
    _description = 'Producto a planear'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'health_sequence desc, abc_class, product_id, warehouse_id'
    _rec_name = 'product_id'
    _check_company_auto = True

    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True, readonly=True)
    product_id = fields.Many2one('product.product', 'Producto', required=True, index=True, readonly=True,
                                 ondelete='cascade')
    product_tmpl_id = fields.Many2one(related='product_id.product_tmpl_id')
    categ_id = fields.Many2one(related='product_id.categ_id', store=True, string='Categoría')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Unidad')
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén', required=True, index=True, readonly=True,
                                   ondelete='cascade')
    abc_class = fields.Selection(related='product_id.dp_abc_class', store=True, string='ABC')
    xyz_class = fields.Selection(related='product_id.dp_xyz_class', store=True, string='XYZ')
    planner_id = fields.Many2one('res.users', 'Planificador', tracking=True,
                                 help='Recibe las alertas de este producto.')

    # ── Perfil efectivo ─────────────────────────────────────────────────────
    profile_id = fields.Many2one('demand.planning.profile', 'Perfil efectivo', readonly=True, index=True)
    assignment_id = fields.Many2one('demand.planning.assignment', 'Asignación', readonly=True)
    profile_origin = fields.Char('Heredado de', readonly=True,
                                 help='Nivel de la asignación de donde sale el perfil.')
    planning_mode = fields.Selection(related='profile_id.planning_mode')

    # ── Patrón y método ─────────────────────────────────────────────────────
    pattern = fields.Selection(forecast_engine.PATTERNS, 'Patrón de demanda', readonly=True)
    adi = fields.Float('Intervalo promedio entre demandas', digits=(16, 2), readonly=True)
    cv2 = fields.Float('CV² del tamaño', digits=(16, 2), readonly=True)
    method_fixed = fields.Selection(
        lambda self: forecast_engine.method_selection(), 'Fijar método', tracking=True,
        help='Si lo fija, se usa este método en lugar de la selección automática del perfil.')
    method_used = fields.Selection(lambda self: forecast_engine.method_selection(), 'Método usado', readonly=True)
    method_reason = fields.Char('Por qué este método', readonly=True)
    ranking = fields.Json('Ranking de métodos', readonly=True)
    ranking_html = fields.Html('Ranking', compute='_compute_ranking_html', sanitize=False)

    # ── Demanda ─────────────────────────────────────────────────────────────
    history_ids = fields.One2many('demand.planning.history', 'item_id', 'Historia')
    peak_ids = fields.One2many('demand.planning.peak', 'item_id', 'Picos')
    peak_pending_count = fields.Integer('Picos por revisar', compute='_compute_peak_pending_count')
    forecast_ids = fields.One2many('demand.planning.forecast', 'item_id', 'Pronósticos')
    last_run_id = fields.Many2one('demand.planning.run', 'Último plan', readonly=True)
    demand_mean = fields.Float('Demanda promedio por periodo', digits='Product Unit', readonly=True,
                               help='Promedio de la demanda depurada de la ventana de historia.')
    demand_std = fields.Float('Desviación de la demanda', digits='Product Unit', readonly=True)
    forecast_next = fields.Float('Pronóstico próximo periodo', digits='Product Unit', readonly=True)
    forecast_total = fields.Float('Pronóstico del horizonte', digits='Product Unit', readonly=True)

    # ── Lead time ───────────────────────────────────────────────────────────
    supply_kind = fields.Selection([('purchase', 'Compra'), ('manufacture', 'Fabricación')], 'Abastecimiento',
                                   readonly=True)
    vendor_id = fields.Many2one('res.partner', 'Proveedor principal', readonly=True)
    leadtime_id = fields.Many2one('demand.planning.leadtime', 'Lead time medido', readonly=True)
    lt_theoretical = fields.Float('Lead time teórico (días)', digits=(16, 1), readonly=True)
    lt_real_mean = fields.Float('Lead time real promedio (días)', digits=(16, 1), readonly=True)
    lt_real_std = fields.Float('Desviación del lead time (días)', digits=(16, 1), readonly=True)
    lt_used = fields.Float('Lead time usado (días)', digits=(16, 1), readonly=True)
    lt_cumulative = fields.Float('Lead time acumulado (días)', digits=(16, 1), readonly=True,
                                 help='Fabricación más el componente comprado más lento (un nivel de la lista de materiales).')
    lt_alert = fields.Boolean(related='leadtime_id.alert', string='Alerta de lead time')

    # ── Parámetros de reabastecimiento ──────────────────────────────────────
    safety_stock = fields.Float('Stock de seguridad', digits='Product Unit', readonly=True)
    reorder_point = fields.Float('Punto de reorden', digits='Product Unit', readonly=True)
    lot_size = fields.Float('Tamaño de lote', digits='Product Unit', readonly=True)
    min_qty = fields.Float('Mínimo', digits='Product Unit', readonly=True)
    max_qty = fields.Float('Máximo', digits='Product Unit', readonly=True)
    calculation = fields.Text('Cálculo', readonly=True, help='Fórmulas y datos de entrada de cada cifra.')
    qty_available = fields.Float('A la mano', compute='_compute_stock', digits='Product Unit')
    coverage_days = fields.Float('Cobertura (días)', compute='_compute_stock', digits=(16, 1))

    # ── Salud de datos ──────────────────────────────────────────────────────
    health_state = fields.Selection(HEALTH, 'Salud de datos', readonly=True, default='ok', index=True)
    health_sequence = fields.Integer(compute='_compute_health_sequence', store=True)
    health_issues = fields.Text('Problemas de datos', readonly=True)

    demand_lt_forecast = fields.Float(
        'Demanda pronosticada en el lead time', digits='Product Unit', readonly=True,
        help='Suma del pronóstico desde hoy hasta que llegaría un pedido lanzado hoy. Es la base del mínimo dinámico.')
    minmax_calculation = fields.Text('Cálculo del mín/máx', readonly=True)
    published_run_id = fields.Many2one('demand.planning.run', 'Plan publicado', readonly=True,
                                       help='Último plan publicado para este producto: el recálculo diario del mín/máx usa su pronóstico.')
    mps_consumption = fields.Text('Consumo del pronóstico en el MPS', readonly=True)
    minmax_change_ids = fields.One2many('demand.planning.minmax.change', 'item_id', 'Cambios de mín/máx')
    mps_schedule_id = fields.Many2one('mrp.production.schedule', 'Plan maestro', readonly=True)
    orderpoint_id = fields.Many2one('stock.warehouse.orderpoint', 'Regla de reabastecimiento', readonly=True)
    published_on = fields.Datetime('Publicado el', readonly=True)

    _product_warehouse_uniq = models.Constraint(
        'UNIQUE(product_id, warehouse_id)', 'El producto ya está en la planeación de ese almacén.')

    @api.depends('health_state')
    def _compute_health_sequence(self):
        order = {'ok': 0, 'warning': 1, 'blocking': 2}
        for item in self:
            item.health_sequence = order.get(item.health_state, 0)

    def _compute_peak_pending_count(self):
        counts = dict(self.env['demand.planning.peak']._read_group(
            [('item_id', 'in', self.ids), ('state', '=', 'pending')], ['item_id'], ['__count']))
        for item in self:
            item.peak_pending_count = counts.get(item, 0)

    def _compute_stock(self):
        for item in self:
            qty = item.product_id.with_context(warehouse_id=item.warehouse_id.id).qty_available
            item.qty_available = qty
            daily = item.demand_mean / item.profile_id.period_days if item.profile_id and item.demand_mean else 0.0
            item.coverage_days = qty / daily if daily else 0.0

    @api.depends('ranking', 'method_used')
    def _compute_ranking_html(self):
        for item in self:
            if not item.ranking:
                item.ranking_html = False
                continue
            rows = Markup('').join(
                Markup('<tr class="%s"><td>%s</td><td class="text-end">%s</td><td class="text-end">%s</td>'
                       '<td class="text-end">%s</td><td class="text-end">%s</td></tr>') % (
                    'table-success fw-bold' if row['code'] == item.method_used else '',
                    escape(row['label']), '%.1f' % row['wape'], '%.1f' % row['mape'],
                    '%.2f' % row['mae'], '%.1f' % row['bias'])
                for row in item.ranking)
            item.ranking_html = Markup(
                '<table class="table table-sm o_list_table"><thead><tr><th>Método</th><th class="text-end">WAPE %%</th>'
                '<th class="text-end">MAPE %%</th><th class="text-end">MAE</th><th class="text-end">Sesgo %%</th>'
                '</tr></thead><tbody>%s</tbody></table>') % rows

    # ── Universo de productos ───────────────────────────────────────────────

    @api.model
    def _sync_items(self, company, warehouses, product_domain=None):
        """Create the missing items and refresh the effective profile of all of them."""
        domain = [('is_storable', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)]
        products = self.env['product.product'].search(domain + (product_domain or []))
        existing = {(i.product_id.id, i.warehouse_id.id): i for i in self.with_context(active_test=False).search([
            ('company_id', '=', company.id), ('warehouse_id', 'in', warehouses.ids),
            ('product_id', 'in', products.ids)])}
        resolved = self.env['demand.planning.assignment']._resolve(products, warehouses, company)
        labels = {code: label for code, label, __ in LEVELS}
        to_create = []
        items = self.browse()
        for (product_id, warehouse_id), assignment in resolved.items():
            vals = {
                'profile_id': assignment.profile_id.id,
                'assignment_id': assignment.id,
                'profile_origin': assignment and '%s: %s' % (labels[assignment.level], assignment.display_name),
            }
            item = existing.get((product_id, warehouse_id))
            if item:
                if any(item[k].id != v for k, v in vals.items() if k != 'profile_origin') or not item.active:
                    item.write(dict(vals, active=True))
                items |= item
            else:
                to_create.append(dict(vals, company_id=company.id, product_id=product_id, warehouse_id=warehouse_id))
        return items | self.create(to_create)

    # ── Historia ────────────────────────────────────────────────────────────

    def _history_window(self):
        profile = self.profile_id
        current = period_start(fields.Date.context_today(self), profile.period)
        start = date_utils.subtract(current, **{k: v * profile.history_periods for k, v in PERIOD_STEP[profile.period].items()})
        return period_range(start, profile.history_periods, profile.period)

    def _build_history(self):
        """Rebuild the history of the items, keeping the manual adjustments."""
        groups = defaultdict(lambda: self.browse())
        for item in self.filtered('profile_id'):
            profile = item.profile_id
            groups[(item.company_id, profile.history_source, profile.date_base, profile.period,
                    profile.history_periods, profile.subtract_returns, profile.estimate_lost_sales)] |= item
        for key, items in groups.items():
            items._build_history_group(*key)

    def _build_history_group(self, company, source, date_base, period, history_periods, subtract_returns,
                             estimate_lost_sales):
        window = self[:1]._history_window()
        date_from, date_to = window[0][0], window[-1][1]
        product_ids = tuple(self.product_id.ids)
        warehouse_ids = tuple(self.warehouse_id.ids)
        default_warehouse = self.env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        demand = defaultdict(float)
        returns = defaultdict(float)
        values = defaultdict(float)
        imported = defaultdict(float)
        params = {'period': period, 'company': company.id, 'products': product_ids, 'date_from': date_from,
                  'date_to': date_to + timedelta(days=1), 'warehouse': default_warehouse.id}
        cr = self.env.cr
        if source == 'sale':
            date_expr = 'so.date_order' if date_base == 'order' else 'COALESCE(so.commitment_date, so.date_order)'
            cr.execute(f"""
                SELECT l.product_id, so.warehouse_id, date_trunc(%(period)s, {date_expr})::date,
                       SUM(l.product_uom_qty * u.factor / u2.factor),
                       SUM(l.price_subtotal / COALESCE(NULLIF(so.currency_rate, 0), 1))
                  FROM sale_order_line l
                  JOIN sale_order so ON so.id = l.order_id
                  JOIN product_product pp ON pp.id = l.product_id
                  JOIN product_template pt ON pt.id = pp.product_tmpl_id
                  JOIN uom_uom u ON u.id = l.product_uom_id
                  JOIN uom_uom u2 ON u2.id = pt.uom_id
                 WHERE so.state = 'sale' AND so.company_id = %(company)s AND l.product_id IN %(products)s
                   AND {date_expr} >= %(date_from)s AND {date_expr} < %(date_to)s
                 GROUP BY 1, 2, 3
            """, params)
            for product_id, warehouse_id, date, qty, value in cr.fetchall():
                demand[(product_id, warehouse_id, date)] += qty or 0.0
                values[(product_id, warehouse_id, date)] += value or 0.0
        elif source == 'invoice':
            cr.execute("""
                SELECT aml.product_id, COALESCE(wh.warehouse_id, %(warehouse)s),
                       date_trunc(%(period)s, am.invoice_date)::date, am.move_type,
                       SUM(aml.quantity * COALESCE(u.factor, 1) / COALESCE(NULLIF(u2.factor, 0), 1)),
                       SUM(-aml.balance)
                  FROM account_move_line aml
                  JOIN account_move am ON am.id = aml.move_id
                  JOIN product_product pp ON pp.id = aml.product_id
                  JOIN product_template pt ON pt.id = pp.product_tmpl_id
                  LEFT JOIN uom_uom u ON u.id = aml.product_uom_id
                  JOIN uom_uom u2 ON u2.id = pt.uom_id
                  LEFT JOIN LATERAL (
                      SELECT so.warehouse_id
                        FROM sale_order_line_invoice_rel rel
                        JOIN sale_order_line sol ON sol.id = rel.order_line_id
                        JOIN sale_order so ON so.id = sol.order_id
                       WHERE rel.invoice_line_id = aml.id
                       LIMIT 1
                  ) wh ON TRUE
                 WHERE am.state = 'posted' AND am.move_type IN ('out_invoice', 'out_refund')
                   AND am.company_id = %(company)s AND aml.product_id IN %(products)s
                   AND aml.display_type = 'product'
                   AND am.invoice_date >= %(date_from)s AND am.invoice_date < %(date_to)s
                 GROUP BY 1, 2, 3, 4
            """, params)
            for product_id, warehouse_id, date, move_type, qty, value in cr.fetchall():
                key = (product_id, warehouse_id, date)
                if move_type == 'out_refund':
                    returns[key] += qty or 0.0
                else:
                    demand[key] += qty or 0.0
                values[key] += value or 0.0
        else:
            cr.execute("""
                SELECT sm.product_id, src.warehouse_id, date_trunc(%(period)s, sm.date)::date, SUM(sm.product_qty)
                  FROM stock_move sm
                  JOIN stock_location src ON src.id = sm.location_id
                  JOIN stock_location dest ON dest.id = sm.location_dest_id
                 WHERE sm.state = 'done' AND sm.company_id = %(company)s AND sm.product_id IN %(products)s
                   AND src.usage = 'internal' AND dest.usage = 'customer'
                   AND sm.date >= %(date_from)s AND sm.date < %(date_to)s
                 GROUP BY 1, 2, 3
            """, params)
            for product_id, warehouse_id, date, qty in cr.fetchall():
                demand[(product_id, warehouse_id, date)] += qty or 0.0
        if subtract_returns and source in ('sale', 'delivery'):
            cr.execute("""
                SELECT sm.product_id, dest.warehouse_id, date_trunc(%(period)s, sm.date)::date, SUM(sm.product_qty)
                  FROM stock_move sm
                  JOIN stock_location src ON src.id = sm.location_id
                  JOIN stock_location dest ON dest.id = sm.location_dest_id
                 WHERE sm.state = 'done' AND sm.company_id = %(company)s AND sm.product_id IN %(products)s
                   AND src.usage = 'customer' AND dest.usage = 'internal'
                   AND sm.date >= %(date_from)s AND sm.date < %(date_to)s
                 GROUP BY 1, 2, 3
            """, params)
            for product_id, warehouse_id, date, qty in cr.fetchall():
                returns[(product_id, warehouse_id, date)] += qty or 0.0
        for product, warehouse, date, qty, value in self.env['demand.planning.history.import']._read_group(
                [('company_id', '=', company.id), ('product_id', 'in', product_ids),
                 ('warehouse_id', 'in', warehouse_ids), ('date', '>=', date_from), ('date', '<=', date_to)],
                ['product_id', 'warehouse_id', 'date:%s' % period], ['qty:sum', 'value:sum']):
            key = (product.id, warehouse.id, period_start(date, period))
            imported[key] += qty
            values[key] += value or qty * product.with_company(company).standard_price
        stockouts = self._stockout_days(window, period) if estimate_lost_sales else {}

        existing = defaultdict(dict)
        for history in self.env['demand.planning.history'].search([('item_id', 'in', self.ids)]):
            existing[history.item_id.id][history.date] = history
        to_create = []
        for item in self:
            rows = []
            for start, stop in window:
                key = (item.product_id.id, item.warehouse_id.id, start)
                rows.append({
                    'date': start,
                    'source': source,
                    'qty_source': demand.get(key, 0.0),
                    'qty_imported': imported.get(key, 0.0),
                    'qty_returns': returns.get(key, 0.0) if subtract_returns else 0.0,
                    'stockout_days': stockouts.get(item.id, {}).get(start, 0),
                    'value': values.get(key, 0.0),
                })
            # Lost sales: daily rate of the days with stock, on the days without it
            item_stockouts = stockouts.get(item.id)
            if item_stockouts:
                sold = sum(r['qty_source'] + r['qty_imported'] - r['qty_returns'] for r in rows)
                total_days = sum((stop - start).days + 1 for start, stop in window)
                available_days = total_days - sum(r['stockout_days'] for r in rows)
                daily = sold / available_days if available_days > 0 else 0.0
                for row in rows:
                    row['qty_lost'] = daily * row['stockout_days']
            for row in rows:
                row['qty_raw'] = max(row['qty_source'] + row['qty_imported'] - row['qty_returns']
                                     + row.get('qty_lost', 0.0), 0.0)
                row.setdefault('qty_lost', 0.0)
                history = existing[item.id].pop(row['date'], None)
                if history:
                    if not history.is_manual:
                        row['qty_clean'] = row['qty_raw']
                    history.write(row)
                else:
                    to_create.append(dict(row, item_id=item.id, qty_clean=row['qty_raw']))
            # Periods that left the window
            old = self.env['demand.planning.history'].concat(*existing[item.id].values())
            old.filtered(lambda h: not h.is_manual).unlink()
        self.env['demand.planning.history'].create(to_create)

    def _stockout_days(self, window, period):
        """Days with no stock in the warehouse, per item and period.

        The daily stock is rebuilt backwards from the current one with the done moves.
        Only the days after the first reception count: before it the product did not exist.
        """
        date_from = window[0][0]
        result = {}
        for item in self:
            locations = self.env['stock.location'].search([
                ('warehouse_id', '=', item.warehouse_id.id), ('usage', '=', 'internal')])
            if not locations:
                continue
            self.env.cr.execute("""
                SELECT sm.date::date,
                       SUM(CASE WHEN sm.location_dest_id IN %(locs)s THEN sm.product_qty ELSE 0 END)
                     - SUM(CASE WHEN sm.location_id IN %(locs)s THEN sm.product_qty ELSE 0 END)
                  FROM stock_move sm
                 WHERE sm.state = 'done' AND sm.product_id = %(product)s
                   AND (sm.location_id IN %(locs)s) <> (sm.location_dest_id IN %(locs)s)
                   AND sm.date >= %(date_from)s
                 GROUP BY 1
            """, {'locs': tuple(locations.ids), 'product': item.product_id.id, 'date_from': date_from})
            net = dict(self.env.cr.fetchall())
            if not net:
                continue
            self.env.cr.execute("""
                SELECT MIN(sm.date)::date FROM stock_move sm
                 WHERE sm.state = 'done' AND sm.product_id = %s AND sm.location_dest_id IN %s
            """, [item.product_id.id, tuple(locations.ids)])
            first_in = self.env.cr.fetchone()[0]
            if not first_in:
                continue
            stock = item.product_id.with_context(location=locations.ids).qty_available
            day = fields.Date.context_today(self)
            days = defaultdict(int)
            while day >= max(date_from, first_in):
                # stock is the quantity at the end of `day`
                if stock <= 0:
                    days[period_start(day, period)] += 1
                stock -= net.get(day, 0.0)
                day -= timedelta(days=1)
            result[item.id] = days
        return result

    def _clean_history(self):
        """Apply the accepted order peaks and the outlier treatment of the profile."""
        Peak = self.env['demand.planning.peak']
        for item in self.filtered('profile_id'):
            profile = item.profile_id
            histories = item.history_ids.sorted('date')
            if not histories:
                continue
            order_adjust = defaultdict(float)
            for peak in item.peak_ids.filtered(lambda p: p.kind == 'order' and p.state in ('accepted', 'edited')):
                order_adjust[period_start(peak.date, profile.period)] += max(peak.qty - peak.proposed_qty, 0.0)
            series = [max(h.qty_raw - order_adjust.get(h.date, 0.0), 0.0) for h in histories]
            # Periods before the first demand are not zeros: the product did not exist yet
            first = next((i for i, value in enumerate(series) if value), len(series))
            flagged, limit = forecast_engine.detect_outliers(
                series[first:], profile.outlier_method, profile.outlier_threshold, profile.level_shift_periods)
            flagged = [index + first for index in flagged]
            base = [v for i, v in enumerate(series) if i >= first and i not in flagged]
            expected = statistics.mean(base) if base else 0.0
            pending = {p.history_id.id: p for p in item.peak_ids.filtered(lambda p: p.kind == 'history')}
            recent = histories[-2:].ids
            new_peaks = []
            for index, history in enumerate(histories):
                is_outlier = index in flagged
                if history.is_manual:
                    history.is_outlier = is_outlier
                    continue
                treated = series[index]
                treatment = 'manual' if order_adjust.get(history.date) else False
                if is_outlier:
                    treated = forecast_engine.treat_value(series, index, profile.outlier_treatment, limit)
                    treatment = profile.outlier_treatment
                history.write({'qty_clean': treated, 'is_outlier': is_outlier, 'treatment': treatment})
                peak = pending.pop(history.id, None)
                if is_outlier and not peak:
                    proposed = treated if profile.outlier_treatment != 'keep' else min(series[index], limit)
                    new_peaks.append({
                        'kind': 'history', 'item_id': item.id, 'history_id': history.id, 'date': history.date,
                        'qty': history.qty_raw, 'expected_qty': expected, 'limit_qty': limit,
                        'proposed_qty': proposed, 'notify': history.id in recent,
                    })
                elif peak and not is_outlier and peak.state == 'pending':
                    peak.unlink()
            notify = [vals.pop('notify') for vals in new_peaks]
            peaks = Peak.create(new_peaks)
            peaks.filtered(lambda p, n=dict(zip(peaks.ids, notify)): n[p.id])._notify_planner()
            item.demand_mean = expected
            item.demand_std = statistics.pstdev(base) if len(base) > 1 else 0.0

    # ── Pronóstico ──────────────────────────────────────────────────────────

    def _compute_forecast(self, run):
        Forecast = self.env['demand.planning.forecast']
        vals_list = []
        for item in self.filtered('profile_id'):
            profile = item.profile_id
            histories = item.history_ids.sorted('date')
            series = histories.mapped('qty_clean')
            # Leading periods before the first sale are not demand: the product did not exist
            while series and not series[0]:
                series.pop(0)
            pattern, adi, cv2 = forecast_engine.classify_pattern(series)
            season = profile.season_length
            ranking = []
            if pattern == forecast_engine.NO_HISTORY:
                method, reason, forecast = False, _('Sin historia: use analogía o pronóstico manual.'), [0.0] * profile.horizon
            else:
                # The ranking is computed even with a fixed method, to compare it with the others
                best = 'moving_average'
                if len(series) > profile.validation_periods + 2:
                    best, ranking = forecast_engine.select_method(
                        series, profile.horizon, season, profile.validation_periods, profile.error_metric)
                fixed = item.method_fixed or (profile.method if profile.method != 'auto' else False)
                if fixed and len(series) < forecast_engine.METHODS[fixed].min_periods:
                    method = 'moving_average'
                    reason = _('%s necesita más historia: se usó promedio móvil.', forecast_engine.METHODS[fixed].label)
                elif fixed:
                    method = fixed
                    reason = _('Fijado en el producto.') if item.method_fixed else _('Fijado en el perfil.')
                else:
                    method = best or 'moving_average'
                    reason = (_('Menor error (%(metric)s) en los últimos %(n)s periodos entre %(count)s métodos para demanda %(pattern)s.',
                                metric=profile.error_metric.upper(), n=profile.validation_periods,
                                count=len(ranking), pattern=dict(forecast_engine.PATTERNS)[pattern].lower())
                              if ranking else _('Poca historia: promedio móvil.'))
                forecast = forecast_engine.run_method(method, series, profile.horizon, season)
            low, high = (forecast_engine.forecast_interval(series, forecast, method, season, profile.interval_level / 100)
                         if method else (forecast, forecast))
            start = period_start(fields.Date.context_today(self), profile.period)
            rounding = item.uom_id.rounding
            events = self.env['demand.planning.event']._for_item(item)
            for (date_start, date_stop), qty, qty_low, qty_high in zip(
                    period_range(start, profile.horizon, profile.period), forecast, low, high):
                qty = float_round(qty, precision_rounding=rounding)
                # Special events add to the plan of their period, not to the variability
                event_qty = float_round(events._qty_between(date_start, date_stop, qty), precision_rounding=rounding)
                vals_list.append({
                    'run_id': run.id, 'item_id': item.id, 'date': date_start, 'date_stop': date_stop,
                    'method': method, 'qty_statistical': qty, 'qty_event': event_qty, 'qty_final': qty + event_qty,
                    'qty_low': float_round(qty_low + event_qty, precision_rounding=rounding),
                    'qty_high': float_round(qty_high + event_qty, precision_rounding=rounding),
                })
            item.write({
                'pattern': pattern, 'adi': adi, 'cv2': cv2, 'method_used': method, 'method_reason': reason,
                'ranking': ranking, 'last_run_id': run.id,
                'forecast_next': forecast[0] if forecast else 0.0, 'forecast_total': sum(forecast),
            })
        Forecast.search([('run_id', '=', run.id), ('item_id', 'in', self.ids)]).unlink()
        Forecast.create(vals_list)

    # ── Lead time, stock de seguridad y lote ────────────────────────────────

    def _compute_parameters(self):
        Leadtime = self.env['demand.planning.leadtime']
        for item in self.filtered('profile_id'):
            item = item.with_company(item.company_id)
            profile = item.profile_id
            product = item.product_id
            bom = self.env['mrp.bom']._bom_find(product, company_id=item.company_id.id, bom_type='normal').get(product)
            kind = 'manufacture' if bom else 'purchase'
            vendor = product.seller_ids.filtered(lambda s, p=product: not s.product_id or s.product_id == p)[:1].partner_id
            domain = [('company_id', '=', item.company_id.id), ('kind', '=', kind), ('product_id', '=', product.id)]
            if kind == 'purchase' and vendor:
                domain.append(('partner_id', '=', vendor.id))
            measured = Leadtime.search(domain, order='count desc', limit=1)
            theoretical = Leadtime._theoretical_days(product, kind, vendor.id or None)
            if measured and profile.lead_time_source == 'real_mean':
                lt_used, lt_label = measured.mean_days, _('real promedio')
            elif measured and profile.lead_time_source == 'real_percentile':
                lt_used = forecast_engine.percentile(measured.samples or [], profile.lead_time_percentile)
                lt_label = _('real P%s', int(profile.lead_time_percentile))
            else:
                lt_used, lt_label = theoretical, _('teórico')
            lt_std = measured.std_days if measured else 0.0
            cumulative = lt_used
            if bom:
                components = max((Leadtime._theoretical_days(line.product_id.with_company(item.company_id), 'purchase')
                                  for line in bom.bom_line_ids), default=0.0)
                cumulative += components

            period_days = profile.period_days
            d, sigma_d = item.demand_mean, item.demand_std
            lt_periods, sigma_lt = lt_used / period_days, lt_std / period_days
            if profile.safety_stock_method == 'service':
                ss = forecast_engine.safety_stock(profile.service_level, d, sigma_d, lt_periods, sigma_lt)
                ss_text = _(
                    'SS = Z · √(LT · σd² + d² · σLT²) = %(z).2f · √(%(lt).2f · %(sd).2f² + %(d).2f² · %(slt).2f²) = %(ss).2f\n'
                    '  Z = %(z).2f (nivel de servicio %(service)s %%), d = %(d).2f y σd = %(sd).2f por periodo '
                    '(demanda base depurada), LT = %(lt).2f periodos (%(days).1f días, %(label)s), σLT = %(slt).2f periodos.',
                    z=forecast_engine.service_z(profile.service_level), lt=lt_periods, sd=sigma_d, d=d, slt=sigma_lt,
                    ss=ss, service=profile.service_level, days=lt_used, label=lt_label)
            elif profile.safety_stock_method == 'days':
                ss = d / period_days * profile.safety_stock_days
                ss_text = _('SS = demanda diaria %(daily).2f × %(days)s días = %(ss).2f',
                            daily=d / period_days, days=profile.safety_stock_days, ss=ss)
            else:
                ss = profile.safety_stock_fixed
                ss_text = _('SS fijo del perfil = %.2f', ss)
            demand_lt = d * lt_periods
            rop = demand_lt + ss
            annual = d * 365 / period_days
            if profile.lot_policy == 'fixed':
                lot, lot_text = profile.lot_qty, _('Lote fijo del perfil = %.2f', profile.lot_qty)
            elif profile.lot_policy == 'periods':
                lot = d * profile.lot_periods
                lot_text = _('Lote = d × %(n)s periodos = %(lot).2f', n=profile.lot_periods, lot=lot)
            elif profile.lot_policy == 'eoq':
                holding = product.standard_price * profile.holding_cost_percent / 100
                lot = forecast_engine.economic_order_quantity(annual, profile.order_cost, holding)
                lot_text = _('EOQ = √(2 · D · S / H) = √(2 · %(D).0f · %(S).2f / %(H).2f) = %(lot).2f',
                             D=annual, S=profile.order_cost, H=holding, lot=lot)
            else:
                lot, lot_text = 0.0, _('Lote a lote: se pide exactamente lo que falta.')
            lot = max(lot, profile.lot_min)
            rounding = item.uom_id.rounding
            ss, rop, lot = (float_round(v, precision_rounding=rounding, rounding_method='UP') for v in (ss, rop, lot))
            max_qty = rop + (lot or d)
            calculation = '\n'.join([
                _('Abastecimiento: %(kind)s. Lead time usado %(lt).1f días (%(label)s); teórico %(theo).1f; '
                  'real %(real)s. Acumulado %(cum).1f días.',
                  kind=dict(self._fields['supply_kind'].selection)[kind], lt=lt_used, label=lt_label,
                  theo=theoretical, cum=cumulative,
                  real=_('%(mean).1f ± %(std).1f en %(n)s mediciones', mean=measured.mean_days, std=measured.std_days,
                         n=measured.count) if measured else _('sin mediciones')),
                ss_text,
                _('Punto de reorden = d × LT + SS = %(d).2f × %(lt).2f + %(ss).2f = %(rop).2f',
                  d=d, lt=lt_periods, ss=ss, rop=rop),
                lot_text,
                _('Con la demanda promedio: mínimo = punto de reorden = %(rop).2f; máximo = mínimo + lote (o un periodo '
                  'de demanda) = %(max).2f', rop=rop, max=max_qty),
            ])
            item.write({
                'supply_kind': kind, 'vendor_id': vendor.id, 'leadtime_id': measured.id,
                'lt_theoretical': theoretical, 'lt_real_mean': measured.mean_days if measured else 0.0,
                'lt_real_std': lt_std, 'lt_used': lt_used, 'lt_cumulative': cumulative,
                'safety_stock': ss, 'reorder_point': rop, 'lot_size': lot, 'min_qty': rop, 'max_qty': max_qty,
                'calculation': calculation, 'demand_lt_forecast': demand_lt, 'minmax_calculation': False,
            })
            if profile.orderpoint_basis == 'forecast':
                lines = item.forecast_ids.filtered(lambda f, r=item.last_run_id: f.run_id == r)
                if lines:
                    dynamic = item._dynamic_min_max(lines)
                    item.write({'min_qty': dynamic['min'], 'max_qty': dynamic['max'], 'lot_size': dynamic['lot'],
                                'demand_lt_forecast': dynamic['demand_lt'], 'minmax_calculation': dynamic['text']})

    def _forecast_between(self, lines, date_from, date_to):
        """Forecast quantity between two dates (date_to excluded), prorated by days. Beyond the
        horizon of the plan, the average demand per day is used."""
        self.ensure_one()
        total, covered_until = 0.0, date_from
        for line in lines.sorted('date'):
            start, stop = max(line.date, date_from), min(line.date_stop + timedelta(days=1), date_to)
            if stop <= start:
                continue
            length = (line.date_stop - line.date).days + 1
            total += line.qty_final * (stop - start).days / length
            covered_until = max(covered_until, stop)
        if covered_until < date_to:
            total += self.demand_mean / self.profile_id.period_days * (date_to - covered_until).days
        return total

    def _dynamic_min_max(self, lines, today=None):
        """Min/max that follow the forecast: the minimum covers the forecast demand of the
        lead time plus the safety stock; the maximum adds the lot."""
        self.ensure_one()
        profile = self.profile_id
        today = today or fields.Date.context_today(self)
        lead_days = max(int(math.ceil(self.lt_used)), 0)
        arrival = today + timedelta(days=lead_days)
        demand_lt = self._forecast_between(lines, today, arrival)
        if profile.lot_policy in ('periods', 'lot_for_lot'):
            periods = profile.lot_periods if profile.lot_policy == 'periods' else 1
            cover_days = int(round(profile.period_days * max(periods, 1)))
            lot = self._forecast_between(lines, arrival, arrival + timedelta(days=cover_days))
            lot_text = _('Lote = pronóstico de %(n)s periodo(s) después de la llegada = %(lot).2f', n=periods, lot=lot)
        else:
            lot = self.lot_size
            lot_text = _('Lote del perfil = %.2f', lot)
        lot = max(lot, profile.lot_min)
        multiple = self.product_id.product_tmpl_id.dp_replenish_multiple
        if lot > 0 and multiple > 0:
            lot = math.ceil(round(lot / multiple, 6)) * multiple
        rounding = self.uom_id.rounding
        demand_lt = float_round(demand_lt, precision_rounding=rounding)
        min_qty = float_round(demand_lt + self.safety_stock, precision_rounding=rounding, rounding_method='UP')
        max_qty = float_round(min_qty + lot, precision_rounding=rounding, rounding_method='UP')
        text = '\n'.join([
            _('Mín/máx dinámico con el pronóstico (calculado el %s):', today),
            _('Demanda pronosticada del %(start)s al %(end)s (lead time de %(days)s días) = %(qty).2f',
              start=today, end=arrival, days=lead_days, qty=demand_lt),
            _('Mínimo = demanda en el lead time + stock de seguridad = %(d).2f + %(ss).2f = %(min).2f',
              d=demand_lt, ss=self.safety_stock, min=min_qty),
            lot_text,
            _('Máximo = mínimo + lote = %(max).2f', max=max_qty),
            _('Con la demanda promedio el mínimo sería %(rop).2f.', rop=self.reorder_point),
        ])
        return {'min': min_qty, 'max': max_qty, 'demand_lt': demand_lt, 'lot': lot, 'text': text}

    # ── Salud de datos maestros ─────────────────────────────────────────────

    def _check_health(self):
        for item in self:
            item = item.with_company(item.company_id)
            blocking, warnings = [], []
            product = item.product_id
            if not item.profile_id:
                blocking.append(_('Sin perfil de planeación efectivo: no se planea.'))
            else:
                if item.supply_kind == 'purchase' and not product.seller_ids:
                    blocking.append(_('Se compra pero no tiene proveedor ni lista de materiales.'))
                if not item.lt_used:
                    blocking.append(_('Lead time en cero: sin plazo de proveedor/lista de materiales ni mediciones.'))
                late = self.env['mrp.production.schedule'].new({
                    'product_id': product.id, 'warehouse_id': item.warehouse_id.id})._dp_late_incoming_moves()
                if late:
                    warnings.append(_('%(qty)s %(uom)s atrasadas en camino (%(docs)s): no se deben volver a pedir; '
                                      'reprograme la fecha con el proveedor o la planta.',
                                      qty=round(sum(late.mapped('product_qty')), 2), uom=item.uom_id.name,
                                      docs=', '.join(sorted(set(late.mapped('reference')) - {False}))[:120]))
                if item.leadtime_id.alert:
                    warnings.append(_('El lead time real (%(real).1f días) se aleja %(dev).0f %% del teórico (%(theo).1f días).',
                                      real=item.lt_real_mean, dev=item.leadtime_id.deviation_percent,
                                      theo=item.lt_theoretical))
                if item.profile_id.lot_policy == 'fixed' and not item.profile_id.lot_qty:
                    blocking.append(_('Política de lote fijo sin cantidad en el perfil.'))
                if item.profile_id.lot_policy == 'eoq' and (not product.standard_price or not item.profile_id.order_cost):
                    warnings.append(_('EOQ sin costo del producto o sin costo de pedido: el lote queda en cero.'))
                if item.pattern == forecast_engine.NO_HISTORY and not self.env['mrp.bom.line'].search_count(
                        [('product_id', '=', product.id)], limit=1):
                    # A component without sales gets its demand from the MPS of the finished product
                    warnings.append(_('Sin historia de demanda.'))
                if item.profile_id.planning_mode == 'mps':
                    orderpoints = self.env['stock.warehouse.orderpoint'].search_count([
                        ('product_id', '=', product.id), ('warehouse_id', '=', item.warehouse_id.id),
                        ('trigger', '=', 'auto'), ('id', '!=', item.orderpoint_id.id)])
                    if orderpoints:
                        warnings.append(_('Se planea por MPS pero tiene reglas de reabastecimiento automáticas: '
                                          'combinarlos genera órdenes innecesarias.'))
                elif item.profile_id.planning_mode == 'orderpoint':
                    if self.env['mrp.production.schedule'].search_count([
                            ('product_id', '=', product.id), ('warehouse_id', '=', item.warehouse_id.id),
                            ('replenish_trigger', '!=', 'never'), ('is_indirect', '=', False)]):
                        warnings.append(_('Se planea por reglas mín/máx pero está en el MPS: combinarlos genera '
                                          'órdenes innecesarias.'))
            state = 'blocking' if blocking else 'warning' if warnings else 'ok'
            item.write({'health_state': state, 'health_issues': '\n'.join(blocking + warnings) or False})

    # ── Publicación ─────────────────────────────────────────────────────────

    def _publish(self, run):
        # MPS first: it adds the components that must not get a min/max rule
        for item in self.filtered('profile_id').sorted(lambda i: i.profile_id.planning_mode != 'mps'):
            lines = run.forecast_ids.filtered(lambda f, i=item: f.item_id == i)
            if item.profile_id.planning_mode == 'mps':
                item._publish_mps(lines)
                item.published_run_id = run
                item._consume_mps_forecast()
            elif item.profile_id.planning_mode == 'orderpoint':
                item._publish_orderpoint(lines)
            item.write({'published_on': fields.Datetime.now(), 'published_run_id': run.id})

    def _publish_mps(self, lines):
        """Write the forecast in the native MPS. Idempotent: publishing again updates."""
        self.ensure_one()
        Schedule = self.env['mrp.production.schedule']
        schedule = self.mps_schedule_id or Schedule.search([
            ('product_id', '=', self.product_id.id), ('warehouse_id', '=', self.warehouse_id.id),
            ('company_id', '=', self.company_id.id)], limit=1)
        values = {
            'forecast_target_qty': self.safety_stock,
            'min_to_replenish_qty': self.lot_size,
            'replenish_trigger': 'automated' if self.profile_id.auto_replenish else 'manual',
        }
        if schedule:
            schedule.write(values)
        else:
            schedule = Schedule.create(dict(values, product_id=self.product_id.id, warehouse_id=self.warehouse_id.id,
                                            company_id=self.company_id.id))
        self.mps_schedule_id = schedule
        self._ensure_component_schedules(self.product_id, Schedule)
        today = fields.Date.context_today(self)
        frozen = self.profile_id.frozen_periods
        Forecast = self.env['mrp.product.forecast']
        lines = lines.with_context(demand_planning_system=True)
        for index, line in enumerate(lines.sorted('date')):
            if line.date_stop < today:
                continue
            existing = schedule.forecast_ids.filtered(lambda f, l=line: l.date <= f.date <= l.date_stop)
            if index < frozen and any(existing.mapped('procurement_launched')):
                continue
            ours = existing.filtered('demand_planning_forecast_id')
            (existing - ours[:1]).filtered('forecast_qty').write({'forecast_qty': 0.0})
            if ours:
                ours[:1].write({'forecast_qty': line.qty_final, 'demand_planning_forecast_id': line.id})
            else:
                Forecast.create({
                    'production_schedule_id': schedule.id, 'date': max(line.date, today),
                    'forecast_qty': line.qty_final, 'replenish_qty': 0.0, 'demand_planning_forecast_id': line.id,
                })
            line.published = True

    def _ensure_component_schedules(self, product, Schedule, seen=None):
        """The MPS computes the indirect demand of a component only if the component is in
        the MPS too: add the storable components of every BoM level as indirect products."""
        seen = seen if seen is not None else set()
        bom = self.env['mrp.bom']._bom_find(product, company_id=self.company_id.id).get(product)
        for line in bom.bom_line_ids if bom else []:
            component = line.product_id
            if component.id in seen or not component.is_storable:
                continue
            seen.add(component.id)
            if not Schedule.search_count([('product_id', '=', component.id), ('warehouse_id', '=', self.warehouse_id.id),
                                          ('company_id', '=', self.company_id.id)]):
                Schedule.create({'product_id': component.id, 'warehouse_id': self.warehouse_id.id,
                                 'company_id': self.company_id.id, 'is_indirect': True})
            self._ensure_component_schedules(component, Schedule, seen)

    def _publish_orderpoint(self, lines=None, refresh=False):
        """Write the min/max in the native replenishment rule, with the trace of the plan.

        :param refresh: daily recalculation. Only acts when the change exceeds the threshold
            of the profile; it applies it and leaves a notice, or only suggests it when the
            profile asks for approval or someone changed the rule by hand.
        :return: the change record (applied or suggested), or False
        """
        self.ensure_one()
        Orderpoint = self.env['stock.warehouse.orderpoint'].with_context(demand_planning_system=True)
        Change = self.env['demand.planning.minmax.change'].sudo()
        orderpoint = self.orderpoint_id or Orderpoint.search([
            ('product_id', '=', self.product_id.id), ('warehouse_id', '=', self.warehouse_id.id),
            ('location_id', '=', self.warehouse_id.lot_stock_id.id)], limit=1)
        in_mps = self.env['mrp.production.schedule'].search_count([
            ('product_id', '=', self.product_id.id), ('warehouse_id', '=', self.warehouse_id.id)])
        if not orderpoint and (not self.max_qty or in_mps):
            # Without own demand there is nothing to replenish; a component in the MPS gets its
            # indirect demand there, and a rule would duplicate it
            return False
        profile = self.profile_id
        if lines and profile.orderpoint_basis == 'forecast':
            dynamic = self._dynamic_min_max(lines)
            min_qty, max_qty = dynamic['min'], dynamic['max']
            self.write({'min_qty': min_qty, 'max_qty': max_qty, 'lot_size': dynamic['lot'],
                        'demand_lt_forecast': dynamic['demand_lt'], 'minmax_calculation': dynamic['text']})
        else:
            min_qty, max_qty = self.min_qty, self.max_qty
        run = lines[:1].run_id if lines else self.published_run_id
        old_min, old_max = (orderpoint.product_min_qty, orderpoint.product_max_qty) if orderpoint else (0.0, 0.0)
        change_percent = max(abs(min_qty - old_min) / (old_min or 1.0), abs(max_qty - old_max) / (old_max or 1.0)) * 100
        change_vals = {
            'item_id': self.id, 'orderpoint_id': orderpoint.id, 'run_id': run.id,
            'old_min': old_min, 'old_max': old_max, 'new_min': min_qty, 'new_max': max_qty,
            'change_percent': change_percent, 'old_demand_lt': orderpoint.dp_demand_lt if orderpoint else 0.0,
            'new_demand_lt': self.demand_lt_forecast, 'safety_stock': self.safety_stock,
            'calculation': self.minmax_calculation or self.calculation,
        }
        if refresh and orderpoint:
            if change_percent < profile.orderpoint_change_percent:
                return False
            if orderpoint.dp_manual_override or profile.orderpoint_update_mode == 'suggest':
                pending = Change.search([('orderpoint_id', '=', orderpoint.id), ('state', '=', 'suggested')])
                if any(abs(p.new_min - min_qty) < 1e-6 and abs(p.new_max - max_qty) < 1e-6 for p in pending):
                    return False
                pending.write({'state': 'superseded'})
                reason = (_('La regla fue modificada a mano: se sugiere, no se aplica.') if orderpoint.dp_manual_override
                          else _('El perfil pide aprobar los cambios antes de aplicarlos.'))
                return Change.create(dict(change_vals, state='suggested', origin='refresh', note=reason))
        if orderpoint.dp_manual_override:
            self.message_post(body=_(
                'La publicación del plan reemplazó el ajuste manual de la regla (mín %(min)s, máx %(max)s).',
                min=orderpoint.product_min_qty, max=orderpoint.product_max_qty))
            self.activity_ids.filtered(lambda a: a.summary == OVERRIDE_SUMMARY).action_feedback(
                feedback=_('Reemplazado por la publicación del plan.'))
        values = {
            'product_min_qty': min_qty,
            'product_max_qty': max_qty,
            'dp_item_id': self.id,
            'dp_run_id': run.id or False,
            'dp_min_planned': min_qty,
            'dp_max_planned': max_qty,
            'dp_safety_stock': self.safety_stock,
            'dp_demand_lt': self.demand_lt_forecast,
            'dp_lead_time': self.lt_used,
            'dp_calculation': self.minmax_calculation or self.calculation,
            'dp_updated_on': fields.Datetime.now(),
            'dp_manual_override': False,
        }
        if not refresh:
            values['trigger'] = 'auto' if profile.auto_replenish else 'manual'
        if orderpoint:
            orderpoint.write(values)
        else:
            orderpoint = Orderpoint.create(dict(values, product_id=self.product_id.id, warehouse_id=self.warehouse_id.id,
                                                location_id=self.warehouse_id.lot_stock_id.id,
                                                company_id=self.company_id.id))
        self.orderpoint_id = orderpoint
        # Earlier suggestions are replaced by what was just applied
        Change.search([('orderpoint_id', '=', orderpoint.id), ('state', '=', 'suggested')]).write({'state': 'superseded'})
        if not change_percent:
            return False
        return Change.create(dict(change_vals, orderpoint_id=orderpoint.id, state='applied',
                                  origin='refresh' if refresh else 'publish'))

    def _consume_mps_forecast(self):
        """Forecast consumption of the current MPS period: what was already sold plus what is
        left, the greater of the rest of the plan and the firm orders. With it the MPS
        projects from today's reality and not from the photo of the start of the month."""
        for item in self.filtered(lambda i: i.mps_schedule_id and i.published_run_id
                                  and i.company_id.dp_mps_consume_forecast):
            schedule = item.mps_schedule_id
            company = item.company_id
            date_start, date_stop = company._get_date_range()[0]
            lines = item.forecast_ids.filtered(lambda f, r=item.published_run_id: f.run_id == r)
            if not lines:
                continue
            plan = item._forecast_between(lines, date_start, date_stop + timedelta(days=1))
            outgoing, outgoing_done, __, __ = schedule._get_outgoing_qty([(date_start, date_stop)])
            key = ((date_start, date_stop), item.product_id, item.warehouse_id)
            done = outgoing_done.get(key, 0.0)
            firm = outgoing.get(key, 0.0)
            consumed = float_round(done + max(plan - done, firm), precision_rounding=item.uom_id.rounding)
            forecasts = schedule.forecast_ids.filtered(lambda f: date_start <= f.date <= date_stop)
            ours = forecasts.filtered('demand_planning_forecast_id')[:1]
            (forecasts - ours).filtered('forecast_qty').write({'forecast_qty': 0.0})
            if ours:
                if ours.forecast_qty != consumed:
                    ours.forecast_qty = consumed
            else:
                self.env['mrp.product.forecast'].create({
                    'production_schedule_id': schedule.id, 'forecast_qty': consumed, 'replenish_qty': 0.0,
                    'date': max(date_start, fields.Date.context_today(self)),
                    'demand_planning_forecast_id': lines.filtered(lambda f: f.date <= date_start)[-1:].id
                    or lines[:1].id,
                })
            item.mps_consumption = _(
                '%(date)s: plan del periodo %(plan)s; vendido %(done)s; pedidos en firme pendientes %(firm)s → '
                'pronóstico en el MPS = vendido + máx(plan − vendido, pedidos) = %(qty)s',
                date=fields.Date.context_today(self), plan=round(plan, 2), done=round(done, 2), firm=round(firm, 2),
                qty=consumed)

    @api.model
    def _cron_consume_mps_forecast(self):
        self.search([('mps_schedule_id', '!=', False), ('published_run_id', '!=', False)])._consume_mps_forecast()

    @api.model
    def _cron_refresh_orderpoints(self):
        """Every day the lead time window moves: recompute the dynamic min/max of the rules
        with the forecast of the last published plan, and notify the planners.

        :return: number of rules updated
        """
        items = self.search([
            ('profile_id.planning_mode', '=', 'orderpoint'), ('profile_id.orderpoint_basis', '=', 'forecast'),
            ('published_run_id', '!=', False), ('orderpoint_id', '!=', False)])
        changes = self.env['demand.planning.minmax.change']
        for item in items:
            item = item.with_company(item.company_id)
            lines = item.forecast_ids.filtered(lambda f, r=item.published_run_id: f.run_id == r)
            if lines:
                changes |= item._publish_orderpoint(lines, refresh=True) or changes.browse()
        changes._notify_planners()
        applied = changes.filtered(lambda c: c.state == 'applied')
        _logger.info('Demand planning: %s replenishment rules updated, %s changes suggested',
                     len(applied), len(changes - applied))
        return len(applied)

    # ── Acciones ────────────────────────────────────────────────────────────

    def action_recompute(self):
        """Recompute these items now, outside of a plan (no forecast is published)."""
        run = self.env['demand.planning.run'].create({
            'company_id': self.company_id[:1].id or self.env.company.id,
            'name': _('Recálculo manual'),
            'warehouse_ids': [(6, 0, self.warehouse_id.ids)],
        })
        run._process_items(self)
        run.state = 'done'
        return True

    def action_export_excel(self):
        """Audit workbook of the selected products, with their last plan."""
        run = self.last_run_id.sorted('id')[-1:] or self.env['demand.planning.run']
        if not run:
            from odoo.exceptions import UserError  # noqa: PLC0415
            raise UserError(_('Los productos seleccionados aún no tienen un plan calculado.'))
        return self.env['demand.planning.excel']._export(run, self.filtered(lambda i: i.last_run_id == run) or self)

    def action_view_mps(self):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id('mrp_mps.action_mrp_mps')
        action['context'] = {'search_default_product_id': self.product_id.id}
        return action

    def action_view_peaks(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mrp_demand_planning.action_demand_planning_peak')
        action['domain'] = [('item_id', '=', self.id)]
        return action
