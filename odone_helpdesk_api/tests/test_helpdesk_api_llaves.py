# -*- coding: utf-8 -*-

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import file_open


@tagged('post_install', '-at_install')
class TestHelpdeskApiLlaves(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dev = new_test_user(
            cls.env, login='hd_llave_dev', name='Dev Llave',
            groups='base.group_user,helpdesk.group_helpdesk_user')
        cls.config = cls.env['helpdesk.api.config'].create({'name': 'Prueba', 'user_id': cls.dev.id})
        cls.team = cls.env['helpdesk.team'].create({'name': 'Soporte llaves'})
        cls.ticket = cls.env['helpdesk.ticket'].create({
            'name': 'No imprime la factura', 'team_id': cls.team.id})
        cls.env.flush_all()

    def _get(self, key, ticket_id=None):
        return self.url_open(
            f'/api/v1/helpdesk/tickets/{ticket_id or self.ticket.id}', headers={'X-API-Key': key})

    def test_la_llave_se_genera_sola(self):
        otra = self.env['helpdesk.api.config'].create({'name': 'Otra'})
        self.assertGreaterEqual(len(self.config.api_key), 32)
        self.assertNotEqual(self.config.api_key, otra.api_key)
        # Al duplicar no se copia la llave: la copia estrena una propia.
        self.assertNotEqual(self.config.copy().api_key, self.config.api_key)

    def test_los_datos_del_modulo_no_traen_llaves(self):
        # En una base ya instalada el registro por defecto conserva la llave
        # que tenía (es noupdate) hasta que se rota con el botón; lo que se
        # garantiza aquí es que el módulo no vuelve a sembrar ninguna.
        with file_open('odone_helpdesk_api/data/api_key_data.xml') as datos:
            self.assertNotIn('name="api_key"', datos.read())

    def test_generar_llave_invalida_la_anterior(self):
        anterior = self.config.api_key
        self.assertEqual(self._get(anterior).status_code, 200)
        accion = self.config.action_generar_llave()
        self.assertEqual(accion['target'], 'new')
        self.assertEqual(accion['res_id'], self.config.id)
        self.assertNotEqual(self.config.api_key, anterior)
        self.env.flush_all()
        self.assertEqual(self._get(anterior).status_code, 401)
        self.assertEqual(self._get(self.config.api_key).status_code, 200)

    def test_llave_inactiva_no_entra(self):
        self.config.active = False
        self.env.flush_all()
        self.assertEqual(self._get(self.config.api_key).status_code, 401)

    def test_registra_las_peticiones(self):
        Log = self.env['helpdesk.api.log']
        self.assertEqual(self._get(self.config.api_key).status_code, 200)
        self.assertEqual(self._get('llave-que-no-existe-9876').status_code, 401)
        self.assertEqual(self._get(self.config.api_key, ticket_id=999999999).status_code, 404)
        self.env.invalidate_all()

        ok = Log.search([('config_id', '=', self.config.id), ('codigo', '=', 200)])
        self.assertEqual(len(ok), 1)
        self.assertEqual(ok.resultado, 'ok')
        self.assertEqual(ok.user_id, self.dev)
        self.assertEqual(ok.ticket_id, self.ticket)
        self.assertTrue(ok.llave_valida)
        self.assertFalse(ok.llave_sufijo)
        self.assertEqual(ok.metodo, 'GET')

        rechazada = Log.search([('codigo', '=', 401), ('llave_sufijo', '=', '9876')])
        self.assertEqual(len(rechazada), 1)
        self.assertEqual(rechazada.resultado, 'rechazada')
        self.assertFalse(rechazada.config_id)
        self.assertFalse(rechazada.llave_valida)
        # De una llave desconocida nunca se guarda el valor completo.
        self.assertFalse(Log.search([('detalle', 'ilike', 'llave-que-no-existe')]))

        perdido = Log.search([('config_id', '=', self.config.id), ('codigo', '=', 404)])
        self.assertEqual(perdido.ticket_ref, 999999999)
        self.assertFalse(perdido.ticket_id)
        self.assertEqual(self.config.log_count, 2)

    def test_limpia_el_registro_viejo(self):
        Log = self.env['helpdesk.api.log']
        viejo = Log.create({'ruta': '/viejo', 'fecha': '2020-01-01 00:00:00'})
        nuevo = Log.create({'ruta': '/nuevo'})
        Log._limpiar_registros()
        self.assertFalse(viejo.exists())
        self.assertTrue(nuevo.exists())

    def test_enviar_por_correo(self):
        with self.assertRaises(UserError):
            self.config.action_enviar_correo()  # el usuario no tiene empleado
        self.env['hr.employee'].create({
            'name': 'Dev Llave', 'user_id': self.dev.id, 'work_email': 'dev.llave@example.com'})
        accion = self.config.action_enviar_correo()
        self.assertEqual(accion['tag'], 'display_notification')
        self.assertEqual(self.config.ultimo_envio_a, 'dev.llave@example.com')
        self.assertTrue(self.config.ultimo_envio)
        sin_usuario = self.env['helpdesk.api.config'].create({'name': 'Sin usuario'})
        with self.assertRaises(UserError):
            sin_usuario.action_enviar_correo()

    def test_solo_el_grupo_administra_las_llaves(self):
        admin_sin_grupo = new_test_user(
            self.env, login='hd_llave_sys', name='Sistema',
            groups='base.group_user,base.group_system,helpdesk.group_helpdesk_manager')
        with self.assertRaises(AccessError):
            self.env['helpdesk.api.config'].with_user(admin_sin_grupo).search([])
        admin_sin_grupo.group_ids = [(4, self.env.ref('odone_helpdesk_api.group_helpdesk_api_admin').id)]
        self.assertIn(self.config, self.env['helpdesk.api.config'].with_user(admin_sin_grupo).search([]))
