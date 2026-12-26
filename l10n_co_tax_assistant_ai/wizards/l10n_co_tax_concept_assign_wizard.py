# -*- coding: utf-8 -*-
"""
Proposes the tax concept of each tax of the company from its name, use and DIAN tax
type, so that the returns can be computed without fiscal tags. Nothing is written until
the accountant applies the proposal.
"""
import re
import unicodedata

from odoo import _, api, fields, models

# (concept code, words that must all appear, words that must not appear, use)
# Checked in order: the first match wins, so the specific rules go first.
NAME_RULES = [
    ('vat_purchase_excluded', ['NO APLICA', 'IVA'], [], 'purchase'),
    ('not_declared', ['NO APLICA'], [], None),
    ('not_declared', ['ARANCEL'], [], None),
    ('not_declared', ['ANTICIPO', 'AUTORRETENCION'], [], None),
    (None, ['IVA', 'ASUMIDO'], [], None),
    ('vat_withholding_received', ['ANTICIPO', 'VENTAS', 'RETENIDO'], [], 'sale'),
    ('vat_withholding_received', ['RETEIVA'], [], 'sale'),
    ('ica_withholding_received', ['ANTICIPO', 'INDUSTRIA'], [], 'sale'),
    ('ica_withholding_received', ['RETEICA'], [], 'sale'),
    ('vat_wh_excess', ['DEV', 'RETEIVA'], [], 'purchase'),
    ('wh_excess', ['DEV', 'RETE'], [], 'purchase'),
    ('self_wh_special', ['AUTORRETENCION', 'ESPECIAL'], [], 'sale'),
    ('self_wh_services', ['AUTORRETENCION', 'SERVICIO'], [], 'sale'),
    ('self_wh_sales', ['AUTORRETENCION'], [], 'sale'),
    ('vat_wh_foreign', ['RETEIVA', 'EXTERIOR'], [], 'purchase'),
    ('vat_wh', ['RETEIVA'], [], 'purchase'),
    ('ica_wh_purchases', ['RETEICA', 'COMPRA'], [], 'purchase'),
    ('ica_wh_services', ['RETEICA'], [], 'purchase'),
    ('wh_labor', ['RETENCION', 'SALARIO'], [], None),
    ('wh_labor', ['RETENCION', 'LABORAL'], [], None),
    ('wh_fees', ['RETENCION', 'HONORARIO'], [], 'purchase'),
    ('wh_commissions', ['RETENCION', 'COMISION'], [], 'purchase'),
    ('wh_rent', ['RETENCION', 'ARRENDAMIENTO'], [], 'purchase'),
    ('wh_rent', ['RETENCION', 'ARRIENDO'], [], 'purchase'),
    ('wh_construction', ['RETENCION', 'CONSTRUCCION'], [], 'purchase'),
    ('wh_foreign', ['RETENCION', 'EXTERIOR'], [], 'purchase'),
    ('wh_services', ['RETENCION', 'SERVICIO'], [], 'purchase'),
    ('wh_services', ['RETENCION', 'TRANSPORTE'], [], 'purchase'),
    ('wh_purchases', ['RETENCION', 'COMBUSTIBLE'], [], 'purchase'),
    ('wh_purchases', ['RETENCION', 'COMPRA'], [], 'purchase'),
    ('wh_financial', ['RETENCION', 'RENDIMIENTO'], [], 'purchase'),
    ('stamp', ['TIMBRE'], [], None),
    ('vat_export', ['IVA', 'EXPORTA'], [], 'sale'),
    # Word stems: the names come as "Exento", "Exentas", "Excluidos", "No gravadas"...
    ('vat_exempt', ['IVA', 'EXENT'], [], 'sale'),
    ('vat_excluded', ['EXCLUID'], [], 'sale'),
    ('vat_not_taxed', ['NO GRAVAD'], [], 'sale'),
    ('vat_generated_{rate}', ['IVA', 'GENERADO'], [], 'sale'),
    ('vat_sales_returns', ['IVA', 'DEV', 'VENTA'], [], 'sale'),
    ('vat_purchase_returns', ['IVA', 'DEV', 'COMPRA'], [], 'purchase'),
    ('vat_foreign_services', ['IVA', 'DESCONTABLE', 'EXTERIOR'], [], 'purchase'),
    ('vat_imports_{rate}', ['IVA', 'IMPORTACION'], [], 'purchase'),
    ('vat_services_{rate}', ['IVA', 'DESCONTABLE', 'SERVICIO'], [], 'purchase'),
    (None, ['IVA', 'OBSEQUIO'], [], None),
    ('vat_goods_{rate}', ['IVA', 'DESCONTABLE'], [], 'purchase'),
]
# Fallback by DIAN tax type when the name says nothing
DIAN_TYPE_RULES = {
    ('01', 'sale'): 'vat_generated_{rate}',
    ('01', 'purchase'): 'vat_goods_{rate}',
    ('05', 'purchase'): 'vat_wh',
    ('05', 'sale'): 'vat_withholding_received',
    ('07', 'purchase'): 'ica_wh_services',
    ('07', 'sale'): 'ica_withholding_received',
}


