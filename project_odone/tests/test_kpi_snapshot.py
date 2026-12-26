# -*- coding: utf-8 -*-

from datetime import date, datetime

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import common, tagged


class SnapshotCommon(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True, no_reset_password=True))
        cls.env.company.project_auto_phases = False
        cls.calendar = cls.env['resource.calendar'].create({'name': 'Horario 40 h', 'tz': 'America/Bogota'})
        cls.quality = cls.env.ref('project_odone.project_process_quality')
        cls.boss_user = cls.env['res.users'].create({'name': 'Jefe', 'login': 'jefe_snap', 'email': 'jefe@example.com'})
        cls.boss = cls.env['hr.employee'].create({'name': 'Jefe', 'user_id': cls.boss_user.id})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Consultora Calidad',
            'parent_id': cls.boss.id,
            'resource_calendar_id': cls.calendar.id,
            'tz': 'America/Bogota',
            'process_id': cls.quality.id,
        })
        cls.manager = cls.env['res.users'].create({'name': 'Gerente', 'login': 'gerente_snap', 'email': 'gerente@example.com'})
        cls.customer = cls.env['res.partner'].create({'name': 'Cliente Snap'})
        cls.project = cls.env['project.project'].create({
            'name': 'Implementación Snap',
            'partner_id': cls.customer.id,
            'user_id': cls.manager.id,
            'phase_tracking': True,
        })
        cls.stage = cls.env['project.project.stage'].create({'name': 'Fase snapshot'})
        cls.phase = cls.env['project.task'].create({
            'name': 'Configuración',
            'project_id': cls.project.id,
            'is_phase': True,
            'project_phase_id': cls.stage.id,
            'planned_date_begin': datetime(2026, 10, 26, 13, 0),
            'date_deadline': datetime(2026, 11, 4, 22, 0),
            'allocated_hours': 100,
        })
        cls.Snapshot = cls.env['project.kpi.snapshot']

    def _slot(self, percentage, **vals):
        return self.env['planning.slot'].create({
            'resource_id': self.employee.resource_id.id,
            'project_id': self.project.id,
            'task_id': self.phase.id,
            'start_datetime': datetime(2026, 11, 2, 5, 0),
            'end_datetime': datetime(2026, 11, 7, 4, 59, 59),
            'allocated_percentage': percentage,
            **vals,
        })

    def _timesheet(self, hours, day=date(2026, 11, 3)):
        return self.env['account.analytic.line'].create({
            'name': '/',
            'project_id': self.project.id,
            'task_id': self.phase.id,
            'employee_id': self.employee.id,
            'date': day,
            'unit_amount': hours,
        })

    def _take(self):
        with freeze_time('2026-11-06 23:00:00'):
            return self.Snapshot._cron_take_snapshot()



