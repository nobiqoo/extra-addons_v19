# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

from .hr_pila_account_map import PILA_SUBSYSTEM

LINE_TREATMENT = [
    ('none', 'Sin diferencia'),
    ('rounding', 'Redondeo'),
    ('expense', 'Gasto empresa (mayor valor)'),
    ('keep_open', 'Dejar saldo abierto'),
    ('pending', 'Pendiente'),
]


class HrPilaPaymentLine(models.Model):
    _name = 'hr.pila.payment.line'
    _description = 'Pago PILA por entidad y subsistema'
    _order = 'payment_id, id'

    payment_id = fields.Many2one(
        comodel_name='hr.pila.payment', string='Pago PILA', required=True,
        ondelete='cascade', index=True)
    company_id = fields.Many2one(related='payment_id.company_id', store=True)
    currency_id = fields.Many2one(related='payment_id.currency_id')
    state = fields.Selection(related='payment_id.state')
    subsystem = fields.Selection(selection=PILA_SUBSYSTEM, string='Subsistema', required=True)
    partner_id = fields.Many2one(comodel_name='res.partner', string='Entidad')

    employee_amount = fields.Monetary(
        string='Pasivo empleado', help='Saldo abierto de las nóminas del periodo.')
    company_amount = fields.Monetary(
        string='Pasivo empresa', help='Saldo abierto del asiento de la PILA.')
    prior_amount = fields.Monetary(
        string='Saldos anteriores', help='Saldos abiertos de periodos anteriores.')
    liability_amount = fields.Monetary(
        string='Total contable', compute='_compute_amounts', store=True)
    form_amount = fields.Monetary(string='Total planilla')
    difference = fields.Monetary(
        string='Diferencia', compute='_compute_amounts', store=True,
        help='Total planilla − total contable.')
    employee_difference = fields.Monetary(
        string='Diferencia por empleados', compute='_compute_amounts', store=True,
        help='Parte de la diferencia que se explica por lo descontado de más a '
             'los empleados (se trata en la pestaña de empleados).')
    residual_difference = fields.Monetary(
        string='Diferencia por tratar', compute='_compute_amounts', store=True)
    within_tolerance = fields.Boolean(
        string='Dentro de tolerancia', compute='_compute_amounts', store=True)
    treatment = fields.Selection(
        selection=LINE_TREATMENT, string='Tratamiento', default='none')
    justification = fields.Char(string='Justificación')
    move_line_ids = fields.Many2many(
        comodel_name='account.move.line', string='Pasivos',
        relation='hr_pila_payment_line_move_line_rel',
        column1='line_id', column2='move_line_id')
    employee_line_ids = fields.One2many(
        comodel_name='hr.pila.payment.employee.line', inverse_name='payment_line_id',
        string='Detalle por empleado')

    @api.depends('employee_amount', 'company_amount', 'prior_amount', 'form_amount',
                 'employee_line_ids.liability_effect', 'payment_id.company_id.pila_rounding_tolerance')
    def _compute_amounts(self):
        for line in self:
            liability = line.employee_amount + line.company_amount + line.prior_amount
            difference = line.form_amount - liability
            employee_difference = sum(line.employee_line_ids.mapped('liability_effect'))
            residual = difference - employee_difference
            line.liability_amount = liability
            line.difference = difference
            line.employee_difference = employee_difference
            line.residual_difference = residual
            line.within_tolerance = abs(residual) <= line.payment_id.company_id.pila_rounding_tolerance

    def write(self, vals):
        if {'treatment', 'justification'} & set(vals) and not self.env.context.get('pila_consolidating'):
            if any(line.payment_id.state != 'consolidated' for line in self):
                raise UserError('El tratamiento solo se cambia con el pago consolidado.')
            self.payment_id._check_group('hr_payroll_co.group_pila_payment_consolidator')
        return super().write(vals)

    def action_view_move_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Pasivos',
            'res_model': 'account.move.line',
            'domain': [('id', 'in', self.move_line_ids.ids)],
            'view_mode': 'list',
        }
