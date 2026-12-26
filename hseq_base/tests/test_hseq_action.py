import base64
from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHseqAction(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Las reglas que tenga la base no deben interferir con las pruebas
        cls.env['hseq.rule'].search([]).active = False
        cls.manager = new_test_user(cls.env, login='hseq_manager', groups='hseq_base.group_hseq_manager')
        cls.responsible = new_test_user(cls.env, login='hseq_resp', groups='hseq_base.group_hseq_user')
        cls.verifier = new_test_user(cls.env, login='hseq_verif', groups='hseq_base.group_hseq_user')
        cls.other = new_test_user(cls.env, login='hseq_other', groups='hseq_base.group_hseq_user')
        cls.supervisor = new_test_user(cls.env, login='hseq_sup', groups='hseq_base.group_hseq_supervisor')
        cls.center = cls.env['hseq.work.center'].create({
            'name': 'Sede Norte', 'supervisor_ids': [(4, cls.supervisor.id)]})
        cls.action = cls.env['hseq.action'].with_user(cls.manager).create({
            'name': 'Señalizar ruta de evacuación',
            'responsible_id': cls.responsible.id,
            'verifier_id': cls.verifier.id,
            'work_center_id': cls.center.id,
            'date_original': date(2026, 12, 1),
        })

    def _attach(self, action):
        self.env['ir.attachment'].create({
            'name': 'foto.png', 'res_model': action._name, 'res_id': action.id,
            'datas': base64.b64encode(b'evidencia'),
        })

    def test_reference_per_company(self):
        self.assertTrue(self.action.reference.startswith('ACC/'))
        sequence = self.env['ir.sequence'].search([
            ('code', '=', 'hseq.action'), ('company_id', '=', self.env.company.id)])
        self.assertEqual(len(sequence), 1)

    def test_verifier_distinct(self):
        with self.assertRaises(ValidationError):
            self.action.verifier_id = self.responsible

    @freeze_time('2026-11-20')
    def test_full_flow(self):
        action = self.action.with_user(self.responsible)
        action.action_open()
        self.assertEqual(action.state, 'open')
        self.assertEqual(action.date_deadline, date(2026, 12, 1))
        action.action_start()
        # Sin evidencia no pasa a verificación
        with self.assertRaises(UserError):
            action.action_submit()
        self._attach(action)
        action.action_submit()
        self.assertEqual(action.state, 'to_verify')
        # El responsable no verifica su propia acción
        with self.assertRaises(UserError):
            action.action_verify_effective()
        # Un tercero que no es el verificador tampoco
        with self.assertRaises(UserError):
            self.action.with_user(self.other).action_verify_effective()
        self.action.with_user(self.verifier).action_verify_effective()
        self.assertEqual(self.action.state, 'closed')
        self.assertTrue(self.action.closed_on_time)
        self.assertTrue(self.action.hseq_locked)
        self.assertEqual(len(self.action.hseq_hash), 64)
        # Cerrada: bloqueada para editar y borrar
        with self.assertRaises(UserError):
            self.action.with_user(self.manager).name = 'Otro nombre'
        with self.assertRaises(UserError):
            self.action.with_user(self.manager).unlink()
        # La huella se verifica
        result = self.action.action_hseq_check_integrity()
        self.assertEqual(result['params']['type'], 'success')
        # Se puede anular con motivo, solo el líder
        self.action.with_user(self.manager).cancel_reason = 'Registrada por error'
        with self.assertRaises(UserError):
            self.action.with_user(self.verifier).action_cancel()
        self.action.with_user(self.manager).action_cancel()
        self.assertEqual(self.action.state, 'cancelled')

    def test_not_effective_reopens(self):
        self.action.action_open()
        self._attach(self.action)
        self.action.action_submit()
        action = self.action.with_user(self.verifier)
        with self.assertRaises(UserError):
            action.action_verify_not_effective()
        action.verification_notes = 'La señal se cayó a la semana'
        action.action_verify_not_effective()
        self.assertEqual(self.action.state, 'in_progress')
        self.assertEqual(self.action.reopen_count, 1)
        self.assertEqual(self.action.effectiveness, 'not_effective')
        self.assertFalse(self.action.hseq_locked)

    def test_reschedule(self):
        self.action.action_open()
        with self.assertRaises(UserError):
            self.action.date_original = date(2027, 1, 1)
        reschedule = self.env['hseq.action.reschedule'].with_user(self.responsible).create({
            'action_id': self.action.id, 'date_to': date(2026, 12, 15), 'reason': 'Proveedor sin stock'})
        self.assertEqual(reschedule.date_from, date(2026, 12, 1))
        # Una sola pendiente a la vez
        with self.assertRaises(ValidationError):
            self.env['hseq.action.reschedule'].create({
                'action_id': self.action.id, 'date_to': date(2026, 12, 20), 'reason': 'Otra'})
        # Solo el líder aprueba
        with self.assertRaises(UserError):
            reschedule.with_user(self.responsible).action_approve()
        reschedule.with_user(self.manager).action_approve()
        self.assertEqual(self.action.date_deadline, date(2026, 12, 15))
        self.assertEqual(self.action.date_original, date(2026, 12, 1))
        # Ejecutada después de la fecha original: no cuenta como a tiempo
        self._attach(self.action)
        self.action.action_submit()
        self.action.date_done = date(2026, 12, 10)
        self.action.with_user(self.verifier).action_verify_effective()
        self.assertFalse(self.action.closed_on_time)

    def test_overdue_search(self):
        self.action.action_open()
        self.action.date_deadline = date(2020, 1, 1)
        self.assertTrue(self.action.is_overdue)
        overdue = self.env['hseq.action'].search([('is_overdue', '=', True)])
        self.assertIn(self.action, overdue)
        not_overdue = self.env['hseq.action'].search([('is_overdue', '=', False)])
        self.assertNotIn(self.action, not_overdue)

    def test_record_rules(self):
        Action = self.env['hseq.action']
        self.assertTrue(Action.with_user(self.responsible).search([('id', '=', self.action.id)]))
        self.assertTrue(Action.with_user(self.supervisor).search([('id', '=', self.action.id)]))
        self.assertFalse(Action.with_user(self.other).search([('id', '=', self.action.id)]))
        with self.assertRaises(AccessError):
            self.action.with_user(self.other).read(['name'])
