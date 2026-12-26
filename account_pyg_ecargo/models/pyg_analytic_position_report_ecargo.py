# -*- coding: utf-8 -*-

from odoo import models, fields, tools


class PygAnalyticPositionReportEcargo(models.Model):
    _name = 'pyg.analytic.position.report.ecargo'
    _auto = False
    _description = 'Commissions Report - Accounting Execution + Purchase Commitments'

    type_doc = fields.Selection([
        ('entry', 'Journal Entry'),
        ('out_invoice', 'Customer Invoice'),
        ('out_refund', 'Customer Credit Note'),
        ('in_invoice', 'Vendor Bill'),
        ('in_refund', 'Vendor Credit Note'),
        ('out_receipt', 'Sales Receipt'),
        ('in_receipt', 'Purchase Receipt'),
        ('purchase_order', 'Purchase Order Commitment'),
    ], 'Document Type')
    document_ref = fields.Char('Document Name')
    document_date = fields.Date('Date')
    partner_name = fields.Char('Partner')
    profit = fields.Float('Income')
    loss = fields.Float('Expense')
    profitability_company = fields.Float('Profitability')
    profitability_doc = fields.Float('Profitability (Doc Currency)')
    profit_usd = fields.Float('Income (USD)')
    loss_usd = fields.Float('Expense (USD)')
    profitability_usd = fields.Float('Profitability (USD)')
    detail = fields.Char('Detail')
    currency = fields.Char('Currency')
    rate = fields.Float('Exchange Rate', group_operator='count_distinct')
    trm_usd = fields.Float('USD Exchange Rate', group_operator='count_distinct')

    account_id = fields.Many2one('account.account', 'Account')
    analytic_account_id = fields.Many2one('account.analytic.account', 'Analytic Account')
    company_id = fields.Many2one('res.company', 'Company')

    state = fields.Selection([
        ('draft', 'Draft'),
        ('cancel', 'Cancelled'),
        ('posted', 'Posted'),
    ], 'Status')
    doc_origin = fields.Char('Origin')
    doc_destination = fields.Char('Destination')
    doc_motor = fields.Char('Vessel')
    doc_weight = fields.Char('Weight')
    doc_position = fields.Char('Position')
    doc_hbl = fields.Char('HBL')
    doc_volume = fields.Char('Volume')
    doc_eta = fields.Char('ETA')
    doc_salesman = fields.Char('Salesperson')

    account_root_id = fields.Char(string='Account Root', readonly=True)

    doc_code_cw = fields.Char('CargoWise Code')
    document_id = fields.Many2one('account.move', 'Journal Entry')
    inv_date = fields.Date('Invoice/Receipt Date')
    inv_date_due = fields.Date('Due Date')
    doc_embarque = fields.Char('Shipment No.')
    doc_department_code = fields.Char('Department Code')
    doc_etd = fields.Char('ETD')
    doc_ref = fields.Char('Reference')
    doc_user = fields.Char('Invoice User')
    doc_team_id = fields.Many2one('crm.team', 'Sales Team')
    doc_payment_mode_id = fields.Many2one('account.payment.mode', 'Payment Mode')
    doc_to_check = fields.Boolean('To Review')
    doc_payment_state = fields.Selection([
        ('not_paid', 'Not Paid'),
        ('in_payment', 'In Payment'),
        ('paid', 'Paid'),
        ('partial', 'Partially Paid'),
        ('reversed', 'Reversed'),
        ('invoicing_legacy', 'Legacy Invoice'),
    ], 'Payment Status')
    doc_inv_status_dian = fields.Selection([
        ('Exitoso', 'Successful'),
        ('Fallida', 'Failed'),
    ], 'DIAN Invoice Status')
    doc_edi_state = fields.Selection([
        ('to_send', 'To Send'),
        ('sent', 'Sent'),
        ('to_cancel', 'To Cancel'),
        ('cancelled', 'Cancelled'),
    ], 'Electronic Invoice')
    partner_vat = fields.Char('Tax ID')
    doc_journal_id = fields.Many2one('account.journal', 'Journal')

    analytic_state = fields.Selection([
        ('unaudited', 'Unaudited'),
        ('audited', 'Audited'),
        ('closed_commissions', 'Closed Commissions'),
        ('pending_commissions', 'Pending Commissions'),
        ('closed', 'Closed'),
    ], 'Analytic Account Status')
    service_level = fields.Char('Service Level')
    id_consol = fields.Char('Consol ID')
    release_status = fields.Selection([
        ('auto_release', 'Automatic Release'),
    ], 'Release Status')
    doc_validity = fields.Date('Document Validity')
    due_days = fields.Integer('Due Days')

    line_type = fields.Selection([
        ('accounting', 'Accounting Entry'),
        ('purchase_commitment', 'Purchase Order Commitment'),
    ], 'Line Type')
    purchase_order_id = fields.Many2one('purchase.order', 'Purchase Order')
    executed_amount = fields.Float('Executed Expense (Accounting)')
    commitment_amount = fields.Float('Pending Commitment (Purchase Order)')

    def _auto_init(self):
        tools.drop_view_if_exists(self._cr, 'pyg_analytic_position_report_ecargo')
        self._cr.execute('''
            CREATE OR REPLACE VIEW pyg_analytic_position_report_ecargo AS
            SELECT
                doc_code_cw,
                document_id,
                inv_date,
                inv_date_due,
                doc_embarque,
                doc_department_code,
                doc_etd,
                doc_ref,
                doc_user,
                doc_team_id,
                doc_payment_mode_id,
                doc_to_check,
                doc_payment_state,
                doc_inv_status_dian,
                doc_edi_state,
                partner_vat,
                doc_journal_id,
                analytic_state,
                service_level,
                doc_validity,
                release_status,
                due_days,
                id_consol,
                id,
                type_doc,
                document_ref,
                document_date,
                partner_name,
                profit,
                loss,
                profitability_company,
                profitability_doc,
                CASE WHEN currency = \'USD\' AND rate > 0 THEN profit / rate
                     WHEN trm_usd IS NOT NULL THEN profit * trm_usd
                     ELSE NULL END AS profit_usd,
                CASE WHEN currency = \'USD\' AND rate > 0 THEN loss / rate
                     WHEN trm_usd IS NOT NULL THEN loss * trm_usd
                     ELSE NULL END AS loss_usd,
                CASE WHEN currency = \'USD\' AND rate > 0 THEN profitability_company / rate
                     WHEN trm_usd IS NOT NULL THEN profitability_company * trm_usd
                     ELSE NULL END AS profitability_usd,
                currency,
                rate,
                1 / NULLIF(trm_usd, 0) AS trm_usd,
                account_id,
                analytic_account_id,
                detail,
                company_id,
                state,
                doc_origin,
                doc_destination,
                doc_motor,
                doc_weight,
                doc_position,
                doc_hbl,
                doc_volume,
                doc_eta,
                doc_salesman,
                account_root_id,
                line_type,
                purchase_order_id,
                CASE WHEN line_type = \'accounting\' THEN loss ELSE 0.0 END AS executed_amount,
                CASE WHEN line_type = \'purchase_commitment\' THEN loss ELSE 0.0 END AS commitment_amount
            FROM (
                -- Accounting execution: identical to account_pyg's pyg_analytic_position_report,
                -- kept as its own independent copy so this module has no dependency on account_pyg.
                SELECT
                    aml.id AS id,
                    am.move_type AS type_doc,
                    am.name AS document_ref,
                    aml.date AS document_date,
                    rp.name AS partner_name,
                    aml.credit AS profit,
                    aml.debit AS loss,
                    aml.credit - aml.debit AS profitability_company,
                    aml.amount_currency * -1 AS profitability_doc,
                    rcr.rate AS trm_usd,
                    rc.name AS currency,
                    am.current_exchange_rate AS rate,
                    aml.account_id AS account_id,
                    CASE
                        WHEN aml.analytic_distribution IS NOT NULL
                             AND aml.analytic_distribution != \'{}\'::jsonb
                        THEN (
                            SELECT SPLIT_PART(key, \',\', 1)::integer
                            FROM jsonb_each_text(aml.analytic_distribution)
                            LIMIT 1
                        )
                        ELSE NULL
                    END AS analytic_account_id,
                    aml.company_id AS company_id,
                    aml.name AS detail,
                    am.state AS state,
                    am.origin AS doc_origin,
                    am.destination AS doc_destination,
                    am.motor_ship AS doc_motor,
                    am.text_weight AS doc_weight,
                    am.position AS doc_position,
                    am.hbl AS doc_hbl,
                    am.volume AS doc_volume,
                    am.eta AS doc_eta,
                    rps.name AS doc_salesman,
                    LEFT(aa.code_store->>\'1\', 2) AS account_root_id,
                    am.code_cw AS doc_code_cw,
                    am.id AS document_id,
                    am.invoice_date AS inv_date,
                    am.invoice_date_due AS inv_date_due,
                    am.shipmentid AS doc_embarque,
                    am.department_code AS doc_department_code,
                    am.etd AS doc_etd,
                    am.ref AS doc_ref,
                    rpu.name AS doc_user,
                    am.team_id AS doc_team_id,
                    am.payment_mode_id AS doc_payment_mode_id,
                    am.checked AS doc_to_check,
                    am.payment_state AS doc_payment_state,
                    \'\' AS doc_inv_status_dian,
                    NULL::varchar AS doc_edi_state,
                    rp.vat AS partner_vat,
                    am.journal_id AS doc_journal_id,
                    aac.state AS analytic_state,
                    am.service_level AS service_level,
                    am.doc_validity AS doc_validity,
                    am.id_consol AS id_consol,
                    CASE WHEN am.release_status = \'auto_release\' THEN \'auto_release\'
                         ELSE NULL END AS release_status,
                    am.due_days AS due_days,
                    \'accounting\'::varchar AS line_type,
                    NULL::integer AS purchase_order_id
                FROM account_move_line AS aml
                LEFT JOIN account_move AS am ON am.id = aml.move_id
                LEFT JOIN res_partner AS rp ON rp.id = aml.partner_id
                LEFT JOIN res_currency AS rc ON rc.id = am.currency_id
                LEFT JOIN account_account AS aa ON aa.id = aml.account_id
                LEFT JOIN account_analytic_account AS aac ON aac.id = (
                    CASE
                        WHEN aml.analytic_distribution IS NOT NULL
                             AND aml.analytic_distribution != \'{}\'::jsonb
                        THEN (
                            SELECT SPLIT_PART(key, \',\', 1)::integer
                            FROM jsonb_each_text(aml.analytic_distribution)
                            LIMIT 1
                        )
                        ELSE NULL
                    END
                )
                LEFT JOIN res_partner AS rps ON rps.id = am.salesman_cw_id
                LEFT JOIN res_users AS ru ON ru.id = am.invoice_user_id
                LEFT JOIN res_partner AS rpu ON rpu.id = ru.partner_id
                LEFT JOIN res_currency_rate AS rcr ON rcr.currency_id = (
                    SELECT id FROM res_currency WHERE name = \'USD\'
                )
                AND rcr.name = aml.date
                AND rcr.company_id = aml.company_id

                UNION ALL

                -- Purchase commitments: confirmed Purchase Order lines still pending to be
                -- invoiced. These rows never touch account_move_line, so they cannot create
                -- an accounting entry or affect the posted accounting result.
                SELECT
                    pol.id + 1000000000 AS id,
                    \'purchase_order\'::varchar AS type_doc,
                    po.name AS document_ref,
                    -- Commitment date = PO confirmation date, since that is when the
                    -- purchase obligation actually arises; falls back to the order date
                    -- for orders confirmed before date_approve was populated.
                    COALESCE(po.date_approve, po.date_order)::date AS document_date,
                    rp.name AS partner_name,
                    0.0 AS profit,
                    pending.amount_company AS loss,
                    -1 * pending.amount_company AS profitability_company,
                    -1 * pending.amount_currency AS profitability_doc,
                    rcr.rate AS trm_usd,
                    rc.name AS currency,
                    -- po.currency_rate is company->doc (e.g. USD per 1 COP); "rate" must be
                    -- doc->company (COP per 1 USD) to match am.current_exchange_rate's
                    -- convention, which the outer profit_usd/loss_usd CASE relies on.
                    1 / NULLIF(po.currency_rate, 0) AS rate,
                    aa.id AS account_id,
                    (
                        SELECT SPLIT_PART(key, \',\', 1)::integer
                        FROM jsonb_each_text(pol.analytic_distribution)
                        LIMIT 1
                    ) AS analytic_account_id,
                    pol.company_id AS company_id,
                    pol.name AS detail,
                    \'posted\'::varchar AS state,
                    NULL::varchar AS doc_origin,
                    NULL::varchar AS doc_destination,
                    NULL::varchar AS doc_motor,
                    NULL::varchar AS doc_weight,
                    NULL::varchar AS doc_position,
                    NULL::varchar AS doc_hbl,
                    NULL::varchar AS doc_volume,
                    NULL::timestamp AS doc_eta,
                    NULL::varchar AS doc_salesman,
                    LEFT(aa.code_store->>pol.company_id::text, 2) AS account_root_id,
                    NULL::varchar AS doc_code_cw,
                    NULL::integer AS document_id,
                    NULL::date AS inv_date,
                    NULL::date AS inv_date_due,
                    NULL::varchar AS doc_embarque,
                    NULL::varchar AS doc_department_code,
                    NULL::timestamp AS doc_etd,
                    po.partner_ref AS doc_ref,
                    NULL::varchar AS doc_user,
                    NULL::integer AS doc_team_id,
                    NULL::integer AS doc_payment_mode_id,
                    FALSE AS doc_to_check,
                    NULL::varchar AS doc_payment_state,
                    \'\' AS doc_inv_status_dian,
                    NULL::varchar AS doc_edi_state,
                    rp.vat AS partner_vat,
                    NULL::integer AS doc_journal_id,
                    aac.state AS analytic_state,
                    NULL::varchar AS service_level,
                    NULL::date AS doc_validity,
                    NULL::varchar AS id_consol,
                    NULL::varchar AS release_status,
                    NULL::integer AS due_days,
                    \'purchase_commitment\'::varchar AS line_type,
                    po.id AS purchase_order_id
                FROM purchase_order_line AS pol
                LEFT JOIN purchase_order AS po ON po.id = pol.order_id
                LEFT JOIN res_partner AS rp ON rp.id = po.partner_id
                LEFT JOIN res_currency AS rc ON rc.id = po.currency_id
                LEFT JOIN product_product AS pp ON pp.id = pol.product_id
                LEFT JOIN product_template AS pt ON pt.id = pp.product_tmpl_id
                LEFT JOIN product_category AS pc ON pc.id = pt.categ_id
                LEFT JOIN account_account AS aa ON aa.id = COALESCE(
                    (pt.property_account_expense_id->>pol.company_id::text)::integer,
                    (pc.property_account_expense_categ_id->>pol.company_id::text)::integer
                )
                LEFT JOIN account_analytic_account AS aac ON aac.id = (
                    SELECT SPLIT_PART(key, \',\', 1)::integer
                    FROM jsonb_each_text(pol.analytic_distribution)
                    LIMIT 1
                )
                LEFT JOIN res_currency_rate AS rcr ON rcr.currency_id = (
                    SELECT id FROM res_currency WHERE name = \'USD\'
                )
                AND rcr.name = COALESCE(po.date_approve, po.date_order)::date
                AND rcr.company_id = pol.company_id
                -- Pending-to-invoice amount = ordered qty minus already-invoiced qty,
                -- converted from order currency to company currency. Deliberately NOT
                -- based on Odoo's own qty_to_invoice: that field stays 0 for
                -- receipt-based invoicing policies until goods are received, which
                -- would hide a confirmed purchase commitment that the business already
                -- considers committed spend even before the goods arrive.
                -- COALESCE guards against lines with a NULL discount/qty/price (seen on
                -- some externally-imported purchase orders); a NULL here would otherwise
                -- make the whole pending amount NULL, silently hiding a real commitment.
                CROSS JOIN LATERAL (
                    SELECT
                        ((COALESCE(pol.product_qty, 0) - COALESCE(pol.qty_invoiced, 0))
                            * COALESCE(pol.price_unit, 0) * (1 - COALESCE(pol.discount, 0) / 100.0))
                            AS amount_currency,
                        ((COALESCE(pol.product_qty, 0) - COALESCE(pol.qty_invoiced, 0))
                            * COALESCE(pol.price_unit, 0) * (1 - COALESCE(pol.discount, 0) / 100.0))
                            / NULLIF(po.currency_rate, 0) AS amount_company
                ) AS pending
                WHERE po.state = \'purchase\'
                    AND pol.display_type IS NULL
                    AND pol.product_id IS NOT NULL
                    AND pol.analytic_distribution IS NOT NULL
                    AND pol.analytic_distribution != \'{}\'::jsonb
                    AND (COALESCE(pol.product_qty, 0) - COALESCE(pol.qty_invoiced, 0)) > 0
                    AND pending.amount_company > 0
            ) AS o
        ''')
        return super()._auto_init()

    def generate_xlsx(self):
        return self.generate_report_file('xlsx')

    def generate_pdf(self):
        return self.generate_report_file('pdf')

    def generate_report_file(self, report_type='xlsx'):
        data = {}
        if report_type == 'xlsx':
            data = self.prepare_data()
            report_name = 'account_pyg_ecargo.pyg_analytic_position_report_ecargo_xlsx'
        if report_type == 'pdf':
            report_name = 'account_pyg_ecargo.pyg_analytic_position_report_ecargo_pdf'
        report = self.env.ref(report_name)
        return report.report_action(self, data=data)

    def prepare_data(self):
        data = {}
        for line in self:
            if line.analytic_account_id.id not in data:
                data[line.analytic_account_id.id] = {
                    'id': line.analytic_account_id.id,
                    'name': line.analytic_account_id and
                            line.analytic_account_id.name or
                            self.env._('No analytic account'),
                    'aml_id': line.id,
                    'line_ids': [],
                    'total_executed': 0.0,
                    'total_commitment': 0.0,
                }
            fields_selection = line.fields_get(['type_doc', 'analytic_state', 'release_status'])
            type_doc_dict = dict(fields_selection['type_doc']['selection'])
            analytic_state_dict = dict(fields_selection['analytic_state']['selection'])
            release_status_dict = dict(fields_selection['release_status']['selection'])
            data_line = {
                'id': line.id,
                'type_doc': type_doc_dict.get(line.type_doc) or '',
                'move': line.document_ref or '',
                'date': line.document_date or False,
                'partner': line.partner_name or False,
                'profit': line.profit or 0.0,
                'loss': line.loss or 0.0,
                'profitability': line.profitability_company,
                'profitability_usd': line.profitability_usd,
                'profitability_doc': line.profitability_doc,
                'currency': line.currency or '',
                'rate': line.rate or 0.0,
                'detail': line.detail or '',
                'origin': line.doc_origin or '',
                'destination': line.doc_destination or '',
                'motor': line.doc_motor or '',
                'weight': line.doc_weight or '',
                'position': line.doc_position or '',
                'hbl': line.doc_hbl or '',
                'volume': line.doc_volume or '',
                'eta': line.doc_eta or '',
                'salesman': line.doc_salesman or '',
                'analytic_state': analytic_state_dict.get(line.analytic_state) or '',
                'service_level': line.service_level or '',
                'id_consol': line.id_consol or '',
                'release_status': release_status_dict.get(line.release_status) or '',
                'due_days': line.due_days or 0,
                'doc_validity': str(line.doc_validity) if line.doc_validity else '',
                'is_commitment': line.line_type == 'purchase_commitment',
                'currency_id': line.company_id.sudo().currency_id,
            }
            bucket = data[line.analytic_account_id.id]
            bucket['line_ids'].append(data_line)
            bucket['total_executed'] += line.executed_amount or 0.0
            bucket['total_commitment'] += line.commitment_amount or 0.0
        return {'account_ids': list(data.values())}
