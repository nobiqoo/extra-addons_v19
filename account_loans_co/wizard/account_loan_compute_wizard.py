# -*- coding: utf-8 -*-
from odoo import models


class AccountLoanComputeWizard(models.TransientModel):
    _inherit = 'account.loan.compute.wizard'

    def action_save(self):
        """Guarda la tasa y fechas en el préstamo para poder recalcular el plan después."""
        res = super().action_save()
        for wizard in self:
            loan = wizard.loan_id
            first_line = loan.line_ids.sorted('date')[:1]
            loan.write({
                'annual_rate': wizard.interest_rate,
                'disbursement_date': loan.disbursement_date or wizard.start_date,
                'payment_day': loan.payment_day or (first_line.date.day if first_line else wizard.start_date.day),
            })
        return res
