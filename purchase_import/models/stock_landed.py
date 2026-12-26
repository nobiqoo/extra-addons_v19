# -*- coding: utf-8 -*-

from collections import defaultdict

from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError


class StockLandedCost(models.Model):
    _inherit = "stock.landed.cost"

    import_is = fields.Boolean(
        string="Is Import?",
        default=False,
        copy=False,
    )
    import_ids = fields.Many2many(
        comodel_name="purchase.import",
        string="Importaciones",
    )

    tariff_missing_product_ids = fields.Many2many(
        comodel_name="product.product",
        string="Productos sin arancel",
        compute="_compute_tariff_missing_product_ids",
        help="Productos que no tienen arancel para el país de la importación: con el método "
        "«Por arancel» no reciben valor.",
    )
    tariff_missing_confirmed = fields.Boolean(
        string="Confirmo los productos sin arancel",
        copy=False,
    )

    def _get_tariff_country(self):
        self.ensure_one()
        return self.import_ids[:1].country_id or self.picking_ids.partner_id[:1].country_id

    @api.depends("cost_lines.split_method", "picking_ids", "import_ids")
    def _compute_tariff_missing_product_ids(self):
        for cost in self:
            products = self.env["product.product"]
            if any(line.split_method == "by_tariff" for line in cost.cost_lines):
                country = cost._get_tariff_country()
                for product in cost._get_targeted_move_ids().product_id:
                    if not product.product_tmpl_id.get_tariff_percent(country):
                        products |= product
            cost.tariff_missing_product_ids = products

    def _vat_deductible(self):
        self.ensure_one()
        if not self.company_id.purchase_import_advanced:
            # Sin las funciones avanzadas el IVA de importación sigue entrando al costo.
            return False
        return self.import_ids[:1]._import_vat_deductible() if self.import_ids else True

    def _exclude_vat_lines(self):
        """HU-07.2: el IVA de importación descontable no se reparte en el costo en destino."""
        for cost in self.filtered(lambda c: c.state == "draft" and c._vat_deductible()):
            vat_lines = cost.cost_lines.filtered(lambda l: l.product_id.import_type == "tax")
            if vat_lines:
                names = ", ".join(vat_lines.mapped("name"))
                cost.valuation_adjustment_lines.filtered(lambda a: a.cost_line_id in vat_lines).unlink()
                vat_lines.unlink()
                cost.message_post(body=_(
                    "Se excluyó del costo en destino el IVA de importación (%s): es descontable y "
                    "no suma al costo de los productos.", names,
                ))

    def button_validate(self):
        self._exclude_vat_lines()
        if not self.env.context.get("skip_tariff_check"):
            for cost in self:
                tariff_lines = cost.cost_lines.filtered(lambda l: l.split_method == "by_tariff")
                if tariff_lines:
                    country = cost._get_tariff_country()
                    products = cost._get_targeted_move_ids().product_id
                    if not country or not any(
                        p.product_tmpl_id.get_tariff_percent(country) for p in products
                    ):
                        raise UserError(_(
                            "No se puede repartir «Por arancel»: %s. Revise el país de la importación "
                            "y la tabla de aranceles de los productos, o use otro método de división.",
                            _("la importación no tiene país") if not country else _(
                                "ningún producto tiene arancel para %s", country.name),
                        ))
            for cost in self:
                if cost.tariff_missing_product_ids and not cost.tariff_missing_confirmed:
                    raise UserError(_(
                        "Estos productos no tienen arancel para %(country)s y no recibirán valor con "
                        "el método «Por arancel»:\n%(products)s\n\nSi es correcto, marque «Confirmo "
                        "los productos sin arancel» y valide de nuevo.",
                        country=cost._get_tariff_country().name or "-",
                        products="\n".join(cost.tariff_missing_product_ids.mapped("display_name")),
                    ))
        return super().button_validate()

    def _tariff_weight(self, adjustment, country):
        """Arancel teórico del movimiento: CIF × porcentaje de arancel del producto."""
        percent = adjustment.product_id.product_tmpl_id.get_tariff_percent(country)
        if not percent:
            return 0.0
        import_line = self.env["purchase.import.line"].search(
            [("move_id", "=", adjustment.move_id.id), ("import_id", "in", self.import_ids.ids)], limit=1
        )
        if import_line and import_line.product_qty:
            cif = import_line.action_currency_convert(import_line.price_cif) / import_line.product_qty
            base = cif * adjustment.quantity
        else:
            base = adjustment.former_cost
        return base * percent / 100.0

    def _apply_tariff_split(self):
        for cost in self:
            rounding = cost.currency_id.rounding
            country = cost._get_tariff_country()
            for cost_line in cost.cost_lines.filtered(lambda l: l.split_method == "by_tariff"):
                adjustments = cost.valuation_adjustment_lines.filtered(
                    lambda a: a.cost_line_id == cost_line
                )
                weights = {adj: cost._tariff_weight(adj, country) for adj in adjustments}
                total = sum(weights.values())
                if not total:
                    continue
                value_split = 0.0
                for adj in adjustments:
                    value = tools.float_round(
                        cost_line.price_unit * weights[adj] / total,
                        precision_rounding=rounding, rounding_method="HALF-UP",
                    )
                    adj.additional_landed_cost = value
                    value_split += value
                diff = cost.currency_id.round(cost_line.price_unit - value_split)
                if diff:
                    target = max(adjustments, key=lambda a: weights[a])
                    target.additional_landed_cost += diff

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("vendor_bill_id") and not vals.get("import_ids"):
                bill = self.env["account.move"].browse(vals["vendor_bill_id"])
                if bill.import_id:
                    vals["import_ids"] = [(4, bill.import_id.id)]
        return super().create(vals_list)

    @api.onchange("vendor_bill_id")
    def _onchange_vendor_bill_id_import(self):
        if self.vendor_bill_id and self.vendor_bill_id.import_id:
            self.import_ids |= self.vendor_bill_id.import_id

    def compute_landed_cost(self):
        self._exclude_vat_lines()
        res = super(StockLandedCost, self).compute_landed_cost()
        self.filtered(lambda c: not c.cost_lines.line_move_ids)._apply_tariff_split()
        for record in self:
            if not record.cost_lines.line_move_ids:
                continue

            rounding = record.currency_id.rounding

            lines = record.cost_lines.line_move_ids

            value_split = 0.0

            for line in record.valuation_adjustment_lines:
                line_move = lines.filtered(
                    lambda l: l.cost_line_id.id == line.cost_line_id.id
                    and l.move_id.id == line.move_id.id
                )
                value = line_move and line_move.cost or 0.0

                if rounding:
                    value = tools.float_round(
                        value, precision_rounding=rounding, rounding_method="HALF-UP"
                    )
                value_split += value

                line.write({"additional_landed_cost": value})

            record.valuation_adjustment_lines.filtered(
                lambda v: not v.additional_landed_cost
            ).unlink()

            total_amount = sum(record.valuation_adjustment_lines.mapped('additional_landed_cost'))
            if not record.currency_id.is_zero(total_amount - record.amount_total):
                rounding_diff = total_amount - record.amount_total
                line = record.valuation_adjustment_lines[-1]
                line.additional_landed_cost -= rounding_diff

            val_to_cost_lines = defaultdict(lambda: 0.0)
            for val_line in record.valuation_adjustment_lines:
                val_to_cost_lines[val_line.cost_line_id] += val_line.additional_landed_cost
            for cost_line, val_amount in val_to_cost_lines.items():
                if not record.currency_id.is_zero(cost_line.price_unit - val_amount):
                    cost_line.price_unit -= cost_line.price_unit - val_amount
        return res


