# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    import_type = fields.Selection(
        selection=[
            ('insurance', 'Seguro'),
            ('freight', 'Flete'),
            ('tariff', 'Arancel'),
            ('tax', 'Impuestos'),
            ('expense', 'Gasto'),
        ],
        string='Cost Type',
    )

    split_method_landed_cost = fields.Selection(
        selection_add=[('by_tariff', 'Por arancel')],
        ondelete={'by_tariff': 'set null'},
    )
    purchase_import_advanced = fields.Boolean(compute='_compute_purchase_import_advanced')

    @api.depends_context('company')
    def _compute_purchase_import_advanced(self):
        self.purchase_import_advanced = self.env.company.purchase_import_advanced

    tariffes_ids = fields.Many2many(
        comodel_name='account.tax',
        relation='template_tax_rel',
        column1='template_id',
        column2='tax_id',
        string='Taxes'
    )

    tariff_ids = fields.One2many(
        comodel_name='product.template.tariff',
        inverse_name='template_id',
        string='Tariffes'
    )

    def get_tariff_ids(self, country):
        self.ensure_one()
        tariff_ids = self.tariff_ids.filtered(
            lambda t: t.country_id.id == country.id
        )
        return tariff_ids.taxes_ids

    def get_tariff_percent(self, country):
        """Porcentaje de arancel del producto para el país (suma de los impuestos de la fila)."""
        self.ensure_one()
        taxes = self.get_tariff_ids(country).filtered(lambda t: t.amount_type == "percent")
        return sum(taxes.mapped("amount"))


class ProductTemplateTariff(models.Model):
    _name = 'product.template.tariff'
    _description = 'Tariffes'

    country_id = fields.Many2one(
        comodel_name='res.country',
        required=True,
        copy=False,
    )

    template_id = fields.Many2one(
        comodel_name='product.template',
        required=True,
        copy=False,
    )

    taxes_ids = fields.Many2many('account.tax')
