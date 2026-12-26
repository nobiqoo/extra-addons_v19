# -*- coding: utf-8 -*-
import base64
import json
from datetime import date
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.ai.utils import llm_providers
from odoo.addons.ai.utils.llm_api_service import LLMApiService

from ..utils import ai_compatible, rut_parser

PDF = base64.b64encode(b'%PDF-1.4 rut de prueba').decode()


def company_values(**changes):
    values = rut_parser.empty_result()
    values.update({
        'nit': '900123456', 'dv': '8', 'taxpayer_type': 'company',
        'company_name': 'TEXTILES DE PRUEBA SAS', 'acronym': 'TDP',
        'country_code': '169', 'state_code': '05', 'state_name': 'Antioquia',
        'city_code': '001', 'city_name': 'Medellín', 'street': 'CL 10   43   21 OF 301',
        'email': 'facturas@prueba.com.co', 'zip': '050021', 'phone1': '6044440000', 'phone2': '3001234567',
        'ciiu_main': '1392', 'ciiu_secondary': '4641', 'ciiu_others': [],
        'responsibilities': ['05', '13', '15', '48'], 'pdf_date': date.today().isoformat(),
    })
    values.update(changes)
    return values


def person_values(**changes):
    values = rut_parser.empty_result()
    values.update({
        'nit': '52000001', 'dv': '7', 'taxpayer_type': 'person', 'id_type_code': '13', 'id_number': '52000001',
        'lastname1': 'PÉREZ', 'lastname2': 'DE LA HOZ', 'name1': 'MARÍA', 'name2': 'JOSÉ',
        'country_code': '169', 'state_code': '05', 'city_code': '001', 'city_name': 'Medellín',
        'street': 'CR 7   12   30', 'ciiu_main': '1392', 'responsibilities': ['05', '49'],
        'pdf_date': date.today().isoformat(),
    })
    values.update(changes)
    return values


class RutCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        co = cls.env.ref('base.co')
        state = cls.env['res.country.state'].search([('country_id', '=', co.id), ('name', 'ilike', 'Antioquia')], limit=1)
        cls.city = cls.env['res.city'].search([('dian_code', '=', '05001')], limit=1) or cls.env['res.city'].create(
            {'name': 'Medellín', 'country_id': co.id, 'state_id': state.id, 'dian_code': '05001'})
        Ciiu = cls.env['res.partner.classification']
        cls.ciiu_main = Ciiu.search([('code', '=', '1392')], limit=1) or Ciiu.create(
            {'code': '1392', 'name': 'Confección de artículos textiles', 'company_id': cls.company.id})
        cls.ciiu_other = Ciiu.search([('code', '=', '4641')], limit=1) or Ciiu.create(
            {'code': '4641', 'name': 'Comercio al por mayor de textiles', 'company_id': cls.company.id})
        TypeCode = cls.env['dian.type_code']

        def obligation(code):
            return TypeCode.search([('type', '=', 'obligation'), ('dian_code', '=', code)], limit=1) or TypeCode.create(
                {'dian_code': code, 'name': code, 'type': 'obligation', 'is_required_dian': True})
        cls.o13, cls.o15, cls.o47, cls.r99 = (obligation(code) for code in ('O-13', 'O-15', 'O-47', 'R-99-PN'))
        cls.iva = cls.env['dian.tax.type'].search([('dian_code', '=', '01')], limit=1)
        cls.no_iva = cls.env['dian.tax.type'].search([('dian_code', '=', 'ZZ')], limit=1)
        Position = cls.env['account.fiscal.position']
        # The data of the database does not take part: only the positions and partners of the test
        Position.search([('company_id', '=', cls.company.id)]).active = False
        cls.env['rut.dian.taxpayer'].search([]).active = False
        cls.env['res.partner'].with_context(active_test=False).search(
            [('vat', 'in', ('900123456', '900123456-8', '9001234568', '52000001'))]).vat = False

        def position(name, scheme=None, obligations=None, **extra):
            return Position.create(dict({
                'name': name, 'company_id': cls.company.id,
                'dian_tax_scheme_id': scheme and scheme.id,
                'dian_obligation_type_ids': [(6, 0, obligations.ids if obligations else [])]}, **extra))
        # The positions of IPM (active ones), with their DIAN data
        cls.p_vat = position('RESPONSABLE DE IVA', cls.iva, cls.r99)
        cls.p_no_vat = position('NO RESPONSABLE DE IVA NO DECLARANTE', cls.no_iva, cls.r99)
        cls.p_no_vat_filer = position('NO RESPONSABLE DE IVA DECLARANTE', cls.no_iva, cls.r99)
        cls.p_big_self = position('GRAN CONTRIBUYENTE AUTORETENEDOR', cls.iva, cls.o13 | cls.o15)
        cls.p_big = position('GRAN CONTRIBUYENTE', cls.iva, cls.o13)
        cls.p_simple = position('REGIMEN SIMPLE DE TRIBUTACION', cls.iva, cls.o47)
        # Only taxes in its name: never chosen by the assistant
        cls.p_taxes = position('IVA+RETENCION 11+ICA BTA 8,66 - VENTA')

    def _read(self, values, **wizard_values):
        wizard = self.env['rut.partner.wizard'].create(dict(
            {'rut_file': PDF, 'rut_filename': 'rut.pdf', 'is_customer': True}, **wizard_values))
        with patch.object(rut_parser, 'parse_pdf', return_value=(values, 'texto del RUT')):
            wizard.action_read()
        return wizard



