# -*- coding: utf-8 -*-

from datetime import date, datetime

from freezegun import freeze_time

from odoo.tests import common, tagged


class CapacityWeekCommon(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True, no_reset_password=True))
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Horario 40 h',
            'tz': 'America/Bogota',
        })
        cls.accounting = cls.env.ref('project_odone.project_process_accounting')
        cls.inventory = cls.env.ref('project_odone.project_process_inventory')
        cls.boss_user = cls.env['res.users'].create({'name': 'Jefe Consultoría', 'login': 'jefe_cap'})
        cls.boss = cls.env['hr.employee'].create({'name': 'Jefe Consultoría', 'user_id': cls.boss_user.id})
        cls.user = cls.env['res.users'].create({'name': 'Consultora Ana', 'login': 'ana_cap'})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Consultora Ana',
            'user_id': cls.user.id,
            'parent_id': cls.boss.id,
            'resource_calendar_id': cls.calendar.id,
            'tz': 'America/Bogota',
            'process_id': cls.accounting.id,
        })
        cls.project = cls.env['project.project'].create({'name': 'Proyecto Quad'})
        cls.Week = cls.env['project.capacity.week']

    def _slot(self, percentage, employee=None, project=None):
        """Turno del lunes 2 al viernes 6 de noviembre de 2026 (hora Colombia)."""
        return self.env['planning.slot'].create({
            'resource_id': (employee or self.employee).resource_id.id,
            'project_id': (project or self.project).id,
            'start_datetime': datetime(2026, 11, 2, 5, 0),
            'end_datetime': datetime(2026, 11, 7, 4, 59, 59),
            'allocated_percentage': percentage,
        })

    def _timesheet(self, day, hours, employee=None):
        return self.env['account.analytic.line'].create({
            'name': '/',
            'project_id': self.project.id,
            'employee_id': (employee or self.employee).id,
            'date': day,
            'unit_amount': hours,
        })

    def _week(self, week_start=date(2026, 11, 2), employee=None):
        return self.Week._refresh(week_start, week_start, employees=employee or self.employee)


