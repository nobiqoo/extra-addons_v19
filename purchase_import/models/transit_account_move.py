# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.fields import Command
from odoo.exceptions import UserError

from .purchase_import_type import COST_SCOPE


class AccountMove(models.Model):
    _inherit = "account.move"

    transit_import_id = fields.Many2one(
        comodel_name="purchase.import",
        string="Importación (tránsito)",
        copy=False,
        index="btree_not_null",
        readonly=True,
    )
    landed_cost_import_ids = fields.Many2many(
        comodel_name="purchase.import",
        relation="account_move_landed_cost_import_rel",
        column1="move_id",
        column2="import_id",
        string="Importaciones del costo en destino",
        copy=False,
        readonly=True,
    )
    import_names = fields.Char(
        string="Importación",
        compute="_compute_import_names",
        store=True,
        help="Importaciones del asiento: la factura, el asiento de tránsito o el costo en destino.",
    )
    transit_line_ids = fields.One2many(
        comodel_name="purchase.import.transit.line",
        inverse_name="invoice_id",
        string="Líneas de tránsito",
    )
    transit_release_ids = fields.One2many(
        comodel_name="purchase.import.transit.release",
        inverse_name="invoice_id",
        string="Mercancía recibida antes de la factura",
    )
    transit_rate_warning = fields.Boolean(compute="_compute_transit_rate_warning")
    import_zf_transfer_id = fields.Many2one(
        comodel_name="import.zf.transfer",
        string="Traslado",
        copy=False,
        index="btree_not_null",
        domain="[('import_id', 'in', imports_ids), ('state', '!=', 'cancel')]",
        help="Traslado parcial desde Zona Franca que se aplica por defecto a las líneas con "
        "imputación Específica.",
    )
    import_zf_mode = fields.Boolean(compute="_compute_import_zf_mode")

    @api.depends("imports_ids.name", "transit_import_id.name", "landed_cost_import_ids.name",
                 "transit_line_ids.import_id")
    def _compute_import_names(self):
        for move in self:
            imports = (move.transit_import_id | move.imports_ids | move.landed_cost_import_ids
                       | move.transit_line_ids.import_id)
            move.import_names = ", ".join(imports.sorted("name").mapped("name")) or False

    @api.depends("imports_ids")
    def _compute_import_zf_mode(self):
        for move in self:
            move.import_zf_mode = bool(move.imports_ids.filtered(
                lambda i: i.transit_control and i.arrival_mode == "free_zone"))

    @api.onchange("imports_ids")
    def _onchange_imports_zf_transfer(self):
        transfers = self.imports_ids.zf_transfer_ids.filtered(lambda t: t.state != "cancel")
        if self.import_zf_transfer_id in transfers:
            return
        open_transfers = transfers.filtered(lambda t: t.state in ("draft", "nationalized"))
        # Con un solo traslado abierto se propone en la factura (HU-10).
        self.import_zf_transfer_id = open_transfers if len(open_transfers) == 1 else False

    @api.onchange("import_zf_transfer_id")
    def _onchange_import_zf_transfer_id(self):
        self.invoice_line_ids.filtered("import_zf_eligible").import_zf_transfer_id = self.import_zf_transfer_id

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves._transit_fill_zf_transfer()
        return moves

    def write(self, vals):
        res = super().write(vals)
        if "import_zf_transfer_id" in vals or "invoice_line_ids" in vals:
            self.filtered(lambda m: m.state == "draft")._transit_fill_zf_transfer()
        return res

    def _transit_fill_zf_transfer(self):
        """Las líneas específicas sin traslado toman el del encabezado."""
        for move in self.filtered("import_zf_transfer_id"):
            move.invoice_line_ids.filtered(
                lambda l: not l.import_zf_transfer_id and (
                    l.import_cost_scope == "specific" or l.product_id.import_type == "tax")
            ).import_zf_transfer_id = move.import_zf_transfer_id

    def _transit_check_specific_costs(self):
        """En Zona Franca un gasto específico no se publica sin su traslado (HU-10)."""
        self._transit_fill_zf_transfer()
        service = self.env["purchase.import.transit.service"]
        for move in self.filtered(lambda m: m.move_type == "in_invoice"):
            imports = move.imports_ids.filtered(
                lambda i: i.transit_control and i.arrival_mode == "free_zone" and i.state != "cancel"
            )
            if not imports:
                continue
            specific = move.invoice_line_ids.filtered(
                lambda l: service._is_transit_cost_line(l) and l.import_cost_scope == "specific"
            )
            missing = specific.filtered(lambda l: not l.import_zf_transfer_id)
            if missing:
                raise UserError(_(
                    "La importación %(import)s llega por Zona Franca: indique el traslado parcial de "
                    "los gastos específicos %(lines)s antes de publicar.",
                    **{"import": ", ".join(imports.mapped("name")),
                       "lines": ", ".join(missing.mapped(lambda l: l.name or l.product_id.display_name))},
                ))
            wrong = specific.filtered(
                lambda l: l.import_zf_transfer_id.import_id not in imports
                or l.import_zf_transfer_id.state == "cancel"
            )
            if wrong:
                raise UserError(_(
                    "El traslado %(transfer)s no es un traslado vigente de %(import)s.",
                    transfer=", ".join(wrong.import_zf_transfer_id.mapped("name")),
                    **{"import": ", ".join(imports.mapped("name"))},
                ))

    packing_picking_ids = fields.Many2many(
        comodel_name="stock.picking",
        relation="account_move_packing_picking_rel",
        column1="move_id",
        column2="picking_id",
        string="Recepción / Packing list",
        copy=False,
        help="Recepciones aún no validadas cuyas cantidades (packing list) se usan en las líneas "
        "de la factura.",
    )

    def _set_packing_from_ready_receipts(self):
        """Deja como packing list las recepciones listas que dieron las cantidades de la factura."""
        for move in self.filtered("purchase_import_advanced"):
            pickings = self.env["stock.picking"]
            for line in move.invoice_line_ids.filtered("purchase_line_id"):
                pickings |= line.purchase_line_id._import_ready_moves().picking_id
            if pickings:
                move.packing_picking_ids = [Command.link(p.id) for p in pickings]

    def _add_purchase_order_lines(self, purchase_order_lines):
        res = super()._add_purchase_order_lines(purchase_order_lines)
        if self.move_type == "in_invoice" and self.purchase_import_advanced:
            pickings = self.env["stock.picking"]
            for pol in purchase_order_lines:
                pickings |= pol._import_ready_moves().picking_id
            if pickings:
                self.packing_picking_ids |= pickings
        return res

    @api.onchange("packing_picking_ids")
    def _onchange_packing_picking_ids(self):
        """Las líneas de la factura toman la cantidad de la recepción (packing list)."""
        if not self.packing_picking_ids or self.move_type != "in_invoice" or not self.purchase_import_advanced:
            return
        quantities = {}
        for move in self.packing_picking_ids.move_ids.filtered(
            lambda m: m.purchase_line_id and m.state not in ("done", "cancel")
        ):
            pol = move.purchase_line_id
            qty = move.quantity or move.product_uom_qty
            quantities[pol] = quantities.get(pol, 0.0) + move.product_uom._compute_quantity(
                qty, pol.product_uom_id
            )
        commands = []
        for line in self.invoice_line_ids.filtered("purchase_line_id"):
            if line.purchase_line_id in quantities:
                line.quantity = quantities.pop(line.purchase_line_id)
        for pol, qty in quantities.items():
            vals = pol._prepare_account_move_line()
            vals["quantity"] = qty
            commands.append(Command.create(vals))
        if commands:
            self.invoice_line_ids = commands

    @api.depends("state", "move_type", "currency_id", "invoice_currency_rate",
                 "invoice_line_ids.purchase_line_id")
    def _compute_transit_rate_warning(self):
        Import = self.env["purchase.import"]
        for move in self:
            move.transit_rate_warning = bool(
                move.purchase_import_advanced
                and move.state == "draft"
                and move.move_type == "in_invoice"
                and move.currency_id != move.company_currency_id
                and move.invoice_currency_rate == 1.0
                and Import._transit_search_for_purchase_lines(
                    move.invoice_line_ids.purchase_line_id
                )
            )

    def _transit_set_cost_accounts(self):
        """Los gastos de una importación con tránsito van a la cuenta de gastos en tránsito del tipo."""
        service = self.env["purchase.import.transit.service"]
        for move in self.filtered(lambda m: m.move_type in ("in_invoice", "in_refund")):
            imports = (move.imports_ids or move.reversed_entry_id.imports_ids).filtered(
                lambda i: i.transit_control and i.state != "cancel"
            )
            import_type = imports[:1].type_id
            if not import_type:
                continue
            for line in move.invoice_line_ids.filtered(service._is_transit_cost_line):
                account = import_type._transit_cost_account(line.product_id)
                if account and line.account_id != account:
                    line.account_id = account

    def _post(self, soft=True):
        # El tránsito solo se reconoce en las compañías con las funciones avanzadas de importación.
        advanced = self.filtered("purchase_import_advanced")
        advanced._transit_check_specific_costs()
        advanced._transit_set_cost_accounts()
        posted = super()._post(soft)
        service = self.env["purchase.import.transit.service"].sudo()
        transit = posted.filtered("purchase_import_advanced")
        service.recognize_invoices(transit.filtered(lambda m: m.move_type == "in_invoice"))
        service.apply_refunds(transit.filtered(lambda m: m.move_type == "in_refund"))
        return posted

    def button_draft(self):
        service = self.env["purchase.import.transit.service"].sudo()
        service.cancel_invoices(self.filtered(lambda m: m.move_type == "in_invoice"))
        service.cancel_refunds(self.filtered(lambda m: m.move_type == "in_refund"))
        return super().button_draft()

    def button_create_landed_costs(self):
        # Los gastos en tránsito se aplican con cada recepción: crearlos a mano los duplicaría.
        managed = self.transit_line_ids.filtered(
            lambda l: l.line_type == "cost" and l.state != "cancel"
        )
        if managed:
            raise UserError(_(
                "Los gastos de esta factura están en tránsito en la importación %s y se "
                "aplican automáticamente como costo en destino con cada recepción.",
                ", ".join(managed.import_id.mapped("name")),
            ))
        return super().button_create_landed_costs()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    import_names = fields.Char(related="move_id.import_names", store=True, string="Importación")

    import_cost_scope = fields.Selection(
        selection=COST_SCOPE,
        string="Imputación",
        compute="_compute_import_cost_scope",
        store=True,
        readonly=False,
        copy=True,
    )
    import_picking_id = fields.Many2one(
        comodel_name="stock.picking",
        string="Retiro",
        copy=False,
        help="Campo anterior a los traslados parciales; se conserva por los datos ya registrados.",
    )
    import_zf_transfer_id = fields.Many2one(
        comodel_name="import.zf.transfer",
        string="Traslado",
        copy=False,
        index="btree_not_null",
        help="Traslado parcial desde Zona Franca al que se carga completo el gasto específico.",
    )
    import_zf_eligible = fields.Boolean(compute="_compute_import_zf_eligible")

    @api.depends("product_id")
    def _compute_import_cost_scope(self):
        for line in self:
            line.import_cost_scope = (
                line.product_id.import_cost_scope if line.product_id.landed_cost_ok else False
            )

    @api.depends("import_cost_scope", "product_id", "move_id.import_zf_mode")
    def _compute_import_zf_eligible(self):
        for line in self:
            line.import_zf_eligible = bool(line.move_id.import_zf_mode and (
                line.import_cost_scope == "specific" or line.product_id.import_type == "tax"
            ))

    @api.onchange("product_id", "import_cost_scope")
    def _onchange_import_zf_transfer(self):
        eligible = self.import_cost_scope == "specific" or self.product_id.import_type == "tax"
        if not eligible:
            self.import_zf_transfer_id = False
        elif not self.import_zf_transfer_id:
            self.import_zf_transfer_id = self.move_id.import_zf_transfer_id

    transit_line_id = fields.Many2one(
        comodel_name="purchase.import.transit.line",
        string="Línea de tránsito",
        copy=False,
        index="btree_not_null",
    )
