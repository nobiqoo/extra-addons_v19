# -*- coding: utf-8 -*-

import base64
import json

from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestTaskApiChatter(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dev = new_test_user(
            cls.env, login='api_dev', name='Dev API',
            groups='base.group_user,project.group_project_user')
        cls.config = cls.env['task.api.config'].create({'name': 'Prueba', 'user_id': cls.dev.id})
        cls.config_sin_usuario = cls.env['task.api.config'].create({'name': 'Sin usuario'})
        cls.stage_dev = cls.env['project.task.type'].create({'name': 'En desarrollo', 'sequence': 1})
        cls.stage_back = cls.env['project.task.type'].create({'name': 'Devuelto', 'sequence': 2})
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Prueba', 'email': 'cliente@example.com'})
        cls.project = cls.env['project.project'].create({
            'name': 'Proyecto API',
            'partner_id': cls.cliente.id,
            'type_ids': [(6, 0, (cls.stage_dev | cls.stage_back).ids)],
        })
        cls.task = cls.env['project.task'].create({
            'name': 'Reporte de ventas',
            'project_id': cls.project.id,
            'stage_id': cls.stage_dev.id,
            'description': '<p>Agregar columna de descuento</p>',
        })
        cls._flush_tracking()

        cls.task.message_post(
            body='<p>El reporte sale en blanco cuando hay descuento</p>',
            author_id=cls.cliente.id, message_type='comment', subtype_xmlid='mail.mt_comment')
        captura = cls.env['ir.attachment'].create({
            'name': 'captura.png', 'datas': base64.b64encode(b'png'), 'mimetype': 'image/png',
            'res_model': 'project.task', 'res_id': cls.task.id,
        })
        cls.task.message_post(
            body='<p>Lo reproduje: falla con descuento del 100%</p>',
            message_type='comment', subtype_xmlid='mail.mt_note', attachment_ids=[captura.id])
        cls.task.write({'stage_id': cls.stage_back.id})
        cls._flush_tracking()

    @classmethod
    def _flush_tracking(cls):
        cls.env.flush_all()
        cls.env.cr.precommit.run()

    def _get(self, path, key=None):
        headers = {'X-API-Key': self.config.api_key if key is None else key}
        return self.url_open(path, headers=headers)

    # ------------------------------------------------------------------ #

    def test_messages_chatter_completo(self):
        response = self._get(f'/api/v1/tasks/{self.task.id}/messages')
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data['task']['stage']['name'], 'Devuelto')

        comentario = next(m for m in data['messages'] if m['kind'] == 'comentario')
        self.assertEqual(comentario['author']['name'], 'Cliente Prueba')
        self.assertFalse(comentario['author']['internal_user'])
        self.assertFalse(comentario['internal'])
        self.assertIn('sale en blanco', comentario['body_text'])

        nota = next(m for m in data['messages'] if m['kind'] == 'nota')
        self.assertTrue(nota['internal'])
        self.assertEqual([a['name'] for a in nota['attachments']], ['captura.png'])

        # Del más antiguo al más reciente: la devolución va después de los comentarios.
        fechas = [(m['date'], m['id']) for m in data['messages']]
        self.assertEqual(fechas, sorted(fechas))
        self.assertEqual(data['stage_history'][-1]['to'], 'Devuelto')
        self.assertEqual(data['stage_history'][-1]['to_id'], self.stage_back.id)
        self.assertEqual(data['stage_history'][-1]['from'], 'En desarrollo')

    def test_messages_since_y_errores(self):
        response = self._get(f'/api/v1/tasks/{self.task.id}/messages?since=2999-01-01T00:00:00Z')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['messages'], [])

        self.assertEqual(self._get(f'/api/v1/tasks/{self.task.id}/messages?since=ayer').status_code, 400)
        self.assertEqual(self._get(f'/api/v1/tasks/{self.task.id}/messages', key='mala').status_code, 401)
        self.assertEqual(self._get(f'/api/v1/tasks/{self.task.id}/messages',
                                   key=self.config_sin_usuario.api_key).status_code, 403)
        self.assertEqual(self._get('/api/v1/tasks/999999999/messages').status_code, 404)

    def test_post_sigue_funcionando(self):
        """GET y POST comparten la ruta /messages."""
        response = self.url_open(
            f'/api/v1/tasks/{self.task.id}/messages',
            data=json.dumps({'body': '<p>Corregido</p>'}),
            headers={'X-API-Key': self.config.api_key, 'Content-Type': 'application/json'})
        self.assertEqual(response.status_code, 201, response.text)

    def test_returned(self):
        response = self._get('/api/v1/tasks/returned')
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        eventos = [e for e in data['events'] if e['task_id'] == self.task.id]
        self.assertEqual(len(eventos), 1)
        self.assertEqual(eventos[0]['from_stage'], 'En desarrollo')
        self.assertEqual(eventos[0]['to_stage'], 'Devuelto')
        self.assertTrue(eventos[0]['still_returned'])
        self.assertEqual(eventos[0]['task']['name'], 'Reporte de ventas')

        # Ya la sacaron de la etapa: sigue el evento, pero no "still_returned".
        self.task.write({'stage_id': self.stage_dev.id})
        self._flush_tracking()
        evento = next(e for e in self._get('/api/v1/tasks/returned').json()['events']
                      if e['task_id'] == self.task.id)
        self.assertFalse(evento['still_returned'])

        futuro = self._get('/api/v1/tasks/returned?since=2999-01-01T00:00:00Z').json()
        self.assertEqual(futuro['events'], [])
        self.assertEqual(self._get('/api/v1/tasks/returned?stage=NoExiste').status_code, 404)
        self.assertEqual(self._get('/api/v1/tasks/returned',
                                   key=self.config_sin_usuario.api_key).status_code, 403)
