from odoo import fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    odone_offer_ids = fields.One2many("odone.offer", "lead_id", "Ofertas con IA")
    odone_offer_count = fields.Integer(compute="_compute_odone_offer_count")

    def _compute_odone_offer_count(self):
        for lead in self:
            lead.odone_offer_count = len(lead.odone_offer_ids)

    def action_odone_offer_studio(self):
        self.ensure_one()
        offer = self.odone_offer_ids[:1]
        if not offer:
            partner = self.partner_id
            if not partner:
                partner = self.env["res.partner"].create({"name": self.partner_name or self.contact_name or self.name,
                                                          "is_company": bool(self.partner_name)})
                self.partner_id = partner
            offer = self.env["odone.offer"].create({
                "name": "Oferta — %s" % (partner.commercial_partner_id.name or self.name),
                "partner_id": partner.id, "lead_id": self.id, "user_id": self.user_id.id or self.env.user.id,
            })
        return offer.action_open_studio()
