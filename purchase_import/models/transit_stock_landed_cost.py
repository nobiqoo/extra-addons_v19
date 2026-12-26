# -*- coding: utf-8 -*-

from markupsafe import Markup

from odoo import _, fields, models


class StockLandedCost(models.Model):
    _inherit = "stock.landed.cost"

    def _transit_release_back(self):
        """Un costo en destino generado que se cancela devuelve su valor a pendiente."""
        releases = self.env["purchase.import.transit.release"].sudo().search(
            [("landed_cost_id", "in", self.ids)]
        )
        if not releases:
            return
        imports = releases.import_id
        names = ", ".join(self.mapped("name"))
        releases.unlink()
        for import_rec in imports:
            import_rec.message_post(body=Markup("<p><b>%s</b> %s</p>") % (
                _("Tránsito:"),
                _("se canceló el costo en destino %s; su valor vuelve a quedar pendiente.", names),
            ))

    def button_validate(self):
        res = super().button_validate()
        # El asiento del costo en destino lleva la importación (auxiliar contable).
        for cost in self.filtered(lambda c: c.account_move_id and c.import_ids):
            cost.account_move_id.landed_cost_import_ids = cost.import_ids
        return res

    def button_cancel(self):
        res = super().button_cancel()
        self._transit_release_back()
        return res

    def unlink(self):
        self._transit_release_back()
        return super().unlink()


class StockLandedCostLine(models.Model):
    _inherit = "stock.landed.cost.lines"

    transit_line_id = fields.Many2one(
        comodel_name="purchase.import.transit.line", string="Gasto en tránsito", copy=False,
        index="btree_not_null",
    )