@tagged('post_install', '-at_install')
class TestKpiSnapshot(SnapshotCommon):

    def test_ca19_snapshot_is_frozen(self):
        """CA-19: queda un registro por consultor y por proyecto que no cambia si luego se editan horas pasadas."""
        self._slot(75)
        line = self._timesheet(30)
        self.project._create_baseline('Inicial')
        snapshots = self._take()
        consultant = snapshots.filtered(lambda s: s.employee_id == self.employee)
        project = snapshots.filtered(lambda s: s.project_id == self.project)
        self.assertEqual(len(consultant), 1)
        self.assertEqual(len(project), 1)
        self.assertEqual(consultant.week_start, date(2026, 11, 2))
        self.assertAlmostEqual(consultant.allocation_rate, 75, places=1)
        self.assertAlmostEqual(consultant.registered_hours, 30, places=1)
        self.assertAlmostEqual(consultant.billability_rate, 75, places=1)
        self.assertAlmostEqual(consultant.plan_compliance_rate, 100, places=1)
        self.assertEqual(consultant.manager_user_id, self.boss_user)
        self.assertEqual(project.delayed_phase_count, 1)
        self.assertAlmostEqual(project.estimation_deviation, 0.3, places=2)
        # Se editan horas pasadas y se vuelve a correr: la foto no cambia ni se duplica
        line.unit_amount = 40
        again = self._take()
        self.assertFalse(again.filtered(lambda s: s.employee_id == self.employee))
        self.assertAlmostEqual(consultant.registered_hours, 30, places=1)
        with self.assertRaises(UserError):
            consultant.write({'registered_hours': 40})

    def test_gap_by_specialty(self):
        role = self.env['planning.role'].create({'name': 'Calidad', 'process_id': self.quality.id})
        # Turno abierto (sin consultor) de 120 h para Calidad
        self.env['planning.slot'].create({
            'role_id': role.id,
            'project_id': self.project.id,
            'start_datetime': datetime(2026, 11, 9, 13, 0),
            'end_datetime': datetime(2026, 11, 9, 17, 0),
            'allocated_hours': 120,
        })
        snapshots = self._take()
        gap = snapshots.filtered(lambda s: s.snapshot_type == 'process' and s.process_id == self.quality)
        self.assertAlmostEqual(gap.demand_hours, 120, places=1)
        # Consultora libre: 12 semanas × 40 h
        self.assertAlmostEqual(gap.free_hours, 480, places=1)
        self.assertAlmostEqual(gap.gap_hours, 120 - 480, places=1)

    # La sesión es del 4 de noviembre: se fija «hoy» antes, porque el puente no crea eventos de sesiones pasadas
    @freeze_time('2026-11-01 12:00:00')
    def test_reschedule_rate(self):
        user = self.env['res.users'].create({'name': 'Consultora', 'login': 'cons_snap', 'email': 'c@example.com'})
        self.env['ir.config_parameter'].sudo().set_param('project_odone.calendar_bridge', True)
        self.employee.user_id = user
        # El puente no crea eventos de sesiones ya terminadas: la sesión debe ser futura
        with freeze_time('2026-11-01 12:00:00'):
            slot = self._slot(10, send_to_calendar=True, state='published',
                              start_datetime=datetime(2026, 11, 4, 13, 0), end_datetime=datetime(2026, 11, 4, 17, 0))
            self.assertTrue(slot.calendar_event_id)
            slot.end_datetime = datetime(2026, 11, 4, 16, 0)
        self.assertEqual(slot.reschedule_count, 1)
        snapshots = self._take()
        project = snapshots.filtered(lambda s: s.project_id == self.project)
        self.assertAlmostEqual(project.reschedule_rate, 100, places=1)

    def test_weekly_summary_mail(self):
        gerencia = self.env['res.users'].create({'name': 'Gerente General', 'login': 'gg_snap', 'email': 'gg@example.com'})
        self.env.company.pmo_summary_user_ids = gerencia
        self._slot(112.5)
        self._take()
        with freeze_time('2026-11-09 12:00:00'):
            mails = self.Snapshot._cron_weekly_summary()
        by_email = {mail.email_to: mail for mail in mails}
        general = next(m for e, m in by_email.items() if 'gg@example.com' in e)
        self.assertIn('Implementación Snap', general.body_html)
        self.assertIn('fases retrasadas', general.body_html)
        self.assertIn('Consultora Calidad', general.body_html)
        self.assertIn('sobrecarga', general.body_html)
        self.assertIn('/web#action=', general.body_html)
        manager = next(m for e, m in by_email.items() if 'gerente@example.com' in e)
        self.assertIn('Implementación Snap', manager.body_html)
        self.assertNotIn('Consultora Calidad', manager.body_html)
        boss = next(m for e, m in by_email.items() if 'jefe@example.com' in e)
        self.assertIn('Consultora Calidad', boss.body_html)
        self.assertNotIn('Implementación Snap', boss.body_html)


@tagged('post_install', '-at_install')
class TestAssignmentState(SnapshotCommon):

    def test_assignment_state_follows_phase(self):
        slot = self._slot(25)
        with freeze_time('2026-11-03 15:00:00'):
            self.phase.date_deadline = datetime(2026, 11, 20, 22, 0)
            self.assertEqual(self.phase.phase_state, 'in_progress')
            self.assertEqual(slot.assignment_state, 'active')
            self.phase.state = '1_done'
            self.assertEqual(slot.assignment_state, 'finished')
        # La fase se crea con la fecha congelada: su estado se calcula al crearla
        with freeze_time('2026-11-03 15:00:00'):
            other = self.env['project.task'].create({
                'name': 'Capacitación',
                'project_id': self.project.id,
                'is_phase': True,
                'project_phase_id': self.env['project.project.stage'].create({'name': 'Capacitación snap'}).id,
                'planned_date_begin': datetime(2026, 12, 1, 13, 0),
                'date_deadline': datetime(2026, 12, 10, 22, 0),
            })
            later = self._slot(25, task_id=other.id)
            self.assertEqual(later.assignment_state, 'planned')

    def test_assignment_state_without_phase(self):
        with freeze_time('2026-11-03 15:00:00'):
            slot = self._slot(25, task_id=False)
            self.assertEqual(slot.assignment_state, 'active')
        with freeze_time('2026-11-10 15:00:00'):
            self.env['planning.slot']._cron_update_assignment_state()
            self.assertEqual(slot.assignment_state, 'finished')

    def test_planned_vs_real(self):
        self._slot(100)
        self._timesheet(20)
        self.phase.invalidate_recordset(['planned_slot_hours', 'planned_real_ratio', 'phase_effective_hours'])
        self.assertAlmostEqual(self.phase.planned_slot_hours, 40, places=1)
        self.assertAlmostEqual(self.phase.planned_real_ratio, 0.5, places=2)
