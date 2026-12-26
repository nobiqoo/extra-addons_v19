# -*- coding: utf-8 -*-
import base64
import json
from datetime import date
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo.tests import tagged

from odoo.addons.ai.utils.llm_api_service import LLMApiService
from ..utils import rut_parser
from .test_rut_partner_wizard import PDF, RutCase, company_values


@tagged('post_install', '-at_install')
class TestRutUpdate(RutCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = cls.env['documents.document'].create({'name': 'RUT de terceros', 'type': 'folder'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'TEXTILES DE PRUEBA', 'is_company': True, 'vat': '900123456-8',
            'street': 'Dirección vieja', 'property_account_position_id': cls.p_vat.id,
        })

    def _document(self, name='rut.pdf', data=PDF, folder=None):
        return self.env['documents.document'].create(
            {'name': name, 'datas': data, 'folder_id': (folder or self.folder).id})

    def _run(self, values, documents=None):
        documents = documents or self._document()
        action = documents.action_rut_update_partners()
        batch = self.env['rut.update.batch'].browse(action['res_id'])
        with patch.object(rut_parser, 'parse_pdf', return_value=(values, 'texto del RUT')):
            batch.action_process_now()
        return batch

    def test_contact_data_applied_and_tax_data_to_review(self):
        batch = self._run(company_values())
        line = batch.line_ids
        self.assertEqual(line.partner_id, self.partner)
        self.assertEqual(line.state, 'review', line.message)
        # Contact data: applied with the previous value in the chatter
        self.assertEqual(self.partner.street, 'CL 10 # 43 - 21 OF 301')
        self.assertEqual(self.partner.email, 'facturas@prueba.com.co')
        self.assertEqual(self.partner.name, 'TEXTILES DE PRUEBA SAS')
        self.assertEqual(self.partner.city_id, self.city)
        body = ''.join(self.partner.message_ids.mapped('body'))
        self.assertIn('Dirección vieja', body)
        self.assertIn('Pendiente de revisión', body)
        self.assertIn('Carga masiva desde Documentos', body)
        # Tax data: never applied alone
        self.assertEqual(self.partner.property_account_position_id, self.p_vat)
        self.assertFalse(self.partner.dian_obligation_type_ids & (self.o13 | self.o15))
        self.assertIn('Posición fiscal', line.review_html)
        self.assertEqual(line.document_id.partner_id, self.partner, 'the document is linked to its partner')
        self.assertEqual((batch.count_review, batch.state), (1, 'done'))

    def test_review_in_the_assistant(self):
        batch = self._run(company_values())
        line = batch.line_ids
        with patch.object(rut_parser, 'parse_pdf', return_value=(company_values(), 'texto del RUT')):
            action = line.action_open_wizard()
        wizard = self.env['rut.partner.wizard'].browse(action['res_id']).with_context(action['context'])
        self.assertEqual(set(wizard.line_ids.mapped('field_name')) & {'street', 'email'}, set(),
                         'what was applied is no longer a difference')
        self.assertIn('fiscal_position_id', wizard.line_ids.mapped('field_name'))
        wizard.action_apply_changes()
        self.assertEqual(self.partner.property_account_position_id, self.p_big_self)
        self.assertEqual(line.state, 'reviewed')

    def test_nit_not_found_creates_nothing(self):
        count = self.env['res.partner'].search_count([])
        batch = self._run(company_values(nit='900999999', dv='0'))
        self.assertEqual(batch.line_ids.state, 'not_found')
        self.assertEqual(self.env['res.partner'].search_count([]), count)

    def test_older_rut_is_not_applied(self):
        self.partner.rut_date = date.today()
        old = (date.today() - relativedelta(months=2)).isoformat()
        batch = self._run(company_values(pdf_date=old))
        self.assertEqual(batch.line_ids.state, 'review')
        self.assertIn('no se aplicó', batch.line_ids.message)
        self.assertEqual(self.partner.street, 'Dirección vieja')

    def test_partner_up_to_date(self):
        self.partner.vat = False
        wizard = self._read(company_values())
        partner = self.env['res.partner'].browse(wizard.action_create_partner()['res_id'])
        batch = self._run(company_values())
        self.assertEqual(batch.line_ids.partner_id, partner)
        self.assertEqual(batch.line_ids.state, 'no_changes', batch.line_ids.review_html)

    def test_wrong_dv_is_an_error(self):
        batch = self._run(company_values(dv='7'))
        self.assertEqual(batch.line_ids.state, 'error')
        self.assertEqual(self.partner.street, 'Dirección vieja')

    def test_ai_over_existing_value_to_review(self):
        self.env['ir.config_parameter'].sudo().set_param('ai.anthropic_key', 'llave-de-prueba')
        photo = base64.b64encode(b'\x89PNG foto').decode()
        documents = self._document('rut.png', photo)
        with patch.object(LLMApiService, '_request_llm_silent', autospec=True,
                          return_value=[json.dumps(company_values(ciiu_others=[]))]):
            batch = self._run(company_values(), documents)
        line = batch.line_ids
        self.assertTrue(line.ai_used)
        self.assertEqual(self.partner.street, 'Dirección vieja', 'the AI does not overwrite an existing value alone')
        self.assertEqual(self.partner.email, 'facturas@prueba.com.co', 'but it fills an empty one')
        self.assertIn('Leído por la IA', line.review_html)

    def test_folder_of_the_company_processes_alone(self):
        self.env.company.rut_documents_folder_id = self.folder
        document = self._document()
        line = self.env['rut.update.line'].search([('document_id', '=', document.id)])
        self.assertEqual(line.state, 'pending')
        with patch.object(rut_parser, 'parse_pdf', return_value=(company_values(), 'texto del RUT')):
            self.env['rut.update.batch']._cron_process()
        self.assertEqual(line.state, 'review')
        self.assertEqual(self.partner.street, 'CL 10 # 43 - 21 OF 301')
        other = self.env['documents.document'].create({'name': 'Otra', 'type': 'folder'})
        self.assertFalse(self.env['rut.update.line'].search([('document_id', '=', self._document(folder=other).id)]))