def normalize(text):
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper()
    return re.sub(r'\s+', ' ', text)


class L10nCoTaxConceptAssignWizard(models.TransientModel):
    _name = 'l10n_co.tax.concept.assign.wizard'
    _description = 'Asignar conceptos tributarios a los impuestos'

    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    only_missing = fields.Boolean('Solo impuestos sin concepto', default=True)
    line_ids = fields.One2many('l10n_co.tax.concept.assign.wizard.line', 'wizard_id', 'Impuestos')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if 'line_ids' in fields_list:
            company = self.env['res.company'].browse(values.get('company_id')) or self.env.company
            values['line_ids'] = self._prepare_lines(company, values.get('only_missing', True))
        return values

    @api.onchange('company_id', 'only_missing')
    def _onchange_company_id(self):
        self.line_ids = [(5, 0, 0)] + self._prepare_lines(self.company_id, self.only_missing)

    @api.model
    def _prepare_lines(self, company, only_missing):
        domain = [('company_id', '=', company.id), ('type_tax_use', 'in', ('sale', 'purchase', 'none'))]
        if only_missing:
            domain.append(('l10n_co_tax_concept_id', '=', False))
        commands = []
        for tax in self.env['account.tax'].search(domain, order='type_tax_use, sequence, id'):
            concept, reason = self._suggest_concept(tax)
            commands.append((0, 0, {
                'tax_id': tax.id,
                'concept_id': concept.id or tax.l10n_co_tax_concept_id.id,
                'reason': reason,
                'apply': bool(concept) and concept != tax.l10n_co_tax_concept_id,
            }))
        return commands

    @api.model
    def _suggest_concept(self, tax):
        """(concept, reason) proposed for ``tax``; an empty concept when nothing fits."""
        name = normalize(tax.name)
        rate = '5' if abs(tax.amount) == 5 else '19'
        Concept = self.env['l10n_co.tax.concept']
        for code, words, excluded, use in NAME_RULES:
            if use and tax.type_tax_use != use:
                continue
            if all(word in name for word in words) and not any(word in name for word in excluded):
                if not code:
                    return Concept, _('No va en las declaraciones (%(words)s).', words=' + '.join(words))
                concept = Concept.search([('code', '=', code.format(rate=rate))], limit=1)
                if concept:
                    return concept, _('El nombre contiene %(words)s.', words=' + '.join(words))
        dian_code = 'dian_tax_type_id' in tax._fields and tax.dian_tax_type_id.dian_code
        code = DIAN_TYPE_RULES.get((dian_code, tax.type_tax_use))
        # A 0 % VAT is exempt, excluded or not taxed: never the general rate
        if dian_code == '01' and not tax.amount:
            code = None
        if code:
            concept = Concept.search([('code', '=', code.format(rate=rate))], limit=1)
            if concept:
                return concept, _('Tipo de impuesto DIAN %(code)s.', code=dian_code)
        return Concept, _('Sin propuesta: asígnelo a mano.')

    def action_apply(self):
        self.ensure_one()
        for line in self.line_ids.filtered('apply'):
            line.tax_id.l10n_co_tax_concept_id = line.concept_id
        return {'type': 'ir.actions.act_window_close'}


class L10nCoTaxConceptAssignWizardLine(models.TransientModel):
    _name = 'l10n_co.tax.concept.assign.wizard.line'
    _description = 'Impuesto por asignar'

    wizard_id = fields.Many2one('l10n_co.tax.concept.assign.wizard', required=True, ondelete='cascade')
    apply = fields.Boolean('Aplicar')
    tax_id = fields.Many2one('account.tax', 'Impuesto', required=True)
    type_tax_use = fields.Selection(related='tax_id.type_tax_use', string='Uso')
    amount = fields.Float(related='tax_id.amount', string='Tarifa')
    current_concept_id = fields.Many2one(related='tax_id.l10n_co_tax_concept_id', string='Concepto actual')
    concept_id = fields.Many2one('l10n_co.tax.concept', 'Concepto propuesto')
    reason = fields.Char('Por qué')
