# -*- coding: utf-8 -*-
from odoo import fields, models


class HrNovelty(models.Model):
    _inherit = 'hr.novelty'

    pila_employee_line_id = fields.Many2one(
        comodel_name='hr.pila.payment.employee.line', string='Diferencia PILA',
        readonly=True, copy=False, index=True)
    pila_payment_id = fields.Many2one(
        related='pila_employee_line_id.payment_id', string='Pago PILA')
    pila_subsystem = fields.Selection(
        related='pila_employee_line_id.subsystem', string='Subsistema PILA')
    pila_entity_partner_id = fields.Many2one(
        related='pila_employee_line_id.entity_partner_id', string='Entidad PILA')

    def to_paid(self):
        res = super().to_paid()
        for novelty in self.filtered(
                lambda n: n.state == 'paid' and n.pila_employee_line_id
                and n.pila_employee_line_id.state == 'approved'):
            novelty.pila_employee_line_id.sudo()._reconcile_with_payslip(novelty.payslip_id.move_id)
        return res
