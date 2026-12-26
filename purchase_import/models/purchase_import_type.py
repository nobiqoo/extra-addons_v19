# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

ARRIVAL_MODE = [
    ("direct", "Directa a bodega"),
    ("free_zone", "Zona Franca con nacionalización parcial"),
]

COST_SCOPE = [
    ("common", "Común del embarque"),
    ("specific", "Específica del traslado"),
]

TRANSIT_POLICY = [
    ("auto", "Asiento automático (factura → recepción)"),
    ("control", "Solo control, sin asientos"),
]


class PurchaseImportType(models.Model):
    _name = "purchase.import.type"
    _inherit = ["mail.thread"]
    _description = "Tipo de importación"
    _order = "sequence, name"
    _check_company_auto = True

    name = fields.Char(string="Nombre", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Compañía",
        required=True,
        default=lambda self: self.env.company,
    )
    company_currency_id = fields.Many2one(related="company_id.currency_id")

    arrival_mode = fields.Selection(
        selection=ARRIVAL_MODE,
        string="Modalidad de llegada",
        required=True,
        default="direct",
        tracking=True,
        help="Directa: la mercancía se nacionaliza completa y los gastos se cargan con cada "
        "recepción en proporción a lo recibido. Zona Franca: el embarque se nacionaliza por "
        "traslados parciales; los gastos comunes se reparten sobre la cantidad en Zona Franca y los "
        "específicos se cargan al traslado que los generó.",
    )
    vat_deductible = fields.Boolean(
        string="IVA de importación descontable",
        default=True,
        tracking=True,
        help="Activo: el IVA de importación va a la cuenta de IVA descontable (2408), es informativo "
        "en la importación y no se reparte en el costo. Inactivo: el IVA se trata como costo en "
        "destino y se distribuye por valor.",
    )
    transit_control = fields.Boolean(
        string="Controlar mercancía en tránsito",
        tracking=True,
        help="Al publicar la factura del proveedor la mercancía no recibida pasa "
        "a la cuenta de tránsito y se libera con cada recepción.",
    )
    transit_policy = fields.Selection(
        selection=TRANSIT_POLICY,
        string="Política de tránsito",
        required=True,
        default="auto",
        tracking=True,
    )
    transit_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Cuenta de tránsito",
        check_company=True,
        tracking=True,
        help="Cuenta conciliable de mercancía en tránsito (ej. 146505).",
    )
    transit_cost_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Cuenta de gastos en tránsito",
        check_company=True,
        tracking=True,
        help="Cuenta de fletes, seguros y demás gastos de importación facturados "
        "antes de la llegada (ej. 146510). Si se deja vacía se acepta la cuenta "
        "que traiga la línea de la factura.",
    )
    transit_tariff_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Cuenta de arancel en tránsito",
        check_company=True,
        tracking=True,
        help="Subcuenta para el arancel facturado antes de la llegada (ej. 146515). Si se deja "
        "vacía, el arancel usa la cuenta de gastos en tránsito.",
    )
    transit_journal_id = fields.Many2one(
        comodel_name="account.journal",
        string="Diario de reclasificación",
        check_company=True,
        domain="[('type', '=', 'general')]",
        tracking=True,
    )

    transit_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="import_type_id",
    )
    transit_amount_pending = fields.Monetary(
        string="Saldo en tránsito",
        currency_field="company_currency_id",
        compute="_compute_transit_amount_pending",
    )

    def _compute_transit_amount_pending(self):
        for record in self:
            lines = record.transit_line_ids.filtered(lambda l: l.state != "cancel")
            record.transit_amount_pending = sum(lines.mapped("amount_pending"))

    @api.constrains("transit_control", "transit_account_id", "transit_journal_id")
    def _check_transit_config(self):
        for record in self.filtered("transit_control"):
            if not record.transit_account_id or not record.transit_journal_id:
                raise ValidationError(_(
                    "El tipo de importación %s controla mercancía en tránsito: "
                    "defina la cuenta de tránsito y el diario de reclasificación.",
                    record.name,
                ))
            if not record.transit_account_id.reconcile:
                raise ValidationError(_(
                    "La cuenta de tránsito %s debe permitir conciliación.",
                    record.transit_account_id.display_name,
                ))

    def write(self, vals):
        if "transit_policy" in vals and not self.env.context.get("transit_policy_confirmed"):
            changed = self.filtered(lambda r: r.transit_policy != vals["transit_policy"])
            if changed.filtered("transit_amount_pending"):
                raise UserError(_(
                    "Hay saldo pendiente en tránsito con la política actual. "
                    "Use el botón «Cambiar política» para revisarlo y confirmar el cambio."
                ))
        return super().write(vals)

    def _transit_cost_account(self, product):
        """Cuenta de tránsito para un gasto de importación (el arancel puede tener la suya)."""
        self.ensure_one()
        if product.import_type == "tariff" and self.transit_tariff_account_id:
            return self.transit_tariff_account_id
        return self.transit_cost_account_id

    def action_change_policy(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cambiar política de tránsito"),
            "res_model": "purchase.import.transit.policy.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_import_type_id": self.id},
        }
