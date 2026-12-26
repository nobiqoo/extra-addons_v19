# -*- coding: utf-8 -*-
import base64

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestPaymentBlock(AccountTestInvoicingCommon):

    def test_bill_blocked_until_pila(self):
        partner = self.env['res.partner'].create({'name': 'Contratista', 'hse_is_contractor': True})
        bill = self.init_invoice('in_invoice', partner=partner, amounts=[100], invoice_date=fields.Date.today())
        with self.assertRaises(UserError):
            bill.action_post()
        doc = self.env['hse.contractor.document'].sudo().create({
            'partner_id': partner.id, 'type_id': self.env.ref('hseq_colombia.contractor_doc_pila_company').id,
            'period': fields.Date.today().replace(day=1), 'attachment': base64.b64encode(b'pila'),
            'company_id': bill.company_id.id})
        doc.action_verify()
        bill.action_post()
        self.assertEqual(bill.state, 'posted')

    def test_pila_only_counts_in_its_company(self):
        """La PILA cargada en otra compañía no desbloquea los pagos de esta."""
        partner = self.env['res.partner'].create({'name': 'Contratista multi', 'hse_is_contractor': True})
        other = self.setup_other_company()['company']
        doc = self.env['hse.contractor.document'].sudo().create({
            'partner_id': partner.id, 'type_id': self.env.ref('hseq_colombia.contractor_doc_pila_company').id,
            'period': fields.Date.today().replace(day=1), 'attachment': base64.b64encode(b'pila'),
            'company_id': other.id})
        doc.action_verify()
        bill = self.init_invoice('in_invoice', partner=partner, amounts=[100], invoice_date=fields.Date.today())
        with self.assertRaises(UserError):
            bill.action_post()
