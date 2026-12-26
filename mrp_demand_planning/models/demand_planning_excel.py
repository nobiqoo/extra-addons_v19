# -*- coding: utf-8 -*-
"""
Audit workbook of a plan: every figure with the data it comes from and, where Excel can
redo it, a live formula next to the value Odoo computed, so the planner can check it.
"""
import base64
import io
import math
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
import xlsxwriter
from xlsxwriter.utility import xl_rowcol_to_cell

from ..tools import forecast_engine
from .demand_planning_item import period_start

METHOD_DOCS = [
    ('moving_average', 'Estable', 'F = promedio de las últimas n demandas (n = 3).'),
    ('weighted_average', 'Estable', 'F = Σ(wᵢ·Dᵢ) / Σwᵢ con pesos 1, 2, 3 (más peso al periodo más reciente).'),
    ('moving_median', 'Estable / con picos', 'F = mediana de las últimas 6 demandas: no la mueve un pico aislado.'),
    ('ses', 'Estable', 'Nivel Lₜ = α·Dₜ + (1-α)·Lₜ₋₁; F = L. α se escoge entre 0,1 y 0,9 con el menor error cuadrático.'),
    ('holt', 'Tendencia', 'Lₜ = α·Dₜ + (1-α)(Lₜ₋₁+Tₜ₋₁); Tₜ = β(Lₜ-Lₜ₋₁) + (1-β)Tₜ₋₁; F(h) = L + (φ+φ²+…+φʰ)·T con φ = 0,9 (tendencia amortiguada).'),
    ('linear_regression', 'Tendencia', 'Recta por mínimos cuadrados D = a + b·t; F(h) = a + b·(n+h).'),
    ('holt_winters_add', 'Estacional', 'Holt con índice estacional aditivo Sₜ: F(h) = L + h·T + S(t+h-m); m = 12 meses. Requiere 24 periodos.'),
    ('holt_winters_mul', 'Estacional', 'Holt con índice estacional multiplicativo: F(h) = (L + h·T)·S(t+h-m). Requiere 24 periodos sin ceros.'),
    ('seasonal_index', 'Estacional', 'Índice de cada mes = demanda del mes / promedio de su año; F = promedio del último año × índice del mes.'),
    ('croston', 'Intermitente', 'Suaviza por separado el tamaño z y el intervalo p entre demandas (α = 0,1); F = z / p.'),
    ('sba', 'Intermitente', 'Croston corregido por sesgo (Syntetos-Boylan): F = (1 - α/2) · z / p.'),
    ('tsb', 'Intermitente', 'Teunter-Syntetos-Babai: suaviza la probabilidad de demanda π cada periodo; F = π · z. Responde a la obsolescencia.'),
]

THEORY = [
    ('Patrón de demanda', 'ADI = periodos / periodos con demanda; CV² = (desviación / promedio)² del tamaño de las demandas. '
                          'Estable: ADI < 1,32 y CV² < 0,49; Errática: ADI < 1,32 y CV² ≥ 0,49; Intermitente: ADI ≥ 1,32 '
                          'y CV² < 0,49; Irregular: ADI ≥ 1,32 y CV² ≥ 0,49 (clasificación Syntetos-Boylan).'),
    ('Selección del método', 'Se esconden los últimos periodos de validación; cada método candidato para el patrón pronostica '
                             'esos periodos solo con la historia anterior y se mide su error. Gana el de menor criterio '
                             '(WAPE por defecto); el empate lo decide el MAE. Ver hojas «Ranking» y «Validación».'),
    ('WAPE', 'Σ|F - D| / ΣD. Error ponderado por volumen; estable con periodos en cero.'),
    ('MAPE', 'Promedio de |F - D| / D en los periodos con demanda.'),
    ('MAE', 'Promedio de |F - D|, en unidades.'),
    ('Sesgo', '(ΣF - ΣD) / ΣD. Positivo: el método sobreestima; negativo: subestima.'),
    ('Rango del pronóstico', 'Bajo / alto = F ∓ z·σₑ·√h, con σₑ el error de pronóstico a un paso dentro de la historia, '
                             'z de la confianza del perfil y h el número de periodos hacia adelante (máx. 4).'),
    ('Historia depurada', 'Original = fuente + importada - devoluciones + venta perdida. Los periodos anteriores a la primera '
                          'venta no cuentan. Atípico: valor sobre la media + k·σ (desviación) o sobre Q3 + k·RIC (rango '
                          'intercuartil). Si los últimos N periodos superan el límite es un cambio de nivel, no un atípico.'),
    ('Venta perdida', 'Demanda diaria de los días con stock × días con stock en cero del periodo (stock al final del día '
                      'reconstruido con los movimientos hechos).'),
    ('Demanda base (d, σd)', 'Promedio y desviación poblacional de la historia sin los atípicos, desde la primera venta.'),
    ('Lead time', 'Compra: confirmación de la orden → primera recepción. Fabricación: inicio → fin de la orden. Se usa el '
                  'teórico, el promedio real o un percentil real (P80 por defecto) según el perfil.'),
    ('Stock de seguridad', 'SS = Z · √(LT · σd² + d² · σLT²), con Z = NORM.S.INV(nivel de servicio), d y σd por periodo, LT '
                           'y σLT en periodos (días / días del periodo). Días de cobertura: SS = d / días del periodo × días.'),
    ('Punto de reorden', 'ROP = d · LT + SS.'),
    ('Lote', 'Lote a lote: lo que falta. Fijo: cantidad del perfil. Cobertura: d × N periodos. EOQ = √(2 · D anual · costo '
             'de pedir / (costo × % de mantener)). Siempre al menos el mínimo a reabastecer del perfil.'),
    ('Mín/máx dinámico', 'Mínimo = demanda pronosticada desde hoy hasta hoy + lead time (cada periodo prorrateado por los días '
                         'que caen en la ventana) + SS. Máximo = mínimo + lote (en lote a lote / cobertura: pronóstico de los '
                         'periodos siguientes a la llegada). Se recalcula cada día con el último plan publicado.'),
]


