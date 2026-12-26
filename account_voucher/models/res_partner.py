# -*- coding: utf-8 -*-

from odoo import _, fields, models, api


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Campo anterior: un solo valor para todas las compañías. Se conserva
    # oculto como respaldo y para el traspaso a property_account_advance_id.
    account_advance_id = fields.Many2one(
        'account.account',
        'Account advance (old)',
        exportable=False)
    property_account_advance_id = fields.Many2one(
        'account.account',
        string='Account advance',
        company_dependent=True,
        check_company=True,
        domain="[('active', '=', True)]",
        help='Account used by default for advance vouchers of this contact '
             'in the current company.')

    @api.model
    def _migrate_account_advance_company(self):
        """Copia la Cuenta Anticipo anterior (un valor para todas las compañías)
        al campo por compañía, asignándola a cada compañía dueña de la cuenta.
        Solo llena las compañías que aún no tienen valor y se marca como hecha,
        así que se puede ejecutar en cada actualización sin pisar cambios."""
        param = 'account_voucher.account_advance_company_migrated'
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(param):
            return
        self.env.flush_all()
        self.env.cr.execute("""
            WITH old AS (
                SELECT p.id AS partner_id,
                       jsonb_object_agg(rel.res_company_id::text, p.account_advance_id) AS value
                  FROM res_partner p
                  JOIN account_account_res_company_rel rel
                    ON rel.account_account_id = p.account_advance_id
                 WHERE p.account_advance_id IS NOT NULL
                 GROUP BY p.id
            )
            UPDATE res_partner p
               SET property_account_advance_id = old.value || COALESCE(p.property_account_advance_id, '{}'::jsonb)
              FROM old
             WHERE p.id = old.partner_id
        """)
        self.env.registry.clear_cache()
        self.invalidate_model(['property_account_advance_id'])
        icp.set_param(param, fields.Datetime.now())