class StockLandedCostLines(models.Model):
    _inherit = "stock.landed.cost.lines"

    split_method = fields.Selection(
        selection_add=[("by_tariff", "Por arancel")],
        ondelete={"by_tariff": lambda recs: recs.write({"split_method": "equal"})},
    )

    @api.onchange("product_id")
    def onchange_product_id(self):
        res = super().onchange_product_id()
        company = self.cost_id.company_id or self.env.company
        if company.purchase_import_advanced and self.product_id.import_type == "tariff":
            self.split_method = "by_tariff"
        return res

    line_move_ids = fields.One2many(
        comodel_name="stock.landed.line.move", inverse_name="cost_line_id"
    )

    partner_id = fields.Many2one(comodel_name="res.partner", copy=False)


class StockLandedLineMove(models.Model):
    _name = "stock.landed.line.move"
    _description = "Stock Landed Line Move"

    cost = fields.Float()
    cost_line_id = fields.Many2one(
        comodel_name="stock.landed.cost.lines", string="Cost Line", required=True
    )

    move_id = fields.Many2one(
        comodel_name="stock.move", string="Stock Move", required=True
    )


class StockValuationAdjustmentLines(models.Model):
    _inherit = "stock.valuation.adjustment.lines"

    partner_id = fields.Many2one(related="cost_line_id.partner_id", readonly=True)

    def _create_account_move_line(
        self, credit_account_id, debit_account_id, remaining_qty
    ):
        lines = super()._create_account_move_line(
            credit_account_id, debit_account_id, remaining_qty
        )
        if self.partner_id:
            for line in lines:
                line[2].update({"partner_id": self.partner_id.id})
        return lines
