# -*- coding: utf-8 -*-

from odoo import api, fields, models


class PygAnalyticPositionWizardEcargo(models.TransientModel):
    _name = 'pyg.analytic.position.wizard.ecargo'
    _description = 'Commissions Report (Purchase Orders) Wizard'

    name = fields.Char('Name')
    account_root_ids = fields.Many2many(
        'account.account', 'pyg_analytic_wizard_ecargo_account_root_rel', 'wizard_id', 'account_id', string='Account Root')
    account_ids = fields.Many2many(
        'account.account', 'pyg_analytic_wizard_ecargo_account_rel', 'wizard_id', 'account_id', string='Accounts')
    analytic_account_ids = fields.Many2many(
        'account.analytic.account', 'pyg_analytic_wizard_ecargo_analytic_rel', 'wizard_id', 'analytic_account_id',
        string='Analytic Accounts')
    template_id = fields.Many2one('pyg.position.report.filter.ecargo', 'Filter Template')
    include_commitments = fields.Boolean(
        'Include Purchase Order Commitments', default=True,
        help='When enabled, confirmed and not-yet-invoiced Purchase Order lines are shown '
             'as pending commitments alongside the accounting execution.')
    
    exclude_draft_invoices = fields.Boolean(string="Exclude draft invoices", default=False)

    @api.onchange('template_id')
    def _onchange_template_id(self):
        if self.template_id:
            self.name = self.template_id.name or False
            self.account_root_ids = self.template_id.account_root_ids.ids or False
            self.account_ids = self.template_id.account_ids.ids or False
            self.analytic_account_ids = self.template_id.analytic_account_ids.ids or False
        else:
            self.name = False
            self.account_root_ids = False
            self.account_ids = False
            self.analytic_account_ids = False

    def _build_domain(self):
        domain = []
        if self.account_root_ids:
            prefixes = [acc.code[:2] for acc in self.account_root_ids if acc.code]
            domain.append(('account_root_id', 'in', prefixes))
        if self.account_ids:
            domain.append(('account_id', 'in', self.account_ids.ids))
        if self.analytic_account_ids:
            domain.append(('analytic_account_id', 'in', self.analytic_account_ids.ids))
        if not self.include_commitments:
            domain.append(('line_type', '=', 'accounting'))
        excluded_states = ['cancel', 'draft'] if self.exclude_draft_invoices else ['cancel']
        domain.append(('state', 'not in', excluded_states))
        return domain

    def view_report(self):
        self.ensure_one()
        action = self.env.ref('account_pyg_ecargo.pyg_analytic_position_report_ecargo_action').read()[0]
        action['domain'] = self._build_domain()
        return action

    def generate_xlsx(self):
        self.ensure_one()
        records = self.env['pyg.analytic.position.report.ecargo'].search(self._build_domain())
        fields_selection = records.fields_get(['analytic_state', 'release_status'])
        analytic_state_dict = dict(fields_selection['analytic_state']['selection'])
        release_status_dict = dict(fields_selection['release_status']['selection'])
        accounts_data = {}
        for rec in records:
            key = rec.analytic_account_id.id if rec.analytic_account_id else 0
            name = (rec.analytic_account_id.name if rec.analytic_account_id else self.env._('No analytic account'))[:31]
            if key not in accounts_data:
                accounts_data[key] = {'name': name, 'line_ids': [], 'total_executed': 0.0, 'total_commitment': 0.0}
            accounts_data[key]['line_ids'].append({
                'type_doc': rec.type_doc or '',
                'move': rec.document_id.name if rec.document_id else rec.document_ref or '',
                'date': str(rec.document_date) if rec.document_date else '',
                'partner': rec.partner_name or '',
                'profit': rec.profit or 0.0,
                'loss': rec.loss or 0.0,
                'profitability': rec.profitability_company or 0.0,
                'profitability_usd': rec.profitability_usd or 0.0,
                'profitability_doc': rec.profitability_doc or 0.0,
                'currency': rec.currency or '',
                'rate': rec.rate or 0.0,
                'name': rec.detail or '',
                'origin': rec.doc_origin or '',
                'destination': rec.doc_destination or '',
                'motor': rec.doc_motor or '',
                'weight': rec.doc_weight or '',
                'position': rec.doc_position or '',
                'hbl': rec.doc_hbl or '',
                'volume': rec.doc_volume or '',
                'eta': str(rec.doc_eta) if rec.doc_eta else '',
                'salesman': rec.doc_salesman or '',
                'analytic_state': analytic_state_dict.get(rec.analytic_state) or '',
                'service_level': rec.service_level or '',
                'id_consol': rec.id_consol or '',
                'release_status': release_status_dict.get(rec.release_status) or '',
                'due_days': rec.due_days or 0,
                'doc_validity': str(rec.doc_validity) if rec.doc_validity else '',
                'is_commitment': rec.line_type == 'purchase_commitment',
            })
            accounts_data[key]['total_executed'] += rec.executed_amount or 0.0
            accounts_data[key]['total_commitment'] += rec.commitment_amount or 0.0
        data = {'account_ids': list(accounts_data.values())}
        return self.env.ref('account_pyg_ecargo.pyg_analytic_position_report_ecargo_xlsx').report_action(self, data=data, config=False)
