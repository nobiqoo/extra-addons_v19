# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.exceptions import UserError


class HrContributionForm(models.Model):
    _inherit = 'hr.contribution.form'

    pila_payment_id = fields.Many2one(
        comodel_name='hr.pila.payment', string='Pago PILA', readonly=True,
        copy=False, index=True)
    pila_payment_state = fields.Selection(
        related='pila_payment_id.state', string='Estado del pago PILA')
    pila_voucher_id = fields.Many2one(
        related='pila_payment_id.voucher_id', string='Comprobante de egreso PILA')
    pila_operator_partner_id = fields.Many2one(
        comodel_name='res.partner', string='Operador PILA',
        help='Si se deja vacío se usa el operador de la configuración de la empresa.')
    pila_due_date = fields.Date(string='Fecha límite de pago')

    def action_create_pila_payment(self):
        """ Botón y acción masiva Consolidar pago PILA """
        self.env['hr.pila.payment']._check_group('hr_payroll_co.group_pila_payment_consolidator')
        if not self:
            return False
        companies = self.company_id
        if len(companies) > 1:
            raise UserError('Seleccione planillas de una sola compañía.')
        not_closed = self.filtered(lambda f: f.state != 'paid')
        if not_closed:
            raise UserError('PPG-01: Las planillas %s no están cerradas (causadas).'
                            % ', '.join(not_closed.mapped('name')))
        active = self.filtered(
            lambda f: f.pila_payment_id and f.pila_payment_id.state != 'cancel')
        if active:
            raise UserError('PPG-02: Las planillas %s ya tienen un pago activo.'
                            % ', '.join(active.mapped('name')))
        operators = self.pila_operator_partner_id
        if len(operators) > 1:
            raise UserError('Las planillas tienen operadores distintos.')
        payment = self.env['hr.pila.payment'].create({
            'company_id': companies.id,
            'contribution_form_ids': [(6, 0, self.ids)],
            'operator_partner_id': (operators or companies.pila_operator_partner_id).id,
            'journal_id': companies.pila_journal_id.id,
        })
        payment.action_consolidate()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.pila.payment',
            'res_id': payment.id,
            'view_mode': 'form',
        }

    def action_view_pila_payment(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.pila.payment',
            'res_id': self.pila_payment_id.id,
            'view_mode': 'form',
        }

    def to_draft(self):
        active = self.filtered(
            lambda f: f.state == 'paid' and f.pila_payment_id
            and f.pila_payment_id.state not in ('draft', 'cancel'))
        if active:
            raise UserError('Las planillas %s tienen el pago PILA %s; anúlelo antes de '
                            'pasar la planilla a borrador.' % (
                                ', '.join(active.mapped('name')),
                                ', '.join(active.mapped('pila_payment_id.name'))))
        return super().to_draft()
