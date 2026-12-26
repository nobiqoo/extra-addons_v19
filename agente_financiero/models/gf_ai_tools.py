# -*- coding: utf-8 -*-
"""
Tools of the Agente Financiero agent (data/ai_agent_data.xml). The AI never queries
the database: it calls these tools, which run with the user who asks (access rights,
companies and record rules apply) and return figures computed by the engine.

Every result is logged in gf.ai.log and kept in the context of the turn, so the
validator of ai.agent can check that each number of the answer comes from a tool.
"""
import json
import time
from functools import wraps

import psycopg2

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gf_engine import VARIABLE_LABELS
from .gf_kpi import KPI_CATEGORIES
from .gf_tools import add_months, fmt_money, month_end, month_label_long, month_range, month_start, parse_period


def gf_tool(func):
    @wraps(func)
    def wrapper(self, **kwargs):
        start = time.perf_counter()
        error = None
        try:
            self.env['gf.engine']._check_gf_access()
            with self.env.cr.savepoint():
                result = func(self, **kwargs)
        except psycopg2.errors.SerializationFailure:
            raise
        except Exception as e:  # noqa: BLE001 - the model receives the reason in natural language
            error = str(e)
            result = {'ok': False, 'error': error}
        result = self.env['gf.engine']._clean(result)
        collector = self.env.context.get('gf_tool_results')
        if collector is not None:
            collector.append(result)
        self.env['gf.ai.log']._log_tool(func.__name__.removeprefix('_ai_tool_'), kwargs, result, error=error,
                                        duration_ms=int((time.perf_counter() - start) * 1000))
        return json.dumps(result, ensure_ascii=False, default=str)
    return wrapper


