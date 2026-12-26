# -*- coding: utf-8 -*-
"""Dynamic queries: what the manager asks the agent (or builds by hand) drawn as a chart; a monthly one can be
saved as a new indicator of the dashboard."""
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gf_engine_analysis import GROUP_BY_OPTIONS
from .gf_tools import UNITS

CHART_TYPES = [('line', 'Línea'), ('bar', 'Barras'), ('area', 'Área'), ('pie', 'Torta'), ('scatter', 'Dispersión')]
GROUP_BY_LABELS = {'mes': 'Mes', 'rubro': 'Rubro', 'cuenta': 'Cuenta', 'tercero': 'Tercero', 'producto': 'Producto',
                   'analitica': 'Cuenta analítica'}


class GfQuery(models.Model):
    _name = 'gf.query'
    _description = 'Consulta dinámica'
    _order = 'id desc'

    name = fields.Char(string='Consulta', required=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    user_id = fields.Many2one('res.users', string='Creada por', default=lambda self: self.env.user)
    measure = fields.Char(string='Medida', required=True,
                          help='Variable del motor (ventas, gastos_personal, utilidad_neta...), código de rubro o, '
                               'agrupando por mes, una fórmula como gastos_personal / ventas * 100.')
    group_by = fields.Selection([(k, GROUP_BY_LABELS[k]) for k in GROUP_BY_OPTIONS], string='Agrupar por',
                                required=True, default='mes')
    date_from = fields.Date(string='Desde')
    date_to = fields.Date(string='Hasta')
    chart_type = fields.Selection(CHART_TYPES, string='Tipo de gráfico', default='line', required=True)
    unit = fields.Selection(UNITS, string='Unidad')
    origin = fields.Selection([('ai', 'Agente IA'), ('manual', 'Manual')], string='Origen', default='manual')
    chart_data = fields.Json(string='Gráfico', readonly=True)
    result_html = fields.Html(string='Datos', readonly=True, sanitize=False)
    saveable = fields.Boolean(string='Se puede guardar como indicador', readonly=True)
    kpi_id = fields.Many2one('gf.kpi', string='Indicador creado', readonly=True)

    def action_run(self):
        Engine = self.env['gf.engine'].with_context(gf_cache={})
        for query in self:
            result = Engine._run_query(query.company_id, query.measure, query.group_by, query.date_from,
                                       query.date_to, query.chart_type, unit=query.unit)
            rows = ''.join(f"<tr><td>{r['label']}</td><td class='text-end'>{r['fmt']}</td></tr>" for r in result['rows'])
            query.write({
                'chart_data': {k: result[k] for k in ('labels', 'series', 'chart_type', 'unit')},
                'unit': result['unit'], 'saveable': result.get('saveable', False),
                'result_html': f"<table class='table table-sm'><tr><th>{GROUP_BY_LABELS[query.group_by]}</th>"
                               f"<th class='text-end'>{_('Valor')}</th></tr>{rows}</table>",
            })
        return True

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.action_run()
        return records

    def action_save_as_kpi(self):
        self.ensure_one()
        if not self.saveable:
            raise UserError(_("Solo una consulta agrupada por mes se puede guardar como indicador."))
        code = 'q_' + re.sub(r'[^a-z0-9]+', '_', self.name.lower()).strip('_')[:40]
        if self.env['gf.kpi'].with_context(active_test=False).search_count([('code', '=', code)]):
            code = f'{code}_{self.id}'
        kpi = self.env['gf.kpi'].create({
            'name': self.name, 'code': code, 'category': 'personalizado', 'formula': self.measure,
            'formula_text': self.measure, 'unit': self.unit or 'number', 'company_id': self.company_id.id,
            'query_id': self.id, 'in_health_score': False, 'green_threshold': 0.0, 'red_threshold': 0.0,
            'simple_text': _("Indicador creado desde una consulta: ajuste sus zonas y su meta."),
        })
        self.kpi_id = kpi
        return {'type': 'ir.actions.act_window', 'res_model': 'gf.kpi', 'res_id': kpi.id, 'view_mode': 'form'}
