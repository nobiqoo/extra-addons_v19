# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    pila_operator_partner_id = fields.Many2one(
        comodel_name='res.partner', string='Operador PILA',
        help='Operador de información (SOI, Aportes en Línea, Mi Planilla...) '
             'al que se le paga la planilla.')
    pila_journal_id = fields.Many2one(
        comodel_name='account.journal', string='Diario de pago PILA',
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', id)]")
    pila_rounding_tolerance = fields.Float(
        string='Tolerancia de redondeo PILA', default=1000,
        help='Diferencia máxima por entidad y subsistema que se ajusta sola '
             'contra la cuenta de ajuste al peso.')
    pila_rounding_expense_account_id = fields.Many2one(
        comodel_name='account.account', string='Ajuste al peso PILA (gasto)')
    pila_rounding_income_account_id = fields.Many2one(
        comodel_name='account.account', string='Ajuste al peso PILA (ingreso)')
    pila_higher_value_account_id = fields.Many2one(
        comodel_name='account.account', string='Mayor valor de aportes (gasto)',
        help='Diferencias que asume la empresa y recuperación del gasto '
             'cuando la diferencia se le cobra al empleado.')
    pila_late_interest_account_id = fields.Many2one(
        comodel_name='account.account', string='Intereses de mora PILA')
    pila_employee_min_amount = fields.Float(
        string='Monto mínimo por empleado', default=5000,
        help='Diferencias por empleado menores a este valor las asume la '
             'empresa sin aprobación.')
    pila_employee_receivable_account_id = fields.Many2one(
        comodel_name='account.account', string='Cuenta por cobrar a empleados (PILA)')
    pila_employee_payable_account_id = fields.Many2one(
        comodel_name='account.account', string='Cuenta por pagar a empleados (PILA)')
    pila_deduction_novelty_type_id = fields.Many2one(
        comodel_name='hr.novelty.type', string='Novedad de deducción PILA',
        help='Categoría de novedad para descontar al empleado la diferencia '
             'de aportes. Su cuenta crédito debe ser la cuenta por cobrar a '
             'empleados para que se concilie al pagar la nómina.')
    pila_refund_novelty_type_id = fields.Many2one(
        comodel_name='hr.novelty.type', string='Novedad de devolución PILA',
        help='Categoría de novedad para devolver al empleado lo descontado '
             'de más. Su cuenta débito debe ser la cuenta por pagar a '
             'empleados para que se concilie al pagar la nómina.')
    pila_include_prior_balances = fields.Boolean(
        string='Incluir saldos de periodos anteriores',
        help='Toma también los pasivos abiertos de periodos anteriores de las '
             'mismas entidades; se muestran aparte.')
    pila_allow_self_approval = fields.Boolean(
        string='Permitir autoaprobación del pago PILA',
        help='Para empresas con un solo responsable: quien consolida puede aprobar.')
    pila_employee_mail_template_id = fields.Many2one(
        comodel_name='mail.template', string='Correo al empleado (PILA)',
        domain="[('model', '=', 'hr.pila.payment.employee.line')]",
        help='Opcional: se envía al empleado al aprobar su diferencia.')
