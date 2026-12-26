# -*- coding: utf-8 -*-
"""Scheduled cash items of the 13 week cash flow: tax calendar, loan installments and other known payments."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models


class GfCashSchedule(models.Model):
    _name = 'gf.cash.schedule'
    _description = 'Movimiento de caja programado'
    _order = 'date, id'

    name = fields.Char(string='Concepto', required=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    item_type = fields.Selection([('tax', 'Impuesto'), ('loan', 'Cuota de crédito'), ('other', 'Otro')],
                                 string='Tipo', required=True, default='tax')
    direction = fields.Selection([('out', 'Egreso'), ('in', 'Ingreso')], string='Sentido', required=True, default='out')
    date = fields.Date(string='Fecha', required=True)
    recurrence = fields.Selection([('none', 'Una vez'), ('monthly', 'Mensual'), ('bimonthly', 'Bimestral'),
                                   ('quarterly', 'Trimestral'), ('yearly', 'Anual')],
                                  string='Repetición', default='none', required=True)
    date_end = fields.Date(string='Hasta')
    amount_mode = fields.Selection([('fixed', 'Valor fijo'), ('balance', 'Saldo de cuentas')],
                                   string='Valor', default='fixed', required=True,
                                   help='Saldo de cuentas: toma el saldo actual de las cuentas con esos prefijos, '
                                        'por ejemplo 2408 para el IVA por pagar.')
    amount = fields.Monetary(string='Valor fijo')
    account_prefixes = fields.Char(string='Prefijos de cuenta', help='Separados por coma, p. ej. 2408,2365')
    active = fields.Boolean(default=True)

    _STEP = {'monthly': 1, 'bimonthly': 2, 'quarterly': 3, 'yearly': 12}

    def _amount(self):
        self.ensure_one()
        if self.amount_mode == 'balance':
            prefixes = [p.strip() for p in (self.account_prefixes or '').split(',') if p.strip()]
            value = abs(self.env['gf.engine']._prefix_balance(self.company_id, prefixes))
        else:
            value = abs(self.amount)
        return value if self.direction == 'in' else -value

    def _occurrences(self, date_from, date_to):
        """[(date, signed amount)] within the range."""
        self.ensure_one()
        result, current = [], self.date
        step = self._STEP.get(self.recurrence)
        amount = None
        while current <= date_to and (not self.date_end or current <= self.date_end):
            if current >= date_from:
                amount = self._amount() if amount is None else amount
                result.append((current, amount))
            if not step:
                break
            current += relativedelta(months=step)
        return result

    @api.model
    def action_load_co_calendar(self):
        """Typical Colombian tax calendar of a large VAT bimonthly taxpayer, as a starting point."""
        company = self.env.company
        today = fields.Date.context_today(self)
        start = today.replace(day=1)
        vals = [
            {'name': 'Retención en la fuente (mensual)', 'item_type': 'tax', 'date': start.replace(day=12),
             'recurrence': 'monthly', 'amount_mode': 'balance', 'account_prefixes': '2365,2367,2368'},
            {'name': 'IVA (bimestral)', 'item_type': 'tax', 'date': start.replace(day=13),
             'recurrence': 'bimonthly', 'amount_mode': 'balance', 'account_prefixes': '2408'},
            {'name': 'Aportes de seguridad social (PILA)', 'item_type': 'tax', 'date': start.replace(day=10),
             'recurrence': 'monthly', 'amount_mode': 'balance', 'account_prefixes': '2370'},
            {'name': 'ICA', 'item_type': 'tax', 'date': start.replace(day=20), 'recurrence': 'bimonthly',
             'amount_mode': 'balance', 'account_prefixes': '2412'},
        ]
        existing = set(self.search([('company_id', '=', company.id)]).mapped('name'))
        self.create([dict(v, company_id=company.id) for v in vals if v['name'] not in existing])
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
