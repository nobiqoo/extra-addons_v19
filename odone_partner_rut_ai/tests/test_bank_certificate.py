# -*- coding: utf-8 -*-
import base64
from datetime import date
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from ..utils import bank_parser, rut_parser
from .test_rut_partner_wizard import PDF, company_values

CERTIFICATE = """BANCOLOMBIA S.A.
CERTIFICA QUE: TEXTILES DE PRUEBA SAS identificado con NIT 900.123.456-8 tiene con nosotros una
Cuenta de Ahorros No. 123-456789-01 abierta desde el 15/01/2015, la cual se encuentra activa.
Se expide en Medellín a los 25 días del mes de noviembre de 2026."""


@tagged('post_install', '-at_install')
class TestBankCertificate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The data of the database does not take part: one Bancolombia, and the account of the test is free
        banks = cls.env['res.bank'].search([('name', '=ilike', 'bancolombia')])
        cls.bank = banks[:1] or cls.env['res.bank'].create({'name': 'Bancolombia'})
        (banks - cls.bank).active = False
        cls.env['res.partner.bank'].search([('sanitized_acc_number', '=', '12345678901')]).unlink()
        cls.env['res.partner'].with_context(active_test=False).search([('vat', 'in', ('900123456', '900123456-8'))]).vat = False
        rut = cls.env['l10n_latam.identification.type'].search([('l10n_co_document_code', '=', 'rut')], limit=1)
        cls.partner = cls.env['res.partner'].create({
            'name': 'TEXTILES DE PRUEBA SAS', 'is_company': True, 'vat': '900123456',
            'l10n_latam_identification_type_id': rut.id, 'country_id': cls.env.ref('base.co').id})

    def _read(self, text, **values):
        wizard = self.env['rut.bank.certificate.wizard'].create(dict({
            'partner_id': self.partner.id, 'file': PDF, 'file_name': 'certificado.pdf'}, **values))
        with patch.object(bank_parser, 'extract_text', return_value=text):
            wizard.action_read()
        return wizard

    def test_parse_text(self):
        values = bank_parser.parse_text(CERTIFICATE, ['Banco de Bogotá', 'Bancolombia'])
        self.assertEqual(values['bank_name'], 'Bancolombia')
        self.assertEqual((values['account_type'], values['account_number']), ('saving', '12345678901'))
        self.assertEqual(values['holder_id'], '900123456', 'without dots nor DV')
        self.assertEqual(values['certificate_date'], '2026-11-25')
        other = bank_parser.parse_text('Davivienda certifica que el señor identificado con C.C. 52.000.001 '
                                       'posee la cuenta corriente número 0570 0000 1234. Bogotá, 01/12/2026', [])
        self.assertEqual((other['account_type'], other['account_number']), ('current', '057000001234'))
        self.assertEqual((other['holder_id'], other['certificate_date']), ('52000001', '2026-12-01'))

    def test_create_untrusted_account(self):
        wizard = self._read(CERTIFICATE)
        self.assertEqual(wizard.bank_id, self.bank)
        self.assertFalse(wizard.ai_used, 'a certificate with text is read without AI')
        self.assertFalse(wizard.blocking, wizard.check_html)
        wizard.action_create_account()
        account = self.partner.bank_ids
        self.assertEqual((account.acc_number, account.bank_id), ('12345678901', self.bank))
        self.assertFalse(account.allow_out_payment, 'no payments until an authorized user trusts it')
        if 'account_type' in account._fields:
            self.assertEqual(account.account_type, 'saving')
        self.assertTrue(self.env['ir.attachment'].search_count(
            [('res_model', '=', 'res.partner'), ('res_id', '=', self.partner.id), ('name', 'like', 'Certificado bancario')]))
        self.assertIn('Cuenta bancaria creada desde el certificado', self.partner.message_ids[0].body)

    def test_holder_must_be_the_partner(self):
        wizard = self._read(CERTIFICATE.replace('900.123.456-8', '800.111.222-3'))
        self.assertTrue(wizard.blocking)
        self.assertIn('El titular no es el tercero', wizard.check_html)

    def test_account_of_another_partner(self):
        other = self.env['res.partner'].create({'name': 'Otro'})
        self.env['res.partner.bank'].create({'partner_id': other.id, 'acc_number': '12345678901'})
        wizard = self._read(CERTIFICATE)
        self.assertTrue(wizard.blocking)
        self.assertIn('ya está registrada a nombre de Otro', wizard.check_html)

    def test_unknown_bank_is_chosen_by_the_user(self):
        wizard = self._read(CERTIFICATE.replace('BANCOLOMBIA S.A.', 'BANCO INEXISTENTE'))
        self.assertTrue(wizard.blocking, 'the bank must exist in Odoo')
        self.assertIn('no existe en Odoo', wizard.check_html)
        self.assertTrue(wizard.ai_error, 'without AI key the user completes by hand')
        wizard.bank_id = self.bank
        self.assertFalse(wizard.blocking, wizard.check_html)

    def test_old_certificate_warns(self):
        wizard = self._read(CERTIFICATE.replace('noviembre de 2026', 'enero de 2020'))
        self.assertFalse(wizard.blocking)
        self.assertIn('más de 30 días', wizard.check_html)

    def test_with_the_rut(self):
        """The certificate loaded with the RUT is read right after the partner is created."""
        self.partner.vat = False
        wizard = self.env['rut.partner.wizard'].create({
            'rut_file': PDF, 'rut_filename': 'rut.pdf', 'bank_file': PDF, 'bank_file_name': 'certificado.pdf'})
        with patch.object(rut_parser, 'parse_pdf', return_value=(company_values(), 'texto')):
            wizard.action_read()
        wizard.fiscal_position_id = self.env['account.fiscal.position'].create({'name': 'Posición de prueba'})
        with patch.object(bank_parser, 'extract_text', return_value=CERTIFICATE):
            action = wizard.action_create_partner()
        self.assertEqual(action['res_model'], 'rut.bank.certificate.wizard')
        bank_wizard = self.env['rut.bank.certificate.wizard'].browse(action['res_id'])
        self.assertEqual(bank_wizard.state, 'review')
        self.assertEqual(bank_wizard.acc_number, '12345678901')
