# -*- coding: utf-8 -*-

from odoo import models


class ColumbianReportCustomHandler(models.AbstractModel):
    _inherit = 'l10n_co.report.handler'

    def _get_partner_values(self, report, options, query_results, expand_function):
        grouped_results = {}
        for results in query_results:
            grouped_results.setdefault(results['partner_id'], {})[results['column_group_key']] = results

        lines = []
        for partner_id, partner_values in grouped_results.items():
            line_id = report._get_generic_line_id('res.partner', partner_id)
            lines.append((0, {
                'id': line_id,
                'name': list(partner_values.values())[0]['partner_name'],
                'level': 2,
                'unfoldable': True,
                'unfolded': options.get('unfold_all') or line_id in options.get('unfolded_lines'),
                'expand_function': expand_function,
                'columns': self._get_column_values(report, options, partner_values),
            }))
        return lines
