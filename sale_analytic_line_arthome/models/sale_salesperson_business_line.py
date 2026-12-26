# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SaleSalespersonBusinessLine(models.Model):
    _name = 'sale.salesperson.business.line'
    _description = 'Salesperson Business Lines'
    _order = 'user_id'
    _rec_name = 'user_id'
    _check_company_auto = True

    user_id = fields.Many2one(
        comodel_name='res.users',
        string='Salesperson',
        required=True,
        index=True,
        domain=[('share', '=', False)],
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        required=True,
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(default=True)
    business_line_ids = fields.Many2many(
        comodel_name='sale.business.line',
        relation='sale_salesperson_business_line_rel',
        column1='salesperson_id',
        column2='business_line_id',
        string='Authorized Business Lines',
        required=True,
        check_company=True,
    )
    base_business_line_id = fields.Many2one(
        comodel_name='sale.business.line',
        string='Base Business Line',
        compute='_compute_base_business_line_id',
        store=True,
        readonly=False,
        check_company=True,
        domain="[('id', 'in', business_line_ids)]",
        help="Cost center used when the product line cannot be determined.",
    )

    _unique_user_company = models.Constraint(
        'UNIQUE(user_id, company_id)',
        'The salesperson already has business lines in this company.',
    )

    @api.depends('business_line_ids')
    def _compute_base_business_line_id(self):
        for record in self:
            if record.base_business_line_id not in record.business_line_ids._origin:
                record.base_business_line_id = record.business_line_ids[:1]._origin

    @api.constrains('business_line_ids', 'base_business_line_id')
    def _check_base_business_line(self):
        """Valida que la línea base pertenezca a las líneas autorizadas del vendedor."""
        for record in self:
            if record.base_business_line_id not in record.business_line_ids:
                raise ValidationError(self.env._(
                    "The base business line of %(user)s must be one of their authorized lines.",
                    user=record.user_id.name,
                ))

    @api.model
    def _get_by_user_company(self, users):
        records = self.sudo().search([('user_id', 'in', users.ids)])
        return {(record.user_id.id, record.company_id.id): record for record in records}

    def _get_active_business_lines(self):
        """Devuelve las líneas autorizadas activas y la línea base efectiva."""
        self.ensure_one()
        lines = self.business_line_ids.filtered('active')
        base_line = self.base_business_line_id if self.base_business_line_id in lines else lines[:1]
        return lines, base_line
