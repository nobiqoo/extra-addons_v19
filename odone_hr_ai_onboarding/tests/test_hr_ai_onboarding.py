# -*- coding: utf-8 -*-
import base64
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

PDF = base64.b64encode(b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF')
REQUEST = 'odoo.addons.odone_hr_ai_onboarding.models.res_company.ResCompany._hr_ai_onboarding_request'


def _field(key, value, document, confidence=0.95, nit='', source=None):
    return {'key': key, 'value': value, 'nit': nit, 'confidence': confidence,
            'source': source or value, 'document': document}


@tagged('post_install', '-at_install')
class TestHrAiOnboarding(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.hr_ai_onboarding_stage_id = False
        colombia = cls.env.ref('base.co')
        state = cls.env['res.country.state'].search([('country_id', '=', colombia.id)], limit=1) or \
            cls.env['res.country.state'].create({'name': 'Cundinamarca', 'code': 'CUN', 'country_id': colombia.id})
        cls.city = cls.env['res.city'].search([('name', '=ilike', 'Bogotá'), ('country_id', '=', colombia.id)], limit=1) or \
            cls.env['res.city'].create({'name': 'Bogotá', 'country_id': colombia.id, 'state_id': state.id})
        IdType = cls.env['l10n_latam.identification.type']
        cls.id_type = IdType.search([('name', '=ilike', 'Cédula de ciudadanía')], limit=1) or \
            IdType.create({'name': 'Cédula de ciudadanía', 'country_id': colombia.id})
        cls.eps = cls.env['res.partner'].create({'name': 'EPS SANITAS', 'eps': True, 'vat': '800251440-6'})
        cls.afp = cls.env['res.partner'].create({'name': 'PORVENIR', 'afp': True, 'vat': '800144331-3'})
        cls.job = cls.env['hr.job'].create({'name': 'Auxiliar contable'})
        cls.applicant = cls.env['hr.applicant'].create({
            'partner_name': 'Laura Gómez', 'email_from': 'laura@example.com', 'job_id': cls.job.id})
        cls.env['ir.attachment'].create({
            'name': 'hoja_de_vida.pdf', 'datas': PDF, 'res_model': 'hr.applicant', 'res_id': cls.applicant.id})

    def _answer(self):
        return {
            'documents': [{'document': 1, 'type': 'cv'}, {'document': 2, 'type': 'id'}, {'document': 3, 'type': 'eps'}],
            'fields': [
                _field('identification_type', 'CC', 2),
                _field('identification_number', '1.099.888.777', 2),
                _field('first_name', 'LAURA', 2),
                _field('second_name', 'MARCELA', 2),
                _field('first_lastname', 'GOMEZ', 2),
                _field('second_lastname', 'RUIZ', 2),
                _field('first_lastname', 'GÓMEZ ARIAS', 1, confidence=0.6),
                _field('birthdate', '1995-04-12', 2),
                _field('sex', 'female', 2),
                _field('nationality', 'Colombiana', 2),
                _field('street', 'Calle 10 # 20-30', 1),
                _field('city', 'Bogotá', 1, confidence=0.55),
                _field('phone', '+57 310 555 1234', 1),
                _field('email', 'NA@GMAIL.COM', 1),
                _field('marital', 'single', 1),
                _field('certificate', 'bachelor', 1),
                _field('study_field', 'Contaduría Pública', 1),
                _field('study_school', 'Universidad Nacional', 1),
                _field('eps', 'EPS Sanitas', 3, nit='800251440-6'),
                # The account of a CV is never taken
                _field('bank_account_number', '123456789', 1),
            ],
            'emergency_contacts': [{'name': 'Pedro Gómez', 'phone': '3201112233', 'relationship': 'Padre',
                                    'confidence': 0.9, 'source': 'Pedro Gómez', 'document': 1}],
            'family': [],
            'references': [{'name': 'Ana Torres', 'reference_type': 'work', 'relationship': 'Jefe anterior',
                            'phone': '3005556677', 'confidence': 0.9, 'source': 'Ana Torres', 'document': 1}],
        }

    def _dossier(self):
        action = self.applicant.action_ai_onboarding()
        dossier = self.env['hr.ai.onboarding'].browse(action['res_id'])
        self.env['hr.ai.onboarding.document'].create([
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'cedula.pdf'},
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'certificado_eps.pdf'},
        ])
        return dossier

    def _extract(self, dossier, answer=None):
        with patch(REQUEST, return_value=(answer or self._answer(), 1234, 'claude-sonnet-5-5')):
            dossier.action_extract()

    def test_full_flow(self):
        dossier = self._dossier()
        self.assertEqual(len(dossier.document_ids), 3, 'The CV of the applicant is taken without uploading it again')
        self._extract(dossier)
        self.assertEqual(dossier.state, 'extracted')
        self.assertEqual(dossier.document_ids.mapped('doc_type'), ['cv', 'id', 'eps'])
        lines = {line.key: line for line in dossier.line_ids if line.key}
        # The ID prevails over the CV and the difference is reported
        self.assertEqual(lines['first_lastname'].value, 'GOMEZ')
        self.assertIn('GÓMEZ ARIAS', dossier.alerts)
        self.assertEqual(lines['identification_number'].value, '1099888777')
        self.assertEqual(lines['phone'].value, '3105551234')
        self.assertNotIn('email', lines, 'Fill-in values are treated as empty')
        self.assertNotIn('bank_account_number', lines, 'The account only comes from the bank certificate')
        self.assertTrue(lines['city'].low_confidence)
        self.assertFalse(lines['eps'].low_confidence)
        self.assertEqual(len(dossier.line_ids.filtered('list_key')), 2)

        # RR. HH. edits a value and discards another
        lines['study_school'].value = 'Universidad Nacional de Colombia'
        lines['study_field'].decision = 'discard'
        dossier.action_approve()
        self.assertEqual(dossier.state, 'approved')
        partner = self.applicant.partner_id
        self.assertEqual(partner.vat, '1099888777')
        self.assertEqual(partner.l10n_latam_identification_type_id, self.id_type)
        self.assertEqual(partner.city_id, self.city)
        self.assertEqual(partner.street, 'Calle 10 # 20-30')

        # Crear empleado leaves the employee filled in the same operation
        self.applicant.date_closed = '2026-12-01 10:00:00'
        action = self.applicant.create_employee_from_applicant()
        employee = self.env['hr.employee'].browse(action['res_id'])
        self.assertEqual(dossier.state, 'applied')
        self.assertEqual(dossier.employee_id, employee)
        self.assertEqual(employee.name, 'LAURA MARCELA GOMEZ RUIZ')
        self.assertEqual(employee.identification_id, '1099888777')
        self.assertEqual(employee.birthday, date(1995, 4, 12))
        self.assertEqual(employee.country_id, self.env.ref('base.co'))
        self.assertEqual(employee.certificate, 'bachelor')
        self.assertEqual(employee.study_school, 'Universidad Nacional de Colombia')
        self.assertFalse(employee.study_field, 'A discarded value is not written')
        self.assertEqual(employee.emergency_contact_ids.mapped('name'), ['Pedro Gómez'])
        self.assertFalse(employee.bank_account_id, 'No bank certificate, no account')
        self.assertEqual(employee.personal_reference_ids.reference_type, 'work')
        self.assertIn('Diligenciado por agente IA', ''.join(employee.message_ids.mapped('body')))

        # The contract takes the EPS of the certificate and the job title
        contract = self.env['hr.contract'].create({
            'name': 'Contrato prueba', 'employee_id': employee.id, 'wage': 2000000,
            'date_start': '2026-12-01', 'resource_calendar_id': self.company.resource_calendar_id.id})
        self.assertEqual(contract.eps_id, self.eps)
        self.assertEqual(contract.job_id, self.job)
        self.assertEqual(dossier.contract_id, contract)
        self.assertEqual(contract.state, 'draft', 'The agent never activates the contract')

    def test_ai_error(self):
        dossier = self._dossier()
        with patch(REQUEST, side_effect=UserError('Sin llave')):
            dossier.action_extract()
        self.assertEqual(dossier.state, 'error')
        self.assertIn('Sin llave', dossier.error_message)
        self._extract(dossier, {'documents': [], 'fields': 'no'})
        self.assertEqual(dossier.state, 'error')

    def test_invalid_edit(self):
        dossier = self._dossier()
        self._extract(dossier)
        dossier.line_ids.filtered(lambda line: line.key == 'birthdate').value = '12 de abril'
        with self.assertRaises(UserError):
            dossier.action_approve()

    def test_duplicate_employee(self):
        partner = self.env['res.partner'].create({'name': 'Laura Gómez', 'vat': '1099888777'})
        self.env['hr.employee'].create({'partner_id': partner.id})
        dossier = self._dossier()
        self._extract(dossier)
        self.assertIn('1099888777', dossier.alerts)
        with self.assertRaises(UserError):
            dossier.action_approve()

    def test_duplicate_partner_is_linked(self):
        partner = self.env['res.partner'].create({'name': 'Laura Gómez', 'vat': '1099888777'})
        dossier = self._dossier()
        self._extract(dossier)
        dossier.action_approve()
        self.assertEqual(self.applicant.partner_id, partner)

    def test_without_dossier(self):
        """Without a dossier Crear empleado works exactly as before."""
        self.applicant.date_closed = '2026-12-01 10:00:00'
        action = self.applicant.create_employee_from_applicant()
        employee = self.env['hr.employee'].browse(action['res_id'])
        self.assertEqual(employee.name, 'Laura Gómez')
        self.assertFalse(employee.emergency_contact_ids)

    def test_employee_entry(self):
        """Alternate entry: everything is written at once on the employee and its contract."""
        # The localization does not create a contract without the identification number
        partner = self.env['res.partner'].create({'name': 'Laura Gómez', 'vat': '1099888777'})
        employee = self.env['hr.employee'].create({'partner_id': partner.id})
        contract = self.env['hr.contract'].create({
            'name': 'Contrato', 'employee_id': employee.id, 'wage': 2000000, 'date_start': '2026-12-01',
            'resource_calendar_id': self.company.resource_calendar_id.id})
        action = employee.action_ai_onboarding()
        dossier = self.env['hr.ai.onboarding'].browse(action['res_id'])
        self.env['hr.ai.onboarding.document'].create([
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'hv.pdf', 'doc_type': 'cv'},
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'cedula.pdf', 'doc_type': 'id'},
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'eps.pdf', 'doc_type': 'eps'},
            {'onboarding_id': dossier.id, 'file': PDF, 'file_name': 'banco.pdf', 'doc_type': 'bank'},
        ])
        bank = self.env['res.bank'].create({'name': 'Banco Prueba Vinculación'})
        answer = self._answer()
        answer['fields'] += [_field('bank_name', 'Banco Prueba Vinculación', 4), _field('bank_account_number', '245-123456-78', 4)]
        self._extract(dossier, answer)
        dossier.action_approve()
        self.assertEqual(employee.bank_account_id.acc_number, '24512345678')
        self.assertEqual(employee.bank_account_id.bank_id, bank)
        self.assertIn(employee.bank_account_id, employee.bank_account_ids)
        self.assertEqual(dossier.state, 'applied')
        self.assertEqual(partner.name, 'LAURA MARCELA GOMEZ RUIZ')
        self.assertEqual(employee.birthday, date(1995, 4, 12))
        self.assertEqual(contract.eps_id, self.eps)
        self.assertEqual(dossier.contract_id, contract)

    def test_stage_setting(self):
        stages = self.env['hr.recruitment.stage'].search([], order='sequence')
        self.company.hr_ai_onboarding_stage_id = stages[-1]
        self.applicant.stage_id = stages[0]
        self.assertFalse(self.applicant.ai_onboarding_available)
        with self.assertRaises(UserError):
            self.applicant.action_ai_onboarding()
        self.applicant.stage_id = stages[-1]
        self.assertTrue(self.applicant.ai_onboarding_available)

    def test_document_type_correction(self):
        dossier = self._dossier()
        form = Form(dossier)
        with form.document_ids.edit(1) as document:
            document.doc_type = 'migration'
        form.save()
        self.assertTrue(dossier.document_ids[1].type_manual)
        self._extract(dossier)
        self.assertEqual(dossier.document_ids[1].doc_type, 'migration', 'The type set by the user is kept')

    def test_default_identification_type(self):
        """Without a proposed type the number is written as a citizenship card (never as a NIT)."""
        answer = self._answer()
        answer['fields'] = [item for item in answer['fields'] if item['key'] != 'identification_type']
        dossier = self._dossier()
        self._extract(dossier, answer)
        dossier.action_approve()
        self.assertEqual(self.applicant.partner_id.vat, '1099888777')
        self.assertEqual(self.applicant.partner_id.l10n_latam_identification_type_id,
                         self.env['hr.ai.onboarding.line']._identification_type('CC'))
