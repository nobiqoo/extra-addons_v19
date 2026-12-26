# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

PERIOD_UNITS = [
    ('days', 'Días'),
    ('months', 'Meses'),
    ('years', 'Años'),
]

PERIOD_UNIT_LABELS = {
    'days': ('día', 'días'),
    'months': ('mes', 'meses'),
    'years': ('año', 'años'),
}


class ResCompany(models.Model):
    _inherit = 'res.company'

    supplier_archive_enabled = fields.Boolean(
        string='Activar archivado automático',
        default=False,
    )
    supplier_archive_period = fields.Integer(
        string='Periodo de inactividad',
        default=12,
    )
    supplier_archive_period_unit = fields.Selection(
        PERIOD_UNITS,
        string='Unidad del periodo',
        default='months',
        required=True,
    )
    supplier_archive_include_refunds = fields.Boolean(
        string='Considerar notas crédito de proveedor',
        default=True,
    )
    supplier_archive_exclude_balance = fields.Boolean(
        string='Excluir proveedores con saldo pendiente',
        default=True,
    )
    supplier_archive_exclude_open_po = fields.Boolean(
        string='Excluir proveedores con órdenes de compra abiertas',
        default=True,
    )
    supplier_archive_simulation = fields.Boolean(
        string='Modo simulación',
        default=False,
    )

    @api.constrains('supplier_archive_period')
    def _check_supplier_archive_period(self):
        for company in self:
            if company.supplier_archive_period < 1:
                raise ValidationError(_('El periodo de inactividad debe ser mínimo 1.'))

    def _supplier_archive_period_delta(self):
        self.ensure_one()
        return relativedelta(**{self.supplier_archive_period_unit: max(self.supplier_archive_period, 1)})

    def _supplier_archive_period_start(self, today):
        """Fecha de inicio del periodo de inactividad (hoy − periodo)."""
        self.ensure_one()
        return today - self._supplier_archive_period_delta()

    def _supplier_archive_period_label(self):
        self.ensure_one()
        number = max(self.supplier_archive_period, 1)
        singular, plural = PERIOD_UNIT_LABELS[self.supplier_archive_period_unit]
        return '%s %s' % (number, singular if number == 1 else plural)
