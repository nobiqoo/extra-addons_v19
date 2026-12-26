# -*- coding: utf-8 -*-

from odoo import api, fields, models

from ..models.purchase_import_type import TRANSIT_POLICY


class PurchaseImportTransitPolicyWizard(models.TransientModel):
    _name = "purchase.import.transit.policy.wizard"
    _description = "Cambiar política de tránsito"

    import_type_id = fields.Many2one(
        comodel_name="purchase.import.type", string="Tipo de importación", required=True, readonly=True
    )
    company_currency_id = fields.Many2one(related="import_type_id.company_currency_id")
    current_policy = fields.Selection(
        related="import_type_id.transit_policy", string="Política actual"
    )
    new_policy = fields.Selection(
        selection=TRANSIT_POLICY, string="Nueva política", required=True
    )
    pending_amount = fields.Monetary(
        string="Saldo pendiente en tránsito",
        currency_field="company_currency_id",
        compute="_compute_pending",
    )
    pending_count = fields.Integer(
        string="Líneas con saldo", compute="_compute_pending"
    )

    @api.depends("import_type_id")
    def _compute_pending(self):
        for wizard in self:
            lines = wizard.import_type_id.transit_line_ids.filtered(
                lambda l: l.state in ("transit", "partial")
            )
            wizard.pending_amount = sum(lines.mapped("amount_pending"))
            wizard.pending_count = len(lines)

    def action_confirm(self):
        self.ensure_one()
        self.import_type_id.with_context(transit_policy_confirmed=True).write(
            {"transit_policy": self.new_policy}
        )
        return {"type": "ir.actions.act_window_close"}
