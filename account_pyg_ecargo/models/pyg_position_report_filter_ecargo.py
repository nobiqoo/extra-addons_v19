# -*- coding: utf-8 -*-

from odoo import models, fields


class PygPositionReportFilterEcargo(models.Model):
    _name = 'pyg.position.report.filter.ecargo'
    _description = 'P&L by Position (Purchase Orders) Filter Template'

    name = fields.Char('Name')
    account_ids = fields.Many2many(
        'account.account', 'pyg_filter_ecargo_account_rel', 'filter_id', 'account_id', string='Accounts')
    analytic_account_ids = fields.Many2many(
        'account.analytic.account', 'pyg_filter_ecargo_analytic_rel', 'filter_id', 'analytic_account_id',
        string='Analytic Accounts')
    account_root_ids = fields.Many2many(
        'account.account', 'pyg_filter_ecargo_account_root_rel', 'filter_id', 'account_id', string='Account Root')
    company_id = fields.Many2one(
        'res.company',
        'Company',
        default=lambda self: self.env.company,
    )

    _name_by_company_unique = models.Constraint(
        'unique(name, company_id)',
        'The template name must be unique per company.',
    )