class GfAiTools(models.AbstractModel):
    _name = 'gf.ai.tools'
    _description = 'Herramientas del agente Agente Financiero'

    # ── Helpers ─────────────────────────────────────────────────────────────

    @api.model
    def _engine(self):
        return self.env['gf.engine'].with_context(gf_cache={})

    @api.model
    def _company(self):
        return self.env['gf.engine']._get_company()

    @api.model
    def _period(self, value, default=None):
        today = month_start(fields.Date.context_today(self))
        try:
            return parse_period(value, default or today)
        except ValueError as e:
            raise UserError(str(e))

    @api.model
    def _range(self, date_from, date_to):
        """Default: the last closed month."""
        last_closed = add_months(month_start(fields.Date.context_today(self)), -1)
        start = self._period(date_from, last_closed)
        end = self._period(date_to, start)
        if end < start:
            start, end = end, start
        return start, month_end(end)

    @api.model
    def _warnings(self, company, month):
        return [w['message'] for w in self._engine()._data_quality(company, month)]

    # ── Tools ───────────────────────────────────────────────────────────────

    @gf_tool
    def _ai_tool_indicadores(self, periodo=None, categoria=None):
        company = self._company()
        engine = self._engine()
        month = self._period(periodo, add_months(month_start(fields.Date.context_today(self)), -1))
        data = engine._load(company)
        budget = engine._budget_data(company, [month, add_months(month, -1), add_months(month, -12)])
        kpis = engine._kpis(company)
        if categoria:
            kpis = kpis.filtered(lambda k: k.category == categoria)
        rows, snapshots = [], []
        for kpi in kpis:
            snap = engine._kpi_snapshot(kpi, data, month, budget, history=0)
            snap['in_score'] = kpi.in_health_score
            snapshots.append(snap)
            rows.append({k: snap[k] for k in ('code', 'name', 'category_name', 'value', 'value_fmt', 'zone', 'prev_fmt',
                                               'ly_fmt', 'budget_fmt', 'target_fmt', 'simple_text', 'formula_text')}
                        | ({'accion_sugerida': snap['action_text']} if snap['zone'] in ('riesgo', 'atencion') else {}))
        v = engine._variables(data, month)
        health = engine._health(company, snapshots, engine._z_score(company, v)['zone'])
        return {
            'ok': True, 'compania': company.name, 'periodo': month_label_long(month),
            'puntaje_salud': health['score'], 'zona_salud': health['zone'],
            'categorias': [{k: c[k] for k in ('name', 'score', 'zone')} for c in health['categories']],
            'indicadores': rows,
            'recomendaciones': engine._recommendations(company, snapshots, v),
            'avisos_calidad_datos': self._warnings(company, month),
            'nota': _("Los indicadores que mezclan balance y resultados usan los últimos 12 meses."),
        }

    @gf_tool
    def _ai_tool_estado_resultados(self, periodo_desde=None, periodo_hasta=None):
        company = self._company()
        engine = self._engine()
        start, end = self._range(periodo_desde, periodo_hasta)
        data = engine._load(company)
        symbol = company.currency_id.symbol or '$'
        months = month_range(start, end)
        length = len(months)

        def total(month_list):
            result = {}
            for m in month_list:
                for key, value in data.pl_month(m, actual=True).items():
                    result[key] = result.get(key, 0.0) + value
            return result
        actual = total(months)
        previous = total([add_months(m, -length) for m in months])
        last_year = total([add_months(m, -12) for m in months])
        lines = []
        for key in ('ventas', 'costo_ventas', 'utilidad_bruta', 'gastos_personal', 'gastos_admin', 'gastos_ventas',
                    'depreciacion', 'gastos_operacionales', 'utilidad_operacional', 'ebitda',
                    'ingresos_no_operacionales', 'gastos_no_operacionales', 'gastos_fin', 'utilidad_antes_impuestos',
                    'impuesto_renta', 'utilidad_neta'):
            lines.append({'concepto': VARIABLE_LABELS.get(key, key), 'variable': key,
                          'actual': actual.get(key, 0.0), 'actual_fmt': fmt_money(actual.get(key, 0.0), symbol),
                          'periodo_anterior': previous.get(key, 0.0), 'anio_anterior': last_year.get(key, 0.0)})
        drill = engine._make_drill(company, _("Estado de resultados %s", month_label_long(start)), start, end,
                                   rubro_ids=[r.id for r in data.rubros.values() if r.statement == 'pl'])
        return {'ok': True, 'compania': company.name, 'desde': fields.Date.to_string(start),
                'hasta': fields.Date.to_string(end), 'lineas': lines, 'enlace_detalle': drill._url(),
                'avisos_calidad_datos': self._warnings(company, month_start(end))}

    @gf_tool
    def _ai_tool_balance_general(self, periodo=None):
        company = self._company()
        engine = self._engine()
        month = self._period(periodo, add_months(month_start(fields.Date.context_today(self)), -1))
        data = engine._load(company)
        return {'ok': True, 'compania': company.name, **engine._balance_sheet(data, month)}

    @gf_tool
    def _ai_tool_explicar_variacion(self, concepto, periodo_desde=None, periodo_hasta=None, comparar_con=None):
        company = self._company()
        engine = self._engine()
        start, end = self._range(periodo_desde, periodo_hasta)
        comparar_con = comparar_con or 'periodo_anterior'
        b_from = b_to = None
        if comparar_con == 'anio_anterior':
            b_from, b_to = add_months(start, -12), month_end(add_months(end, -12))
        result = engine._explain_variance(company, concepto, start, end, b_from, b_to,
                                          vs_budget=comparar_con == 'presupuesto')
        result['ok'] = True
        result['avisos_calidad_datos'] = self._warnings(company, month_start(end))
        return result

    @gf_tool
    def _ai_tool_detalle(self, concepto, agrupar_por='cuenta', periodo_desde=None, periodo_hasta=None):
        company = self._company()
        engine = self._engine()
        start, end = self._range(periodo_desde, periodo_hasta)
        if agrupar_por == 'tercero' and not self.env.user.has_group('agente_financiero.group_gf_payroll'):
            data = engine._load(company)
            components, _label, _better = engine._concept_components(data, concepto)
            if any(r.sensitive for r, _f in components):
                return {'ok': False, 'error': _("El detalle por tercero de la nómina no está disponible: "
                                               "se muestra solo agregado.")}
        result = engine._run_query(company, concepto, agrupar_por, start, end)
        drill = engine._make_drill(company, f"{concepto} {month_label_long(start)}", start, end,
                                   rubro_ids=result.get('drill_rubro_ids'))
        return {'ok': True, 'concepto': concepto, 'agrupado_por': agrupar_por, 'periodo': result.get('periodo'),
                'filas': result['rows'], 'enlace_detalle': drill._url()}

    @gf_tool
    def _ai_tool_diagnostico(self, modelo, periodo=None):
        company = self._company()
        engine = self._engine()
        month = self._period(periodo, add_months(month_start(fields.Date.context_today(self)), -1))
        data = engine._load(company)
        if modelo == 'dupont':
            result = engine._dupont(data, month)
        elif modelo == 'zscore':
            result = engine._zscore_history(data, month, history=12)
            result['componentes'] = dict(zip(['X1 capital de trabajo/activo', 'X2 utilidades retenidas/activo',
                                              'X3 utilidad operacional/activo', 'X4 patrimonio/pasivo',
                                              'X5 ventas/activo'], result.pop('x')))
        elif modelo == 'eva':
            result = engine._eva_history(data, month, history=12)
        elif modelo == 'bsc':
            result = engine._bsc(data, month)
        else:
            dashboard = engine.get_dashboard(company.id, month.strftime('%Y-%m'), sections=[])
            result = {'salud': dashboard['health'], 'recomendaciones': dashboard['recommendations']}
        result['ok'] = True
        result['periodo'] = month_label_long(month)
        return result

    @gf_tool
    def _ai_tool_flujo_caja(self, escenario_id=None):
        company = self._company()
        engine = self._engine()
        params = None
        if escenario_id:
            scenario = self.env['gf.scenario'].browse(int(escenario_id)).exists()
            if not scenario:
                raise UserError(_("No existe el escenario %s.", escenario_id))
            params = scenario._params()
        result = engine._cashflow(company, params)
        result['ok'] = True
        for week in result['weeks']:
            week['detail'] = {k: v for k, v in week['detail'].items() if v}
        return result

    @gf_tool
    def _ai_tool_proyeccion(self, meses=12):
        company = self._company()
        result = self._engine()._projection(company, months=max(1, min(int(meses or 12), 24)))
        result.pop('escenario', None)
        result.pop('diferencia', None)
        result.pop('diferencia_fmt', None)
        result['ok'] = True
        return result

    @gf_tool
    def _ai_tool_simular_escenario(self, nombre, descripcion=None, var_precio=None, var_volumen=None, var_costo=None,
                                   var_gastos=None, var_personal=None, trm=None, dias_cobro_extra=None, cliente=None,
                                   cliente_dias_extra=None):
        company = self._company()
        partner = self.env['res.partner']
        if cliente:
            partner = partner.search([('name', 'ilike', cliente), ('customer_rank', '>', 0)], limit=1) or \
                partner.search([('name', 'ilike', cliente)], limit=1)
            if not partner:
                raise UserError(_("No encontré el cliente «%s».", cliente))
        scenario = self.env['gf.scenario'].create({
            'name': nombre, 'description': descripcion, 'company_id': company.id,
            'var_precio': var_precio or 0.0, 'var_volumen': var_volumen or 0.0, 'var_costo': var_costo or 0.0,
            'var_gastos': var_gastos or 0.0, 'var_personal': var_personal or 0.0, 'trm': trm or 0.0,
            'dias_cobro_extra': int(dias_cobro_extra or 0), 'partner_id': partner.id or False,
            'partner_dias_extra': int(cliente_dias_extra or 0),
        })
        result = scenario.result_json or {}
        projection, cash = result.get('proyeccion', {}), result.get('caja', {})
        return {
            'ok': True, 'escenario_id': scenario.id, 'enlace': f'/odoo/gf.scenario/{scenario.id}',
            'parametros_aplicados': result.get('parametros'),
            'totales_12_meses_base': projection.get('totales_fmt', {}).get('base'),
            'totales_12_meses_escenario': projection.get('totales_fmt', {}).get('escenario'),
            'diferencia_12_meses': projection.get('diferencia_fmt'),
            'caja': {k: v for k, v in cash.items() if not k.startswith('series') and k != 'labels'},
            'nota': _("Los parámetros quedaron guardados en el escenario y se pueden editar."),
        }

    @gf_tool
    def _ai_tool_evaluar_inversion(self, nombre, valor, vida_util, ingresos_anuales=None, costos_anuales=None,
                                   ahorros_anuales=None, gastos_operacion_anuales=None, valor_residual=None,
                                   crecimiento=None, porcentaje_financiado=None, tasa_credito=None, plazo_credito=None,
                                   fecha=None, tasa_descuento=None):
        company = self._company()
        vals = {
            'name': nombre, 'company_id': company.id, 'amount': valor, 'useful_life': int(vida_util),
            'annual_revenue': ingresos_anuales or 0.0, 'annual_cost': costos_anuales or 0.0,
            'use_historical_margin': not costos_anuales, 'annual_savings': ahorros_anuales or 0.0,
            'annual_opex': gastos_operacion_anuales or 0.0, 'residual_value': valor_residual or 0.0,
            'growth_rate': crecimiento or 0.0, 'financed_pct': porcentaje_financiado or 0.0,
            'loan_rate': tasa_credito or 0.0, 'loan_years': int(plazo_credito or 3),
        }
        if fecha:
            vals['date'] = fields.Date.to_date(fecha)
        if tasa_descuento:
            vals['discount_rate'] = tasa_descuento
        investment = self.env['gf.investment'].create(vals)
        investment.action_compute()
        result = dict(investment.result_json or {})
        result.update({'ok': True, 'inversion_id': investment.id, 'enlace': f'/odoo/gf.investment/{investment.id}',
                       'flujos_por_anio': [{'anio': y.year, 'flujo_caja_libre': y.fcf, 'ebitda': y.ebitda}
                                           for y in investment.year_ids],
                       'nota': _("Decisión de la gerencia: muestra siempre los supuestos y la sensibilidad.")})
        return result

    @gf_tool
    def _ai_tool_inventario(self, senal=None, clase_abc=None, producto=None, limite=15):
        company = self._company()
        Line = self.env['gf.inventory.line']
        if 'stock.quant' not in self.env:
            return {'ok': False, 'error': _("La compañía no usa el módulo de Inventario.")}
        if not Line.search_count([('company_id', '=', company.id)]):
            Line._refresh(company)
        domain = [('company_id', '=', company.id)]
        if senal:
            domain.append(('signal', '=', senal))
        if clase_abc:
            domain.append(('abc', '=', clase_abc.upper()[:1]))
        if producto:
            domain.append(('product_id', 'ilike', producto))
        lines = Line.search(domain, limit=max(1, min(int(limite or 15), 50)))
        engine = self._engine()
        trm = engine._trm_info(company)
        summary = engine._inventory_dashboard(company)
        signals = dict(Line._fields['signal'].selection)
        return {
            'ok': True,
            'trm': {k: trm[k] for k in ('currency', 'trm', 'avg90', 'budget')} if trm else None,
            'resumen_senales': summary.get('signals'),
            'valor_total_inventario': summary.get('total_value_fmt'),
            'productos': [{
                'producto': l.product_id.display_name, 'senal': signals.get(l.signal), 'razon': l.reason,
                'abc_xyz': l.abc_xyz, 'existencias': l.qty, 'valor': l.value, 'cobertura_dias': l.coverage,
                'dias_sin_movimiento': l.idle_days, 'punto_reorden': l.reorder, 'cantidad_sugerida': l.suggested,
                'tiempo_entrega': l.lead, 'costo_promedio': l.cost, 'costo_reposicion': l.replacement,
                'precio_venta': l.sale_price, 'margen_reposicion_pct': l.margin_replacement,
            } for l in lines],
            'nota': _("El sistema no predice el dólar: compara la TRM de hoy con su promedio de 90 días y la presupuestada."),
        }

    @gf_tool
    def _ai_tool_consulta_dinamica(self, nombre, medida, agrupar_por='mes', periodo_desde=None, periodo_hasta=None,
                                   grafico=None):
        company = self._company()
        start, end = None, None
        if periodo_desde or periodo_hasta:
            start, end = self._range(periodo_desde, periodo_hasta)
        query = self.env['gf.query'].create({
            'name': nombre, 'company_id': company.id, 'measure': medida, 'group_by': agrupar_por or 'mes',
            'date_from': start, 'date_to': end, 'chart_type': grafico or ('line' if agrupar_por in (None, 'mes') else 'bar'),
            'origin': 'ai',
        })
        chart = query.chart_data or {}
        return {'ok': True, 'consulta_id': query.id, 'enlace_grafico': f'/odoo/gf.query/{query.id}',
                'etiquetas': chart.get('labels'), 'series': chart.get('series'), 'unidad': query.unit,
                'se_puede_guardar_como_indicador': query.saveable}

    @gf_tool
    def _ai_tool_calidad_datos(self, periodo=None):
        company = self._company()
        month = self._period(periodo)
        return {'ok': True, 'avisos': self._warnings(company, month),
                'cubo_actualizado': fields.Datetime.to_string(company.gf_cube_last_build) if company.gf_cube_last_build else None}

    @gf_tool
    def _ai_tool_catalogo(self):
        """Variables, rubros and indicators the agent can ask for."""
        rubros = self.env['gf.rubro'].search([])
        return {
            'ok': True,
            'variables_resultados': {k: v for k, v in VARIABLE_LABELS.items()},
            'rubros': [{'codigo': r.code, 'nombre': r.name, 'grupo': r.group} for r in rubros],
            'indicadores': [{'codigo': k.code, 'nombre': k.name, 'categoria': dict(KPI_CATEGORIES).get(k.category),
                             'formula': k.formula_text or k.formula} for k in self._engine()._kpis(self._company())],
        }


    # ── Reports and files ───────────────────────────────────────────────────

    @api.model
    def _tool_data(self, tool, **kwargs):
        """Result of another tool as a dict (also kept for the validator of the turn)."""
        result = json.loads(getattr(self, f'_ai_tool_{tool}')(**kwargs))
        if not result.get('ok', True):
            raise UserError(result.get('error') or _("No se pudieron calcular las cifras de %s.", tool))
        return result

    @gf_tool
    def _ai_tool_generar_informe(self, titulo=None, periodo=None, periodo_desde=None, secciones=None, resumen=None,
                                 comentarios=None, recomendaciones=None):
        from .ai_agent import unverified_numbers  # noqa: PLC0415 - ai_agent imports this module's helpers
        from .gf_report import SECTIONS  # noqa: PLC0415
        company = self._company()
        start, end = self._range(periodo_desde or periodo, periodo)
        month = month_start(end)
        codes = [code for code, _label in SECTIONS]
        secciones = [s for s in (secciones or codes) if s in codes] or codes
        comentarios = {k: v for k, v in (comentarios or {}).items() if k in codes and v}
        recomendaciones = [r for r in (recomendaciones or []) if r]
        data = {}
        if 'indicadores' in secciones or 'recomendaciones' in secciones:
            data['indicadores'] = self._tool_data('indicadores', periodo=month.strftime('%Y-%m'))
        if 'resultados' in secciones:
            data['resultados'] = self._tool_data('estado_resultados', periodo_desde=start.strftime('%Y-%m'),
                                                 periodo_hasta=month.strftime('%Y-%m'))
        if 'balance' in secciones:
            data['balance'] = self._tool_data('balance_general', periodo=month.strftime('%Y-%m'))
        if 'flujo_caja' in secciones:
            data['flujo_caja'] = self._tool_data('flujo_caja')
        # The commentary of the AI goes into a document: its figures must come from the data, like in the chat
        text = '\n'.join([resumen or '', *comentarios.values(), *recomendaciones])
        missing = unverified_numbers(text, [data, *(self.env.context.get('gf_tool_results') or [])])
        if missing:
            raise UserError(_(
                "El texto del informe tiene cifras que no vienen de los datos: %s. Escríbelo de nuevo usando solo "
                "cifras devueltas por las herramientas, tal como vienen.", ', '.join(missing[:10])))
        period = month_label_long(start) if start == month else \
            _("%(desde)s a %(hasta)s", desde=month_label_long(start), hasta=month_label_long(month))
        report = self.env['gf.report'].create({
            'name': titulo or _("Informe gerencial %s", period),
            'kind': 'gerencial', 'company_id': company.id,
            'date_from': start, 'date_to': end, 'period_label': period,
            'sections': ','.join(secciones), 'summary': resumen or False,
            'comments': comentarios, 'recommendations': recomendaciones, 'data': data,
            'conversation': self.env.context.get('gf_conversation') or False,
        })
        report._render_files()
        return {
            'ok': True, 'informe': report.name, 'periodo': period,
            'secciones': [label for code, label in report._section_list()],
            'pdf': report._download_url(report.pdf_id), 'excel': report._download_url(report.xlsx_id),
            'instruccion': _("Entrega los archivos como enlaces Markdown: [Descargar PDF](pdf) y "
                             "[Descargar Excel](excel), con una frase de lo que contiene el informe."),
        }

    @gf_tool
    def _ai_tool_exportar_informe(self, informe, formato='pdf', periodo_desde=None, periodo_hasta=None,
                                  comparar=None):
        from .gf_report import FINANCIAL_REPORTS, XLSX_MIMETYPE  # noqa: PLC0415
        if informe not in FINANCIAL_REPORTS:
            raise UserError(_("Informe desconocido: %(i)s. Opciones: %(o)s.", i=informe, o=', '.join(FINANCIAL_REPORTS)))
        if formato not in ('pdf', 'xlsx'):
            raise UserError(_("Formato desconocido: %s. Usa pdf o xlsx.", formato))
        company = self._company()
        start, end = self._range(periodo_desde, periodo_hasta)
        xmlid, label = FINANCIAL_REPORTS[informe]
        account_report = self.env.ref(f'agente_financiero.{xmlid}').with_company(company)
        options = account_report.get_options({
            'date': {'date_from': fields.Date.to_string(start), 'date_to': fields.Date.to_string(end),
                     'filter': 'custom', 'mode': 'single' if informe == 'situacion_financiera' else 'range'},
            'comparison': {'filter': comparar, 'number_period': 1} if comparar in ('previous_period', 'same_last_year')
            else {'filter': 'no_comparison'},
        })
        exported = account_report.export_to_pdf(options) if formato == 'pdf' else account_report.export_to_xlsx(options)
        period = month_label_long(start) if month_start(start) == month_start(end) else \
            _("%(desde)s a %(hasta)s", desde=month_label_long(start), hasta=month_label_long(month_start(end)))
        report = self.env['gf.report'].create({
            'name': f'{label} {period}', 'kind': 'financiero', 'company_id': company.id,
            'date_from': start, 'date_to': end, 'period_label': period,
            'conversation': self.env.context.get('gf_conversation') or False,
        })
        attachment = report._attach(exported['file_content'], report._file_name(formato),
                                    'application/pdf' if formato == 'pdf' else XLSX_MIMETYPE)
        report.write({'pdf_id' if formato == 'pdf' else 'xlsx_id': attachment.id})
        return {
            'ok': True, 'informe': report.name, 'formato': formato.upper(), 'enlace': report._download_url(attachment),
            'instruccion': _("Entrega el archivo como enlace Markdown, por ejemplo [Descargar %s](enlace).",
                             'PDF' if formato == 'pdf' else 'Excel'),
        }