@tagged('post_install', '-at_install')
class TestRutPartnerWizard(RutCase):

    def test_create_company(self):
        wizard = self._read(company_values())
        self.assertEqual(wizard.state, 'review')
        self.assertFalse(wizard.ai_used, 'a complete digital PDF is read without AI')
        self.assertFalse(wizard.blocking, wizard.check_html)
        self.assertEqual(wizard.fiscal_position_id, self.p_big_self,
                         'gran contribuyente (13) and autorretenedor (15) in the RUT')
        action = wizard.action_create_partner()
        partner = self.env['res.partner'].browse(action['res_id'])
        self.assertEqual(partner.name, 'TEXTILES DE PRUEBA SAS')
        self.assertTrue(partner.is_company)
        self.assertEqual(partner.vat, '900123456')
        self.assertEqual(partner.l10n_co_verification_code, '8')
        self.assertEqual(partner.l10n_latam_identification_type_id.dian_code, '31')
        self.assertEqual(partner.city_id, self.city)
        self.assertEqual(partner.street, 'CL 10 # 43 - 21 OF 301')
        self.assertEqual(partner.phone, '+57 6044440000')
        self.assertEqual(partner.edi_email, 'facturas@prueba.com.co')
        self.assertEqual(partner.dian_commercial_name, 'TDP')
        self.assertEqual(partner.classification_id, self.ciiu_main)
        self.assertEqual(partner.classifications_ids, self.ciiu_other)
        self.assertEqual(partner.dian_obligation_type_ids, self.o13 | self.o15)
        self.assertEqual(partner.dian_tax_scheme_id, self.iva)
        self.assertEqual(partner.dian_fiscal_regimen, '48')
        self.assertEqual(partner.property_account_position_id, self.p_big_self)
        self.assertEqual(partner.customer_rank, 1)
        self.assertEqual(partner.rut_date, date.today())
        self.assertTrue(self.env['ir.attachment'].search_count(
            [('res_model', '=', 'res.partner'), ('res_id', '=', partner.id), ('name', 'like', 'RUT 900123456')]))
        self.assertIn('Texto del PDF, sin IA', partner.message_ids[0].body)

    def test_wrong_dv_blocks(self):
        wizard = self._read(company_values(dv='7'))
        self.assertTrue(wizard.blocking)
        self.assertIn('El DV calculado para 900123456 es 8', wizard.check_html)
        with self.assertRaises(UserError):
            wizard.action_create_partner()
        wizard.dv = '8'
        self.assertFalse(wizard.blocking, 'once corrected the partner can be created')

    def test_company_nit_has_nine_digits(self):
        wizard = self._read(company_values(nit='90012345', dv='6'))
        self.assertTrue(wizard.blocking)
        self.assertEqual(wizard._check_field('vat')[0], 'red')
        # The user corrects the NIT and the DV that the review shows
        wizard.write({'vat': '900123456', 'dv': '8'})
        self.assertFalse(wizard.blocking, wizard.check_html)
        partner = self.env['res.partner'].browse(wizard.action_create_partner()['res_id'])
        self.assertEqual((partner.vat, partner.l10n_co_verification_code), ('900123456', '8'))

    def test_nit_with_its_dv_from_the_ai(self):
        wizard = self._read(company_values(nit='9001234568', dv='8'))
        self.assertEqual((wizard.vat, wizard.dv), ('900123456', '8'))

    def test_short_nit_is_not_the_same_partner(self):
        partner = self.env['res.partner'].create({'name': 'TEXTILES', 'is_company': True, 'vat': '900123456'})
        wizard = self._read(company_values(nit='90012345', dv='6'), mode='update', partner_id=partner.id)
        self.assertEqual(wizard._check_field('vat')[0], 'red')
        with self.assertRaises(UserError):
            wizard.action_apply_changes()
        self.assertEqual(partner.vat, '900123456')

    def test_nit_cut_by_the_format_is_repaired(self):
        """A partner with the last digit of the NIT as its DV is found and corrected with its RUT."""
        partner = self.env['res.partner'].create({
            'name': 'TEXTILES', 'is_company': True, 'country_id': self.env.ref('base.co').id, 'vat': '90012345-6'})
        wizard = self._read(company_values())
        self.assertEqual((wizard.mode, wizard.partner_id), ('update', partner))
        wizard.action_apply_changes()
        self.assertEqual((partner.vat, partner.l10n_co_verification_code), ('900123456', '8'))

    def test_format_keeps_the_nit(self):
        vat, _country = self.env['res.partner']._run_vat_checks(
            self.env.ref('base.co'), '860014918', validation=False)
        self.assertEqual(vat, '860014918')

    def test_existing_nit_updates(self):
        partner = self.env['res.partner'].create({
            'name': 'TEXTILES DE PRUEBA', 'is_company': True, 'vat': '900123456-8',
            'street': 'Dirección vieja', 'email': 'viejo@prueba.com.co'})
        wizard = self._read(company_values())
        self.assertEqual(wizard.mode, 'update', 'the NIT exists: the wizard never creates a second partner')
        self.assertEqual(wizard.partner_id, partner)
        lines = {line.field_name: line for line in wizard.line_ids}
        self.assertNotIn('company_type', lines, 'same value with another label is not a difference')
        self.assertEqual(lines['street'].current_value, 'Dirección vieja')
        self.assertEqual(lines['street'].new_value, 'CL 10 # 43 - 21 OF 301')
        wizard.line_ids.apply = False
        lines['street'].apply = True
        wizard.action_apply_changes()
        self.assertEqual(partner.street, 'CL 10 # 43 - 21 OF 301')
        self.assertEqual(partner.email, 'viejo@prueba.com.co', 'fields not marked are not touched')
        self.assertEqual(partner.name, 'TEXTILES DE PRUEBA')
        self.assertIn('Dirección vieja', partner.message_ids[0].body, 'the previous value stays in the chatter')

    def test_create_person(self):
        wizard = self._read(person_values())
        self.assertEqual(wizard.company_type, 'person')
        self.assertEqual(wizard.fiscal_position_id, self.p_no_vat_filer,
                         'no responsable de IVA (49) that files income tax (05)')
        self.assertFalse(wizard.blocking, wizard.check_html)
        partner = self.env['res.partner'].browse(wizard.action_create_partner()['res_id'])
        self.assertFalse(partner.is_company)
        self.assertEqual(partner.l10n_latam_identification_type_id.dian_code, '13')
        self.assertEqual(partner.vat, '52000001')
        self.assertEqual((partner.lastname1, partner.lastname2, partner.name1, partner.name2),
                         ('PÉREZ', 'DE LA HOZ', 'MARÍA', 'JOSÉ'))
        self.assertEqual(partner.name, 'MARÍA JOSÉ PÉREZ DE LA HOZ')
        self.assertEqual(partner.dian_obligation_type_ids, self.r99)
        self.assertEqual(partner.dian_fiscal_regimen, '49')
        self.assertEqual(partner.dian_tax_scheme_id, self.no_iva)

    def test_scan_read_by_ai(self):
        self.env['ir.config_parameter'].sudo().set_param('ai.anthropic_key', 'llave-de-prueba')
        answer = company_values(ciiu_others=[])
        calls = []

        def request(service, **kwargs):
            calls.append(kwargs)
            return [json.dumps(answer)]
        with patch.object(LLMApiService, '_request_llm_silent', autospec=True, side_effect=request):
            wizard = self.env['rut.partner.wizard'].create(
                {'rut_file': base64.b64encode(b'\x89PNG foto').decode(), 'rut_filename': 'rut.png'})
            wizard.action_read()
        self.assertEqual(calls[0]['files'][0]['mimetype'], 'image/png', 'a photo goes to the AI as an image')
        self.assertTrue(wizard.ai_used)
        self.assertEqual(wizard.ai_provider, 'Anthropic (Claude)')
        self.assertEqual(wizard.vat, '900123456')
        self.assertIn('text-nowrap">IA</td>', wizard.check_html)
        self.assertFalse(wizard.blocking, wizard.check_html)

    def test_digital_pdf_sends_only_text_to_ai(self):
        """The parser left boxes empty: the AI gets the text of the PDF, not the file, and fills only those."""
        self.env['ir.config_parameter'].sudo().set_param('ai.anthropic_key', 'llave-de-prueba')
        calls = []

        def request(service, **kwargs):
            calls.append(kwargs)
            return [json.dumps(company_values(street='CL 99   1   1', ciiu_main='4641'))]
        with patch.object(LLMApiService, '_request_llm_silent', autospec=True, side_effect=request):
            wizard = self._read(company_values(ciiu_main=''))
        self.assertEqual(calls[0]['files'][0]['mimetype'], 'text/plain')
        self.assertEqual(wizard.ciiu_main_id, self.ciiu_other, 'the AI fills what the parser left empty')
        self.assertEqual(wizard.street, 'CL 10 # 43 - 21 OF 301', 'what the parser read is kept')

    def test_ai_without_key(self):
        wizard = self._read(company_values(ciiu_main=''))
        self.assertFalse(wizard.ai_used)
        self.assertIn('no tiene la llave', wizard.ai_error)
        self.assertFalse(wizard.blocking, 'without AI the user goes on with what the parser read')

    def test_old_rut_asks_for_a_new_one(self):
        old = (date.today() - relativedelta(months=13)).isoformat()
        wizard = self._read(company_values(pdf_date=old))
        self.assertIn('más de 12 meses', wizard.check_html)
        partner = self.env['res.partner'].browse(wizard.action_create_partner()['res_id'])
        self.assertEqual(partner.activity_ids.summary, 'Pedir RUT actualizado')

    def _position_for(self, responsibilities, **changes):
        wizard = self._read(company_values(responsibilities=responsibilities, **changes))
        return wizard.fiscal_position_id

    def test_fiscal_position_rules(self):
        self.assertEqual(self._position_for(['05', '07', '48', '52']), self.p_vat,
                         'not gran contribuyente: responsable de IVA')
        self.assertEqual(self._position_for(['05', '13', '48']), self.p_big)
        self.assertEqual(self._position_for(['05', '13', '15', '48']), self.p_big_self)
        self.assertEqual(self._position_for(['05', '15', '48']), self.p_vat,
                         'autorretenedor alone does not change the position')
        self.assertEqual(self._position_for(['05', '47', '48']), self.p_simple, 'régimen simple wins')
        self.assertEqual(self._position_for(['47', '49']), self.p_simple)
        self.assertEqual(self._position_for(['49']), self.p_no_vat, 'no declarante: without responsibility 05')
        self.assertEqual(self._position_for(['05', '49']), self.p_no_vat_filer)

    def test_fiscal_position_by_name(self):
        """Positions without DIAN data are recognized by their name."""
        self.p_big.active = False
        by_name = self.env['account.fiscal.position'].create({'name': 'Gran Contribuyente - ventas', 'company_id': self.company.id})
        self.assertEqual(self._position_for(['05', '13', '48']), by_name)

    def test_fiscal_position_ambiguous(self):
        self.env['account.fiscal.position'].create({
            'name': 'Responsable de IVA (copia)', 'company_id': self.company.id,
            'dian_tax_scheme_id': self.iva.id, 'dian_obligation_type_ids': [(6, 0, self.r99.ids)]})
        wizard = self._read(company_values(responsibilities=['05', '48']))
        self.assertFalse(wizard.fiscal_position_id)
        self.assertTrue(wizard.blocking)
        self.assertIn('Coinciden 2 posiciones fiscales', wizard.check_html)
        self.assertIn('responsable de IVA', wizard.check_html)

    def test_dian_resolution(self):
        """Gran contribuyente and autorretenedor by DIAN resolution, although the RUT does not say it."""
        Taxpayer = self.env['rut.dian.taxpayer']
        Taxpayer.create([
            {'nit': '900.123.456-8', 'name': 'TEXTILES DE PRUEBA SAS', 'kind': 'big', 'resolution': '000123 de 2026'},
            {'nit': '900123456', 'kind': 'self_withholding', 'resolution': '000456 de 2026'},
        ])
        self.assertEqual(Taxpayer.search([('resolution', '=', '000123 de 2026')]).nit, '900123456',
                         'the NIT is kept without dots nor DV')
        wizard = self._read(company_values(responsibilities=['05', '48']))
        self.assertEqual(wizard.obligation_ids, self.o13 | self.o15)
        self.assertEqual(wizard.fiscal_position_id, self.p_big_self)
        self.assertIn('Gran contribuyente por la resolución DIAN 000123 de 2026', wizard.check_html)
        self.assertFalse(wizard.blocking, wizard.check_html)

    def test_dian_resolution_not_listed(self):
        self.env['rut.dian.taxpayer'].create({'nit': '800000000', 'kind': 'big', 'resolution': '000123 de 2026'})
        wizard = self._read(company_values(responsibilities=['05', '13', '48']))
        self.assertEqual(wizard.fiscal_position_id, self.p_big, 'the RUT still counts')
        self.assertIn('no está en la resolución DIAN cargada', wizard.check_html)

    def test_complete_what_is_missing(self):
        """City and activity not found: they are pending, the user picks them and the RUT values are shown."""
        wizard = self._read(company_values(city_code='999', city_name='Pueblo Inexistente', ciiu_main='0000'))
        self.assertIn(',city_id,', wizard.pending_fields)
        self.assertIn(',ciiu_main_id,', wizard.pending_fields)
        self.assertTrue(wizard.blocking, 'without city the partner cannot be created')
        extras = {extra.label: extra.value for extra in wizard.extra_ids}
        self.assertEqual(extras['Ciudad no encontrada (casilla 40)'], 'Pueblo Inexistente (05999)')
        self.assertEqual(extras['CIIU principal no encontrado (casilla 46)'], '0000')
        wizard.write({'city_id': self.city.id, 'ciiu_main_id': self.ciiu_main.id})
        self.assertNotIn(',city_id,', wizard.pending_fields or '')
        self.assertFalse(wizard.blocking, wizard.check_html)

    def test_value_without_field_saved_where_the_user_chooses(self):
        wizard = self._read(company_values(phone2='3001234567'))
        extra = wizard.extra_ids.filtered(lambda e: e.label.startswith('Teléfono 2'))
        self.assertEqual(extra.value, '+57 3001234567')
        self.assertIn('ref', dict(extra._fields['target']._description_selection(self.env)))
        extra.target = 'ref'
        partner = self.env['res.partner'].browse(wizard.action_create_partner()['res_id'])
        self.assertEqual(partner.ref, '+57 3001234567')

    def test_complete_existing_contact_only_empty(self):
        """Contact already created: chosen in the same assistant, only its empty fields are filled."""
        partner = self.env['res.partner'].create({
            'name': 'TEXTILES DE PRUEBA', 'is_company': True, 'vat': '900123456', 'street': 'Dirección propia'})
        wizard = self.env['rut.partner.wizard'].with_context(
            active_model='res.partner', active_id=partner.id).create({'rut_file': PDF, 'rut_filename': 'rut.pdf'})
        self.assertEqual((wizard.mode, wizard.partner_id), ('update', partner), 'opened from the contact')
        wizard.only_empty = True
        with patch.object(rut_parser, 'parse_pdf', return_value=(company_values(), 'texto')):
            wizard.action_read()
        lines = {line.field_name: line for line in wizard.line_ids}
        self.assertFalse(lines['street'].apply, 'the contact already has an address: it is not touched')
        self.assertTrue(lines['email'].apply)
        wizard.action_apply_changes()
        self.assertEqual(partner.street, 'Dirección propia')
        self.assertEqual(partner.email, 'facturas@prueba.com.co')
        self.assertEqual(partner.property_account_position_id, self.p_big_self)

    def test_use_attached_rut(self):
        partner = self.env['res.partner'].create({'name': 'TEXTILES DE PRUEBA', 'is_company': True, 'vat': '900123456'})
        self.env['ir.attachment'].create({'name': 'RUT TEXTILES 2025.pdf', 'datas': PDF, 'mimetype': 'application/pdf',
                                          'res_model': 'res.partner', 'res_id': partner.id})
        wizard = self.env['rut.partner.wizard'].create({'mode': 'update', 'partner_id': partner.id})
        self.assertTrue(wizard.has_attached_rut)
        with patch.object(rut_parser, 'parse_pdf', return_value=(company_values(), 'texto')):
            wizard.action_use_attached_rut()
        self.assertEqual(wizard.state, 'review')
        self.assertEqual(wizard.rut_filename, 'RUT TEXTILES 2025.pdf')

    def _google_model(self):
        google = next(p for p in llm_providers.PROVIDERS if p.name == 'google')
        return google.llms[0][0]

    def test_gemini_through_odoo_agent(self):
        """Same assistant, other provider: only the model of the agent changes."""
        self.env['ir.config_parameter'].sudo().set_param('ai.google_key', 'llave-de-prueba')
        agent = self.env.ref('odone_partner_rut_ai.ai_agent_partner_rut')
        agent.llm_model = self._google_model()
        self.company.rut_ai_agent_id = agent
        providers = []

        def request(service, **kwargs):
            providers.append(service.provider)
            return ['```json\n%s\n```' % json.dumps(company_values())]
        with patch.object(LLMApiService, '_request_llm_silent', autospec=True, side_effect=request):
            wizard = self.env['rut.partner.wizard'].create(
                {'rut_file': base64.b64encode(b'\x89PNG foto').decode(), 'rut_filename': 'rut.png'})
            wizard.action_read()
        self.assertEqual(providers, ['google'])
        self.assertEqual(wizard.ai_provider, 'Google (Gemini)')
        self.assertEqual(wizard.vat, '900123456', 'the JSON is read also when the model wraps it in fences')


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self._data, self.text = status, data, json.dumps(data)

    def json(self):
        return self._data


