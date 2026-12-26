# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class StockMove(models.Model):
    _inherit = 'stock.move'

    # Not named `analytic_distribution` (and not using analytic.mixin) on purpose: the
    # product_maintenance module already declares its own stock.move.analytic_distribution
    # field for repair-order reporting. Sharing that name would silently feed this field's
    # value into product_maintenance's unrelated _get_analytic_distribution()/
    # _prepare_analytic_lines() flow, which isn't guarded for the case this creates.
    inventory_analytic_distribution = fields.Json(
        string='Analytic Distribution',
        copy=True,
    )
    analytic_precision = fields.Integer(
        store=False,
        default=lambda self: self.env['decimal.precision'].precision_get('Percentage Analytic'),
    )

    def _is_analytic_distribution_required(self):
        """Whether this move must carry an analytic distribution before it can be done.

        Only Inventory Adjustments (is_inventory) and Internal Transfers (picking type
        code 'internal', which covers Internal Consumptions) are in scope, matching the
        two flows this module adds the field to.
        """
        self.ensure_one()
        if self.env.context.get('stock_analytic_distribution_skip_required'):
            return False
        company = self.company_id
        if not company.stock_analytic_distribution_enabled:
            return False
        if self.is_inventory:
            # Owned (consignment) stock is exempt: restrict_partner_id mirrors the quant's
            # Owner field for this flow (see stock_quant._get_inventory_move_values).
            if self.restrict_partner_id:
                return False
            return company.stock_analytic_distribution_required
        picking_type = self.picking_type_id
        if picking_type.code != 'internal':
            return False
        if picking_type.analytic_distribution_required == 'company':
            return company.stock_analytic_distribution_required
        return picking_type.analytic_distribution_required == 'required'

    def _action_done(self, cancel_backorder=False):
        for move in self:
            if move._is_analytic_distribution_required() and not move.inventory_analytic_distribution:
                raise UserError(_(
                    'Please set an Analytic Distribution on "%(move)s" before validating '
                    'this operation.',
                    move=move.display_name,
                ))
        return super()._action_done(cancel_backorder=cancel_backorder)

    def _get_account_move_line_vals(self):
        # In 19.0 the real-time valuation entry is only generated when the source or
        # destination location has a valuation account (e.g. an Inventory Adjustment or
        # consumption location); see stock_account's _should_create_account_move.
        # setdefault: a distribution already set by another module takes precedence over
        # the one set directly on the move.
        vals_list = super()._get_account_move_line_vals()
        if self.inventory_analytic_distribution:
            for vals in vals_list:
                vals.setdefault('analytic_distribution', self.inventory_analytic_distribution)
        return vals_list
