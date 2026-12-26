# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.fields import Command


class PurchaseImportTransitReportWizard(models.TransientModel):
    _name = "purchase.import.transit.report.wizard"
    _description = "Informe de mercancía en tránsito"

    date = fields.Date(
        string="Fecha de corte", required=True, default=fields.Date.context_today
    )
    company_id = fields.Many2one(
        comodel_name="res.company", string="Compañía", required=True,
        default=lambda self: self.env.company,
    )
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    import_ids = fields.Many2many(comodel_name="purchase.import", string="Importaciones")
    partner_ids = fields.Many2many(comodel_name="res.partner", string="Proveedores")
    purchase_ids = fields.Many2many(comodel_name="purchase.order", string="Órdenes de compra")
    line_ids = fields.One2many(
        comodel_name="purchase.import.transit.report.line", inverse_name="wizard_id"
    )

    goods_total = fields.Monetary(string="Mercancía en tránsito (informe)", currency_field="company_currency_id")
    goods_balance = fields.Monetary(string="Saldo contable cuenta de tránsito", currency_field="company_currency_id")
    goods_difference = fields.Monetary(string="Diferencia mercancía", currency_field="company_currency_id")
    goods_accounts = fields.Char(string="Cuentas de mercancía")
    cost_total = fields.Monetary(string="Gastos en tránsito (informe)", currency_field="company_currency_id")
    cost_balance = fields.Monetary(string="Saldo contable cuenta de gastos", currency_field="company_currency_id")
    cost_difference = fields.Monetary(string="Diferencia gastos", currency_field="company_currency_id")
    cost_accounts = fields.Char(string="Cuentas de gastos")
    control_total = fields.Monetary(
        string="Saldo en «Solo control» (sin asientos)", currency_field="company_currency_id"
    )
    computed = fields.Boolean()
    show_balance = fields.Boolean(
        help="La comparación contra el saldo contable solo aplica sin filtros de "
        "importación, proveedor u OC."
    )

    def _get_transit_lines(self):
        domain = [
            ("company_id", "=", self.company_id.id),
            ("state", "!=", "cancel"),
            ("date", "<=", self.date),
        ]
        if self.import_ids:
            domain.append(("import_id", "in", self.import_ids.ids))
        if self.partner_ids:
            domain.append(("partner_id", "in", self.partner_ids.ids))
        if self.purchase_ids:
            domain.append(("purchase_id", "in", self.purchase_ids.ids))
        return self.env["purchase.import.transit.line"].search(domain, order="import_id, date, id")

    def _account_balance(self, accounts):
        if not accounts:
            return 0.0
        domain = [
            ("company_id", "=", self.company_id.id),
            ("account_id", "in", accounts.ids),
            ("parent_state", "=", "posted"),
            ("date", "<=", self.date),
        ]
        if self.import_ids or self.partner_ids or self.purchase_ids:
            # Filtrado: el saldo contable se toma de los asientos de las líneas filtradas.
            return None
        groups = self.env["account.move.line"]._read_group(domain, aggregates=["balance:sum"])
        return groups[0][0] if groups else 0.0

    def _prepare_lines(self):
        vals_list = []
        for tl in self._get_transit_lines():
            releases = tl.release_ids.filtered(lambda r: r.date <= self.date)
            qty_released = sum(releases.mapped("quantity"))
            amount_released = sum(releases.mapped("amount"))
            amount_pending = tl.amount - amount_released
            if tl.company_currency_id.is_zero(amount_pending):
                continue
            # Lo recibido sin factura es saldo crédito en la cuenta de tránsito.
            sign = -1 if tl.line_type == "received" else 1
            vals_list.append({
                "transit_line_id": tl.id,
                "line_type": tl.line_type,
                "import_id": tl.import_id.id,
                "purchase_id": tl.purchase_id.id,
                "partner_id": tl.partner_id.id,
                "invoice_id": tl.invoice_id.id,
                "product_id": tl.product_id.id,
                "policy": tl.policy,
                "account_id": tl.transit_account_id.id,
                "quantity": tl.quantity,
                "amount": sign * tl.amount,
                "qty_released": qty_released,
                "amount_released": sign * amount_released,
                "qty_pending": tl.quantity - qty_released if tl.line_type != "cost" else 0.0,
                "amount_pending": sign * amount_pending,
            })
        return vals_list

    def action_compute(self):
        self.ensure_one()
        self.line_ids.unlink()
        self.write({"line_ids": [Command.create(v) for v in self._prepare_lines()]})
        types = self.env["purchase.import.type"].with_context(active_test=False).search(
            [("company_id", "=", self.company_id.id)]
        )
        all_lines = self.env["purchase.import.transit.line"].search(
            [("company_id", "=", self.company_id.id)]
        )
        goods_accounts = types.transit_account_id | all_lines.filtered(
            lambda l: l.line_type in ("goods", "received")).transit_account_id
        cost_accounts = types.transit_cost_account_id | types.transit_tariff_account_id | all_lines.filtered(
            lambda l: l.line_type == "cost").transit_account_id
        # Solo las líneas con asiento automático tienen contrapartida en la contabilidad.
        auto = self.line_ids.filtered(lambda l: l.policy == "auto")
        goods = auto.filtered(lambda l: l.line_type in ("goods", "received"))
        costs = auto - goods
        goods_total = sum(goods.mapped("amount_pending"))
        cost_total = sum(costs.mapped("amount_pending"))
        control_total = sum((self.line_ids - auto).mapped("amount_pending"))
        goods_balance = self._account_balance(goods_accounts)
        cost_balance = self._account_balance(cost_accounts)
        self.write({
            "computed": True,
            "control_total": control_total,
            "show_balance": goods_balance is not None,
            "goods_total": goods_total,
            "cost_total": cost_total,
            "goods_balance": goods_balance or 0.0,
            "cost_balance": cost_balance or 0.0,
            "goods_difference": (goods_balance - goods_total) if goods_balance is not None else 0.0,
            "cost_difference": (cost_balance - cost_total) if cost_balance is not None else 0.0,
            "goods_accounts": ", ".join(goods_accounts.mapped("display_name")),
            "cost_accounts": ", ".join(cost_accounts.mapped("display_name")),
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "name": _("Mercancía en tránsito al %s", self.date),
        }

    def action_export_xlsx(self):
        self.ensure_one()
        if not self.computed:
            self.action_compute()
        return self.env.ref(
            "purchase_import.action_report_transit_xlsx"
        ).report_action(self)


class PurchaseImportTransitReportLine(models.TransientModel):
    _name = "purchase.import.transit.report.line"
    _description = "Línea del informe de mercancía en tránsito"
    _order = "line_type desc, import_id, id"

    wizard_id = fields.Many2one(
        comodel_name="purchase.import.transit.report.wizard", ondelete="cascade"
    )
    company_currency_id = fields.Many2one(related="wizard_id.company_currency_id")
    transit_line_id = fields.Many2one(comodel_name="purchase.import.transit.line")
    line_type = fields.Selection(
        selection=[("goods", "Mercancía"), ("received", "Recibido sin factura"),
                   ("cost", "Gasto de importación")], string="Tipo"
    )
    import_id = fields.Many2one(comodel_name="purchase.import", string="Importación")
    purchase_id = fields.Many2one(comodel_name="purchase.order", string="OC")
    partner_id = fields.Many2one(comodel_name="res.partner", string="Proveedor")
    invoice_id = fields.Many2one(comodel_name="account.move", string="Factura")
    product_id = fields.Many2one(comodel_name="product.product", string="Producto")
    policy = fields.Selection(
        selection=[("auto", "Asiento automático"), ("control", "Solo control")], string="Política"
    )
    account_id = fields.Many2one(comodel_name="account.account", string="Cuenta")
    quantity = fields.Float(string="Cant. reconocida", digits="Product Unit")
    amount = fields.Monetary(string="Valor reconocido", currency_field="company_currency_id")
    qty_released = fields.Float(string="Cant. liberada", digits="Product Unit")
    amount_released = fields.Monetary(string="Valor liberado", currency_field="company_currency_id")
    qty_pending = fields.Float(string="Cant. pendiente", digits="Product Unit")
    amount_pending = fields.Monetary(string="Saldo al corte", currency_field="company_currency_id")