@tagged('post_install', '-at_install')
class TestCapacityWeek(CapacityWeekCommon):

    def test_ca13_holiday_and_planned_hours(self):
        """CA-13: 40 h de capacidad, 8 h de festivo y 28 h planificadas: 87,5 % (28 ÷ 32), Ocupado."""
        self.env['resource.calendar.leaves'].create({
            'name': 'Festivo',
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 11, 2, 5, 0),
            'date_to': datetime(2026, 11, 3, 4, 59, 59),
        })
        # 28 h sobre los 4 días laborables que quedan
        self._slot(87.5)
        week = self._week()
        self.assertEqual(len(week), 1)
        self.assertAlmostEqual(week.capacity, 40, places=2)
        self.assertAlmostEqual(week.absence_hours, 8, places=2)
        self.assertAlmostEqual(week.net_capacity, 32, places=2)
        self.assertAlmostEqual(week.planned_hours, 28, places=2)
        self.assertAlmostEqual(week.free_hours, 4, places=2)
        self.assertAlmostEqual(week.allocation_rate, 87.5, places=2)
        self.assertEqual(week.load_status, 'busy')

    def test_status_thresholds(self):
        self.assertEqual(self.Week._get_status(112.5), 'overloaded')
        self.assertEqual(self.Week._get_status(100), 'busy')
        self.assertEqual(self.Week._get_status(80), 'busy')
        self.assertEqual(self.Week._get_status(79), 'balanced')
        self.assertEqual(self.Week._get_status(40), 'balanced')
        self.assertEqual(self.Week._get_status(39.9), 'available')

    def test_registered_hours_and_projects(self):
        other_project = self.env['project.project'].create({'name': 'Proyecto Argos'})
        self._slot(25)
        self._slot(25, project=other_project)
        self._timesheet(date(2026, 11, 3), 30)
        self._timesheet(date(2026, 11, 6), 6)
        self._timesheet(date(2026, 11, 9), 8)  # otra semana
        week = self._week()
        self.assertAlmostEqual(week.registered_hours, 36, places=2)
        self.assertAlmostEqual(week.utilization_rate, 90, places=2)
        self.assertTrue(week.registration_ok)
        self.assertEqual(week.project_count, 2)
        self.assertEqual(week.manager_user_id, self.boss_user)

    def test_leave_timesheets_are_not_worked_hours(self):
        """Las horas que Odoo registra por festivos y vacaciones no cuentan como horas trabajadas."""
        self.env['resource.calendar.leaves'].create({
            'name': 'Festivo',
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 11, 2, 5, 0),
            'date_to': datetime(2026, 11, 3, 4, 59, 59),
        })
        self._timesheet(date(2026, 11, 4), 8)
        Line = self.env['account.analytic.line']
        if 'global_leave_id' in Line._fields:
            self.assertTrue(Line.search_count([
                ('employee_id', '=', self.employee.id), ('global_leave_id', '!=', False),
            ]), 'Odoo registra horas por el festivo')
        week = self._week()
        self.assertAlmostEqual(week.net_capacity, 32, places=2)
        self.assertAlmostEqual(week.registered_hours, 8, places=2)

    def test_support_reserve(self):
        self.env.company.planning_support_reserve = 20
        self._slot(50)
        week = self._week()
        self.assertAlmostEqual(week.support_reserve_hours, 8, places=2)
        self.assertAlmostEqual(week.net_capacity, 32, places=2)
        self.assertAlmostEqual(week.allocation_rate, 62.5, places=2)

    def test_refresh_updates_same_row(self):
        week = self._week()
        self.assertEqual(week.load_status, 'available')
        self._slot(112.5)
        again = self._week()
        self.assertEqual(again, week)
        self.assertEqual(week.load_status, 'overloaded')

    def test_ca20_drill_down(self):
        """CA-20: la celda abre los turnos y las horas que la forman."""
        slot = self._slot(50)
        self._timesheet(date(2026, 11, 3), 4)
        week = self._week()
        action = week.action_open_slots()
        self.assertEqual(self.env['planning.slot'].search(action['domain']), slot)
        action = week.action_open_timesheets()
        self.assertEqual(len(self.env['account.analytic.line'].search(action['domain'])), 1)

    def test_heatmap_data(self):
        self._slot(87.5)
        self.Week._refresh(date(2026, 11, 2), date(2026, 11, 15), employees=self.employee)
        data = self.Week.get_heatmap_data(date_from='2026-11-04', weeks=2)
        self.assertEqual([w['key'] for w in data['weeks']], ['2026-11-02', '2026-11-09'])
        row = next(r for r in data['rows'] if r['employee_id'] == self.employee.id)
        self.assertEqual(row['cells']['2026-11-02']['status'], 'busy')
        self.assertEqual(row['cells']['2026-11-02']['rate'], 87.5)
        self.assertEqual(row['cells']['2026-11-09']['status'], 'available')
        filtered = self.Week.get_heatmap_data(date_from='2026-11-02', weeks=1, process_id=self.inventory.id)
        self.assertFalse([r for r in filtered['rows'] if r['employee_id'] == self.employee.id])

    def test_consultant_sees_only_own_weeks(self):
        internal = [(6, 0, [self.env.ref('base.group_user').id])]
        self.user.group_ids = internal
        self.boss_user.group_ids = internal
        other_user = self.env['res.users'].create({'name': 'Luis', 'login': 'luis_cap', 'group_ids': internal})
        other = self.env['hr.employee'].create({
            'name': 'Luis',
            'user_id': other_user.id,
            'resource_calendar_id': self.calendar.id,
            'process_id': self.inventory.id,
        })
        self.Week._refresh(date(2026, 11, 2), date(2026, 11, 2), employees=self.employee | other)
        visible = self.Week.with_user(self.user).search([('week_start', '=', date(2026, 11, 2))])
        self.assertEqual(visible.employee_id, self.employee)
        visible = self.Week.with_user(self.boss_user).search([('week_start', '=', date(2026, 11, 2))])
        self.assertEqual(visible.employee_id, self.employee)