@tagged('post_install', '-at_install')
class TestRutCompatibleProvider(RutCase):
    """Any provider with an OpenAI compatible API: DeepSeek, Mistral, Groq, OpenRouter, Ollama..."""

    def _configure(self, provider, url, model, key='llave-de-prueba'):
        self.company.sudo().write({'rut_ai_connection': 'compatible', 'rut_ai_provider': provider,
                                   'rut_ai_base_url': url, 'rut_ai_model': model, 'rut_ai_api_key': key})

    def test_compatible_reads_photo(self):
        self._configure('deepseek', 'https://api.deepseek.com/v1/', 'deepseek-chat')
        calls = []

        def post(url, **kwargs):
            calls.append((url, kwargs['json'], kwargs['headers']))
            return FakeResponse(200, {'choices': [{'message': {'content': json.dumps(company_values())}}],
                                      'usage': {'prompt_tokens': 900, 'completion_tokens': 300}})
        with patch.object(ai_compatible.requests, 'post', side_effect=post):
            wizard = self.env['rut.partner.wizard'].create(
                {'rut_file': base64.b64encode(b'\x89PNG foto').decode(), 'rut_filename': 'rut.png'})
            wizard.action_read()
        url, body, headers = calls[0]
        self.assertEqual(url, 'https://api.deepseek.com/v1/chat/completions')
        self.assertEqual(headers['Authorization'], 'Bearer llave-de-prueba')
        self.assertEqual(body['model'], 'deepseek-chat')
        self.assertEqual(body['response_format']['type'], 'json_schema')
        self.assertTrue(body['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/png;base64,'))
        self.assertEqual((wizard.ai_provider, wizard.ai_model, wizard.ai_tokens), ('DeepSeek', 'deepseek-chat', 1200))
        self.assertEqual(wizard.vat, '900123456')
        self.assertFalse(wizard.blocking, wizard.check_html)

    def test_compatible_without_json_schema(self):
        """A provider that rejects the JSON schema gets JSON mode, and the answer is read the same."""
        self._configure('mistral', 'https://api.mistral.ai/v1', 'mistral-small-latest')
        formats = []

        def post(url, **kwargs):
            formats.append((kwargs['json'].get('response_format') or {}).get('type'))
            if formats[-1] == 'json_schema':
                return FakeResponse(400, {'error': 'response_format json_schema not supported'})
            return FakeResponse(200, {'choices': [{'message': {'content': 'Aquí está: ' + json.dumps(company_values())}}]})
        with patch.object(ai_compatible.requests, 'post', side_effect=post):
            wizard = self._read(company_values(ciiu_main=''))
        self.assertEqual(formats, ['json_schema', 'json_object'])
        self.assertTrue(wizard.ai_used)
        self.assertEqual(wizard.ciiu_main_id, self.ciiu_main)

    def test_compatible_error_does_not_stop_the_user(self):
        self._configure('groq', 'https://api.groq.com/openai/v1', 'modelo-x')
        with patch.object(ai_compatible.requests, 'post', return_value=FakeResponse(401, {'error': 'invalid api key'})):
            wizard = self._read(company_values(ciiu_main=''))
        self.assertIn('401', wizard.ai_error)
        self.assertEqual(wizard.state, 'review', 'the user goes on with what the parser read')

    def test_connection_button(self):
        self._configure('ollama', 'http://localhost:11434/v1', 'llama3.2-vision', key=False)
        with patch.object(ai_compatible.requests, 'post', return_value=FakeResponse(
                200, {'choices': [{'message': {'content': '{"ok": true}'}}]})) as post:
            action = self.company.action_rut_ai_test()
        self.assertEqual(action['params']['type'], 'success')
        self.assertNotIn('Authorization', post.call_args.kwargs['headers'], 'Ollama has no key')


@tagged('post_install', '-at_install')
class TestRutAccountingMenus(TransactionCase):

    def test_customer_and_vendor_menus(self):
        """Accounting › Customers / Vendors open the assistant with the partner already marked."""
        for xmlid, parent, field in (
                ('menu_rut_partner_wizard_customer', 'account.menu_finance_receivables', 'is_customer'),
                ('menu_rut_partner_wizard_supplier', 'account.menu_finance_payables', 'is_supplier')):
            menu = self.env.ref(f'odone_partner_rut_ai.{xmlid}')
            self.assertEqual(menu.parent_id, self.env.ref(parent))
            context = safe_eval(menu.action.context)
            wizard = self.env['rut.partner.wizard'].with_context(**context).create({})
            self.assertTrue(wizard[field])
            self.assertEqual(wizard.mode, 'create')
