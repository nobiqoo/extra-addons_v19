# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    supplier_no_auto_archive = fields.Boolean(
        string='No archivar automáticamente',
        copy=False,
        tracking=True,
        help='Si está marcado, el proceso de archivado de proveedores inactivos nunca archivará este contacto.',
    )
    supplier_no_auto_archive_until = fields.Date(
        string='No archivar hasta',
        copy=False,
        tracking=True,
        help='El proceso de archivado automático no archivará este contacto hasta esta fecha (inclusive). '
             'Se llena automáticamente al reactivar el contacto.',
    )
    supplier_auto_archived_date = fields.Date(
        string='Archivado automáticamente el',
        copy=False,
        readonly=True,
    )

    def write(self, vals):
        if not vals.get('active'):
            return super().write(vals)
        reactivated = self.filtered(lambda p: not p.active)
        res = super().write(vals)
        if reactivated and 'supplier_no_auto_archive_until' not in vals:
            today = fields.Date.context_today(self)
            by_date = {}
            for partner in reactivated:
                company = partner.company_id or partner.commercial_partner_id.company_id or self.env.company
                until = today + company._supplier_archive_period_delta()
                by_date.setdefault(until, self.browse())
                by_date[until] |= partner
            for until, partners in by_date.items():
                super(ResPartner, partners).write({
                    'supplier_no_auto_archive_until': until,
                    'supplier_auto_archived_date': False,
                })
        return res
