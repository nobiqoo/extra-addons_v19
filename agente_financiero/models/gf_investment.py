# -*- coding: utf-8 -*-
"""Investment evaluation: incremental cash flow, NPV, IRR, payback, sensitivity and impact on cash and ratios."""
from dateutil.relativedelta import relativedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

from .gf_tools import annuity_payment, div, fmt_money, fmt_number, irr, month_start, npv, payback


class GfInvestment(models.Model):
    _name = 'gf.investment'
    _description = 'Evaluación de inversión'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string='Inversión', required=True, tracking=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one('res.users', string='Responsable', default=lambda self: self.env.user)
    state = fields.Selection([('draft', 'En evaluación'), ('approved', 'Aprobada'), ('rejected', 'Rechazada')],
                             string='Decisión de la gerencia', default='draft', required=True, tracking=True)
    date = fields.Date(string='Fecha de la inversión', required=True, default=fields.Date.context_today)
    amount = fields.Monetary(string='Valor de la inversión', required=True, tracking=True)
    useful_life = fields.Integer(string='Vida útil (años)', required=True, default=5)
    residual_value = fields.Monetary(string='Valor residual al final')
    annual_revenue = fields.Monetary(string='Ingresos adicionales al año')
    annual_cost = fields.Monetary(string='Costos adicionales al año',
                                  help='Si se deja en cero y hay ingresos, se usa el margen bruto real de los últimos 12 meses.')
    use_historical_margin = fields.Boolean(string='Usar el margen bruto real para el costo', default=True)
    annual_savings = fields.Monetary(string='Ahorros al año')
    annual_opex = fields.Monetary(string='Gastos de operación adicionales al año')
    growth_rate = fields.Float(string='Crecimiento anual de los flujos (%)')
    discount_rate = fields.Float(string='Tasa de descuento (%)',
                                 default=lambda self: self.env.company.gf_discount_rate)
    tax_rate = fields.Float(string='Tarifa de renta (%)', default=lambda self: self.env.company.gf_tax_rate)
    financed_pct = fields.Float(string='Parte financiada (%)')
    loan_rate = fields.Float(string='Tasa del crédito (% E.A.)',
                             help='Si se deja en cero se usa el costo real de la deuda de la compañía.')
    loan_years = fields.Integer(string='Plazo del crédito (años)', default=3)
    note = fields.Text(string='Supuestos y comentarios')

    npv_value = fields.Monetary(string='VPN', readonly=True)
    irr_value = fields.Float(string='TIR (%)', readonly=True)
    payback_simple = fields.Float(string='Payback simple (años)', readonly=True)
    payback_discounted = fields.Float(string='Payback descontado (años)', readonly=True)
    historical_margin = fields.Float(string='Margen bruto real usado (%)', readonly=True)
    used_loan_rate = fields.Float(string='Tasa de crédito usada (%)', readonly=True)
    recommendation = fields.Selection([('viable', 'Viable'), ('review', 'Revisar'), ('not_viable', 'No viable')],
                                      string='Lectura del motor', readonly=True)
    result_html = fields.Html(string='Resultado', readonly=True, sanitize=False)
    result_json = fields.Json(string='Datos del resultado', readonly=True)
    chart_data = fields.Json(string='Gráfico de flujos', readonly=True)
    year_ids = fields.One2many('gf.investment.year', 'investment_id', string='Flujo por año', readonly=True)

    def _inputs_check(self):
        for inv in self:
            if inv.amount <= 0 or inv.useful_life <= 0:
                raise UserError(_("Indica el valor de la inversión y la vida útil."))
            if not (inv.annual_revenue or inv.annual_savings):
                raise UserError(_("Indica los ingresos o los ahorros que espera la inversión."))

    def action_compute(self):
        self._inputs_check()
        for inv in self:
            inv._compute_evaluation()
        return True

    def action_approve(self):
        self.state = 'approved'

    def action_reject(self):
        self.state = 'rejected'

    def action_draft(self):
        self.state = 'draft'

    def action_ask(self):
        self.ensure_one()
        return self.env['gf.engine'].action_ask(
            _("Analiza la evaluación de la inversión «%(n)s» (id %(id)s): ¿es conveniente, qué riesgos tiene y cómo "
              "conviene financiarla?", n=self.name, id=self.id), self.company_id.id)

    def _cashflows(self, revenue_factor=1.0, rate=None):
        """Annual unlevered free cash flows; [0] is the investment."""
        self.ensure_one()
        tax = self.tax_rate / 100.0
        depreciation = (self.amount - self.residual_value) / self.useful_life
        flows = [-self.amount]
        rows = []
        margin = self.historical_margin / 100.0 if self.use_historical_margin and not self.annual_cost else None
        for year in range(1, self.useful_life + 1):
            growth = (1 + self.growth_rate / 100.0) ** (year - 1)
            revenue = self.annual_revenue * growth * revenue_factor
            cost = revenue * (1 - margin) if margin is not None else self.annual_cost * growth * revenue_factor
            savings = self.annual_savings * growth * revenue_factor
            opex = self.annual_opex * growth
            ebitda = revenue - cost + savings - opex
            ebit = ebitda - depreciation
            taxes = max(0.0, ebit) * tax
            fcf = ebit - taxes + depreciation
            if year == self.useful_life:
                fcf += self.residual_value
            flows.append(fcf)
            rows.append({'year': year, 'revenue': revenue, 'cost': cost, 'savings': savings, 'opex': opex,
                         'ebitda': ebitda, 'depreciation': depreciation, 'ebit': ebit, 'taxes': taxes, 'fcf': fcf})
        return flows, rows

    def _compute_evaluation(self):
        self.ensure_one()
        company = self.company_id
        symbol = company.currency_id.symbol or '$'
        Engine = self.env['gf.engine'].with_context(gf_cache={})
        data = Engine._load(company)
        v = Engine._variables(data, month_start(fields.Date.context_today(self)))
        self.historical_margin = (div(v['utilidad_bruta_12m'], v['ventas_12m']) or 0.0) * 100
        self.used_loan_rate = self.loan_rate or v['kd'] or company.gf_discount_rate
        rate = self.discount_rate / 100.0
        flows, rows = self._cashflows()
        npv_value = npv(rate, flows)
        irr_value = irr(flows)
        pb = payback(flows)
        pbd = payback(flows, rate)
        # Sensitivity: revenue ±10/20 % and rate ±2 points
        factors = [0.8, 0.9, 1.0, 1.1, 1.2]
        rates = [self.discount_rate - 2, self.discount_rate, self.discount_rate + 2]
        sensitivity = [[npv(r / 100.0, self._cashflows(f)[0]) for r in rates] for f in factors]
        # Financing
        financed = self.amount * self.financed_pct / 100.0
        loan_rate = self.used_loan_rate / 100.0
        monthly_rate = (1 + loan_rate) ** (1 / 12.0) - 1
        months = max(self.loan_years, 1) * 12
        installment = annuity_payment(financed, monthly_rate, months) if financed else 0.0
        interest_year1 = 0.0
        balance = financed
        for _m in range(min(12, months)):
            interest = balance * monthly_rate
            interest_year1 += interest
            balance -= installment - interest
        # Impact on the 13 week cash flow
        extra = [(self.date, -(self.amount - financed))]
        if installment:
            for i in range(1, 4):
                extra.append((self.date + relativedelta(months=i), -installment))
        cash_base = Engine._cashflow(company)
        cash_after = Engine._cashflow(company, extra_items=extra)
        below = [w['label'] for w in cash_after['weeks'] if w['below_min']]
        # Impact on ratios
        year1 = rows[0]
        debt_before = div(v['pasivo_total'], v['activo_total'])
        debt_after = div(v['pasivo_total'] + financed, v['activo_total'] + self.amount)
        coverage_before = div(v['utilidad_operacional_12m'], v['gastos_fin_12m'])
        coverage_after = div(v['utilidad_operacional_12m'] + year1['ebit'], v['gastos_fin_12m'] + interest_year1)
        ebitda_m_before = div(v['ebitda_12m'], v['ventas_12m'])
        ebitda_m_after = div(v['ebitda_12m'] + year1['ebitda'], v['ventas_12m'] + year1['revenue'])
        if npv_value > 0 and not below and (irr_value or 0) * 100 > self.discount_rate:
            recommendation = 'viable'
        elif npv_value > 0:
            recommendation = 'review'
        else:
            recommendation = 'not_viable'
        self.write({
            'npv_value': npv_value, 'irr_value': irr_value * 100 if irr_value is not None else 0.0,
            'payback_simple': pb or 0.0, 'payback_discounted': pbd or 0.0, 'recommendation': recommendation,
        })
        self.year_ids = [(5, 0, 0)] + [(0, 0, {k: r[k] for k in ('year', 'revenue', 'cost', 'savings', 'opex', 'ebitda',
                                                                  'depreciation', 'ebit', 'taxes', 'fcf')}) for r in rows]
        cumulative, acc = [], 0.0
        for f in flows:
            acc += f
            cumulative.append(round(acc, 2))
        self.chart_data = {'chart_type': 'bar', 'unit': 'currency', 'labels': [self.env._("Año %s", i) for i in range(len(flows))],
                           'series': [{'name': _("Flujo de caja libre"), 'data': [round(f, 2) for f in flows]},
                                      {'name': _("Acumulado"), 'data': cumulative, 'type': 'line'}]}
        result = {
            'vpn': npv_value, 'tir': irr_value, 'payback': pb, 'payback_descontado': pbd,
            'tasa_descuento': self.discount_rate, 'margen_historico': self.historical_margin,
            'cuota_mensual_credito': installment, 'intereses_ano1': interest_year1, 'financiado': financed,
            'sensibilidad': {'factores_ingreso': factors, 'tasas': rates, 'vpn': sensitivity},
            'caja': {'minimo_antes': cash_base['lowest']['closing'], 'minimo_despues': cash_after['lowest']['closing'],
                     'caja_minima': company.gf_min_cash, 'semanas_bajo_minimo': below},
            'indicadores': {'endeudamiento_antes': debt_before, 'endeudamiento_despues': debt_after,
                            'cobertura_antes': coverage_before, 'cobertura_despues': coverage_after,
                            'margen_ebitda_antes': ebitda_m_before, 'margen_ebitda_despues': ebitda_m_after},
            'lectura': dict(self._fields['recommendation'].selection)[recommendation],
        }
        self.result_json = Engine._clean(result)
        self.result_html = self._render_result(result, symbol)

    def _render_result(self, r, symbol):
        def pct(x):
            return f"{fmt_number(x * 100, 1)} %" if x is not None else '—'

        def ratio(x):
            return fmt_number(x, 2) if x is not None else '—'
        sens_rows = ''.join(
            f"<tr><td>{'+' if f > 1 else ''}{round((f - 1) * 100)} %</td>" +
            ''.join(f"<td class='text-end'>{fmt_money(val, symbol, short=True)}</td>" for val in row) + '</tr>'
            for f, row in zip(r['sensibilidad']['factores_ingreso'], r['sensibilidad']['vpn']))
        rate_heads = ''.join(f"<th class='text-end'>{fmt_number(t, 1)} %</th>" for t in r['sensibilidad']['tasas'])
        cash = r['caja']
        cash_msg = _("La caja no baja del mínimo en las próximas 13 semanas.") if not cash['semanas_bajo_minimo'] else \
            _("Atención: con la inversión la caja queda por debajo del mínimo en %(w)s. Conviene financiar una parte "
              "mayor o diferir la compra.", w=', '.join(cash['semanas_bajo_minimo'][:4]))
        ind = r['indicadores']
        tir = pct(r['tir']) if r['tir'] is not None else _("no se puede calcular")
        return f"""
<div class="gf-investment-result">
  <p><b>{_("Lectura del motor")}: {r['lectura']}</b> — {_("Decisión de la gerencia: la IA y el motor sugieren, no deciden.")}</p>
  <table class="table table-sm">
    <tr><td>{_("VPN a")} {fmt_number(r['tasa_descuento'], 1)} %</td><td class="text-end"><b>{fmt_money(r['vpn'], symbol)}</b></td></tr>
    <tr><td>{_("TIR")}</td><td class="text-end">{tir}</td></tr>
    <tr><td>{_("Payback simple")}</td><td class="text-end">{fmt_number(r['payback'], 1) + ' ' + _("años") if r['payback'] else _("no se recupera")}</td></tr>
    <tr><td>{_("Payback descontado")}</td><td class="text-end">{fmt_number(r['payback_descontado'], 1) + ' ' + _("años") if r['payback_descontado'] else _("no se recupera")}</td></tr>
    <tr><td>{_("Margen bruto real usado")}</td><td class="text-end">{fmt_number(r['margen_historico'], 1)} %</td></tr>
    <tr><td>{_("Cuota mensual del crédito")}</td><td class="text-end">{fmt_money(r['cuota_mensual_credito'], symbol)}</td></tr>
  </table>
  <p><b>{_("Impacto en caja")}</b>: {_("mínimo proyectado")} {fmt_money(cash['minimo_antes'], symbol)} → {fmt_money(cash['minimo_despues'], symbol)}. {cash_msg}</p>
  <p><b>{_("Impacto en indicadores (año 1)")}</b></p>
  <table class="table table-sm">
    <tr><th></th><th class="text-end">{_("Antes")}</th><th class="text-end">{_("Después")}</th></tr>
    <tr><td>{_("Endeudamiento")}</td><td class="text-end">{pct(ind['endeudamiento_antes'])}</td><td class="text-end">{pct(ind['endeudamiento_despues'])}</td></tr>
    <tr><td>{_("Cobertura de intereses")}</td><td class="text-end">{ratio(ind['cobertura_antes'])}</td><td class="text-end">{ratio(ind['cobertura_despues'])}</td></tr>
    <tr><td>{_("Margen EBITDA")}</td><td class="text-end">{pct(ind['margen_ebitda_antes'])}</td><td class="text-end">{pct(ind['margen_ebitda_despues'])}</td></tr>
  </table>
  <p><b>{_("Sensibilidad del VPN")}</b> ({_("ingresos en filas, tasa en columnas")})</p>
  <table class="table table-sm"><tr><th>{_("Ingresos")}</th>{rate_heads}</tr>{sens_rows}</table>
</div>"""


class GfInvestmentYear(models.Model):
    _name = 'gf.investment.year'
    _description = 'Flujo anual de la inversión'
    _order = 'investment_id, year'

    investment_id = fields.Many2one('gf.investment', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='investment_id.currency_id')
    year = fields.Integer(string='Año')
    revenue = fields.Monetary(string='Ingresos')
    cost = fields.Monetary(string='Costos')
    savings = fields.Monetary(string='Ahorros')
    opex = fields.Monetary(string='Gastos de operación')
    ebitda = fields.Monetary(string='EBITDA')
    depreciation = fields.Monetary(string='Depreciación')
    ebit = fields.Monetary(string='Utilidad operacional')
    taxes = fields.Monetary(string='Impuestos')
    fcf = fields.Monetary(string='Flujo de caja libre')
