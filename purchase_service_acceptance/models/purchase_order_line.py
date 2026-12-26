# -*- coding: utf-8 -*-

import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    service_acceptance_line_ids = fields.One2many(
        comodel_name='purchase.service.acceptance.line',
        inverse_name='purchase_line_id',
        string='Service Acceptance Lines',
    )
    qty_pending_reception = fields.Float(
        string='Pending Reception Qty',
        compute='_compute_qty_pending_reception',
        digits='Product Unit of Measure',
        help='Ordered quantity still not covered by an accepted Service Acceptance line.',
    )
    amount_committed = fields.Monetary(
        string='Committed Amount',
        compute='_compute_pyg_amounts',
        currency_field='currency_id',
        help='Ordered but not yet received: a purchase commitment, not yet an accounting expense.',
    )
    amount_service_received = fields.Monetary(
        string='Received, Not Yet Billed',
        compute='_compute_pyg_amounts',
        currency_field='currency_id',
        help='Received (executed) but not yet billed by the vendor: not yet an accounting expense.',
    )
    amount_service_invoiced = fields.Monetary(
        string='Billed Amount',
        compute='_compute_pyg_amounts',
        currency_field='currency_id',
        help='Already billed by the vendor: a real accounting expense.',
    )

    @api.depends('invoice_lines.move_id.state', 'invoice_lines.quantity', 'qty_received',
                 'product_uom_qty', 'order_id.state', 'product_id.purchase_method')
    def _compute_qty_invoiced(self):
        """Service lines are always billable only up to what has been accepted.

        Native `qty_to_invoice` follows the product's Control Policy: products
        set to "On ordered quantities" (e.g. services created before this
        module, whose stored `purchase_method` was never recomputed) get
        qty_to_invoice = ordered - invoiced. A bill auto-filled from the PO
        (e.g. an uploaded PDF matched to the PO) then carries the full ordered
        quantity and trips the over-invoicing constraint even though one unit
        was accepted. Force the received-quantity basis for services."""
        super()._compute_qty_invoiced()
        for line in self:
            if (not line.display_type
                    and line.product_id.type == 'service'
                    and line.order_id.state == 'purchase'):
                line.qty_to_invoice = line.qty_received - line.qty_invoiced

    @api.model
    def _recompute_service_qty_to_invoice(self):
        """`qty_to_invoice` is stored: service lines computed before they were billed on the
        accepted quantity (orders approved before this rule) keep the ordered quantity, and
        "Create Bill" on the order bills services nobody accepted. Called on every update of
        the module."""
        lines = self.search([
            ('order_id.state', '=', 'purchase'),
            ('display_type', '=', False),
            ('product_id.type', '=', 'service'),
        ])
        before = {line.id: line.qty_to_invoice for line in lines}
        for field_name in ('qty_invoiced', 'qty_to_invoice'):
            self.env.add_to_compute(self._fields[field_name], lines)
        lines.flush_recordset(['qty_invoiced', 'qty_to_invoice'])
        changed = lines.filtered(lambda line: line.qty_to_invoice != before[line.id])
        _logger.info('Service acceptance: quantity to bill recomputed on %s service lines, %s changed',
                     len(lines), len(changed))
        return changed

    @api.depends('product_qty', 'qty_received')
    def _compute_qty_pending_reception(self):
        for line in self:
            line.qty_pending_reception = max(line.product_qty - line.qty_received, 0.0)

    @api.depends('product_qty', 'qty_received', 'qty_invoiced', 'price_unit')
    def _compute_pyg_amounts(self):
        """Splits the line's value into the three P&L-relevant buckets asked
        for by the ARGOS spec (§11): Compromiso / Servicio Recibido / Gasto.
        Purely informational (quantity x price) — no accounting entries are
        created; the real accounting expense is still recognized natively
        only when the vendor bill posts."""
        for line in self:
            line.amount_committed = max(line.product_qty - line.qty_received, 0.0) * line.price_unit
            line.amount_service_received = max(line.qty_received - line.qty_invoiced, 0.0) * line.price_unit
            line.amount_service_invoiced = line.qty_invoiced * line.price_unit

    def _get_service_acceptance_qty_accepted(self, exclude_line=None):
        """Sum of qty_accepted validated (state 'done') for this PO line,
        across all its service acceptance lines, optionally excluding one
        line."""
        self.ensure_one()
        domain = [
            ('purchase_line_id', '=', self.id),
            ('acceptance_id.state', '=', 'done'),
        ]
        if exclude_line:
            domain.append(('id', '!=', exclude_line.id))
        acceptance_lines = self.env['purchase.service.acceptance.line'].search(domain)
        return sum(acceptance_lines.mapped('qty_accepted'))

    def _get_service_acceptance_qty_pending(self):
        self.ensure_one()
        return max(self.product_qty - self._get_service_acceptance_qty_accepted(), 0.0)
