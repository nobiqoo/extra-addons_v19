# -*- coding: utf-8 -*-

from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, html2plaintext

TRANSFER_STATE = [
    ("draft", "Borrador"),
    ("nationalized", "Nacionalizado"),
    ("done", "En bodega"),
    ("cancel", "Cancelado"),
]


class ImportZfProduct(models.Model):
    """Cantidad de cada línea de OC que llegó a Zona Franca en el embarque (HU-08)."""

    _name = "import.zf.product"
    _description = "Mercancía de la importación en Zona Franca"
    _order = "import_id, id"

    import_id = fields.Many2one(
        comodel_name="purchase.import", string="Importación", required=True, index=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(related="import_id.company_id", store=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    purchase_line_id = fields.Many2one(
        comodel_name="purchase.order.line", string="Línea de OC", required=True, index=True,
        ondelete="cascade",
    )
    purchase_id = fields.Many2one(related="purchase_line_id.order_id", string="Orden de compra", store=True)
    product_id = fields.Many2one(related="purchase_line_id.product_id", string="Producto", store=True)
    product_uom_id = fields.Many2one(related="product_id.uom_id", string="UdM")
    qty_ordered = fields.Float(
        string="Cantidad OC", digits="Product Unit", compute="_compute_quantities",
    )
    qty_invoiced = fields.Float(
        string="Facturada por el proveedor", digits="Product Unit", compute="_compute_quantities",
        help="Cantidad de la factura del proveedor del exterior reconocida en tránsito en esta "
        "importación, descontadas las notas crédito.",
    )
    qty_zf = fields.Float(
        string="Cantidad en Zona Franca", digits="Product Unit",
        help="Base del reparto de los gastos comunes. Por defecto toma la cantidad facturada por el "
        "proveedor del exterior; se corrige según el Formulario de Movimiento de Mercancías.",
    )
    qty_zf_manual = fields.Boolean(
        copy=False, help="El usuario corrigió la cantidad en Zona Franca: no se reemplaza al facturar.",
    )
    qty_transferred = fields.Float(
        string="En traslados", digits="Product Unit", compute="_compute_quantities",
        help="Cantidad de los traslados no cancelados.",
    )
    qty_in_warehouse = fields.Float(
        string="Ingresada a bodega", digits="Product Unit", compute="_compute_quantities",
    )
    qty_to_transfer = fields.Float(
        string="Por trasladar", digits="Product Unit", compute="_compute_quantities",
    )
    qty_remaining = fields.Float(
        string="Sigue en Zona Franca", digits="Product Unit", compute="_compute_quantities",
    )
    unit_value = fields.Monetary(
        string="Valor unitario histórico", currency_field="company_currency_id",
        compute="_compute_quantities",
    )
    value_remaining = fields.Monetary(
        string="Valor en Zona Franca", currency_field="company_currency_id",
        compute="_compute_quantities",
        help="Saldo pendiente en la cuenta de tránsito de esta línea.",
    )

    _unique_line = models.Constraint(
        "UNIQUE(import_id, purchase_line_id)",
        "La línea de OC ya está en la mercancía en Zona Franca de la importación.",
    )

    @api.depends("purchase_id", "product_id")
    def _compute_display_name(self):
        for record in self:
            record.display_name = " · ".join(p for p in (record.purchase_id.name, record.product_id.display_name) if p)

    def _goods_lines(self):
        self.ensure_one()
        return self.import_id.transit_line_ids.filtered(
            lambda l: l.purchase_line_id == self.purchase_line_id and l.state != "cancel"
        )

    def _qty_received_outside(self):
        """Lo recibido antes de usar traslados (recepciones validadas directamente)."""
        self.ensure_one()
        releases = self._goods_lines().release_ids.filtered(
            lambda r: r.release_type == "receipt" and not r.zf_transfer_id
        )
        return sum(releases.mapped("quantity"))

    def _transfer_lines(self, states=None):
        self.ensure_one()
        lines = self.import_id.zf_transfer_ids.line_ids.filtered(
            lambda l: l.purchase_line_id == self.purchase_line_id
        )
        return lines.filtered(lambda l: l.transfer_id.state in (states or ("draft", "nationalized", "done")))

    @api.depends("purchase_line_id.product_qty", "import_id.transit_line_ids.state",
                 "import_id.transit_line_ids.quantity", "import_id.transit_line_ids.amount_pending",
                 "import_id.zf_transfer_ids.state", "import_id.zf_transfer_ids.line_ids.quantity", "qty_zf")
    def _compute_quantities(self):
        for record in self:
            pol = record.purchase_line_id
            record.qty_ordered = pol.product_uom_id._compute_quantity(pol.product_qty, pol.product_id.uom_id)
            goods = record._goods_lines() if record.import_id else self.env["purchase.import.transit.line"]
            refunded = sum(goods.release_ids.filtered(lambda r: r.release_type == "refund").mapped("quantity"))
            record.qty_invoiced = sum(goods.mapped("quantity")) - refunded
            qty_goods = sum(goods.mapped("quantity"))
            record.unit_value = sum(goods.mapped("amount")) / qty_goods if qty_goods else 0.0
            record.value_remaining = sum(goods.mapped("amount_pending"))
            if record.import_id:
                outside = record._qty_received_outside()
                record.qty_transferred = sum(record._transfer_lines().mapped("quantity")) + outside
                record.qty_in_warehouse = sum(record._transfer_lines(("done",)).mapped("quantity")) + outside
            else:
                record.qty_transferred = record.qty_in_warehouse = 0.0
            record.qty_to_transfer = record.qty_zf - record.qty_transferred
            record.qty_remaining = record.qty_zf - record.qty_in_warehouse

    @api.constrains("qty_zf")
    def _check_qty_zf(self):
        for record in self:
            rounding = record.product_uom_id.rounding or 0.01
            if float_compare(record.qty_zf, 0.0, precision_rounding=rounding) < 0:
                raise ValidationError(_("La cantidad en Zona Franca no puede ser negativa."))
            if float_compare(record.qty_zf, record.qty_invoiced, precision_rounding=rounding) > 0:
                raise ValidationError(_(
                    "%(product)s: la cantidad en Zona Franca (%(zf)s) no puede superar la cantidad "
                    "facturada por el proveedor del exterior (%(invoiced)s).",
                    product=record.product_id.display_name, zf=record.qty_zf, invoiced=record.qty_invoiced,
                ))
            if float_compare(record.qty_zf, record.qty_transferred, precision_rounding=rounding) < 0:
                raise ValidationError(_(
                    "%(product)s: la cantidad en Zona Franca (%(zf)s) no puede ser menor que la de los "
                    "traslados registrados (%(transferred)s).",
                    product=record.product_id.display_name, zf=record.qty_zf,
                    transferred=record.qty_transferred,
                ))

    def write(self, vals):
        if "qty_zf" in vals and not self.env.context.get("zf_sync"):
            vals = dict(vals, qty_zf_manual=True)
        return super().write(vals)

    def action_reset_qty_zf(self):
        for record in self:
            record.with_context(zf_sync=True).write({"qty_zf": record.qty_invoiced, "qty_zf_manual": False})


class ImportZfTransfer(models.Model):
    _name = "import.zf.transfer"
    _description = "Traslado parcial desde Zona Franca"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "import_id, id"
    _check_company_auto = True

    name = fields.Char(string="Número", readonly=True, copy=False, default="/")
    import_id = fields.Many2one(
        comodel_name="purchase.import", string="Importación", required=True, index=True,
        ondelete="restrict", tracking=True,
        domain="[('arrival_mode', '=', 'free_zone'), ('type_id.transit_control', '=', True), "
        "('state', '!=', 'cancel')]",
    )
    company_id = fields.Many2one(related="import_id.company_id", store=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    declaration_number = fields.Char(
        string="N.º declaración de importación", tracking=True, copy=False,
        help="Formulario 500 de la nacionalización parcial.",
    )
    release_date = fields.Date(string="Fecha de levante", tracking=True, copy=False,
                               help="Fecha autorizada por la DIAN.")
    date_done = fields.Date(string="Fecha de ingreso a bodega", readonly=True, copy=False)
    state = fields.Selection(
        selection=TRANSFER_STATE, string="Estado", default="draft", required=True, tracking=True,
        copy=False,
    )
    line_ids = fields.One2many(
        comodel_name="import.zf.transfer.line", inverse_name="transfer_id", string="Productos",
        copy=True,
    )
    lot_ids = fields.One2many(
        comodel_name="import.zf.transfer.lot", inverse_name="transfer_id", string="Lotes y series",
    )
    picking_ids = fields.Many2many(
        comodel_name="stock.picking", relation="import_zf_transfer_picking_rel",
        column1="transfer_id", column2="picking_id", string="Recepciones", readonly=True, copy=False,
    )
    landed_cost_ids = fields.Many2many(
        comodel_name="stock.landed.cost", string="Costos en destino",
        compute="_compute_landed_cost_ids",
        help="Un costo en destino por factura: los gastos de la importación y los del traslado van "
        "en asientos separados.",
    )
    cost_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line", inverse_name="zf_transfer_id",
        string="Facturas específicas",
    )
    release_ids = fields.One2many(
        comodel_name="purchase.import.transit.release", inverse_name="zf_transfer_id",
        string="Liberaciones",
    )
    invoice_line_ids = fields.One2many(
        comodel_name="account.move.line", inverse_name="import_zf_transfer_id",
        string="Líneas de factura",
    )

    quantity = fields.Float(string="Cantidad", digits="Product Unit", compute="_compute_amounts")
    roll_count = fields.Integer(string="Lotes", compute="_compute_amounts")
    has_lot_products = fields.Boolean(compute="_compute_has_lot_products")
    single_product = fields.Boolean(compute="_compute_amounts")
    initial_value = fields.Monetary(
        string="Valor inicial", currency_field="company_currency_id", compute="_compute_amounts",
        help="Cantidad × valor unitario histórico de la mercancía en tránsito.",
    )
    common_amount = fields.Monetary(
        string="Gastos comunes", currency_field="company_currency_id", compute="_compute_amounts",
        help="Antes del ingreso es una estimación con el saldo pendiente de los gastos comunes.",
    )
    specific_amount = fields.Monetary(
        string="Gastos específicos", currency_field="company_currency_id", compute="_compute_amounts",
    )
    specific_released = fields.Monetary(
        string="Específicos cargados al costo", currency_field="company_currency_id",
        compute="_compute_amounts",
    )
    total_cost = fields.Monetary(string="Costo total", currency_field="company_currency_id",
                                 compute="_compute_amounts")
    unit_cost = fields.Monetary(
        string="Costo por unidad", currency_field="company_currency_id", compute="_compute_amounts",
        help="Solo con un producto en el traslado; con varios, el costo por unidad está en la pestaña "
        "Costos, por producto.",
    )
    tariff_theoretical = fields.Monetary(
        string="Arancel teórico", currency_field="company_currency_id", compute="_compute_tax_control",
        help="Cantidad trasladada × CIF unitario × % de arancel del producto para el país de origen.",
    )
    tariff_invoiced = fields.Monetary(string="Arancel facturado", currency_field="company_currency_id",
                                      compute="_compute_tax_control")
    tariff_difference = fields.Monetary(string="Diferencia arancel", currency_field="company_currency_id",
                                        compute="_compute_tax_control")
    vat_theoretical = fields.Monetary(
        string="IVA teórico", currency_field="company_currency_id", compute="_compute_tax_control",
        help="(CIF + arancel teórico) × tarifa de IVA del producto.",
    )
    vat_invoiced = fields.Monetary(string="IVA facturado", currency_field="company_currency_id",
                                   compute="_compute_tax_control")
    vat_difference = fields.Monetary(string="Diferencia IVA", currency_field="company_currency_id",
                                     compute="_compute_tax_control")
    invoice_count = fields.Integer(compute="_compute_invoice_count")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            if record.name == "/":
                count = self.with_context(active_test=False).search_count([("import_id", "=", record.import_id.id)])
                record.name = "TRS/%s/%03d" % (record.import_id.name, count)
            record.import_id._zf_check_transfer_mode()
        return records

    @api.depends("release_ids.landed_cost_id")
    def _compute_landed_cost_ids(self):
        for record in self:
            record.landed_cost_ids = record.release_ids.landed_cost_id

    def _qty_by_purchase_line(self):
        qty = defaultdict(float)
        for line in self.line_ids:
            qty[line.purchase_line_id] += line.quantity
        return qty

    @api.depends("line_ids.quantity", "lot_ids", "release_ids.amount", "cost_line_ids.amount",
                 "cost_line_ids.amount_released", "state")
    def _compute_amounts(self):
        for record in self:
            record.quantity = sum(record.line_ids.mapped("quantity"))
            record.roll_count = len(record.lot_ids)
            record.initial_value = sum(record.line_ids.mapped("initial_value"))
            costs = record.cost_line_ids.filtered(lambda l: l.state != "cancel")
            record.specific_amount = sum(costs.mapped("amount"))
            record.specific_released = sum(record.release_ids.filtered(
                lambda r: r.line_type == "cost" and r.transit_line_id.cost_scope == "specific"
            ).mapped("amount"))
            if record.state == "done":
                record.common_amount = sum(record.release_ids.filtered(
                    lambda r: r.line_type == "cost" and r.transit_line_id.cost_scope != "specific"
                ).mapped("amount"))
            elif record.state == "cancel" or not record.import_id:
                record.common_amount = 0.0
            else:
                record.common_amount = record.import_id._zf_common_estimate(record)
            record.total_cost = record.initial_value + record.common_amount + record.specific_amount
            record.single_product = len(record.line_ids.product_id) == 1
            record.unit_cost = (
                record.total_cost / record.quantity if record.quantity and record.single_product else 0.0
            )

    @api.depends("line_ids.product_id.tracking")
    def _compute_has_lot_products(self):
        for record in self:
            record.has_lot_products = any(t != "none" for t in record.line_ids.product_id.mapped("tracking"))

    @api.depends("line_ids.quantity", "invoice_line_ids.balance", "invoice_line_ids.parent_state",
                 "cost_line_ids.amount")
    def _compute_tax_control(self):
        for record in self:
            import_rec = record.import_id
            tariff = vat = 0.0
            for line in record.line_ids:
                if not import_rec or not line.purchase_line_id:
                    continue
                pol = line.purchase_line_id
                cif = import_rec._zf_cif_unit(pol) * line.quantity
                line_tariff = cif * import_rec._zf_tariff_percent(pol) / 100.0
                tariff += line_tariff
                taxes = import_rec._zf_vat_taxes(pol)
                if taxes:
                    res = taxes.compute_all(
                        cif + line_tariff, currency=record.company_currency_id, quantity=1,
                        product=line.product_id, partner=import_rec.partner_id,
                    )
                    vat += res["total_included"] - res["total_excluded"]
            currency = record.company_currency_id
            record.tariff_theoretical = currency.round(tariff) if currency else tariff
            record.vat_theoretical = currency.round(vat) if currency else vat
            record.tariff_invoiced = sum(record.cost_line_ids.filtered(
                lambda l: l.state != "cancel" and l.cost_type == "tariff").mapped("amount"))
            record.vat_invoiced = sum(record.invoice_line_ids.filtered(
                lambda l: l.parent_state == "posted" and l.product_id.import_type == "tax"
                and l.move_id.move_type == "in_invoice"
            ).mapped("balance"))
            record.tariff_difference = (
                record.tariff_invoiced - record.tariff_theoretical if record.tariff_invoiced else 0.0
            )
            record.vat_difference = record.vat_invoiced - record.vat_theoretical if record.vat_invoiced else 0.0

    def _cost_portions(self):
        """Gastos del traslado {línea de tránsito: valor}: los liberados tras el ingreso; antes, lo estimado."""
        self.ensure_one()
        portions = defaultdict(float)
        if self.state == "done":
            for release in self.release_ids.filtered(lambda r: r.line_type == "cost"):
                portions[release.transit_line_id] += release.amount
            return portions
        if self.state == "cancel" or not self.import_id:
            return portions
        import_rec = self.import_id
        currency = self.company_currency_id
        for cl in import_rec.transit_cost_line_ids.filtered(lambda l: l.state in ("transit", "partial")):
            if cl.cost_scope == "specific":
                if cl.zf_transfer_id == self:
                    portions[cl] = cl.amount_pending
            else:
                ratio = import_rec._zf_common_ratio(self, tariff=cl.cost_type == "tariff")
                portions[cl] = currency.round(cl.amount_pending * ratio)
        return portions

    def _compute_invoice_count(self):
        for record in self:
            record.invoice_count = len(record.invoice_line_ids.move_id)

    # ------------------------------------------------------------------ validaciones

    def _check_quantities(self):
        """No se traslada más de lo que sigue en Zona Franca (HU-09)."""
        for record in self.filtered(lambda r: r.state != "cancel"):
            zf_products = record.import_id.zf_product_ids
            for pol, qty in record._qty_by_purchase_line().items():
                zf = zf_products.filtered(lambda z, pol=pol: z.purchase_line_id == pol)
                rounding = pol.product_id.uom_id.rounding or 0.01
                if not zf:
                    raise ValidationError(_(
                        "%(product)s (%(order)s) no está en la mercancía en Zona Franca de %(import)s.",
                        product=pol.product_id.display_name, order=pol.order_id.name,
                        **{"import": record.import_id.name},
                    ))
                if float_compare(qty, 0.0, precision_rounding=rounding) < 0:
                    raise ValidationError(_("La cantidad del traslado no puede ser negativa."))
                if float_compare(zf.qty_transferred, zf.qty_zf, precision_rounding=rounding) > 0:
                    raise ValidationError(_(
                        "%(product)s: no se puede trasladar más de lo que sigue en Zona Franca. "
                        "En Zona Franca %(zf)s, en traslados no cancelados %(transferred)s.",
                        product=pol.product_id.display_name, zf=zf.qty_zf, transferred=zf.qty_transferred,
                    ))

    @api.constrains("state", "line_ids")
    def _constrains_quantities(self):
        self._check_quantities()

    def write(self, vals):
        if "import_id" in vals and any(r.import_id.id != vals["import_id"] for r in self):
            if self.filtered(lambda r: r.state != "draft" or r.invoice_line_ids):
                raise UserError(_("No se puede cambiar la importación de un traslado con facturas o ya nacionalizado."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda r: r.state not in ("draft", "cancel")):
            raise UserError(_("Solo se pueden eliminar traslados en borrador o cancelados."))
        if self.invoice_line_ids or self.cost_line_ids:
            raise UserError(_("El traslado tiene facturas vinculadas: reasígnelas a otro traslado antes de eliminarlo."))
        return super().unlink()

    # ------------------------------------------------------------------ acciones

    def action_nationalize(self):
        for record in self:
            if record.state != "draft":
                continue
            if not record.line_ids.filtered("quantity"):
                raise UserError(_("%s no tiene productos para trasladar.", record.name))
            record.state = "nationalized"

    def action_draft(self):
        self.filtered(lambda r: r.state == "nationalized").write({"state": "draft"})

    def action_cancel(self):
        for record in self:
            if record.state == "done":
                raise UserError(_("%s ya ingresó a bodega: no se puede cancelar.", record.name))
            linked = record.invoice_line_ids.filtered(lambda l: l.parent_state != "cancel")
            if linked or record.cost_line_ids.filtered(lambda l: l.state != "cancel"):
                raise UserError(_(
                    "%(transfer)s tiene facturas vinculadas (%(invoices)s). Vincúlelas a otro traslado "
                    "antes de cancelarlo.",
                    transfer=record.name,
                    invoices=", ".join((linked.move_id | record.cost_line_ids.invoice_id).mapped("display_name")),
                ))
        self.write({"state": "cancel"})

    def action_open_lot_import(self):
        self.ensure_one()
        if self.state not in ("draft", "nationalized"):
            raise UserError(_("Los lotes y series se cargan con el traslado en borrador o nacionalizado."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Importar números de serie o lote – %s", self.name),
            "res_model": "import.zf.transfer.lot.import",
            "view_mode": "form",
            "target": "new",
            "context": {"default_transfer_id": self.id},
        }

    def action_register_invoice(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Factura de %s", self.name),
            "res_model": "account.move",
            "view_mode": "form",
            "views": [(self.env.ref("account.view_move_form").id, "form")],
            "context": {
                "default_move_type": "in_invoice",
                "default_imports_ids": [self.import_id.id],
                "default_import_zf_transfer_id": self.id,
                "default_currency_id": self.company_currency_id.id,
            },
        }

    def action_view_invoices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Facturas de %s", self.name),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", self.invoice_line_ids.move_id.ids)],
        }

    def action_view_pickings(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Recepciones de %s", self.name),
            "res_model": "stock.picking",
            "view_mode": "list,form",
            "domain": [("id", "in", self.picking_ids.ids)],
        }

    def action_view_landed_costs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Costos en destino de %s", self.name),
            "res_model": "stock.landed.cost",
            "view_mode": "list,form",
            "domain": [("id", "in", self.release_ids.landed_cost_id.ids)],
        }

    def _pending_moves(self, purchase_line):
        """Entradas pendientes de la línea de OC (la recepción nativa que se ajusta al traslado)."""
        return purchase_line.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
            and m.picking_id
            and m.location_id.usage == "supplier"
            and m.location_dest_id.usage != "supplier"
        ).sorted("id")

    def _receipt_lot_rows(self, purchase_line):
        """Lotes ya cargados en la recepción pendiente con el botón de la importación."""
        self.ensure_one()
        product = purchase_line.product_id
        rows = []
        for line in self._pending_moves(purchase_line).move_line_ids:
            name = line.lot_name or line.lot_id.name
            if name:
                rows.append({
                    "lot_name": name,
                    "quantity": line.product_uom_id._compute_quantity(line.quantity, product.uom_id),
                    "comment": (getattr(line, "pending_lot_note", False)
                                or html2plaintext(line.lot_id.note or "").strip() or ""),
                    "dim": line.move_id.x_dim_number or "",
                })
        return rows

    def _available_receipt_rows(self, line):
        """Lotes de la recepción que ningún otro traslado abierto ha tomado."""
        self.ensure_one()
        taken = self.env["import.zf.transfer.lot"].search([
            ("transfer_id", "!=", self.id),
            ("transfer_id.state", "in", ("draft", "nationalized")),
            ("line_id.purchase_line_id", "=", line.purchase_line_id.id),
        ]).mapped("lot_name")
        return [row for row in self._receipt_lot_rows(line.purchase_line_id) if row["lot_name"] not in taken]

    def _take_lots_from_receipt(self):
        """Si los lotes de la importación cuadran con la cantidad del traslado, se toman tal cual."""
        self.ensure_one()
        for line in self.line_ids.filtered(lambda l: l.quantity and l.tracking != "none" and not l.lot_ids):
            rows = self._available_receipt_rows(line)
            total = sum(row["quantity"] for row in rows)
            if rows and float_compare(total, line.quantity, precision_rounding=line.product_uom_id.rounding or 0.01) == 0:
                self.env["import.zf.transfer.lot"].create([{
                    "line_id": line.id,
                    "lot_name": row["lot_name"],
                    "quantity": row["quantity"],
                    "comment": row["comment"] or False,
                    "dim": row["dim"] or False,
                } for row in rows])

    def _ingress_differences(self):
        """Productos con lotes cuya carga es menor que la cantidad del traslado."""
        self.ensure_one()
        return self.line_ids.filtered(
            lambda l: l.quantity and l.tracking != "none" and float_compare(
                l.qty_lots, l.quantity, precision_rounding=l.product_uom_id.rounding or 0.01) < 0
        )

    def _check_ingress(self):
        self.ensure_one()
        if self.state != "nationalized":
            raise UserError(_("%s debe estar nacionalizado para ingresar a bodega.", self.name))
        lines = self.line_ids.filtered("quantity")
        if not lines:
            raise UserError(_("%s no tiene cantidades para ingresar.", self.name))
        if not lines.filtered(lambda l: l.tracking == "none" or l.lot_ids):
            raise UserError(_(
                "%s no tiene lotes cargados: use «Importar números de serie o lote» del traslado.", self.name,
            ))
        for line in lines:
            rounding = line.product_uom_id.rounding or 0.01
            if line.tracking != "none" and float_compare(line.qty_lots, line.quantity, precision_rounding=rounding) > 0:
                raise UserError(_(
                    "%(product)s: los lotes cargados suman %(lots)s y el traslado es de %(qty)s. "
                    "Ajuste los lotes o la cantidad del traslado.",
                    product=line.product_id.display_name, lots=line.qty_lots, qty=line.quantity,
                ))
            if not self._pending_moves(line.purchase_line_id):
                raise UserError(_(
                    "%(product)s (%(order)s) no tiene una recepción pendiente para ingresar el traslado.",
                    product=line.product_id.display_name, order=line.purchase_id.name,
                ))
            zf = line.zf_product_id
            others = zf._transfer_lines(("done",)) - line
            if float_compare(sum(others.mapped("quantity")) + line.quantity, zf.qty_zf,
                             precision_rounding=rounding) > 0:
                raise UserError(_(
                    "%(product)s: el traslado supera lo que sigue en Zona Franca (%(remaining)s).",
                    product=line.product_id.display_name, remaining=zf.qty_remaining,
                ))

    def _apply_lot_rows(self, moves, rows):
        """Registra los lotes en los movimientos: reemplaza sus líneas por una por lote."""
        product = moves[:1].product_id
        rounding = product.uom_id.rounding
        free = {m: m.product_uom._compute_quantity(m.product_uom_qty, product.uom_id) for m in moves}
        rows_by_move = defaultdict(list)
        for row in rows:
            move = next((m for m in moves if float_compare(
                row["quantity"], free[m], precision_rounding=rounding) <= 0), moves[-1])
            free[move] -= row["quantity"]
            rows_by_move[move].append(row)
        Lot = self.env["stock.lot"]
        vals_list = []
        for move, move_rows in rows_by_move.items():
            move.move_line_ids.unlink()
            company = move.company_id
            names = [row["lot_name"] for row in move_rows]
            lots = {lot.name: lot for lot in Lot.search([
                ("product_id", "=", product.id), ("name", "in", names),
                "|", ("company_id", "=", company.id), ("company_id", "=", False),
            ])}
            create_lots = move.picking_type_id.use_existing_lots and not move.picking_type_id.use_create_lots
            for row in move_rows:
                qty = product.uom_id._compute_quantity(row["quantity"], move.product_uom)
                vals = {
                    "move_id": move.id,
                    "picking_id": move.picking_id.id,
                    "product_id": product.id,
                    "company_id": company.id,
                    "location_id": move.location_id.id,
                    "location_dest_id": move.location_dest_id._get_putaway_strategy(product, qty).id,
                    "product_uom_id": move.product_uom.id,
                    "quantity": qty,
                }
                lot = lots.get(row["lot_name"])
                if not lot and create_lots:
                    lot = lots[row["lot_name"]] = Lot.create({
                        "name": row["lot_name"], "product_id": product.id, "company_id": company.id,
                    })
                if lot:
                    vals["lot_id"] = lot.id
                # En recepciones la vista muestra lot_name, no lot_id.
                vals["lot_name"] = row["lot_name"]
                vals_list.append(vals)
            dims = [row.get("dim") for row in move_rows if row.get("dim")]
            if dims:
                move.x_dim_number = dims[-1]
        self.env["stock.move.line"].create(vals_list)
        return self.env["stock.move"].concat(*rows_by_move)

    def _receipt_leftovers(self, pickings):
        """Lotes cargados en la recepción que no van en este traslado: siguen para el backorder.

        Un lote que entra en el traslado ya no queda en el backorder, aunque se haya cargado
        en la importación por más cantidad.
        """
        self.ensure_one()
        leftovers = {}
        for pol in pickings.move_ids.filtered(lambda m: m.state not in ("done", "cancel")).purchase_line_id:
            used = set(self.lot_ids.filtered(lambda l, pol=pol: l.line_id.purchase_line_id == pol).mapped("lot_name"))
            rows = [row for row in self._receipt_lot_rows(pol) if row["lot_name"] not in used]
            if rows:
                leftovers[pol] = rows
        return leftovers

    def _prepare_receipt(self):
        """Ajusta las recepciones pendientes a las cantidades y lotes del traslado."""
        self.ensure_one()
        Move = self.env["stock.move"]
        moves_to_receive = Move
        lines = self.line_ids.filtered("quantity")
        pending = Move
        for line in lines:
            pending |= self._pending_moves(line.purchase_line_id)
        pickings = pending.picking_id
        leftovers = self._receipt_leftovers(pickings)
        for line in lines:
            moves = self._pending_moves(line.purchase_line_id).filtered(lambda m: m.picking_id in pickings)
            product = line.product_id
            if product.tracking == "none":
                remaining = line.quantity
                for move in moves:
                    demand = move.product_uom._compute_quantity(move.product_uom_qty, product.uom_id)
                    take = remaining if move == moves[-1] else min(remaining, demand)
                    if float_is_zero(take, precision_rounding=product.uom_id.rounding):
                        continue
                    move.move_line_ids.unlink()
                    move.quantity = product.uom_id._compute_quantity(take, move.product_uom)
                    moves_to_receive |= move
                    remaining -= take
                continue
            moves_to_receive |= self._apply_lot_rows(moves, [{
                "lot_name": lot.lot_name, "quantity": lot.quantity, "comment": lot.comment or "",
                "dim": lot.dim or self.declaration_number or "",
            } for lot in line.lot_ids.sorted("id")])
        for move in pickings.move_ids.filtered(lambda m: m.state not in ("done", "cancel")):
            if move in moves_to_receive:
                move.picked = True
                if not move.x_dim_number and self.declaration_number:
                    move.x_dim_number = self.declaration_number
            else:
                move.move_line_ids.unlink()
                move.write({"quantity": 0.0, "picked": False})
        pickings.write({
            "import_declaration_number": self.declaration_number,
            "import_release_date": self.release_date,
        })
        return pickings, moves_to_receive, leftovers

    def _adjust_to_loaded_lots(self):
        """Como una recepción parcial: entra lo cargado y el resto sigue en Zona Franca."""
        self.ensure_one()
        for line in self._ingress_differences():
            self.message_post(body=_(
                "%(product)s: se ingresan los %(qty)s cargados de %(planned)s; la diferencia sigue en Zona Franca.",
                product=line.product_id.display_name, qty=line.qty_lots, planned=line.quantity,
            ))
            line.quantity = line.qty_lots

    def action_ingress(self):
        """HU-11: ingresa a la bodega principal solo lo del traslado, con su costo completo."""
        for record in self:
            record._take_lots_from_receipt()
            record._check_ingress()
            if record._ingress_differences() and not self.env.context.get("zf_ingress_confirmed"):
                return record._action_confirm_ingress()
            record._adjust_to_loaded_lots()
            pickings, moves, leftovers = record._prepare_receipt()
            # Antes de validar: los movimientos que no entran pasan a la recepción del backorder.
            purchase_lines = pickings.move_ids.purchase_line_id | record.line_ids.purchase_line_id
            ctx = {
                "zf_transfer_ingress": record.id,
                "skip_backorder": True,
                "from_import": True,
            }
            pickings.with_context(**ctx).button_validate()
            done_moves = moves.filtered(lambda m: m.state == "done")
            if not done_moves:
                raise UserError(_("No se pudo validar la recepción de %s.", record.name))
            received = defaultdict(float)
            for move in done_moves:
                received[move.purchase_line_id] += move.product_uom._compute_quantity(
                    move.quantity, move.product_id.uom_id)
            for line in record.line_ids:
                qty = received.get(line.purchase_line_id, 0.0)
                rounding = line.product_uom_id.rounding or 0.01
                if float_compare(qty, line.quantity, precision_rounding=rounding) < 0:
                    # Se recibió menos: el traslado se ajusta y la diferencia sigue en Zona Franca.
                    record.message_post(body=_(
                        "%(product)s: se recibieron %(qty)s de %(planned)s; el traslado se ajusta y la "
                        "diferencia sigue en Zona Franca.",
                        product=line.product_id.display_name, qty=qty, planned=line.quantity,
                    ))
                    line.quantity = qty
            record.line_ids.filtered(lambda l: not l.quantity).unlink()
            lots = done_moves.move_line_ids.lot_id
            for lot in record.lot_ids:
                stock_lot = lots.filtered(lambda l, lot=lot: l.name == lot.lot_name and l.product_id == lot.product_id)
                lot.write({"loaded": bool(stock_lot), "lot_id": stock_lot[:1].id})
                # El comentario de trazabilidad queda en la nota del lote.
                if lot.comment and stock_lot and not html2plaintext(stock_lot[:1].note or "").strip():
                    stock_lot[:1].note = lot.comment
            record.write({
                "state": "done",
                "picking_ids": [(6, 0, done_moves.picking_id.ids)],
                "date_done": fields.Date.context_today(record),
            })
            # Los lotes de la importación que no entraron siguen disponibles en el backorder.
            for pol, rows in leftovers.items():
                pending = record._pending_moves(pol)
                if pending:
                    record._apply_lot_rows(pending, rows)
            record._clear_backorder_without_lots(purchase_lines)
            service = self.env["purchase.import.transit.service"].sudo()
            service.release_transfer(record)
            record.import_id._zf_update_after_ingress()
        return True

    def _clear_backorder_without_lots(self, purchase_lines):
        """En el backorder solo llevan cantidad los productos con lotes asignados."""
        self.ensure_one()
        for pol in purchase_lines.filtered(lambda l: l.product_id.tracking != "none"):
            for move in self._pending_moves(pol):
                lines = move.move_line_ids
                if lines and not lines.filtered(lambda l: l.lot_id or l.lot_name):
                    lines.unlink()
        import_rec = self.import_id
        if import_rec.state in ("confirm", "partial"):
            import_rec.action_moves()
            import_rec.action_lines()

    def _action_confirm_ingress(self):
        self.ensure_one()
        wizard = self.env["import.zf.transfer.ingress.wizard"].create({
            "transfer_id": self.id,
            "line_ids": [Command.create({
                "transfer_line_id": line.id,
                "qty_transfer": line.quantity,
                "qty_lots": line.qty_lots,
            }) for line in self._ingress_differences()],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Ingreso parcial de %s", self.name),
            "res_model": wizard._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }


class ImportZfTransferLine(models.Model):
    _name = "import.zf.transfer.line"
    _description = "Producto del traslado parcial"
    _order = "transfer_id, id"

    transfer_id = fields.Many2one(
        comodel_name="import.zf.transfer", string="Traslado", required=True, index=True, ondelete="cascade",
    )
    import_id = fields.Many2one(related="transfer_id.import_id", store=True)
    state = fields.Selection(related="transfer_id.state")
    company_currency_id = fields.Many2one(related="transfer_id.company_currency_id")
    zf_product_id = fields.Many2one(
        comodel_name="import.zf.product", string="Mercancía en Zona Franca", required=True,
        ondelete="restrict", domain="[('import_id', '=', import_id)]",
    )
    purchase_line_id = fields.Many2one(related="zf_product_id.purchase_line_id", store=True, string="Línea de OC")
    purchase_id = fields.Many2one(related="zf_product_id.purchase_id", string="Orden de compra")
    product_id = fields.Many2one(related="zf_product_id.product_id", store=True, string="Producto")
    product_uom_id = fields.Many2one(related="product_id.uom_id", string="UdM")
    tracking = fields.Selection(related="product_id.tracking")
    quantity = fields.Float(string="Cantidad", digits="Product Unit")
    lot_ids = fields.One2many(comodel_name="import.zf.transfer.lot", inverse_name="line_id", string="Lotes y series")
    qty_lots = fields.Float(string="Cant. en lotes", digits="Product Unit", compute="_compute_lots")
    roll_count = fields.Integer(string="Lotes", compute="_compute_lots")
    initial_value = fields.Monetary(string="Valor inicial", currency_field="company_currency_id",
                                    compute="_compute_costs")
    common_amount = fields.Monetary(string="Gastos comunes", currency_field="company_currency_id",
                                    compute="_compute_costs")
    specific_amount = fields.Monetary(string="Gastos específicos", currency_field="company_currency_id",
                                      compute="_compute_costs")
    unit_cost = fields.Monetary(string="Costo por unidad", currency_field="company_currency_id",
                                compute="_compute_costs")

    # Pestaña Costos: las mismas columnas de la pestaña Costos de la importación, sobre la cantidad
    # del traslado (sufijo _currency = moneda de la compañía; sin sufijo = moneda de la importación).
    currency_id = fields.Many2one(related="import_id.currency_id")
    price_unit = fields.Monetary(string="Precio", compute="_compute_costs")
    price_unit_currency = fields.Monetary(string="Precio en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_cost = fields.Monetary(string="Costo", compute="_compute_costs")
    price_cost_currency = fields.Monetary(string="Costo en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_insurance = fields.Monetary(string="Seguro", compute="_compute_costs")
    price_insurance_currency = fields.Monetary(string="Seguro en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_freight = fields.Monetary(string="Flete", compute="_compute_costs")
    price_freight_currency = fields.Monetary(string="Flete en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_cif = fields.Monetary(string="CIF", compute="_compute_costs")
    price_cif_currency = fields.Monetary(string="CIF en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_tariff = fields.Monetary(string="Arancel", compute="_compute_costs")
    price_tariff_currency = fields.Monetary(string="Arancel en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_import_tax = fields.Monetary(string="Impuestos (IVA)", compute="_compute_costs")
    price_import_tax_currency = fields.Monetary(string="Impuestos en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_expense = fields.Monetary(string="Gasto", compute="_compute_costs")
    price_expense_currency = fields.Monetary(string="Gasto en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_subtotal = fields.Monetary(string="Subtotal", compute="_compute_costs")
    price_subtotal_currency = fields.Monetary(string="Subtotal en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_total = fields.Monetary(string="Total", compute="_compute_costs")
    price_total_currency = fields.Monetary(string="Total en moneda", currency_field="company_currency_id", compute="_compute_costs")
    price_total_unit = fields.Monetary(string="Total unitario", compute="_compute_costs")
    price_total_unit_currency = fields.Monetary(string="Total unitario en moneda", currency_field="company_currency_id", compute="_compute_costs")

    @api.depends("lot_ids.quantity")
    def _compute_lots(self):
        for line in self:
            line.qty_lots = sum(line.lot_ids.mapped("quantity"))
            line.roll_count = len(line.lot_ids)

    def _cost_weight(self, cost_line):
        """Peso de la línea en el reparto de un gasto, con el mismo método del costo en destino."""
        self.ensure_one()
        import_rec = self.import_id
        pol = self.purchase_line_id
        if cost_line.cost_type == "tariff":
            return self.quantity * import_rec._zf_cif_unit(pol) * import_rec._zf_tariff_percent(pol) / 100.0
        method = "by_current_cost_price" if cost_line.cost_type == "tax" else import_rec.cost_type
        if method == "by_weight":
            return self.quantity * self.product_id.weight
        if method == "by_volume":
            return self.quantity * self.product_id.volume
        if method == "by_current_cost_price":
            return self.quantity * self.zf_product_id.unit_value
        if method == "equal":
            return 1.0 if self.quantity else 0.0
        return self.quantity

    def _cost_amounts(self):
        """Gastos de cada línea por (tipo, imputación): los del costo en destino o, antes, lo estimado."""
        amounts = {line: defaultdict(float) for line in self}
        for transfer in self.transfer_id:
            lines = self.filtered(lambda l, transfer=transfer: l.transfer_id == transfer)
            adjustments = transfer.release_ids.landed_cost_id.valuation_adjustment_lines.filtered(
                lambda a: a.cost_line_id.transit_line_id
            )
            if transfer.state == "done" and adjustments:
                for adj in adjustments:
                    cost_line = adj.cost_line_id.transit_line_id
                    for line in lines.filtered(lambda l, adj=adj: l.purchase_line_id == adj.move_id.purchase_line_id):
                        amounts[line][(cost_line.cost_type, cost_line.cost_scope)] += adj.additional_landed_cost
                continue
            for cost_line, amount in transfer._cost_portions().items():
                weights = {line: line._cost_weight(cost_line) for line in lines}
                total = sum(weights.values())
                if not total:
                    weights = {line: line.quantity for line in lines}
                    total = sum(weights.values())
                for line, weight in weights.items():
                    if total:
                        amounts[line][(cost_line.cost_type, cost_line.cost_scope)] += amount * weight / total
        return amounts

    @api.depends("quantity", "zf_product_id.unit_value", "transfer_id.state", "transfer_id.release_ids.amount",
                 "transfer_id.invoice_line_ids.balance", "transfer_id.invoice_line_ids.parent_state",
                 "import_id.transit_cost_line_ids.amount_pending", "import_id.zf_product_ids.qty_zf",
                 "import_id.zf_transfer_ids.state")
    def _compute_costs(self):
        amounts = self._cost_amounts()
        for line in self:
            import_rec = line.import_id
            pol = line.purchase_line_id
            releases = line.transfer_id.release_ids.filtered(
                lambda r, pol=pol: r.line_type == "goods" and r.transit_line_id.purchase_line_id == pol
            )
            if line.transfer_id.state == "done":
                cost = sum(releases.mapped("amount"))
            elif line.company_currency_id:
                cost = line.company_currency_id.round(line.quantity * line.zf_product_id.unit_value)
            else:
                cost = 0.0
            by_type = defaultdict(float)
            common = specific = 0.0
            for (cost_type, scope), amount in amounts[line].items():
                by_type[cost_type] += amount
                if scope == "specific":
                    specific += amount
                else:
                    common += amount
            insurance, freight = by_type["insurance"], by_type["freight"]
            tariff, expense = by_type["tariff"], by_type["expense"]
            # IVA descontable: informativo, no suma al costo. No descontable: es un gasto más (HU-07.2).
            tax_cost = by_type["tax"]
            tax = tax_cost or line._vat_share()
            subtotal = insurance + freight + tariff + expense + tax_cost
            total = cost + subtotal
            line.initial_value = cost
            line.common_amount = common
            line.specific_amount = specific
            line.unit_cost = total / line.quantity if line.quantity else 0.0

            def foreign(value):
                return import_rec.action_currency_company_convert(value) if import_rec and value else 0.0

            price = pol.price_unit_product_uom * (1 - (pol.discount or 0.0) / 100.0) if pol else 0.0
            if pol and import_rec and pol.currency_id != import_rec.currency_id:
                price = foreign(line.zf_product_id.unit_value)
            cost_foreign = price * line.quantity
            subtotal_foreign = foreign(subtotal)
            line.update({
                "price_unit": price,
                "price_unit_currency": line.zf_product_id.unit_value,
                "price_cost": cost_foreign,
                "price_cost_currency": cost,
                "price_insurance": foreign(insurance),
                "price_insurance_currency": insurance,
                "price_freight": foreign(freight),
                "price_freight_currency": freight,
                "price_cif": cost_foreign + foreign(insurance) + foreign(freight),
                "price_cif_currency": cost + insurance + freight,
                "price_tariff": foreign(tariff),
                "price_tariff_currency": tariff,
                "price_import_tax": foreign(tax),
                "price_import_tax_currency": tax,
                "price_expense": foreign(expense),
                "price_expense_currency": expense,
                "price_subtotal": subtotal_foreign,
                "price_subtotal_currency": subtotal,
                "price_total": cost_foreign + subtotal_foreign,
                "price_total_currency": total,
                "price_total_unit": (cost_foreign + subtotal_foreign) / line.quantity if line.quantity else 0.0,
                "price_total_unit_currency": total / line.quantity if line.quantity else 0.0,
            })

    def _vat_share(self):
        """IVA facturado al traslado que le corresponde a la línea, según su IVA teórico."""
        self.ensure_one()
        transfer = self.transfer_id
        invoiced = transfer.vat_invoiced
        if not invoiced:
            return 0.0
        weights = {}
        for line in transfer.line_ids:
            import_rec = line.import_id
            pol = line.purchase_line_id
            cif = import_rec._zf_cif_unit(pol) * line.quantity
            base = cif * (1 + import_rec._zf_tariff_percent(pol) / 100.0)
            taxes = import_rec._zf_vat_taxes(pol)
            res = taxes.compute_all(base, currency=line.company_currency_id, quantity=1, product=line.product_id,
                                    partner=import_rec.partner_id) if taxes else None
            weights[line] = res["total_included"] - res["total_excluded"] if res else 0.0
        total = sum(weights.values())
        if total:
            return invoiced * weights[self] / total
        return invoiced * self.quantity / (transfer.quantity or 1.0)

    @api.depends("transfer_id", "product_id", "purchase_id")
    def _compute_display_name(self):
        for line in self:
            line.display_name = " · ".join(p for p in (
                line.transfer_id.name, line.purchase_id.name, line.product_id.display_name) if p)

    def write(self, vals):
        if "quantity" in vals and self.filtered(lambda l: l.state in ("done", "cancel")) \
                and not self.env.context.get("zf_ingress"):
            raise UserError(_("No se puede cambiar la cantidad de un traslado en bodega o cancelado."))
        return super().write(vals)

    @api.constrains("quantity", "zf_product_id")
    def _check_quantity(self):
        self.transfer_id._check_quantities()


class ImportZfTransferLot(models.Model):
    _name = "import.zf.transfer.lot"
    _description = "Lote o serie del traslado parcial"
    _order = "transfer_id, line_id, id"

    line_id = fields.Many2one(
        comodel_name="import.zf.transfer.line", string="Producto del traslado", required=True,
        index=True, ondelete="cascade",
    )
    transfer_id = fields.Many2one(related="line_id.transfer_id", store=True, index=True)
    product_id = fields.Many2one(related="line_id.product_id", store=True)
    purchase_id = fields.Many2one(related="line_id.purchase_id")
    product_uom_id = fields.Many2one(related="line_id.product_uom_id")
    lot_name = fields.Char(string="Lote / Serie", required=True)
    quantity = fields.Float(string="Cantidad", digits="Product Unit", required=True)
    comment = fields.Char(string="Comentario de trazabilidad")
    dim = fields.Char(string="DIM", help="Por defecto, el número de declaración del traslado.")
    loaded = fields.Boolean(string="Cargado", readonly=True, copy=False,
                            help="El lote ya se registró en la recepción validada.")
    lot_id = fields.Many2one(comodel_name="stock.lot", string="Lote", readonly=True, copy=False)

    _unique_lot = models.Constraint(
        "UNIQUE(line_id, lot_name)", "El lote ya está cargado para ese producto en el traslado.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records.filtered(lambda r: not r.dim):
            record.dim = record.transfer_id.declaration_number
        return records
