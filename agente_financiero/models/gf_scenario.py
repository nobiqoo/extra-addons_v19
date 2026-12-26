# -*- coding: utf-8 -*-
"""Named "what if" scenarios: editable assumptions, compared against the base projection and cash flow."""
from odoo import _, api, fields, models

from .gf_tools import fmt_money


class GfScenario(models.Model):
    _name = 'gf.scenario'
    _description = 'Escenario qué pasa si'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string='Escenario', required=True, tracking=True)
    description = fields.Text(string='Supuesto en palabras', help='Cómo lo pidió el gerente, por ejemplo «sube precios 5 %».')
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    user_id = fields.Many2one('res.users', string='Creado por', default=lambda self: self.env.user)
    var_precio = fields.Float(string='Variación de precios (%)', tracking=True)
    var_volumen = fields.Float(string='Variación de unidades vendidas (%)', tracking=True)
    var_costo = fields.Float(string='Variación del costo unitario (%)', tracking=True)
    var_gastos = fields.Float(string='Variación de gastos generales (%)', tracking=True)
    var_personal = fields.Float(string='Variación de gastos de personal (%)', tracking=True)
    trm = fields.Float(string='Nueva TRM', tracking=True,
                       help='Recalcula el costo de la parte de las compras en dólares (ver Ajustes).')
    dias_cobro_extra = fields.Integer(string='Días adicionales de cobro (todos los clientes)', tracking=True)
    partner_id = fields.Many2one('res.partner', string='Cliente con nuevo plazo')
    partner_dias_extra = fields.Integer(string='Días adicionales de ese cliente')

    utilidad_base = fields.Monetary(string='Utilidad neta 12 meses (base)', readonly=True)
    utilidad_escenario = fields.Monetary(string='Utilidad neta 12 meses (escenario)', readonly=True)
    ebitda_base = fields.Monetary(string='EBITDA 12 meses (base)', readonly=True)
    ebitda_escenario = fields.Monetary(string='EBITDA 12 meses (escenario)', readonly=True)
    caja_min_base = fields.Monetary(string='Caja mínima 13 semanas (base)', readonly=True)
    caja_min_escenario = fields.Monetary(string='Caja mínima 13 semanas (escenario)', readonly=True)
    result_json = fields.Json(string='Resultado', readonly=True)
    chart_data = fields.Json(string='Utilidad mensual', readonly=True)
    cash_chart_data = fields.Json(string='Caja semanal', readonly=True)
    result_html = fields.Html(string='Comparación', readonly=True, sanitize=False)
    computed_on = fields.Datetime(string='Calculado el', readonly=True)

    def _params(self):
        self.ensure_one()
        return {
            'var_precio': self.var_precio, 'var_volumen': self.var_volumen, 'var_costo': self.var_costo,
            'var_gastos': self.var_gastos, 'var_personal': self.var_personal, 'trm': self.trm,
            'dias_cobro_extra': self.dias_cobro_extra,
            'partner_id': self.partner_id.commercial_partner_id.id if self.partner_id else None,
            'partner_dias_extra': self.partner_dias_extra,
        }

    def action_compute(self):
        Engine = self.env['gf.engine']
        for scenario in self:
            company = scenario.company_id
            symbol = company.currency_id.symbol or '$'
            result = Engine.with_context(gf_cache={})._scenario_compare(company, scenario._params())
            projection, cash = result['proyeccion'], result['caja']
            scenario.write({
                'utilidad_base': projection['base']['totals']['utilidad_neta'],
                'utilidad_escenario': projection['escenario']['totals']['utilidad_neta'],
                'ebitda_base': projection['base']['totals']['ebitda'],
                'ebitda_escenario': projection['escenario']['totals']['ebitda'],
                'caja_min_base': cash['base_minimo'], 'caja_min_escenario': cash['escenario_minimo'],
                'result_json': Engine._clean(result), 'computed_on': fields.Datetime.now(),
                'chart_data': {'chart_type': 'line', 'unit': 'currency', 'labels': projection['labels'],
                               'series': [{'name': _("Base"), 'data': projection['base']['rows']['utilidad_neta']},
                                          {'name': _("Escenario"), 'data': projection['escenario']['rows']['utilidad_neta']}]},
                'cash_chart_data': {'chart_type': 'line', 'unit': 'currency', 'labels': cash['labels'],
                                    'series': [{'name': _("Base"), 'data': cash['series_base']},
                                               {'name': _("Escenario"), 'data': cash['series_escenario']}]},
                'result_html': scenario._render(projection, cash, symbol),
            })
        return True

    def _render(self, projection, cash, symbol):
        labels = {
            'ventas': _("Ventas"), 'costo_ventas': _("Costo de ventas"), 'utilidad_bruta': _("Utilidad bruta"),
            'gastos_operacionales': _("Gastos operacionales"), 'ebitda': _("EBITDA"),
            'utilidad_operacional': _("Utilidad operacional"), 'utilidad_neta': _("Utilidad neta"),
        }
        rows = ''.join(
            f"<tr><td>{label}</td><td class='text-end'>{fmt_money(projection['base']['totals'][key], symbol)}</td>"
            f"<td class='text-end'>{fmt_money(projection['escenario']['totals'][key], symbol)}</td>"
            f"<td class='text-end'><b>{fmt_money(projection['diferencia'][key], symbol)}</b></td></tr>"
            for key, label in labels.items())
        weeks = cash['semanas_bajo_minimo_escenario']
        warning = (f"<p class='text-danger'>{_('Con este escenario la caja queda por debajo del mínimo en')} "
                   f"{', '.join(weeks[:5])}.</p>") if weeks else ''
        return f"""
<p><b>{_("Próximos 12 meses")}</b> — {projection['metodo']}</p>
<table class="table table-sm">
<tr><th></th><th class="text-end">{_("Base")}</th><th class="text-end">{_("Escenario")}</th><th class="text-end">{_("Diferencia")}</th></tr>
{rows}
</table>
<p><b>{_("Caja 13 semanas")}</b>: {_("punto más bajo")} {cash['base_minimo_fmt']} → {cash['escenario_minimo_fmt']}; {_("saldo final")} {cash['base_final_fmt']} → {cash['escenario_final_fmt']}.</p>
{warning}"""

    def action_ask(self):
        self.ensure_one()
        return self.env['gf.engine'].action_ask(
            _("Explícame el escenario «%(n)s» (id %(id)s) frente al escenario base y qué decisión sugieres.",
              n=self.name, id=self.id), self.company_id.id)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.action_compute()
        return records
