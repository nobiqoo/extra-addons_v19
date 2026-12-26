# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountLoanCharge(models.Model):
    """Concepto de cobro aplicado a un crédito: una columna del plan."""
    _name = 'account.loan.charge'
    _description = 'Concepto de cobro del préstamo'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    loan_id = fields.Many2one('account.loan', string='Préstamo', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='loan_id.company_id')
    currency_id = fields.Many2one(related='loan_id.currency_id')
    charge_type_id = fields.Many2one(
        'account.loan.charge.type', string='Concepto', required=True, ondelete='restrict',
        domain="[('apply_on', 'in', ('installment', 'both')), ('company_id', '=', company_id)]")
    name = fields.Char(string='Nombre', compute='_compute_from_type', store=True, readonly=False, precompute=True, required=True)
    account_id = fields.Many2one(
        'account.account', string='Cuenta contable', compute='_compute_from_type', store=True, precompute=True,
        readonly=False, required=True, check_company=True)
    amount_type = fields.Selection(
        [('fixed', 'Fijo'), ('variable', 'Variable')], string='Tipo',
        compute='_compute_from_type', store=True, readonly=False, precompute=True, required=True)
    fixed_amount = fields.Monetary(string='Valor fijo', compute='_compute_from_type', store=True, readonly=False, precompute=True)
    has_vat = fields.Boolean(string='Genera IVA', compute='_compute_from_type', store=True, readonly=False, precompute=True)
    vat_percent = fields.Float(string='% IVA', compute='_compute_from_type', store=True, readonly=False, precompute=True)
    line_charge_ids = fields.One2many('account.loan.line.charge', 'loan_charge_id', string='Valores por cuota')

    _unique_charge_type = models.Constraint(
        'UNIQUE(loan_id, charge_type_id)',
        'Un concepto solo se puede agregar una vez a cada préstamo.',
    )

    @api.depends('charge_type_id')
    def _compute_from_type(self):
        for charge in self:
            ctype = charge.charge_type_id
            charge.name = ctype.name
            charge.account_id = ctype.account_id
            charge.amount_type = ctype.amount_type or 'variable'
            charge.fixed_amount = ctype.fixed_amount
            charge.has_vat = ctype.has_vat
            charge.vat_percent = ctype.vat_percent

    @api.model_create_multi
    def create(self, vals_list):
        charges = super().create(vals_list)
        charges._fill_fixed_amounts()
        for charge in charges:
            charge.loan_id.message_post(body=_("Concepto agregado al crédito: %s", charge.name))
        return charges

    def write(self, vals):
        old_amounts = {charge.id: charge.fixed_amount for charge in self}
        res = super().write(vals)
        if 'fixed_amount' in vals or 'amount_type' in vals:
            for charge in self:
                pending = charge.line_charge_ids.filtered(lambda lc: lc.line_id._is_editable())
                if charge.amount_type == 'fixed':
                    # Solo se actualizan las cuotas que conservaban el valor fijo anterior
                    pending.filtered(lambda lc: lc.currency_id.compare_amounts(lc.amount, old_amounts[charge.id]) == 0)\
                        .write({'amount': charge.fixed_amount})
                    charge._fill_fixed_amounts()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_if_not_used(self):
        for charge in self:
            used = charge.line_charge_ids.filtered(lambda lc: lc.amount and not lc.line_id._is_editable())
            if used:
                raise UserError(_(
                    "No se puede quitar el concepto «%s» porque ya se usó en una cuota causada.", charge.name))

    def unlink(self):
        for charge in self:
            charge.loan_id.message_post(body=_("Concepto retirado del crédito: %s", charge.name))
        return super().unlink()

    def _fill_fixed_amounts(self):
        """Crea el valor fijo en las cuotas pendientes que aún no tienen valor para el concepto."""
        values = []
        for charge in self.filtered(lambda c: c.amount_type == 'fixed' and c.fixed_amount):
            existing = charge.line_charge_ids.line_id
            for line in charge.loan_id.line_ids.filtered(lambda l: l._is_editable() and l.line_type == 'installment'):
                if line not in existing:
                    values.append({'line_id': line.id, 'loan_charge_id': charge.id, 'amount': charge.fixed_amount})
        if values:
            self.env['account.loan.line.charge'].create(values)
