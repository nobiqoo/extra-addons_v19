# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import fields, models, _


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    def _get_workcenters_analytic_distribution(self):
        """Analytic distribution to apply to this order's raw material consumption and
        finished good valuation entries, derived from the work centers used on it.

        When a single work center is involved (the common case), this is simply that work
        center's own distribution. When several work centers with different distributions
        contributed to the order, they are merged into one distribution weighted by each
        work order's duration, so the work center that spent more time on the job carries
        proportionally more weight.

        Weighting is deliberately based on duration, not on labour cost: a work center with
        no "Cost per hour" configured still has a real distribution that must be applied,
        and weighting by cost would silently drop it (zero cost look like zero weight).
        """
        self.ensure_one()
        weighted_percentages = defaultdict(float)
        total_weight = 0.0
        for wo in self.workorder_ids:
            distribution = wo.workcenter_id.analytic_distribution
            if not distribution:
                continue
            weight = wo.duration or wo.duration_expected or 1.0
            total_weight += weight
            for account_ids, percentage in distribution.items():
                weighted_percentages[account_ids] += percentage * weight
        if not total_weight:
            return {}
        return {
            account_ids: percentage / total_weight
            for account_ids, percentage in weighted_percentages.items()
        }

    def _post_inventory(self, cancel_backorder=False):
        for mo in self:
            distribution = mo._get_workcenters_analytic_distribution()
            if not distribution:
                continue
            moves = (mo.move_raw_ids | mo.move_finished_ids).filtered(lambda m: m.state not in ('done', 'cancel'))
            moves.inventory_analytic_distribution = distribution
        return super()._post_inventory(cancel_backorder=cancel_backorder)

    def _post_labour(self):
        """Full override of mrp_account's _post_labour.

        Core groups the labour cost solely by expense account and posts a single lump
        counterpart line for the whole order, which merges workorders from different work
        centers together and never carries any analytic distribution on the counterpart
        side. This reimplements the same entry crediting each work center's expense account
        (as core does) but also splits the counterpart/WIP debit per work center, so both
        sides of the entry carry that work center's analytic distribution
        (mrp.workcenter.analytic_distribution).
        """
        for mo in self:
            production_location = mo.product_id.with_company(mo.company_id).property_stock_production
            if mo.with_company(mo.company_id).product_id.valuation != 'real_time' or not production_location.valuation_account_id:
                continue

            if mo.workorder_ids.time_ids.account_move_line_id:
                continue

            product_accounts = mo.product_id.product_tmpl_id.get_product_accounts()
            src_account = production_location.valuation_account_id

            credit_amounts = defaultdict(float)  # key: (expense_account, workcenter)
            debit_amounts = defaultdict(float)  # key: (src_account, workcenter)
            workorders = defaultdict(self.env['mrp.workorder'].browse)
            for wo in mo.workorder_ids:
                cost = wo.company_id.currency_id.round(wo._cal_cost())
                if wo.company_id.currency_id.is_zero(cost):
                    continue
                expense_account = wo.workcenter_id.expense_account_id or product_accounts['expense']
                credit_key = (expense_account, wo.workcenter_id)
                credit_amounts[credit_key] += cost
                debit_amounts[(src_account, wo.workcenter_id)] += cost
                workorders[credit_key] |= wo
            workcenter_cost = sum(credit_amounts.values())

            if mo.company_id.currency_id.is_zero(workcenter_cost):
                continue

            desc = _('%s - Labour', mo.name)

            # Credit lines first, debit lines after: the account.move.line recordset below is
            # matched back to `credit_keys` positionally, relying on that order.
            credit_keys = list(credit_amounts.keys())
            line_vals = [(0, 0, {
                'name': desc,
                'ref': desc,
                'balance': -credit_amounts[key],
                'account_id': key[0].id,
                'analytic_distribution': key[1].analytic_distribution,
            }) for key in credit_keys]
            line_vals += [(0, 0, {
                'name': desc,
                'ref': desc,
                'balance': amount,
                'account_id': key[0].id,
                'analytic_distribution': key[1].analytic_distribution,
            }) for key, amount in debit_amounts.items()]

            account_move = self.env['account.move'].sudo().create({
                'journal_id': product_accounts['stock_journal'].id,
                'date': fields.Date.context_today(self),
                'ref': desc,
                'move_type': 'entry',
                'line_ids': line_vals,
            })
            account_move._post()
            for line, key in zip(account_move.line_ids[:len(credit_keys)], credit_keys):
                workorders[key].time_ids.write({'account_move_line_id': line.id})
