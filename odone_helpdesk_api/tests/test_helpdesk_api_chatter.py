# -*- coding: utf-8 -*-

import base64
import json

from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHelpdeskApiChatter(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dev = new_test_user(
            cls.env, login='hd_api_dev', name='Dev API',
            groups='base.group_user,helpdesk.group_helpdesk_user')
        cls.companero = new_test_user(
            cls.env, login='hd_api_otro', name='Compañero',
            groups='base.group_user,helpdesk.group_helpdesk_user')
        cls.config = cls.env['helpdesk.api.config'].create({
            'name': 'Prueba', 'api_key': 'llave-con-usuario', 'user_id': cls.dev.id})
        cls.config_sin_usuario = cls.env['helpdesk.api.config'].create({
            'name': 'Sin usuario', 'api_key': 'llave-sin-usuario'})
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Prueba', 'email': 'cliente@example.com'})
        cls.team = cls.env['helpdesk.team'].create({'name': 'Soporte API'})
        cls.ticket = cls.env['helpdesk.ticket'].create({
            'name': 'No calcula la prima',
            'team_id': cls.team.id,
            'partner_id': cls.cliente.id,
            'description': '<p>La prima de junio sale en cero</p>',
        })
        cls.ticket.message_post(
            body='<p>Adjunto la nómina de junio</p>', author_id=cls.cliente.id,
            message_type='comment', subtype_xmlid='mail.mt_comment')
        captura = cls.env['ir.attachment'].create({
            'name': 'captura.png', 'datas': base64.b64encode(b'png'), 'mimetype': 'image/png',
            'res_model': 'helpdesk.ticket', 'res_id': cls.ticket.id,
        })
        cls.ticket.message_post(
            body='<p>Lo reproduje en pruebas</p>', message_type='comment',
            subtype_xmlid='mail.mt_note', attachment_ids=[captura.id])
        cls.env.flush_all()

    def _get(self, path, key='llave-con-usuario'):
        return self.url_open(path, headers={'X-API-Key': key})

    def _post(self, payload, key='llave-con-usuario'):
        return self.url_open(
            f'/api/v1/helpdesk/tickets/{self.ticket.id}/messages',
            data=json.dumps(payload),
            headers={'X-API-Key': key, 'Content-Type': 'application/json'})

    def _messages(self, **params):
        query = '&'.join(f'{k}={v}' for k, v in params.items())
        resp = self._get(f'/api/v1/helpdesk/tickets/{self.ticket.id}/messages?{query}')
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_lee_el_chatter(self):
        data = self._messages()
        self.assertEqual(data['ticket']['name'], 'No calcula la prima')
        def find(fragment):
            found = [m for m in data['messages'] if fragment in m['body_text']]
            self.assertTrue(found, f'{fragment!r} no está en {[m["body_text"] for m in data["messages"]]}')
            return found[0]

        cliente = find('Adjunto la nómina de junio')
        self.assertEqual(cliente['kind'], 'comentario')
        self.assertFalse(cliente['author']['internal_user'])
        self.assertFalse(cliente['via_api'])
        nota = find('Lo reproduje en pruebas')
        self.assertEqual(nota['kind'], 'nota')
        self.assertTrue(nota['internal'])
        self.assertEqual(nota['attachments'][0]['name'], 'captura.png')

    def test_since_filtra(self):
        data = self._messages(since='2999-01-01T00:00:00Z')
        self.assertEqual(data['count'], 0)
        resp = self._get(f'/api/v1/helpdesk/tickets/{self.ticket.id}/messages?since=ayer')
        self.assertEqual(resp.status_code, 400)

    def test_llaves(self):
        resp = self._get(f'/api/v1/helpdesk/tickets/{self.ticket.id}/messages', key='mala')
        self.assertEqual(resp.status_code, 401)
        resp = self._get(f'/api/v1/helpdesk/tickets/{self.ticket.id}/messages', key='llave-sin-usuario')
        self.assertEqual(resp.status_code, 403)
        # Lo que ya existía sigue funcionando sin usuario.
        resp = self._get(f'/api/v1/helpdesk/tickets/{self.ticket.id}', key='llave-sin-usuario')
        self.assertEqual(resp.status_code, 200)
        resp = self._get('/api/v1/helpdesk/tickets/999999999/messages')
        self.assertEqual(resp.status_code, 404)

    def test_publica_nota_marcada(self):
        resp = self._post({'body': '<p>Revisado: falta el tope</p>'})
        self.assertEqual(resp.status_code, 201, resp.text)
        message = self.env['mail.message'].browse(resp.json()['message_id'])
        self.assertTrue(message.helpdesk_api_posted)
        self.assertEqual(message.author_id, self.dev.partner_id)
        self.assertEqual(message.subtype_id, self.env.ref('mail.mt_note'))
        publicado = [m for m in self._messages()['messages'] if m['id'] == message.id][0]
        self.assertTrue(publicado['via_api'])
        self.assertTrue(publicado['internal'])

    def test_publica_respuesta_con_mencion_y_adjunto(self):
        resp = self._post({
            'body': '<p>{{mention:%s}} ya quedó corregido</p>' % self.companero.id,
            'internal': False,
            'mention_user_ids': [self.companero.id],
            'attachments': [{'name': 'soporte.txt', 'datas': base64.b64encode(b'ok').decode(),
                             'mimetype': 'text/plain'}],
        })
        self.assertEqual(resp.status_code, 201, resp.text)
        message = self.env['mail.message'].browse(resp.json()['message_id'])
        self.assertEqual(message.subtype_id, self.env.ref('mail.mt_comment'))
        self.assertIn(self.companero.partner_id, message.partner_ids)
        self.assertIn('@Compañero', message.body)
        self.assertEqual(message.attachment_ids.name, 'soporte.txt')

    def test_publicar_valida(self):
        self.assertEqual(self._post({'body': '<p> </p>'}).status_code, 400)
        self.assertEqual(self._post({'body': '<p>x</p>', 'mention_user_ids': [999999999]}).status_code, 400)
        self.assertEqual(self._post({'body': '<p>x</p>'}, key='llave-sin-usuario').status_code, 403)
