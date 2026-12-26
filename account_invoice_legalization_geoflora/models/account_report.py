from odoo import models
from odoo.tools import SQL


class AccountReport(models.Model):
    _inherit = 'account.report'

    def _legalization_is_customer_statement(self, options):
        # account.report exists in account; these hooks are used by the optional
        # Enterprise reporting engine. Other reports must retain their history.
        statement = self.env.ref('account_reports.customer_statement_report', raise_if_not_found=False)
        return bool(statement and options.get('report_id') == statement.id)

    def _get_column_group_options(self, options, group_key):
        group_options = super()._get_column_group_options(options, group_key)
        if self._legalization_is_customer_statement(group_options) and not options.get('owner_column_group'):
            # Preserve the report cutoff when the ledger later changes date_to
            # to date_from - 1 for its opening balance. Comparisons each get
            # their own cutoff, not the main period's cutoff.
            group_options['geoflora_legalization_cutoff'] = group_options['date']['date_to']
        return group_options

    def _get_report_query(self, options, date_scope, domain=None):
        query = super()._get_report_query(options, date_scope, domain=domain)
        if not self._legalization_is_customer_statement(options) or options.get('compute_budget'):
            return query
        cutoff = options.get('geoflora_legalization_cutoff') or options['date']['date_to']
        query.add_where(SQL('''
            NOT EXISTS (
                SELECT 1 FROM account_move legalization_move
                WHERE legalization_move.id = account_move_line.move_id
                  AND (legalization_move.reversion_id IS NOT NULL
                       OR legalization_move.legalization_reversal_of_id IS NOT NULL)
                  AND account_move_line.reconciled
                  AND NOT EXISTS (
                      SELECT 1 FROM account_partial_reconcile legalization_partial
                      WHERE (legalization_partial.debit_move_id = account_move_line.id
                             OR legalization_partial.credit_move_id = account_move_line.id)
                        AND legalization_partial.max_date > %s
                  )
            )
        ''', cutoff))
        return query
