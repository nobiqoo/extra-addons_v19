# -*- coding: utf-8 -*-
import base64

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPartnerApproval(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.category = cls.env.ref('odone_partner_approval.approval_category_partner')
        cls.approver = cls.env['res.users'].create({
            'name': 'Aprobador de terceros', 'login': 'aprobador_terceros',
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id, cls.env.ref('approvals.group_approval_user').id])],
        })
        cls.category.approver_ids = [(5, 0, 0), (0, 0, {'user_id': cls.approver.id})]
        cls.company.write({'partner_approval_enabled': True, 'partner_approval_category_id': cls.category.id,
                           'partner_approval_auto_request': True, 'sagrilaft_enabled': False})
        cls.product = cls.env['product.product'].create({'name': 'Servicio de prueba', 'list_price': 100, 'standard_price': 80})

    def _sale(self, partner):
        return self.env['sale.order'].create({
            'partner_id': partner.id, 'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1})]})

    def _approve(self, partner):
        request = partner.partner_approval_request_ids.filtered(lambda r: r.request_status == 'pending')
        request.with_user(self.approver).action_approve()
        return request

    def test_existing_partners_stay_approved(self):
        self.company.partner_approval_enabled = False
        partner = self.env['res.partner'].create({'name': 'Cliente antiguo', 'customer_rank': 1})
        self.company.partner_approval_enabled = True
        self.assertEqual(partner.partner_approval_state, 'approved')
        self._sale(partner).action_confirm()

    def test_new_customer_blocked_until_approved(self):
        partner = self.env['res.partner'].create({'name': 'Cliente nuevo', 'is_company': True, 'customer_rank': 1})
        self.assertEqual(partner.partner_approval_state, 'pending', 'the approval is requested on creation')
        request = partner.partner_approval_request_ids
        self.assertEqual((request.request_status, request.partner_approval_scope), ('pending', 'sale'))
        order = self._sale(partner)
        with self.assertRaisesRegex(UserError, 'no está aprobado para ventas'):
            order.action_confirm()
        self._approve(partner)
        self.assertEqual(partner.partner_approval_state, 'approved')
        self.assertTrue(partner.sale_approved)
        self.assertFalse(partner.purchase_approved, 'approved only for what was asked')
        order.action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_contacts_follow_their_company(self):
        partner = self.env['res.partner'].create({'name': 'Proveedor nuevo', 'is_company': True, 'supplier_rank': 1})
        contact = self.env['res.partner'].create({'name': 'Contacto', 'parent_id': partner.id})
        self.assertEqual(contact.partner_approval_state, 'approved', 'only the main partner is approved')
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice', 'partner_id': contact.id, 'invoice_date': '2026-12-01',
            'invoice_line_ids': [(0, 0, {'product_id': self.product.id, 'quantity': 1, 'price_unit': 80})]})
        with self.assertRaisesRegex(UserError, 'no está aprobado para compras'):
            bill.action_post()
        self._approve(partner)
        bill.action_post()
        self.assertEqual(bill.state, 'posted')

    def test_purchase_order_blocked(self):
        partner = self.env['res.partner'].create({'name': 'Proveedor nuevo', 'is_company': True, 'supplier_rank': 1})
        order = self.env['purchase.order'].create({
            'partner_id': partner.id, 'order_line': [(0, 0, {'product_id': self.product.id, 'product_qty': 1})]})
        with self.assertRaises(UserError):
            order.button_confirm()
        self._approve(partner)
        order.button_confirm()
        self.assertEqual(order.state, 'purchase')

    def test_refused(self):
        partner = self.env['res.partner'].create({'name': 'Tercero dudoso', 'is_company': True})
        request = partner.partner_approval_request_ids
        request.with_user(self.approver).action_refuse()
        self.assertEqual(partner.partner_approval_state, 'refused')
        self.assertFalse(partner.sale_approved or partner.purchase_approved)
        self.assertTrue(partner.activity_ids, 'the requester is asked to review it')
        partner.action_request_partner_approval()
        self.assertEqual(partner.partner_approval_state, 'pending', 'it can be requested again')

    def test_without_approvers_stays_to_approve(self):
        self.category.approver_ids = [(5, 0, 0)]
        self.category.approval_minimum = 1
        partner = self.env['res.partner'].create({'name': 'Sin aprobadores', 'is_company': True})
        self.assertEqual(partner.partner_approval_state, 'to_approve')
        self.assertFalse(partner.partner_approval_request_ids)

    def test_sagrilaft_blocks_approval(self):
        self.company.sagrilaft_enabled = True
        Type = self.env['partner.sagrilaft.document.type']
        Type.search([]).active = False
        lists = Type.create({'name': 'Consulta en listas', 'validity_days': 180})
        Type.create({'name': 'Estados financieros', 'required': False})
        partner = self.env['res.partner'].create({'name': 'Cliente SAGRILAFT', 'is_company': True, 'customer_rank': 1})
        self.assertEqual(partner.sagrilaft_missing, 'Consulta en listas')
        with self.assertRaisesRegex(UserError, 'faltan documentos SAGRILAFT'):
            self._approve(partner)
        partner.action_sagrilaft_load_documents()
        self.assertEqual(len(partner.sagrilaft_document_ids), 2)
        document = partner.sagrilaft_document_ids.filtered(lambda d: d.type_id == lists)
        document.write({'file': base64.b64encode(b'consulta'), 'file_name': 'consulta.pdf', 'document_date': '2026-01-01'})
        self.assertEqual(document.state, 'expired', 'older than 180 days')
        self.assertIn('vencido', partner.sagrilaft_missing)
        document.document_date = False
        self.assertEqual(document.state, 'valid')
        self.assertEqual(document.uploaded_by_id, self.env.user)
        self._approve(partner)
        self.assertTrue(partner.sale_approved)

    def test_disabled_nothing_changes(self):
        self.company.partner_approval_enabled = False
        partner = self.env['res.partner'].create({'name': 'Sin control', 'customer_rank': 1})
        self.assertEqual(partner.partner_approval_state, 'approved')
        self.assertFalse(partner.partner_approval_request_ids)
        self._sale(partner).action_confirm()

    def test_untrusted_bank_account_cannot_be_paid(self):
        partner = self.env['res.partner'].create({'name': 'Proveedor con cuenta', 'is_company': True, 'supplier_rank': 1})
        self._approve(partner)
        account = self.env['res.partner.bank'].create({'partner_id': partner.id, 'acc_number': '987654321'})
        journal = self.env['account.journal'].search([('type', '=', 'bank'), ('company_id', '=', self.company.id)], limit=1)
        payment = self.env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier', 'partner_id': partner.id,
            'amount': 100, 'journal_id': journal.id, 'partner_bank_id': account.id})
        with self.assertRaisesRegex(UserError, 'no está validada'):
            payment.action_post()
        account.sudo().allow_out_payment = True
        payment.action_post()
        self.assertNotEqual(payment.state, 'draft')

    def test_sagrilaft_document_from_attachment(self):
        """The RUT attached by the RUT assistant (description "RUT") fills the SAGRILAFT document."""
        self.company.sagrilaft_enabled = True
        Type = self.env['partner.sagrilaft.document.type']
        Type.search([]).active = False
        rut = Type.create({'name': 'RUT', 'attachment_description': 'RUT', 'validity_days': 365})
        partner = self.env['res.partner'].create({'name': 'Con RUT', 'is_company': True, 'customer_rank': 1})
        self.assertEqual(partner.sagrilaft_missing, 'RUT')
        self.env['ir.attachment'].create({'name': 'RUT 900.pdf', 'datas': base64.b64encode(b'pdf'), 'description': 'RUT',
                                          'res_model': 'res.partner', 'res_id': partner.id})
        document = partner.sagrilaft_document_ids.filtered(lambda d: d.type_id == rut)
        self.assertEqual(document.state, 'valid')
        self.assertFalse(partner.sagrilaft_missing)
