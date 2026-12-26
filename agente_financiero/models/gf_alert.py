# -*- coding: utf-8 -*-
"""Threshold and anomaly alerts, and the weekly summary. Never repeated in the same period."""
from markupsafe import Markup, escape

from odoo import _, api, fields, models

from .gf_tools import ZONES, add_months, compute_zone, fmt_money, fmt_value, month_label_long, month_start


class GfAlert(models.Model):
    _name = 'gf.alert'
    _description = 'Alerta del Agente Financiero'
    _inherit = ['mail.thread']
    _order = 'period desc, id desc'

    name = fields.Char(string='Alerta', required=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True)
    period = fields.Date(string='Período', required=True, index=True)
    alert_type = fields.Selection([('threshold', 'Umbral'), ('anomaly', 'Anomalía'), ('budget', 'Presupuesto')],
                                  string='Tipo', required=True)
    kpi_id = fields.Many2one('gf.kpi', string='Indicador', ondelete='cascade')
    rubro_id = fields.Many2one('gf.rubro', string='Rubro', ondelete='cascade')
    zone = fields.Selection(ZONES, string='Zona')
    value = fields.Float(string='Valor')
    message = fields.Text(string='Explicación')
    state = fields.Selection([('new', 'Nueva'), ('seen', 'Revisada'), ('done', 'Atendida')], string='Estado',
                             default='new', required=True, tracking=True)
    key = fields.Char(string='Clave', index=True, help='Evita repetir la misma alerta en el mismo período.')

    _key_uniq = models.Constraint('unique(company_id, key)', 'La alerta ya se generó en este período.')

    def action_seen(self):
        self.state = 'seen'

    def action_done(self):
        self.state = 'done'

    def action_ask(self):
        self.ensure_one()
        return self.env['gf.engine'].action_ask(
            _("Recibí esta alerta: «%(m)s». Explícame la causa y qué puedo hacer.", m=self.message),
            self.company_id.id)

    @api.model
    def _cron_check(self):
        for company in self.env['res.company'].search([]):
            self.with_company(company)._check_company(company)

    @api.model
    def _check_company(self, company, month=None):
        Engine = self.env['gf.engine'].with_context(gf_cache={})
        month = month or add_months(month_start(fields.Date.context_today(self)), -1)
        data = Engine._load(company)
        if not data.first_month:
            return self.browse()
        symbol = company.currency_id.symbol or '$'
        created = self.browse()
        bad_zones = ('riesgo', 'atencion') if company.gf_alert_on_attention else ('riesgo',)
        for kpi in Engine._kpis(company).filtered('alert_enabled'):
            value = Engine._kpi_value(kpi, data, month)
            zone = compute_zone(value, kpi.direction, *Engine._kpi_thresholds(kpi, company))
            if zone not in bad_zones:
                continue
            limit = kpi.red_threshold if zone == 'riesgo' else kpi.green_threshold
            message = _("%(kpi)s en %(m)s: %(v)s, en zona de %(z)s (umbral %(l)s). %(s)s",
                        kpi=kpi.name, m=month_label_long(month), v=fmt_value(value, kpi.unit, symbol),
                        z=dict(ZONES)[zone].lower(), l=fmt_value(limit, kpi.unit, symbol), s=kpi.simple_text or '')
            created |= self._create_once(company, month, f'kpi-{kpi.code}-{zone}-{month}', {
                'name': _("%(kpi)s en %(z)s", kpi=kpi.name, z=dict(ZONES)[zone].lower()),
                'alert_type': 'threshold', 'kpi_id': kpi.id, 'zone': zone, 'value': value or 0.0, 'message': message})
        # Anomalies: a P&L rubro far from its 12 month average or from the budget
        pct = (company.gf_anomaly_pct or 0.0) / 100.0
        budget = self.env['gf.budget']._budget_amounts(company, [month]).get(month, {})
        if pct:
            for code, rubro in data.rubros.items():
                if rubro.statement != 'pl' or not rubro.active:
                    continue
                value = data.movement(month, code)
                history = [data.movement(add_months(month, -i), code) for i in range(1, 13)]
                history = [h for h in history if h]
                average = sum(history) / len(history) if len(history) >= 3 else None
                if average and abs(average) > 1 and abs(value - average) / abs(average) > pct and abs(value - average) > 1000:
                    direction = _("por encima") if value > average else _("por debajo")
                    created |= self._create_once(company, month, f'anom-{code}-{month}', {
                        'name': _("%s fuera de lo normal", rubro.name), 'alert_type': 'anomaly', 'rubro_id': rubro.id,
                        'zone': 'atencion', 'value': value,
                        'message': _("%(r)s de %(m)s fue %(v)s, %(p)s %% %(d)s de su promedio de 12 meses (%(a)s).",
                                     r=rubro.name, m=month_label_long(month), v=fmt_money(value, symbol),
                                     p=round(abs(value - average) / abs(average) * 100), d=direction,
                                     a=fmt_money(average, symbol))})
                planned = budget.get(code)
                if planned and abs(value - planned) / abs(planned) > pct and abs(value - planned) > 1000:
                    direction = _("por encima") if value > planned else _("por debajo")
                    created |= self._create_once(company, month, f'bud-{code}-{month}', {
                        'name': _("%s desviado del presupuesto", rubro.name), 'alert_type': 'budget',
                        'rubro_id': rubro.id, 'zone': 'atencion', 'value': value,
                        'message': _("%(r)s de %(m)s fue %(v)s, %(p)s %% %(d)s del presupuesto (%(b)s).",
                                     r=rubro.name, m=month_label_long(month), v=fmt_money(value, symbol),
                                     p=round(abs(value - planned) / abs(planned) * 100), d=direction,
                                     b=fmt_money(planned, symbol))})
        # Cash below the minimum in the next 13 weeks
        cash = Engine._cashflow(company)
        if cash['first_below_min']:
            week = month_start(fields.Date.context_today(self))
            created |= self._create_once(company, week, f'cash-{fields.Date.context_today(self).isocalendar()[1]}-{week.year}', {
                'name': _("Caja por debajo del mínimo"), 'alert_type': 'threshold', 'zone': 'riesgo',
                'value': cash['lowest']['closing'],
                'message': _("El flujo de caja proyecta %(v)s en %(w)s, por debajo de la caja mínima de %(m)s.",
                             v=cash['lowest']['closing_fmt'], w=cash['lowest']['label'], m=cash['min_cash_fmt'])})
        created._notify()
        return created

    @api.model
    def _create_once(self, company, month, key, vals):
        if self.search_count([('company_id', '=', company.id), ('key', '=', key)]):
            return self.browse()
        return self.create(dict(vals, company_id=company.id, period=month, key=key))

    def _notify(self):
        for alert in self:
            users = alert.company_id.gf_alert_user_ids
            if not users:
                continue
            body = Markup("<p>%s</p><p><a href='/odoo/gf.alert/%s'>%s</a></p>") % (
                alert.message, alert.id, _("Ver la alerta y preguntar al Agente Financiero"))
            alert.message_post(body=body, subject=_("Alerta financiera: %s", alert.name),
                               partner_ids=users.partner_id.ids, message_type='comment',
                               subtype_xmlid='mail.mt_comment')

    # ── Weekly summary ──────────────────────────────────────────────────────

    @api.model
    def _cron_weekly_summary(self):
        for company in self.env['res.company'].search([('gf_weekly_summary', '=', True)]):
            if company.gf_alert_user_ids:
                self.with_company(company)._send_weekly_summary(company)

    @api.model
    def _weekly_summary_html(self, company):
        Engine = self.env['gf.engine'].with_context(gf_cache={})
        month = month_start(fields.Date.context_today(self))
        dashboard = Engine.get_dashboard(company.id, month.strftime('%Y-%m'), sections=['cash'])
        kpis = [k for k in dashboard['kpis'] if k['zone'] != 'sin_dato']
        good = [k for k in kpis if k['zone'] == 'sana'][:3]
        bad = sorted([k for k in kpis if k['zone'] == 'riesgo'], key=lambda k: k['category'])[:3] or \
            [k for k in kpis if k['zone'] == 'atencion'][:3]
        actions = dashboard.get('recommendations', [])[:3]
        health = dashboard['health']

        def items(rows, fn):
            empty = Markup('<li>%s</li>') % self.env._("Nada que destacar.")
            return Markup('').join(Markup('<li>%s</li>') % fn(r) for r in rows) or empty
        cash = dashboard.get('cashflow') or {}
        cash_line = _("Caja proyectada a 13 semanas: punto más bajo %(v)s en %(w)s.",
                      v=cash.get('lowest', {}).get('closing_fmt', '—'), w=cash.get('lowest', {}).get('label', '—'))
        return Markup("""
<p>%(intro)s</p>
<p><b>%(score_label)s: %(score)s / 100</b></p>
<p><b>%(good_label)s</b></p><ul>%(good)s</ul>
<p><b>%(bad_label)s</b></p><ul>%(bad)s</ul>
<p><b>%(actions_label)s</b></p><ul>%(actions)s</ul>
<p>%(cash)s</p>
<p><a href="/odoo/action-agente_financiero.action_gf_dashboard">%(open)s</a></p>""") % {
            'intro': _("Resumen financiero de %(c)s a %(m)s.", c=company.name, m=month_label_long(month)),
            'score_label': _("Puntaje de salud financiera"),
            'score': health['score'] if health['score'] is not None else '—',
            'good_label': _("Lo bueno"), 'good': items(good, lambda k: f"{k['name']}: {k['value_fmt']}"),
            'bad_label': _("Lo preocupante"), 'bad': items(bad, lambda k: f"{k['name']}: {k['value_fmt']} — {k['simple_text']}"),
            'actions_label': _("Tres acciones sugeridas"),
            'actions': items(actions, lambda r: f"{r['title']}: {r['text']}"),
            'cash': escape(cash_line), 'open': _("Abrir el tablero del Agente Financiero"),
        }

    @api.model
    def _send_weekly_summary(self, company):
        body = self._weekly_summary_html(company)
        users = company.gf_alert_user_ids
        channel = self.env['discuss.channel'].sudo().search([('name', '=', 'Agente Financiero'),
                                                             ('channel_type', '=', 'channel')], limit=1)
        if channel:
            channel.message_post(body=body, subject=_("Resumen semanal"), message_type='comment',
                                 subtype_xmlid='mail.mt_comment')
        self.env['mail.mail'].sudo().create({
            'subject': _("Resumen financiero semanal · %s", company.name),
            'body_html': body,
            'recipient_ids': [(6, 0, users.partner_id.ids)],
            'auto_delete': True,
        })
        return body