@tagged('post_install', '-at_install')
class TestCapacityAlerts(CapacityWeekCommon):

    def _reminders(self, week):
        return week.activity_ids.filtered(lambda a: 'Registro de horas pendiente' in (a.summary or ''))

    def test_ca18_timesheet_reminder(self):
        """CA-18: sin horas registradas el lunes a las 10:00, el consultor y su jefe reciben una actividad."""
        complete_user = self.env['res.users'].create({'name': 'Cumplido', 'login': 'cumplido_cap'})
        complete = self.env['hr.employee'].create({
            'name': 'Cumplido',
            'user_id': complete_user.id,
            'parent_id': self.boss.id,
            'resource_calendar_id': self.calendar.id,
            'tz': 'America/Bogota',
            'process_id': self.inventory.id,
        })
        self._timesheet(date(2026, 11, 4), 38, employee=complete)
        self._timesheet(date(2026, 11, 4), 10)
        with freeze_time('2026-11-09 15:00:00'):
            self.Week._cron_timesheet_reminder()
        week = self.Week.search([('employee_id', '=', self.employee.id), ('week_start', '=', date(2026, 11, 2))])
        reminders = self._reminders(week)
        self.assertEqual(reminders.user_id, self.user | self.boss_user)
        self.assertIn('10.0 h de 40.0 h', reminders[0].note)
        week_ok = self.Week.search([('employee_id', '=', complete.id), ('week_start', '=', date(2026, 11, 2))])
        self.assertTrue(week_ok.registration_ok)
        self.assertFalse(self._reminders(week_ok))
        # Volver a correr no duplica
        with freeze_time('2026-11-09 16:00:00'):
            self.Week._cron_timesheet_reminder()
        self.assertEqual(len(self._reminders(week)), 2)

    def test_no_reminder_on_vacation_week(self):
        self.env['resource.calendar.leaves'].create({
            'name': 'Vacaciones',
            'calendar_id': self.calendar.id,
            'resource_id': self.employee.resource_id.id,
            'date_from': datetime(2026, 11, 2, 5, 0),
            'date_to': datetime(2026, 11, 7, 4, 59, 59),
        })
        with freeze_time('2026-11-09 15:00:00'):
            rows = self.Week._cron_timesheet_reminder()
        week = rows.filtered(lambda r: r.employee_id == self.employee)
        self.assertEqual(week.net_capacity, 0)
        self.assertFalse(self._reminders(week))

    def test_overload_alert_to_manager(self):
        self._slot(112.5)
        with freeze_time('2026-10-28 15:00:00'):
            self.Week._cron_refresh()
        week = self.Week.search([('employee_id', '=', self.employee.id), ('week_start', '=', date(2026, 11, 2))])
        alerts = week.activity_ids.filtered(lambda a: 'Sobrecarga' in (a.summary or ''))
        self.assertEqual(alerts.user_id, self.boss_user)

    def test_delayed_phase_alert(self):
        manager = self.env['res.users'].create({'name': 'Gerente', 'login': 'gerente_cap'})
        project = self.env['project.project'].create({'name': 'Implementación', 'user_id': manager.id})
        phase = self.env['project.task'].create({
            'name': 'Fase prueba',
            'project_id': project.id,
            'is_phase': True,
            'project_phase_id': self.env['project.project.stage'].create({'name': 'Fase prueba alerta'}).id,
            'planned_date_begin': datetime(2026, 11, 2, 13, 0),
            'date_deadline': datetime(2026, 11, 6, 22, 0),
        })
        with freeze_time('2026-11-04 15:00:00'):
            phase.invalidate_recordset(['phase_state'])
            self.env['project.task']._cron_update_phase_state()
        with freeze_time('2026-11-09 15:00:00'):
            self.env['project.task']._cron_update_phase_state()
            self.env['project.task']._cron_update_phase_state()
        self.assertEqual(phase.phase_state, 'delayed')
        alerts = phase.activity_ids.filtered(lambda a: 'Fase retrasada' in (a.summary or ''))
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts.user_id, manager)


@tagged('post_install', '-at_install')
class TestCapacityHeatmapUi(common.HttpCase):

    def test_heatmap_renders(self):
        calendar = self.env['resource.calendar'].create({'name': 'Horario UI', 'tz': 'America/Bogota'})
        employee = self.env['hr.employee'].create({
            'name': 'Consultor Mapa',
            'resource_calendar_id': calendar.id,
            'tz': 'America/Bogota',
            'process_id': self.env.ref('project_odone.project_process_accounting').id,
        })
        today = date.today()
        self.env['project.capacity.week']._refresh(today, today, employees=employee)
        code = """
            const deadline = Date.now() + 20000;
            const check = () => {
                const cells = document.querySelectorAll('.o_capacity_heatmap td.o_heatmap_cell');
                const names = [...document.querySelectorAll('.o_capacity_heatmap tbody td:first-child')].map(td => td.textContent);
                if (cells.length && names.includes('Consultor Mapa')) {
                    console.log('test successful');
                } else if (Date.now() > deadline) {
                    console.error('heatmap not rendered');
                } else {
                    setTimeout(check, 250);
                }
            };
            check();
        """
        self.browser_js('/web#action=project_odone.action_project_capacity_heatmap', code, login='admin', timeout=60)
