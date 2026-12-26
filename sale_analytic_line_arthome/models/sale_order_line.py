# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

ANALYTIC_EDITOR_GROUPS = 'sales_team.group_sale_manager,account.group_account_manager'


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    business_line_id = fields.Many2one(
        comodel_name='sale.business.line',
        string='Business Line',
        compute='_compute_analytic_assignment',
        store=True,
        index='btree_not_null',
    )
    analytic_assignment_case = fields.Selection(
        selection=[
            ('single', "Single line"),
            ('cross', "Cross match"),
            ('priority', "Priority resolution"),
            ('fallback', "Missing data"),
            ('manual', "Manual"),
        ],
        string='Analytic Assignment',
        compute='_compute_analytic_assignment',
        store=True,
    )
    analytic_review_reason = fields.Selection(
        selection=[
            ('no_product_line', "Product without business line"),
            ('no_match', "Product line not authorized for the salesperson"),
            ('ambiguous', "Ambiguous match"),
        ],
        string='Review Reason',
        compute='_compute_analytic_assignment',
        store=True,
    )
    analytic_review_required = fields.Boolean(
        string='Analytic Review Required',
        compute='_compute_analytic_assignment',
        store=True,
    )
    analytic_manual = fields.Boolean(
        string='Manual Analytic Distribution',
        copy=False,
        readonly=True,
    )
    analytic_edit_allowed = fields.Boolean(compute='_compute_analytic_edit_allowed')

    @api.depends_context('uid')
    def _compute_analytic_edit_allowed(self):
        """Indica si el usuario actual puede sobrescribir la distribución analítica."""
        self.analytic_edit_allowed = self.env.user.has_groups(ANALYTIC_EDITOR_GROUPS)

    @api.depends('order_id.user_id')
    def _compute_analytic_distribution(self):
        """Reemplaza el plan de centros de costos por la línea de negocio resuelta para el vendedor."""
        cost_center_ids = self.env['sale.business.line']._get_cost_center_account_ids()
        previous = {line: line.analytic_distribution for line in self}
        super()._compute_analytic_distribution()
        if not cost_center_ids:
            return

        pending = self.browse()
        for line in self:
            old_distribution = previous[line]
            # Las ediciones manuales y las líneas ya facturadas conservan su centro de costos.
            if line.analytic_manual or (
                line._has_active_invoice_lines()
                and line._get_cost_center_shares(old_distribution, cost_center_ids)
            ):
                line.analytic_distribution = old_distribution
            else:
                pending |= line

        for line, assignment in pending._get_business_line_assignment().items():
            account = assignment['business_line'].analytic_account_id
            line.analytic_distribution = line._merge_distribution(line.analytic_distribution or {}, {
                str(account.id): 100,
                '__update__': [account.root_plan_id._column_name()],
            })

    @api.depends('product_id', 'display_type', 'order_id.user_id', 'analytic_distribution', 'analytic_manual')
    def _compute_analytic_assignment(self):
        """Registra la línea de negocio y el caso aplicado para trazabilidad y revisión."""
        business_lines = self.env['sale.business.line'].with_context(active_test=False).sudo().search([])
        line_by_account = {bl.analytic_account_id.id: bl for bl in business_lines}
        pending = self.browse()
        for line in self:
            if line.analytic_manual:
                shares = line._get_cost_center_shares(line.analytic_distribution, set(line_by_account))
                line.business_line_id = len(shares) == 1 and line_by_account.get(next(iter(shares))) or False
                line.analytic_assignment_case = 'manual'
                line.analytic_review_reason = False
                line.analytic_review_required = False
            elif line.business_line_id and line._has_active_invoice_lines():
                line.business_line_id = line.business_line_id
                line.analytic_assignment_case = line.analytic_assignment_case
                line.analytic_review_reason = line.analytic_review_reason
                line.analytic_review_required = line.analytic_review_required
            else:
                pending |= line

        assignments = pending._get_business_line_assignment()
        for line in pending:
            assignment = assignments.get(line, {})
            line.business_line_id = assignment.get('business_line', False)
            line.analytic_assignment_case = assignment.get('case', False)
            line.analytic_review_reason = assignment.get('reason', False)
            line.analytic_review_required = bool(assignment.get('reason'))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines.browse([
            line.id for line, vals in zip(lines, vals_list) if 'analytic_distribution' in vals
        ])._check_analytic_manual_override()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if 'analytic_distribution' in vals:
            self._check_analytic_manual_override()
        return res

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        for line, vals in zip(self, vals_list):
            if line.analytic_manual:
                vals.pop('analytic_distribution', None)
        return vals_list

    def action_reset_analytic_assignment(self):
        if not self.env.user.has_groups(ANALYTIC_EDITOR_GROUPS):
            raise UserError(self.env._("Only Sales or Accounting administrators can reset the analytic assignment."))
        lines = self.filtered(lambda line: line.analytic_manual and not line._has_active_invoice_lines())
        lines.analytic_manual = False
        self.env.add_to_compute(self._fields['analytic_distribution'], lines)
        return True

    def _check_analytic_manual_override(self):
        cost_center_ids = self.env['sale.business.line']._get_cost_center_account_ids()
        if not cost_center_ids:
            return
        precision = self.env['decimal.precision'].precision_get('Percentage Analytic')
        assignments = self._get_business_line_assignment()
        manual_lines = self.browse()
        for line, assignment in assignments.items():
            shares = line._get_cost_center_shares(line.analytic_distribution, cost_center_ids)
            expected_id = assignment['business_line'].analytic_account_id.id
            if set(shares) != {expected_id} or float_compare(shares[expected_id], 100, precision_digits=precision):
                manual_lines |= line

        new_manual_lines = manual_lines.filtered(lambda line: not line.analytic_manual)
        if new_manual_lines and not self.env.su and not self.env.user.has_groups(ANALYTIC_EDITOR_GROUPS):
            raise UserError(self.env._(
                "Only Sales or Accounting administrators can change the cost center assigned to a sale line."
            ))
        new_manual_lines.analytic_manual = True
        (self - manual_lines).filtered('analytic_manual').analytic_manual = False

    def _get_business_line_assignment(self):
        result = {}
        lines = self.sudo()
        salespersons = self.env['sale.salesperson.business.line']._get_by_user_company(lines.order_id.user_id)
        for line in lines:
            if line.display_type or line.is_downpayment or not line.product_id:
                continue
            company = line.company_id
            salesperson = salespersons.get((line.order_id.user_id.id, company.id))
            if not salesperson:
                continue
            user_lines, base_line = salesperson._get_active_business_lines()
            if not user_lines:
                continue
            product_lines = line.product_id.categ_id.business_line_resolved_ids.filtered(
                lambda bl: bl.active and (not bl.company_id or bl.company_id == company)
            )
            matches = user_lines & product_lines
            specific_matches = matches.filtered(lambda bl: not bl.is_generic)

            if len(user_lines) == 1:
                assignment = {'business_line': user_lines, 'case': 'single',
                              'reason': not product_lines and 'no_product_line'}
            elif not product_lines:
                assignment = {'business_line': base_line, 'case': 'fallback', 'reason': 'no_product_line'}
            elif not matches:
                assignment = {'business_line': base_line, 'case': 'fallback', 'reason': 'no_match'}
            elif len(matches) == 1:
                assignment = {'business_line': matches, 'case': 'cross', 'reason': False}
            elif len(specific_matches) == 1:
                assignment = {'business_line': specific_matches, 'case': 'priority', 'reason': False}
            else:
                assignment = {'business_line': base_line, 'case': 'fallback', 'reason': 'ambiguous'}
            result[line.with_env(self.env)] = assignment
        return result

    def _has_active_invoice_lines(self):
        """Indica si la línea ya tiene facturas no canceladas."""
        self.ensure_one()
        return any(inv_line.parent_state != 'cancel' for inv_line in self.invoice_lines)

    @api.model
    def _get_cost_center_shares(self, distribution, cost_center_ids):
        shares = defaultdict(float)
        for key, percentage in (distribution or {}).items():
            for account_id in key.split(','):
                if account_id.strip() and int(account_id) in cost_center_ids:
                    shares[int(account_id)] += percentage
        return dict(shares)
