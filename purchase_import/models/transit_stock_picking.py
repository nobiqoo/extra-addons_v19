# -*- coding: utf-8 -*-

from odoo import _, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    import_declaration_number = fields.Char(
        string="N.º declaración de importación",
        copy=False,
        help="Declaración de importación del traslado parcial desde Zona Franca.",
    )
    import_release_date = fields.Date(string="Fecha de levante", copy=False)
    zf_transfer_ids = fields.Many2many(
        comodel_name="import.zf.transfer",
        relation="import_zf_transfer_picking_rel",
        column1="picking_id",
        column2="transfer_id",
        string="Traslados Zona Franca",
        readonly=True,
        copy=False,
    )

    def _zf_check_direct_validation(self):
        """En Zona Franca la mercancía solo entra a bodega con el traslado parcial (HU-11)."""
        Import = self.env["purchase.import"]
        for picking in self.filtered(
            lambda p: p.purchase_import_advanced and p.picking_type_code == "incoming"
            and p.state not in ("done", "cancel")
        ):
            moves = picking.move_ids.filtered(
                lambda m: m.purchase_line_id and m.location_id.usage == "supplier"
                and m.state not in ("done", "cancel")
            )
            if not moves:
                continue
            imports = Import._transit_search_for_purchase_lines(moves.purchase_line_id).filtered(
                lambda i: i._zf_is_transfer_mode() and i.state != "done"
                and any(i._transit_owns_purchase_line(pol) for pol in moves.purchase_line_id)
            )
            if imports:
                raise UserError(_(
                    "La recepción %(picking)s es de la importación %(import)s, que llega por Zona Franca. "
                    "La mercancía ingresa a bodega con el botón «Ingresar a bodega» de su traslado parcial.",
                    picking=picking.name, **{"import": ", ".join(imports.mapped("name"))},
                ))

    def button_validate(self):
        if not self.env.context.get("zf_transfer_ingress"):
            self._zf_check_direct_validation()
        return super().button_validate()
