# -*- coding: utf-8 -*-

from odoo import models, api
from odoo.exceptions import ValidationError


class res_partner(models.Model):
    _inherit = "res.partner"

    # _sql_constraints = [
    #     (
    #         "check_name",
    #         "unique(company_id, vat)",
    #         "Contacts require a name",
    #     )
    # ]

    @api.constrains("vat", "company_id")
    def _check_vat_company(self):
        for record in self:
            if record.same_vat_partner_id:
                raise ValidationError(
                    "Ya existe un contacto con el mismo número de identificación"
                )