SHEETS = ['Léame', 'Resumen', 'Historia', 'Pronóstico', 'Ranking', 'Validación', 'Lead time', 'Mín-máx',
          'Cambios mín-máx', 'Picos', 'Perfiles', 'Metodología']


class DemandPlanningExcel(models.AbstractModel):
    _name = 'demand.planning.excel'
    _description = 'Informe Excel de la planeación de la demanda'

    @api.model
    def _export(self, run, items):
        content = self._build(run, items)
        name = _('Calculo_%s.xlsx', (run.name or 'plan').replace(' ', '_'))
        attachment = self.env['ir.attachment'].create({
            'name': name, 'datas': base64.b64encode(content), 'res_model': run._name, 'res_id': run.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id, 'target': 'self'}

    def _build(self, run, items):
        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {'in_memory': True, 'use_future_functions': True,
                                          'strings_to_formulas': False})
        f = self._formats(wb)
        items = items.sorted(lambda i: (i.product_id.default_code or '', i.product_id.name or '', i.warehouse_id.code or ''))
        lines_by_item = defaultdict(lambda: self.env['demand.planning.forecast'])
        for line in run.forecast_ids.sorted('date'):
            lines_by_item[line.item_id.id] |= line
        today = fields.Date.context_today(self)
        for name in SHEETS:
            wb.add_worksheet(name)

        self._sheet_readme(wb, f, run, items, today)
        hist_rows = self._sheet_history(wb, f, items)
        fc_rows = self._sheet_forecast(wb, f, items, lines_by_item, today)
        self._sheet_summary(wb, f, run, items, hist_rows)
        self._sheet_ranking(wb, f, items)
        self._sheet_validation(wb, f, items)
        self._sheet_leadtime(wb, f, items)
        self._sheet_minmax(wb, f, items, fc_rows, today)
        self._sheet_changes(wb, f, items)
        self._sheet_peaks(wb, f, items)
        self._sheet_profiles(wb, f, items)
        self._sheet_methodology(wb, f)
        wb.get_worksheet_by_name('Resumen').activate()
        wb.close()
        return output.getvalue()

    # ── Utilidades ──────────────────────────────────────────────────────────

    def _formats(self, wb):
        return {
            'title': wb.add_format({'bold': True, 'font_size': 16, 'font_color': '#714B67'}),
            'subtitle': wb.add_format({'bold': True, 'font_size': 11, 'font_color': '#017E84'}),
            'head': wb.add_format({'bold': True, 'bg_color': '#714B67', 'font_color': '#FFFFFF', 'text_wrap': True,
                                   'valign': 'vcenter', 'border': 1}),
            'head_f': wb.add_format({'bold': True, 'bg_color': '#017E84', 'font_color': '#FFFFFF', 'text_wrap': True,
                                     'valign': 'vcenter', 'border': 1}),
            'text': wb.add_format({'valign': 'top'}),
            'wrap': wb.add_format({'text_wrap': True, 'valign': 'top'}),
            'num': wb.add_format({'num_format': '#,##0.00'}),
            'int': wb.add_format({'num_format': '#,##0'}),
            'pct': wb.add_format({'num_format': '0.0%'}),
            'pct100': wb.add_format({'num_format': '0.0" %"'}),
            'date': wb.add_format({'num_format': 'yyyy-mm-dd'}),
            'formula': wb.add_format({'num_format': '#,##0.00', 'bg_color': '#E8F4F5', 'font_color': '#014D52'}),
            'formula_pct': wb.add_format({'num_format': '0.0%', 'bg_color': '#E8F4F5', 'font_color': '#014D52'}),
            'formula_date': wb.add_format({'num_format': 'yyyy-mm-dd', 'bg_color': '#E8F4F5', 'font_color': '#014D52'}),
            'bold': wb.add_format({'bold': True}),
            'bold_num': wb.add_format({'bold': True, 'num_format': '#,##0.00', 'top': 1}),
            'flag': wb.add_format({'bg_color': '#FCE4D6'}),
            'flag_num': wb.add_format({'bg_color': '#FCE4D6', 'num_format': '#,##0.00'}),
            'note': wb.add_format({'italic': True, 'font_color': '#666666', 'text_wrap': True}),
        }

    def _write_headers(self, ws, f, headers, row=0, formula_cols=()):
        for col, (title, width) in enumerate(headers):
            ws.write(row, col, title, f['head_f'] if col in formula_cols else f['head'])
            ws.set_column(col, col, width)
        ws.set_row(row, 32)
        ws.freeze_panes(row + 1, 2)

    @staticmethod
    def _key(item):
        return item.id

    @staticmethod
    def _cell(row, col, absolute=False):
        return xl_rowcol_to_cell(row, col, row_abs=absolute, col_abs=absolute)

    @staticmethod
    def _label(item):
        return item.product_id.display_name

    # ── Hojas ───────────────────────────────────────────────────────────────

    def _sheet_readme(self, wb, f, run, items, today):
        ws = wb.get_worksheet_by_name('Léame')
        ws.set_column(0, 0, 28)
        ws.set_column(1, 1, 110)
        ws.write(0, 0, _('Cálculo de la planeación de la demanda'), f['title'])
        info = [
            (_('Plan'), run.name), (_('Estado'), dict(run._fields['state'].selection).get(run.state)),
            (_('Compañía'), run.company_id.name), (_('Productos'), len(items)),
            (_('Calculado'), fields.Datetime.to_string(run.date_done) if run.date_done else ''),
            (_('Publicado'), fields.Datetime.to_string(run.published_on) if run.published_on else ''),
            (_('Informe generado'), '%s · %s' % (today, self.env.user.name)),
        ]
        for i, (label, value) in enumerate(info, start=2):
            ws.write(i, 0, label, f['bold'])
            ws.write(i, 1, value)
        row = len(info) + 3
        ws.write(row, 0, _('Hojas'), f['subtitle'])
        sheets = [
            ('Resumen', _('Una fila por producto: segmento, perfil, patrón, método, demanda, lead time, stock de seguridad, '
                          'punto de reorden, lote y mín/máx. Las celdas en azul son fórmulas de Excel que rehacen el '
                          'cálculo con los datos de las otras hojas; al lado está el valor que calculó Odoo.')),
            ('Historia', _('Periodo a periodo: fuente, importada, devoluciones, días en quiebre, venta perdida, original '
                           '(fórmula), atípico, tratamiento, depurada y el valor que entra en la base del promedio.')),
            ('Pronóstico', _('Periodos del plan: bajo, estadístico, alto, plan, año anterior y los días que caen en la '
                             'ventana del lead time (base del mín/máx dinámico).')),
            ('Ranking', _('Error de cada método probado (WAPE, MAPE, MAE, sesgo) y cuál ganó.')),
            ('Validación', _('Backtest del método elegido: los periodos escondidos, lo que pronosticó y los errores con '
                             'fórmulas.')),
            ('Lead time', _('Cada medición real en días y las fórmulas de promedio, desviación y percentiles frente al teórico.')),
            ('Mín-máx', _('Ventana del lead time, demanda pronosticada en ella (fórmula), stock de seguridad, mínimo y '
                          'máximo, frente a la regla vigente en Odoo y su sugerencia pendiente.')),
            ('Cambios mín-máx', _('Historial de cambios aplicados y sugeridos de las reglas.')),
            ('Picos', _('Atípicos y pedidos no recurrentes con la decisión del planificador y la propuesta del agente de IA.')),
            ('Perfiles', _('Parámetros de cada perfil usado.')),
            ('Metodología', _('Fórmula de cada método de pronóstico y de cada cálculo.')),
        ]
        for i, (name, desc) in enumerate(sheets, start=row + 1):
            ws.write_url(i, 0, "internal:'%s'!A1" % name, string=name)
            ws.write(i, 1, desc, f['wrap'])
        ws.write(row + len(sheets) + 2, 0, _('Convención'), f['subtitle'])
        ws.write(row + len(sheets) + 3, 0, _('Celda azul'), f['formula'])
        ws.write(row + len(sheets) + 3, 1, _('Fórmula de Excel: cambie un dato de entrada y verá el efecto.'))

    def _sheet_history(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Historia')
        headers = [('Id', 6), ('Producto', 34), ('Almacén', 12), ('Periodo', 11), ('Fuente', 14), ('Demanda de la fuente', 12),
                   ('Importada', 11), ('Devoluciones', 12), ('Días en quiebre', 10), ('Venta perdida', 11),
                   ('Original (fórmula)', 13), ('Original Odoo', 12), ('Pedidos excluidos', 11), ('Atípico', 8),
                   ('Tratamiento', 16), ('Depurada', 11), ('Ajuste manual', 9), ('Motivo', 28), ('Valor en la base', 12)]
        self._write_headers(ws, f, headers, formula_cols=(10,))
        ws.autofilter(0, 0, 0, len(headers) - 1)
        treatments = dict(self.env['demand.planning.history']._fields['treatment'].selection)
        sources = dict(self.env['demand.planning.history']._fields['source'].selection)
        row = 1
        rows = {}
        for item in items:
            histories = item.history_ids.sorted('date')
            order_adjust = defaultdict(float)
            for peak in item.peak_ids.filtered(lambda p: p.kind == 'order' and p.state in ('accepted', 'edited')):
                order_adjust[period_start(peak.date, item.profile_id.period or 'month')] += max(peak.qty - peak.proposed_qty, 0.0)
            series = [max(h.qty_raw - order_adjust.get(h.date, 0.0), 0.0) for h in histories]
            first = next((i for i, v in enumerate(series) if v), len(series))
            start = row
            for index, h in enumerate(histories):
                flag = f['flag'] if h.is_outlier else None
                ws.write(row, 0, item.id)
                ws.write(row, 1, self._label(item))
                ws.write(row, 2, item.warehouse_id.code)
                ws.write_datetime(row, 3, fields.Datetime.to_datetime(h.date), f['date'])
                ws.write(row, 4, sources.get(h.source, ''))
                ws.write_number(row, 5, h.qty_source, f['num'])
                ws.write_number(row, 6, h.qty_imported, f['num'])
                ws.write_number(row, 7, h.qty_returns, f['num'])
                ws.write_number(row, 8, h.stockout_days, f['int'])
                ws.write_number(row, 9, h.qty_lost, f['num'])
                r = row + 1
                ws.write_formula(row, 10, '=MAX(F%s+G%s-H%s+J%s,0)' % (r, r, r, r), f['formula'], h.qty_raw)
                ws.write_number(row, 11, h.qty_raw, f['num'])
                ws.write_number(row, 12, order_adjust.get(h.date, 0.0), f['num'])
                ws.write(row, 13, _('Sí') if h.is_outlier else '', flag)
                ws.write(row, 14, treatments.get(h.treatment, ''), flag)
                ws.write_number(row, 15, h.qty_clean, f['flag_num'] if h.is_outlier else f['num'])
                ws.write(row, 16, _('Sí') if h.is_manual else '')
                ws.write(row, 17, h.adjust_reason or '')
                if index >= first and not h.is_outlier:
                    ws.write_number(row, 18, series[index], f['num'])
                row += 1
            rows[item.id] = (start, row - 1)
        return {'rows': rows, 'last': max(row - 1, 1)}

    def _sheet_forecast(self, wb, f, items, lines_by_item, today):
        ws = wb.get_worksheet_by_name('Pronóstico')
        headers = [('Id', 6), ('Producto', 34), ('Almacén', 12), ('Periodo', 11), ('Fin', 11), ('Días del periodo', 9),
                   ('Método', 22), ('Bajo', 11), ('Estadístico', 11), ('Alto', 11), ('Plan', 11), ('Ajuste manual', 9),
                   ('Motivo', 24), ('Año anterior', 11), ('Días en la ventana del LT', 11), ('Días en la ventana del lote', 11),
                   ('Publicado', 9)]
        self._write_headers(ws, f, headers)
        ws.autofilter(0, 0, 0, len(headers) - 1)
        methods = dict(forecast_engine.method_selection())
        row = 1
        rows = {}
        for item in items:
            lines = lines_by_item.get(item.id)
            if not lines:
                continue
            last_year = {h.date: h.qty_raw for h in item.history_ids}
            lead_days = max(int(math.ceil(item.lt_used)), 0)
            arrival = today + timedelta(days=lead_days)
            profile = item.profile_id
            periods = (profile.lot_periods if profile.lot_policy == 'periods' else 1) or 1
            lot_end = arrival + timedelta(days=int(round(profile.period_days * periods)))
            start = row
            for line in lines:
                stop = line.date_stop + timedelta(days=1)
                in_lt = max((min(stop, arrival) - max(line.date, today)).days, 0)
                in_lot = max((min(stop, lot_end) - max(line.date, arrival)).days, 0)
                ws.write(row, 0, item.id)
                ws.write(row, 1, self._label(item))
                ws.write(row, 2, item.warehouse_id.code)
                ws.write_datetime(row, 3, fields.Datetime.to_datetime(line.date), f['date'])
                ws.write_datetime(row, 4, fields.Datetime.to_datetime(line.date_stop), f['date'])
                ws.write_number(row, 5, (line.date_stop - line.date).days + 1, f['int'])
                ws.write(row, 6, methods.get(line.method, ''))
                ws.write_number(row, 7, line.qty_low, f['num'])
                ws.write_number(row, 8, line.qty_statistical, f['num'])
                ws.write_number(row, 9, line.qty_high, f['num'])
                ws.write_number(row, 10, line.qty_final, f['num'])
                ws.write(row, 11, _('Sí') if line.is_manual else '')
                ws.write(row, 12, line.adjust_reason or '')
                previous = line.date.replace(year=line.date.year - 1) if not (line.date.month == 2 and line.date.day == 29) else None
                ws.write_number(row, 13, last_year.get(previous, 0.0), f['num'])
                ws.write_number(row, 14, in_lt, f['int'])
                ws.write_number(row, 15, in_lot, f['int'])
                ws.write(row, 16, _('Sí') if line.published else '')
                row += 1
            rows[item.id] = (start, row - 1)
        return {'rows': rows, 'last': max(row - 1, 1)}

    def _sheet_summary(self, wb, f, run, items, hist):
        ws = wb.get_worksheet_by_name('Resumen')
        headers = [
            ('Id', 6), ('Producto', 34), ('Almacén', 10), ('Categoría', 16), ('ABC', 5), ('XYZ', 5), ('Perfil', 20),
            ('Heredado de', 28), ('Patrón', 11), ('ADI', 7), ('CV²', 7), ('Método', 22), ('Por qué', 40),
            ('WAPE validación', 9), ('Días del periodo', 8),
            ('d (fórmula)', 11), ('d Odoo', 10), ('σd (fórmula)', 11), ('σd Odoo', 10),
            ('Abastecimiento', 11), ('LT teórico (días)', 9), ('LT real prom. (días)', 9), ('LT usado (días)', 9),
            ('σLT (días)', 8), ('Nivel de servicio %', 9), ('Método SS', 14),
            ('Z (fórmula)', 9), ('LT en periodos (fórmula)', 10), ('σLT en periodos (fórmula)', 10),
            ('SS (fórmula)', 11), ('SS Odoo', 10), ('ROP (fórmula)', 11), ('ROP Odoo', 10),
            ('Política de lote', 14), ('Lote', 10), ('Planear con', 12), ('Mínimo', 10), ('Máximo', 10),
            ('Próximo periodo', 11), ('Horizonte', 11), ('Salud de datos', 11), ('Problemas', 40),
        ]
        formula_cols = (15, 17, 26, 27, 28, 29, 31)
        self._write_headers(ws, f, headers, formula_cols=formula_cols)
        ws.autofilter(0, 0, 0, len(headers) - 1)
        patterns = dict(forecast_engine.PATTERNS)
        methods = dict(forecast_engine.method_selection())
        Item = self.env['demand.planning.item']
        Profile = self.env['demand.planning.profile']
        last = hist['last'] + 1
        for row, item in enumerate(items, start=1):
            r = row + 1
            profile = item.profile_id
            chosen = next((x for x in item.ranking or [] if x['code'] == item.method_used), None)
            values = [
                item.id, self._label(item), item.warehouse_id.code, item.categ_id.display_name, item.abc_class or '',
                item.xyz_class or '', profile.complete_name or '', item.profile_origin or '',
                patterns.get(item.pattern, ''), item.adi, item.cv2, methods.get(item.method_used, ''),
                item.method_reason or '', (chosen['wape'] / 100) if chosen else '', profile.period_days if profile else 0,
            ]
            for col, value in enumerate(values):
                fmt = f['pct'] if col == 13 and value != '' else f['num'] if isinstance(value, float) else None
                ws.write(row, col, value, fmt)
            id_range = "Historia!$A$2:$A$%s" % last
            base_range = "Historia!$S$2:$S$%s" % last
            ws.write_formula(row, 15, '=IFERROR(AVERAGEIFS(%s,%s,A%s),0)' % (base_range, id_range, r), f['formula'],
                             item.demand_mean)
            ws.write_number(row, 16, item.demand_mean, f['num'])
            ws.write_array_formula(row, 17, row, 17,
                                   '{=IFERROR(STDEV.P(IF((%s=A%s)*ISNUMBER(%s),%s)),0)}' % (id_range, r, base_range, base_range),
                                   f['formula'], item.demand_std)
            ws.write_number(row, 18, item.demand_std, f['num'])
            ws.write(row, 19, dict(Item._fields['supply_kind'].selection).get(item.supply_kind, ''))
            ws.write_number(row, 20, item.lt_theoretical, f['num'])
            ws.write_number(row, 21, item.lt_real_mean, f['num'])
            ws.write_number(row, 22, item.lt_used, f['num'])
            ws.write_number(row, 23, item.lt_real_std, f['num'])
            ws.write_number(row, 24, profile.service_level if profile else 0, f['num'])
            ws.write(row, 25, dict(Profile._fields['safety_stock_method'].selection).get(profile.safety_stock_method, ''))
            ws.write_formula(row, 26, '=NORM.S.INV(Y%s/100)' % r, f['formula'],
                             forecast_engine.service_z(profile.service_level) if profile else 0)
            ws.write_formula(row, 27, '=W%s/O%s' % (r, r), f['formula'], item.lt_used / (profile.period_days if profile else 1))
            ws.write_formula(row, 28, '=X%s/O%s' % (r, r), f['formula'], item.lt_real_std / (profile.period_days if profile else 1))
            if profile.safety_stock_method == 'days':
                ss_formula = '=P%s/O%s*%s' % (r, r, profile.safety_stock_days)
            elif profile.safety_stock_method == 'fixed':
                ss_formula = '=%s' % profile.safety_stock_fixed
            else:
                ss_formula = '=AA%s*SQRT(AB%s*R%s^2+P%s^2*AC%s^2)' % (r, r, r, r, r)
            ws.write_formula(row, 29, ss_formula, f['formula'], item.safety_stock)
            ws.write_number(row, 30, item.safety_stock, f['num'])
            ws.write_formula(row, 31, '=P%s*AB%s+AD%s' % (r, r, r), f['formula'], item.reorder_point)
            ws.write_number(row, 32, item.reorder_point, f['num'])
            ws.write(row, 33, dict(Profile._fields['lot_policy'].selection).get(profile.lot_policy, ''))
            ws.write_number(row, 34, item.lot_size, f['num'])
            ws.write(row, 35, dict(Profile._fields['planning_mode'].selection).get(profile.planning_mode, ''))
            ws.write_number(row, 36, item.min_qty, f['num'])
            ws.write_number(row, 37, item.max_qty, f['num'])
            ws.write_number(row, 38, item.forecast_next, f['num'])
            ws.write_number(row, 39, item.forecast_total, f['num'])
            ws.write(row, 40, dict(Item._fields['health_state'].selection).get(item.health_state, ''))
            ws.write(row, 41, (item.health_issues or '').replace('\n', ' / '))
        note_row = len(items) + 3
        ws.write(note_row, 1, _('Las columnas en azul son fórmulas: d y σd salen de la columna «Valor en la base» de la hoja '
                                'Historia; SS y ROP rehacen el cálculo con Z, lead time y σLT. Las columnas «Odoo» son '
                                'los valores que guardó el sistema, para comparar. Diferencias de centésimas vienen del '
                                'redondeo hacia arriba a la unidad del producto.'), f['note'])

    def _sheet_ranking(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Ranking')
        headers = [('Id', 6), ('Producto', 34), ('Almacén', 10), ('Posición', 8), ('Método', 26), ('WAPE', 9),
                   ('MAPE', 9), ('MAE', 9), ('Sesgo', 9), ('Elegido', 8)]
        self._write_headers(ws, f, headers)
        ws.autofilter(0, 0, 0, len(headers) - 1)
        row = 1
        for item in items:
            for position, rank in enumerate(item.ranking or [], start=1):
                chosen = rank['code'] == item.method_used
                ws.write(row, 0, item.id)
                ws.write(row, 1, self._label(item))
                ws.write(row, 2, item.warehouse_id.code)
                ws.write_number(row, 3, position, f['int'])
                ws.write(row, 4, rank['label'], f['bold'] if chosen else None)
                for col, key in ((5, 'wape'), (6, 'mape'), (8, 'bias')):
                    ws.write_number(row, col, rank[key] / 100, f['pct'])
                ws.write_number(row, 7, rank['mae'], f['num'])
                ws.write(row, 9, '✔' if chosen else '')
                row += 1

    def _sheet_validation(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Validación')
        ws.set_column(0, 0, 6)
        ws.set_column(1, 1, 34)
        ws.set_column(2, 8, 13)
        ws.write(0, 1, _('Backtest del método elegido: se esconden los últimos periodos y el método los pronostica solo '
                         'con la historia anterior.'), f['note'])
        row = 2
        for item in items:
            profile = item.profile_id
            series = item.history_ids.sorted('date').mapped('qty_clean')
            dates = item.history_ids.sorted('date').mapped('date')
            while series and not series[0]:
                series.pop(0)
                dates.pop(0)
            method = item.method_used
            if not method or not profile or len(series) <= profile.validation_periods + 2:
                continue
            n = min(profile.validation_periods, max(len(series) // 3, 1))
            train, test = series[:-n], series[-n:]
            try:
                predicted = forecast_engine.run_method(method, train, n, profile.season_length)
            except (ValueError, ZeroDivisionError, OverflowError, IndexError):
                continue
            ws.write(row, 1, '%s · %s' % (self._label(item), dict(forecast_engine.method_selection())[method]), f['subtitle'])
            row += 1
            heads = [_('Periodo'), _('Real'), _('Pronóstico'), _('|Error|'), _('|Error| / Real'), _('Error')]
            for col, title in enumerate(heads, start=2):
                ws.write(row, col, title, f['head_f'] if col >= 5 else f['head'])
            ws.write(row, 0, _('Id'), f['head'])
            ws.write(row, 1, _('Producto'), f['head'])
            first = row + 1
            for date, actual, forecast in zip(dates[-n:], test, predicted):
                row += 1
                r = row + 1
                ws.write(row, 0, item.id)
                ws.write(row, 1, self._label(item))
                ws.write_datetime(row, 2, fields.Datetime.to_datetime(date), f['date'])
                ws.write_number(row, 3, actual, f['num'])
                ws.write_number(row, 4, forecast, f['num'])
                ws.write_formula(row, 5, '=ABS(E%s-D%s)' % (r, r), f['formula'], abs(forecast - actual))
                ws.write_formula(row, 6, '=IF(D%s=0,"",F%s/D%s)' % (r, r, r), f['formula_pct'],
                                 abs(forecast - actual) / actual if actual else '')
                ws.write_formula(row, 7, '=E%s-D%s' % (r, r), f['formula'], forecast - actual)
            a, b = first + 1, row + 1
            errors = forecast_engine.forecast_errors(test, predicted)
            for label, formula, value, fmt in [
                ('WAPE', '=SUM(F%s:F%s)/SUM(D%s:D%s)' % (a, b, a, b), errors['wape'] / 100, f['formula_pct']),
                ('MAPE', '=IFERROR(AVERAGE(G%s:G%s),0)' % (a, b), errors['mape'] / 100, f['formula_pct']),
                ('MAE', '=AVERAGE(F%s:F%s)' % (a, b), errors['mae'], f['formula']),
                (_('Sesgo'), '=(SUM(E%s:E%s)-SUM(D%s:D%s))/SUM(D%s:D%s)' % (a, b, a, b, a, b), errors['bias'] / 100,
                 f['formula_pct']),
            ]:
                row += 1
                ws.write(row, 4, label, f['bold'])
                ws.write_formula(row, 5, formula, fmt, value)
            row += 3

    def _sheet_leadtime(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Lead time')
        leadtimes = self.env['demand.planning.leadtime'].search([
            ('product_id', 'in', items.product_id.ids), ('company_id', 'in', items.company_id.ids)])
        max_samples = max([len(lt.samples or []) for lt in leadtimes] + [1])
        headers = [('Producto', 34), ('Tipo', 11), ('Proveedor', 26), ('Mediciones', 9), ('Teórico (días)', 10),
                   ('Promedio (fórmula)', 11), ('Desviación (fórmula)', 11), ('P80 (fórmula)', 10), ('P90 (fórmula)', 10),
                   ('Desviación vs teórico (fórmula)', 12), ('Promedio Odoo', 10), ('Alerta', 7)]
        headers += [('Medición %s' % (i + 1), 8) for i in range(max_samples)]
        self._write_headers(ws, f, headers, formula_cols=(5, 6, 7, 8, 9))
        kinds = dict(leadtimes._fields['kind'].selection)
        first_sample = 12
        for row, lt in enumerate(leadtimes, start=1):
            r = row + 1
            samples = lt.samples or []
            rng = '%s:%s' % (self._cell(row, first_sample), self._cell(row, first_sample + max(len(samples), 1) - 1))
            ws.write(row, 0, lt.product_id.display_name)
            ws.write(row, 1, kinds.get(lt.kind))
            ws.write(row, 2, lt.partner_id.display_name or '')
            ws.write_number(row, 3, lt.count, f['int'])
            ws.write_number(row, 4, lt.theoretical_days, f['num'])
            ws.write_formula(row, 5, '=AVERAGE(%s)' % rng, f['formula'], lt.mean_days)
            ws.write_formula(row, 6, '=STDEV.P(%s)' % rng, f['formula'], lt.std_days)
            ws.write_formula(row, 7, '=PERCENTILE.INC(%s,0.8)' % rng, f['formula'], lt.p80_days)
            ws.write_formula(row, 8, '=PERCENTILE.INC(%s,0.9)' % rng, f['formula'], lt.p90_days)
            ws.write_formula(row, 9, '=IF(E%s=0,"",(F%s-E%s)/E%s)' % (r, r, r, r), f['formula_pct'],
                             lt.deviation_percent / 100 if lt.theoretical_days else '')
            ws.write_number(row, 10, lt.mean_days, f['num'])
            ws.write(row, 11, _('Sí') if lt.alert else '', f['flag'] if lt.alert else None)
            for i, sample in enumerate(samples):
                ws.write_number(row, first_sample + i, sample, f['num'])
        ws.write(len(leadtimes) + 2, 0, _('Compra: confirmación de la orden → primera recepción. Fabricación: inicio → fin '
                                          'de la orden. Se muestran hasta las 50 mediciones más recientes.'), f['note'])

    def _sheet_minmax(self, wb, f, items, fc, today):
        ws = wb.get_worksheet_by_name('Mín-máx')
        headers = [('Id', 6), ('Producto', 34), ('Almacén', 10), ('Planear con', 14), ('Base', 12), ('Hoy', 11),
                   ('LT usado (días)', 9), ('Llegada (fórmula)', 11), ('Demanda en el LT (fórmula)', 12),
                   ('Demanda en el LT Odoo', 11), ('Stock de seguridad', 10), ('Mínimo (fórmula)', 11), ('Lote (fórmula)', 11),
                   ('Máximo (fórmula)', 11), ('Mínimo Odoo', 10), ('Máximo Odoo', 10), ('Regla: mínimo', 10),
                   ('Regla: máximo', 10), ('Modificada a mano', 9), ('Mínimo sugerido', 10), ('Máximo sugerido', 10),
                   ('Con demanda promedio (ROP)', 11)]
        self._write_headers(ws, f, headers, formula_cols=(7, 8, 11, 12, 13))
        modes = dict(self.env['demand.planning.profile']._fields['planning_mode'].selection)
        bases = dict(self.env['demand.planning.profile']._fields['orderpoint_basis'].selection)
        last = fc['last'] + 1
        row = 0
        for item in items.filtered(lambda i: i.profile_id.planning_mode == 'orderpoint'):
            row += 1
            r = row + 1
            profile = item.profile_id
            op = item.orderpoint_id
            ws.write(row, 0, item.id)
            ws.write(row, 1, self._label(item))
            ws.write(row, 2, item.warehouse_id.code)
            ws.write(row, 3, modes.get(profile.planning_mode))
            ws.write(row, 4, bases.get(profile.orderpoint_basis))
            ws.write_datetime(row, 5, fields.Datetime.to_datetime(today), f['date'])
            ws.write_number(row, 6, math.ceil(item.lt_used), f['int'])
            ws.write_formula(row, 7, '=F%s+G%s' % (r, r), f['formula_date'])
            id_rng = 'Pronóstico!$A$2:$A$%s' % last
            plan = 'Pronóstico!$K$2:$K$%s' % last
            days = 'Pronóstico!$F$2:$F$%s' % last
            in_lt = 'Pronóstico!$O$2:$O$%s' % last
            in_lot = 'Pronóstico!$P$2:$P$%s' % last
            dynamic = profile.orderpoint_basis == 'forecast' and item.id in fc['rows']
            if dynamic:
                ws.write_formula(row, 8, '=SUMPRODUCT((%s=A%s)*%s*%s/%s)' % (id_rng, r, plan, in_lt, days),
                                 f['formula'], item.demand_lt_forecast)
            else:
                ws.write_formula(row, 8, "=Resumen!P%s*Resumen!AB%s" % (self._summary_row(items, item), self._summary_row(items, item)),
                                 f['formula'], item.demand_lt_forecast)
            ws.write_number(row, 9, item.demand_lt_forecast, f['num'])
            ws.write_number(row, 10, item.safety_stock, f['num'])
            ws.write_formula(row, 11, '=I%s+K%s' % (r, r), f['formula'], item.min_qty)
            if dynamic and profile.lot_policy in ('periods', 'lot_for_lot'):
                lot_formula = '=MAX(SUMPRODUCT((%s=A%s)*%s*%s/%s),%s)' % (id_rng, r, plan, in_lot, days, profile.lot_min)
            else:
                lot_formula = '=%s' % item.lot_size
            ws.write_formula(row, 12, lot_formula, f['formula'], item.lot_size)
            ws.write_formula(row, 13, '=L%s+M%s' % (r, r), f['formula'], item.max_qty)
            ws.write_number(row, 14, item.min_qty, f['num'])
            ws.write_number(row, 15, item.max_qty, f['num'])
            ws.write_number(row, 16, op.product_min_qty if op else 0.0, f['num'])
            ws.write_number(row, 17, op.product_max_qty if op else 0.0, f['num'])
            ws.write(row, 18, _('Sí') if op.dp_manual_override else '', f['flag'] if op.dp_manual_override else None)
            if op.dp_suggestion_id:
                ws.write_number(row, 19, op.dp_suggested_min, f['num'])
                ws.write_number(row, 20, op.dp_suggested_max, f['num'])
            ws.write_number(row, 21, item.reorder_point, f['num'])
        ws.write(row + 2, 1, _('Demanda en el LT = Σ plan del periodo × días del periodo dentro de la ventana [hoy, llegada) '
                               '/ días del periodo (columnas O y P de la hoja Pronóstico). Más allá del horizonte del plan '
                               'Odoo completa con la demanda promedio diaria. El recálculo diario mueve «Hoy» y la ventana.'),
                 f['note'])

    @staticmethod
    def _summary_row(items, item):
        return list(items).index(item) + 2

    def _sheet_changes(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Cambios mín-máx')
        headers = [('Fecha', 17), ('Producto', 34), ('Origen', 16), ('Estado', 16), ('Mín. anterior', 10), ('Mín. nuevo', 10),
                   ('Máx. anterior', 10), ('Máx. nuevo', 10), ('Variación %', 9), ('Demanda LT', 10), ('SS', 9),
                   ('Nota', 40), ('Decidido por', 18)]
        self._write_headers(ws, f, headers)
        changes = self.env['demand.planning.minmax.change'].search([('item_id', 'in', items.ids)])
        states = dict(changes._fields['state'].selection)
        origins = dict(changes._fields['origin'].selection)
        for row, change in enumerate(changes, start=1):
            ws.write(row, 0, fields.Datetime.to_string(change.create_date))
            ws.write(row, 1, change.product_id.display_name)
            ws.write(row, 2, origins.get(change.origin))
            ws.write(row, 3, states.get(change.state))
            for col, value in enumerate([change.old_min, change.new_min, change.old_max, change.new_max], start=4):
                ws.write_number(row, col, value, f['num'])
            ws.write_number(row, 8, change.change_percent / 100, f['pct'])
            ws.write_number(row, 9, change.new_demand_lt, f['num'])
            ws.write_number(row, 10, change.safety_stock, f['num'])
            ws.write(row, 11, change.note or '')
            ws.write(row, 12, change.decided_by.name or '')

    def _sheet_peaks(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Picos')
        Peak = self.env['demand.planning.peak']
        peaks = Peak.search([('item_id', 'in', items.ids)])
        headers = [('Producto', 34), ('Tipo', 18), ('Periodo', 11), ('Pedido', 12), ('Cliente', 24), ('Cantidad', 10),
                   ('Habitual', 10), ('Límite', 10), ('Veces', 7), ('Valor propuesto', 10), ('Estado', 16),
                   ('Motivo de la decisión', 30), ('Decidido por', 18)]
        has_ai = 'ai_cause' in Peak._fields
        if has_ai:
            headers += [('Causa IA', 20), ('Tratamiento IA', 20), ('Confianza IA', 9), ('Explicación IA', 60)]
        self._write_headers(ws, f, headers)
        kinds = dict(Peak._fields['kind'].selection)
        states = dict(Peak._fields['state'].selection)
        for row, peak in enumerate(peaks, start=1):
            ws.write(row, 0, peak.product_id.display_name)
            ws.write(row, 1, kinds.get(peak.kind))
            ws.write_datetime(row, 2, fields.Datetime.to_datetime(peak.date), f['date'])
            ws.write(row, 3, peak.order_id.name or '')
            ws.write(row, 4, peak.partner_id.display_name or '')
            for col, value in enumerate([peak.qty, peak.expected_qty, peak.limit_qty, peak.deviation, peak.proposed_qty], start=5):
                ws.write_number(row, col, value, f['num'])
            ws.write(row, 10, states.get(peak.state))
            ws.write(row, 11, peak.decision_reason or '')
            ws.write(row, 12, peak.decided_by.name or '')
            if has_ai and peak.ai_state:
                ws.write(row, 13, dict(Peak._fields['ai_cause'].selection).get(peak.ai_cause, ''))
                ws.write(row, 14, dict(Peak._fields['ai_treatment'].selection).get(peak.ai_treatment, ''))
                ws.write_number(row, 15, peak.ai_confidence, f['pct'])
                ws.write(row, 16, peak.ai_explanation or '', f['wrap'])

    def _sheet_profiles(self, wb, f, items):
        ws = wb.get_worksheet_by_name('Perfiles')
        profiles = items.profile_id
        ws.set_column(0, 0, 36)
        ws.write(0, 0, _('Parámetro'), f['head'])
        for col, profile in enumerate(profiles, start=1):
            ws.set_column(col, col, 26)
            ws.write(0, col, profile.complete_name, f['head'])
        for row, name in enumerate(['parent_id'] + profiles.PARAM_FIELDS, start=1):
            field = profiles._fields[name]
            ws.write(row, 0, field.get_description(self.env)['string'], f['bold'])
            for col, profile in enumerate(profiles, start=1):
                value = profile[name]
                if field.type == 'selection':
                    value = dict(field._description_selection(self.env)).get(value, '')
                elif field.type == 'many2one':
                    value = value.display_name or ''
                elif field.type == 'boolean':
                    value = _('Sí') if value else _('No')
                own = name in (profile.overridden_fields or [])
                ws.write(row, col, value, f['bold'] if own else None)
        ws.write(len(profiles.PARAM_FIELDS) + 3, 0, _('En negrita: el perfil cambió ese parámetro frente a su padre.'), f['note'])

    def _sheet_methodology(self, wb, f):
        ws = wb.get_worksheet_by_name('Metodología')
        ws.set_column(0, 0, 30)
        ws.set_column(1, 1, 18)
        ws.set_column(2, 2, 110)
        ws.write(0, 0, _('Métodos de pronóstico'), f['title'])
        ws.write(2, 0, _('Método'), f['head'])
        ws.write(2, 1, _('Patrón'), f['head'])
        ws.write(2, 2, _('Fórmula'), f['head'])
        labels = dict(forecast_engine.method_selection())
        row = 3
        for code, pattern, formula in METHOD_DOCS:
            ws.write(row, 0, labels.get(code, code))
            ws.write(row, 1, pattern)
            ws.write(row, 2, formula, f['wrap'])
            row += 1
        row += 2
        ws.write(row, 0, _('Cálculos'), f['title'])
        row += 2
        ws.write(row, 0, _('Concepto'), f['head'])
        ws.merge_range(row, 1, row, 2, _('Cómo se calcula'), f['head'])
        for name, text in THEORY:
            row += 1
            ws.write(row, 0, name, f['bold'])
            ws.merge_range(row, 1, row, 2, text, f['wrap'])
            ws.set_row(row, 45)
