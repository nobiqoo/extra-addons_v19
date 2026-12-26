# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command, Domain

from odoo.tools import float_compare

from .purchase_import_type import ARRIVAL_MODE


class PurchaseImport(models.Model):
    _inherit = "purchase.import"

    type_id = fields.Many2one(
        comodel_name="purchase.import.type",
        string="Tipo de importación (tránsito)",
        check_company=True,
        domain="[('company_id', '=', company_id)]",
        tracking=True,
    )
    transit_control = fields.Boolean(related="type_id.transit_control")
    arrival_mode = fields.Selection(
        selection=ARRIVAL_MODE,
        string="Modalidad de llegada",
        compute="_compute_arrival_mode",
        store=True,
        readonly=False,
        tracking=True,
    )
    transit_cost_common_pending = fields.Monetary(
        string="Gastos comunes diferidos", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_cost_specific_pending = fields.Monetary(
        string="Gastos específicos pendientes de su traslado", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )

    zf_product_ids = fields.One2many(
        comodel_name="import.zf.product", inverse_name="import_id", string="Mercancía en Zona Franca",
    )
    zf_transfer_ids = fields.One2many(
        comodel_name="import.zf.transfer", inverse_name="import_id", string="Traslados parciales",
    )
    zf_cost_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="import_id",
        string="Facturas Zona Franca",
        domain=[("line_type", "=", "cost"), ("cost_scope", "=", "specific")],
    )
    zf_qty_total = fields.Float(string="Cantidad en Zona Franca", digits="Product Unit",
                                compute="_compute_zf_totals")
    zf_qty_remaining = fields.Float(string="Sigue en Zona Franca", digits="Product Unit",
                                    compute="_compute_zf_totals")
    zf_qty_to_transfer = fields.Float(string="Pendiente por trasladar", digits="Product Unit",
                                      compute="_compute_zf_totals")
    zf_value_remaining = fields.Monetary(
        string="Valor en Zona Franca", currency_field="company_currency_id", compute="_compute_zf_totals",
        help="Saldo de la mercancía en tránsito de la importación (146505).",
    )

    def _import_vat_deductible(self):
        self.ensure_one()
        if self.type_id and self.purchase_import_advanced:
            return self.type_id.vat_deductible
        return super()._import_vat_deductible()

    @api.depends("type_id")
    def _compute_arrival_mode(self):
        for record in self:
            record.arrival_mode = record.type_id.arrival_mode or record.arrival_mode or "direct"

    transit_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="import_id",
        string="Mercancía en tránsito",
        domain=[("line_type", "=", "goods")],
    )
    transit_cost_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="import_id",
        string="Gastos en tránsito",
        domain=[("line_type", "=", "cost")],
    )
    transit_received_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="import_id",
        string="Recibido sin factura",
        domain=[("line_type", "=", "received")],
    )
    transit_release_ids = fields.One2many(
        comodel_name="purchase.import.transit.release",
        inverse_name="import_id",
        string="Liberaciones",
    )

    transit_amount = fields.Monetary(
        string="Reconocido", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_amount_released = fields.Monetary(
        string="Liberado", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_amount_pending = fields.Monetary(
        string="Saldo en tránsito", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_cost_amount = fields.Monetary(
        string="Gastos reconocidos", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_cost_amount_released = fields.Monetary(
        string="Gastos liberados", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_cost_amount_pending = fields.Monetary(
        string="Gastos pendientes", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
    )
    transit_received_amount_pending = fields.Monetary(
        string="Recibido sin factura", currency_field="company_currency_id",
        compute="_compute_transit_totals", store=True,
        help="Mercancía recibida cuya factura no ha llegado (saldo crédito en la cuenta de tránsito).",
    )
    transit_state = fields.Selection(
        selection=[
            ("none", "Sin tránsito"),
            ("transit", "En tránsito"),
            ("partial", "Recibida parcial"),
            ("released", "Liberada"),
        ],
        string="Estado de tránsito",
        compute="_compute_transit_totals",
        store=True,
    )
    transit_move_count = fields.Integer(compute="_compute_transit_move_count")

    @api.depends(
        "transit_line_ids.state",
        "transit_line_ids.amount",
        "transit_line_ids.amount_released",
        "transit_cost_line_ids.state",
        "transit_cost_line_ids.amount",
        "transit_cost_line_ids.amount_released",
        "transit_cost_line_ids.cost_scope",
        "transit_received_line_ids.state",
        "transit_received_line_ids.amount_released",
    )
    def _compute_transit_totals(self):
        for record in self:
            goods = record.transit_line_ids.filtered(lambda l: l.state != "cancel")
            costs = record.transit_cost_line_ids.filtered(lambda l: l.state != "cancel")
            record.transit_amount = sum(goods.mapped("amount"))
            record.transit_amount_released = sum(goods.mapped("amount_released"))
            record.transit_amount_pending = sum(goods.mapped("amount_pending"))
            record.transit_cost_amount = sum(costs.mapped("amount"))
            record.transit_cost_amount_released = sum(costs.mapped("amount_released"))
            record.transit_cost_amount_pending = sum(costs.mapped("amount_pending"))
            record.transit_cost_common_pending = sum(
                costs.filtered(lambda l: l.cost_scope != "specific").mapped("amount_pending"))
            record.transit_cost_specific_pending = sum(
                costs.filtered(lambda l: l.cost_scope == "specific").mapped("amount_pending"))
            received = record.transit_received_line_ids.filtered(lambda l: l.state != "cancel")
            record.transit_received_amount_pending = sum(received.mapped("amount_pending"))
            lines = goods | costs | received
            if not lines:
                record.transit_state = "none"
            elif all(l.state == "released" for l in lines):
                record.transit_state = "released"
            elif any(l.state in ("partial", "released") for l in lines):
                record.transit_state = "partial"
            else:
                record.transit_state = "transit"

    @api.depends("zf_product_ids.qty_zf", "zf_transfer_ids.state", "zf_transfer_ids.line_ids.quantity",
                 "transit_amount_pending")
    def _compute_zf_totals(self):
        for record in self:
            products = record.zf_product_ids
            record.zf_qty_total = sum(products.mapped("qty_zf"))
            record.zf_qty_remaining = sum(products.mapped("qty_remaining"))
            record.zf_qty_to_transfer = sum(products.mapped("qty_to_transfer"))
            record.zf_value_remaining = record.transit_amount_pending

    def _get_transit_moves(self):
        self.ensure_one()
        lines = self.transit_line_ids | self.transit_cost_line_ids | self.transit_received_line_ids
        return (
            lines.move_id
            | self.transit_release_ids.move_id
            | self.env["account.move"].search([("transit_import_id", "=", self._origin.id)])
        )

    def _compute_transit_move_count(self):
        for record in self:
            record.transit_move_count = len(record._get_transit_moves()) if record._origin.id else 0

    def action_view_transit_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Asientos de tránsito",
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", self._get_transit_moves().ids)],
        }

    # -------------------------------------------------------------------------
    # Mercancía de la importación
    # -------------------------------------------------------------------------

    @api.model
    def _transit_search_for_purchase_lines(self, purchase_lines):
        """Importaciones activas con control de tránsito a las que pertenecen las líneas de OC."""
        if not purchase_lines:
            return self.browse()
        domain = Domain([
            ("state", "!=", "cancel"),
            ("type_id.transit_control", "=", True),
        ]) & (
            Domain("purchases_ids", "in", purchase_lines.order_id.ids)
            | Domain("pickings_ids.move_ids.purchase_line_id", "in", purchase_lines.ids)
        )
        return self.search(domain, order="id desc")

    def _transit_purchase_lines(self):
        """Líneas de OC de mercancía almacenable que forman la importación."""
        self.ensure_one()
        if self.import_type == "purchase":
            lines = self.purchases_ids.order_line
        else:
            lines = self.pickings_ids.move_ids.purchase_line_id
        return lines.filtered(lambda l: l.product_id.is_storable)

    def _transit_owns_purchase_line(self, purchase_line):
        self.ensure_one()
        return purchase_line in self._transit_purchase_lines()

    def _transit_price_unit(self, purchase_line):
        """Precio de compra por unidad (UdM del producto) en moneda de la compañía."""
        self.ensure_one()
        price = purchase_line.price_unit_product_uom * (1 - (purchase_line.discount or 0.0) / 100.0)
        return purchase_line.currency_id._convert(
            price, self.company_id.currency_id, self.company_id,
            self.date_rate or fields.Date.context_today(self),
        )

    def _transit_measure_factor(self, purchase_line):
        """Factor por unidad (UdM del producto) según el método de costo de la importación."""
        self.ensure_one()
        product = purchase_line.product_id
        if self.cost_type == "by_weight":
            return product.weight
        if self.cost_type == "by_volume":
            return product.volume
        if self.cost_type == "by_current_cost_price":
            return self._transit_price_unit(purchase_line)
        if self.cost_type == "equal":
            qty = purchase_line.product_uom_id._compute_quantity(
                purchase_line.product_qty, product.uom_id
            )
            return 1.0 / qty if qty else 0.0
        return 1.0

    def _transit_tariff_weights(self):
        """Arancel teórico por línea de OC: cantidad pedida × CIF unitario × % de arancel."""
        self.ensure_one()
        weights = {}
        for pol in self._transit_purchase_lines():
            percent = pol.product_id.product_tmpl_id.get_tariff_percent(self.country_id)
            if not percent:
                continue
            qty = pol.product_uom_id._compute_quantity(pol.product_qty, pol.product_id.uom_id)
            import_lines = self.line_ids.filtered(lambda l, pol=pol: l.line_id == pol and l.product_qty)
            if import_lines:
                unit = sum(import_lines.mapped("price_cif")) / sum(import_lines.mapped("product_qty"))
            else:
                unit = pol.price_unit_product_uom * (1 - (pol.discount or 0.0) / 100.0)
            weights[pol] = qty * unit * percent / 100.0
        return weights

    def _transit_incoming_moves(self):
        """Movimientos de entrada desde el proveedor de las líneas de OC de la importación, sin los
        que ya tomó otra importación de la misma orden."""
        self.ensure_one()
        return self._transit_purchase_lines().move_ids.filtered(
            lambda m: m.location_id.usage == "supplier"
            and m.location_dest_id.usage != "supplier"
            and (m.purchase_import_id in (self.browse(), self) or m.purchase_import_id.state == "cancel")
        )

    def _transit_receipt_ratio(self, moves, tariff=False):
        """Importación directa: porción de los gastos pendientes que le toca a lo recibido.

        Porción = recibido / (recibido + pendiente por recibir), ponderado con el método de costo
        de la importación o, para el arancel, con el arancel teórico (CIF × %). Si ya no queda
        nada por recibir, o la importación se cerró, toma todo el saldo.
        """
        self.ensure_one()
        pending = (self._transit_incoming_moves() - moves).filtered(
            lambda m: m.state not in ("done", "cancel") and m.product_uom_qty
            and m.product_id.cost_method in ("fifo", "average")
        )
        if self.state == "done" or not pending:
            return 1.0

        def factor(purchase_line):
            if not tariff:
                return self._transit_measure_factor(purchase_line)
            percent = purchase_line.product_id.product_tmpl_id.get_tariff_percent(self.country_id)
            return percent and self._transit_cif_unit(purchase_line) * percent / 100.0

        def quantity(move):
            qty = move.quantity if move.state == "done" else move.product_uom_qty
            return move.product_uom._compute_quantity(qty, move.product_id.uom_id)

        def measure(items, by_qty=False):
            return sum(quantity(m) * (1.0 if by_qty else factor(m.purchase_line_id)) for m in items)

        received = measure(moves)
        total = received + measure(pending)
        if total:
            return received / total
        if tariff:
            return self._transit_receipt_ratio(moves)
        # Método por peso o volumen sin esos datos en los productos: se reparte por cantidad.
        received = measure(moves, by_qty=True)
        return received / (received + measure(pending, by_qty=True))

    def _transit_cif_unit(self, purchase_line):
        """CIF unitario en moneda de la compañía: precio de compra + flete y seguro por unidad."""
        self.ensure_one()
        quantities = {
            pol: pol.product_uom_id._compute_quantity(pol.product_qty, pol.product_id.uom_id)
            for pol in self._transit_purchase_lines()
        }
        return self._transit_price_unit(purchase_line) + self._transit_cif_commons_unit(purchase_line, quantities)

    def _transit_cif_commons_unit(self, purchase_line, quantities):
        """Flete y seguro comunes por unidad, repartidos con el método de costo sobre ``quantities``."""
        self.ensure_one()
        amount = sum(self.transit_cost_line_ids.filtered(
            lambda l: l.state != "cancel" and l.cost_scope != "specific" and l.cost_type in ("freight", "insurance")
        ).mapped("amount"))
        base = amount and sum(q * self._transit_measure_factor(pol) for pol, q in quantities.items())
        return amount * self._transit_measure_factor(purchase_line) / base if base else 0.0

    def action_done(self):
        res = super().action_done()
        for record in self.filtered(
            lambda r: r.purchase_import_advanced and r.transit_control and r.arrival_mode != "free_zone"
        ):
            self.env["purchase.import.transit.service"].sudo().release_closed_import(record)
        return res

    # -------------------------------------------------------------------------
    # Zona Franca: traslados parciales (HU-08 a HU-13)
    # -------------------------------------------------------------------------

    def _import_cost_invoices(self):
        """La pestaña Costos es la capa de origen: sin las facturas propias de los traslados."""
        invoices = super()._import_cost_invoices()
        if self.arrival_mode != "free_zone":
            return invoices
        return invoices.filtered(lambda inv: not inv.invoice_line_ids or inv.invoice_line_ids.filtered(
            lambda l: not l.import_zf_transfer_id and l.display_type == "product"
        ))

    def action_line_price(self, delivery_ratio=1.0):
        res = super().action_line_price(delivery_ratio)
        # El arancel real queda en blanco hasta que se registre su factura (se reparte después en
        # action_line_tariff). El cálculo queda como referencia en «Arancel teórico».
        for record in self.filtered(lambda r: r.purchase_import_advanced and r.transit_control):
            record.line_ids.write({"price_tariff": 0.0})
        return res

    def _import_cost_lines(self, lines):
        lines = super()._import_cost_lines(lines)
        if self.arrival_mode != "free_zone":
            return lines
        return lines.filtered(lambda l: not l.import_zf_transfer_id)

    def _zf_is_transfer_mode(self):
        self.ensure_one()
        return bool(self.transit_control and self.arrival_mode == "free_zone" and self.state != "cancel")

    def _zf_check_transfer_mode(self):
        for record in self:
            if not record.transit_control or record.arrival_mode != "free_zone":
                raise UserError(_(
                    "%s no es una importación en Zona Franca con control de tránsito: no admite "
                    "traslados parciales.", record.name,
                ))

    @api.constrains("arrival_mode", "type_id")
    def _check_zf_mode_change(self):
        for record in self:
            if record.arrival_mode != "free_zone" or not record.transit_control:
                if record.zf_transfer_ids.filtered(lambda t: t.state == "done"):
                    raise ValidationError(_(
                        "%s tiene traslados parciales ingresados a bodega: no se puede cambiar la "
                        "modalidad a Directa.", record.name,
                    ))

    def _zf_sync_products(self):
        """Crea la mercancía en Zona Franca por línea de OC y propone la cantidad facturada."""
        for record in self.filtered(lambda r: r.transit_control and r.arrival_mode == "free_zone"):
            existing = record.zf_product_ids
            invoiced_lines = record.transit_line_ids.filtered(lambda l: l.state != "cancel").purchase_line_id
            missing = (record._transit_purchase_lines() | invoiced_lines) - existing.purchase_line_id
            if missing:
                record.write({"zf_product_ids": [Command.create({"purchase_line_id": pol.id}) for pol in missing]})
            for zf in record.zf_product_ids.filtered(lambda z: not z.qty_zf_manual):
                qty = max(zf.qty_invoiced, zf.qty_transferred)
                if zf.qty_zf != qty:
                    zf.with_context(zf_sync=True).qty_zf = qty

    def action_zf_sync_products(self):
        self._zf_sync_products()
        return True

    def action_new_zf_transfer(self):
        """HU-09: el traslado propone, por producto, lo que sigue en Zona Franca."""
        self.ensure_one()
        self._zf_check_transfer_mode()
        self._zf_sync_products()
        available = self.zf_product_ids.filtered(
            lambda z: float_compare(z.qty_to_transfer, 0.0, precision_rounding=z.product_uom_id.rounding or 0.01) > 0
        )
        if not available:
            raise UserError(_("%s no tiene cantidades pendientes por trasladar desde Zona Franca.", self.name))
        transfer = self.env["import.zf.transfer"].create({
            "import_id": self.id,
            "line_ids": [Command.create({"zf_product_id": z.id, "quantity": z.qty_to_transfer}) for z in available],
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": "import.zf.transfer",
            "res_id": transfer.id,
            "view_mode": "form",
        }

    def action_view_zf_invoices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Facturas Zona Franca de %s", self.name),
            "res_model": "purchase.import.transit.line",
            "view_mode": "list,form",
            "domain": [("import_id", "=", self.id), ("line_type", "=", "cost"), ("cost_scope", "=", "specific")],
            "context": {"group_by": "zf_transfer_id",
                        "list_view_ref": "purchase_import.view_import_zf_invoice_line_list"},
        }

    def _zf_update_after_ingress(self):
        """Recalcula la mercancía en Zona Franca tras el ingreso de un traslado."""
        self.zf_product_ids.invalidate_recordset()
        self.invalidate_recordset(["zf_qty_total", "zf_qty_remaining", "zf_qty_to_transfer"])

    def _zf_measure_factor(self, purchase_line, tariff=False):
        """Factor por unidad para repartir gastos entre traslados."""
        self.ensure_one()
        if tariff:
            return self._zf_cif_unit(purchase_line) * self._zf_tariff_percent(purchase_line) / 100.0
        if self.cost_type == "equal":
            zf = self.zf_product_ids.filtered(lambda z: z.purchase_line_id == purchase_line)
            return 1.0 / zf.qty_zf if zf and zf.qty_zf else 0.0
        return self._transit_measure_factor(purchase_line)

    def _zf_measure(self, qty_by_pol, tariff=False):
        self.ensure_one()
        return sum(qty * self._zf_measure_factor(pol, tariff) for pol, qty in qty_by_pol.items())

    def _zf_remaining_by_pol(self, exclude=None):
        """Cantidad que sigue físicamente en Zona Franca (sin los traslados ya en bodega)."""
        self.ensure_one()
        remaining = {}
        for zf in self.zf_product_ids:
            done = zf._transfer_lines(("done",))
            if exclude:
                done = done.filtered(lambda l: l.transfer_id not in exclude)
            remaining[zf.purchase_line_id] = zf.qty_zf - sum(done.mapped("quantity")) - zf._qty_received_outside()
        return remaining

    def _zf_common_ratio(self, transfer, tariff=False):
        """Porción de los gastos comunes pendientes que toma el traslado (HU-08).

        Porción = saldo pendiente × cantidad del traslado / cantidad que sigue en Zona Franca
        antes del traslado, ponderada con el método de costo de la importación.
        """
        self.ensure_one()
        remaining = self._zf_remaining_by_pol(exclude=transfer)
        qty = transfer._qty_by_purchase_line()
        base = self._zf_measure(remaining, tariff)
        measure = self._zf_measure(qty, tariff)
        if tariff and not base:
            return self._zf_common_ratio(transfer)
        # El último traslado (no queda nada en Zona Franca) toma el saldo completo.
        nothing_left = all(
            float_compare(left - qty.get(pol, 0.0), 0.0,
                          precision_rounding=pol.product_id.uom_id.rounding or 0.01) <= 0
            for pol, left in remaining.items()
        )
        if nothing_left or not base:
            return 1.0
        return min(1.0, measure / base)

    def _zf_common_estimate(self, transfer):
        self.ensure_one()
        costs = self.transit_cost_line_ids.filtered(
            lambda l: l.state in ("transit", "partial") and l.cost_scope != "specific"
        )
        if not costs:
            return 0.0
        total = 0.0
        for cl in costs:
            total += cl.amount_pending * self._zf_common_ratio(transfer, tariff=cl.cost_type == "tariff")
        return self.company_currency_id.round(total)

    def _zf_cif_unit(self, purchase_line):
        """CIF unitario en moneda de la compañía: valor histórico + flete y seguro comunes por unidad."""
        self.ensure_one()
        zf = self.zf_product_ids.filtered(lambda z: z.purchase_line_id == purchase_line)[:1]
        return zf.unit_value + self._transit_cif_commons_unit(
            purchase_line, {z.purchase_line_id: z.qty_zf for z in self.zf_product_ids},
        )

    def _zf_tariff_percent(self, purchase_line):
        self.ensure_one()
        return purchase_line.product_id.product_tmpl_id.get_tariff_percent(self.country_id) or 0.0

    def _zf_vat_taxes(self, purchase_line):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda l: l.line_id == purchase_line)
        taxes = lines.taxes_ids
        if not taxes:
            taxes = purchase_line.product_id.supplier_taxes_id.filtered(
                lambda t: t.company_id == self.company_id or not t.company_id
            )
        return taxes
