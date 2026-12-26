# -*- coding: utf-8 -*-
import re

from odoo import api, fields, models


class RutDianTaxpayer(models.Model):
    """NIT listed in a DIAN resolution as gran contribuyente or autorretenedor.

    These qualities are given by resolution and the RUT of the taxpayer may not show
    them yet, so the list of the resolution in force is loaded here (import the annex of
    the resolution as Excel or CSV) and the RUT assistant takes it into account.
    """
    _name = 'rut.dian.taxpayer'
    _description = 'Contribuyente calificado por resolución DIAN'
    _order = 'nit, kind'
    _rec_name = 'nit'

    _nit_kind_resolution_uniq = models.Constraint(
        'UNIQUE(nit, kind, resolution)',
        'El NIT ya está en esa resolución con esa calificación.',
    )

    nit = fields.Char('NIT', required=True, index=True, help='Sin DV, puntos ni guiones.')
    name = fields.Char('Razón social')
    kind = fields.Selection(
        [('big', 'Gran contribuyente'), ('self_withholding', 'Autorretenedor')],
        'Calificación', required=True, default='big')
    resolution = fields.Char('Resolución DIAN', required=True, help='Número y año, p. ej. "000xxx de 2026".')
    date_from = fields.Date('Vigente desde')
    date_to = fields.Date('Vigente hasta', help='Vacío: vigente hasta que se cargue otra resolución.')
    active = fields.Boolean(default=True)

    @api.model
    def _clean_nit(self, nit):
        """The annexes of the DIAN write the NIT with dots and sometimes with the DV."""
        nit = (nit or '').strip()
        nit = re.split(r'\s*-\s*', nit)[0]
        return re.sub(r'\D', '', nit)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('nit'):
                vals['nit'] = self._clean_nit(vals['nit'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('nit'):
            vals['nit'] = self._clean_nit(vals['nit'])
        return super().write(vals)

    @api.model
    def _qualities(self, nit, on_date=None):
        """Records in force for ``nit``: {kind: record}."""
        nit = self._clean_nit(nit)
        if not nit:
            return {}
        on_date = on_date or fields.Date.context_today(self)
        records = self.search([
            ('nit', '=', nit),
            '|', ('date_from', '=', False), ('date_from', '<=', on_date),
            '|', ('date_to', '=', False), ('date_to', '>=', on_date),
        ], order='date_from desc')
        result = {}
        for record in records:
            result.setdefault(record.kind, record)
        return result
