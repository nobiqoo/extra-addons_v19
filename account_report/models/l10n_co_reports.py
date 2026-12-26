# -*- coding: utf-8 -*-

from odoo import models


class L10nCoReportHandler(models.AbstractModel):
    _inherit = 'l10n_co.report.handler'

    # Los certificados nativos de 19.0 separan Fuente, IVA e ICA por
    # l10n_co_edi_type y, sin l10n_co_edi, no filtran nada: los tres mostraban
    # todos los impuestos de compra, incluido el IVA descontable.
    # Sin ese módulo se clasifica por el tipo DIAN del impuesto (dian_tax_type_id,
    # de l10n_co_data_bloodo) y, si el impuesto no lo tiene, por la cuenta de
    # retención, como en 16.0.
    _withholding_dian_tax_code = False
    _withholding_account_domain = []

    def _get_domain(self, report, options, line_dict_id=None):
        domain = super()._get_domain(report, options, line_dict_id=line_dict_id)
        tax_fields = self.env['account.tax']._fields
        if not self._withholding_dian_tax_code or 'l10n_co_edi_type' in tax_fields:
            return domain
        account_domain = self._withholding_account_domain
        if 'dian_tax_type_id' not in tax_fields:
            # Sin l10n_co_data_bloodo solo se puede filtrar por cuenta
            return domain + account_domain
        domain += ['|', ('tax_line_id.dian_tax_type_id.dian_code', '=', self._withholding_dian_tax_code)]
        domain += ['&'] * len(account_domain)
        domain += [('tax_line_id.dian_tax_type_id', '=', False)] + account_domain
        return domain


class L10nCoFuenteReportHandler(models.AbstractModel):
    _inherit = 'l10n_co.fuente.report.handler'

    _withholding_dian_tax_code = '06'
    _withholding_account_domain = [
        ('account_id.code', '=like', '2365%'),
        ('account_id.code', '!=', '236505'),
    ]

    def _get_query_results(self, report, options, domain, expanded=False):
        results = super()._get_query_results(report, options, domain, expanded=expanded)
        if expanded:
            # El concepto sale de la "Descripción en factura" del impuesto; si
            # está vacía se muestra el nombre del impuesto.
            taxes = self.env['account.tax'].browse(
                {res['origin_tax_id'] for res in results if res.get('origin_tax_id')})
            names = {tax.id: tax.name for tax in taxes}
            for res in results:
                if not (res.get('origin_tax_desc') or '').strip():
                    res['origin_tax_desc'] = names.get(res.get('origin_tax_id'), '')
        return results


class L10nCoIvaReportHandler(models.AbstractModel):
    _inherit = 'l10n_co.iva.report.handler'

    _withholding_dian_tax_code = '05'
    _withholding_account_domain = [('account_id.code', '=like', '2367%')]


class L10nCoIcaReportHandler(models.AbstractModel):
    _inherit = 'l10n_co.ica.report.handler'

    _withholding_dian_tax_code = '07'
    _withholding_account_domain = [('account_id.code', '=like', '2368%')]
