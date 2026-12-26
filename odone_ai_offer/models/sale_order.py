from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    odone_offer_id = fields.Many2one("odone.offer", "Oferta con IA", copy=False)
    odone_offer_version_id = fields.Many2one("odone.offer.version", "Versión de la oferta", copy=False)

    def action_odone_offer_studio(self):
        self.ensure_one()
        offer = self.odone_offer_id or self.env["odone.offer"].search([("sale_order_id", "=", self.id)], limit=1)
        if not offer:
            offer = self.env["odone.offer"].create({
                "name": "%s — %s" % (self.name, self.partner_id.commercial_partner_id.name),
                "partner_id": self.partner_id.id, "sale_order_id": self.id,
                "lead_id": self.opportunity_id.id or False, "user_id": self.user_id.id or self.env.user.id,
            })
            self.odone_offer_id = offer
        return offer.action_open_studio()


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    odone_offer_generated = fields.Boolean("Generada por oferta IA", copy=False)


class QuotationDocument(models.Model):
    _inherit = "quotation.document"

    odone_offer_id = fields.Many2one("odone.offer", "Oferta con IA", ondelete="set null")
