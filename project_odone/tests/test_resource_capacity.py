# -*- coding: utf-8 -*-

from datetime import date, datetime

from odoo.tests import Form, common, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestResourceCapacity(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Los consultores que ya existan en la base no deben entrar al ranking de las pruebas
        cls.env['hr.employee'].search([
            '|', ('process_id', '!=', False), ('secondary_process_ids', '!=', False),
        ]).active = False
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Horario 40 h',
            'tz': 'America/Bogota',
        })
        cls.accounting = cls.env.ref('project_odone.project_process_accounting')
        cls.payroll = cls.env.ref('project_odone.project_process_payroll')
        cls.hr = cls.env.ref('project_odone.project_process_hr')
        cls.inventory = cls.env.ref('project_odone.project_process_inventory')
        cls.project = cls.env['project.project'].create({
            'name': 'Implementación Cliente',
        })
        cls.task = cls.env['project.task'].create({
            'name': 'Configuración y Desarrollo',
            'project_id': cls.project.id,
            # 1 al 28 de noviembre de 2026, hora Colombia
            'planned_date_begin': datetime(2026, 11, 1, 13, 0),
            'date_deadline': datetime(2026, 11, 28, 22, 0),
        })

    def _create_consultant(self, name, process, secondary=None, seniority='2', hourly_cost=0.0, user=None):
        return self.env['hr.employee'].create({
            'name': name,
            'resource_calendar_id': self.calendar.id,
            'tz': 'America/Bogota',
            'process_id': process.id,
            'secondary_process_ids': [(6, 0, (secondary or self.env['project.process']).ids)],
            'seniority': seniority,
            'hourly_cost': hourly_cost,
            'user_id': user.id if user else False,
        })

    def _create_week_slot(self, employee, percentage, project=None):
        """Turno del lunes 2 al viernes 6 de noviembre de 2026 (hora Colombia)."""
        return self.env['planning.slot'].create({
            'resource_id': employee.resource_id.id,
            'project_id': (project or self.project).id,
            'start_datetime': datetime(2026, 11, 2, 5, 0),
            'end_datetime': datetime(2026, 11, 7, 4, 59, 59),
            'allocated_percentage': percentage,
        })

    def _availability(self, process, date_from, date_to, required_hours=0.0, project=None):
        wizard = self.env['project.resource.availability.wizard'].create({
            'project_id': project.id if project else False,
            'process_id': process.id,
            'date_from': date_from,
            'date_to': date_to,
            'required_hours': required_hours,
        })
        wizard.action_compute()
        return wizard

    def test_weekly_hours(self):
        employee = self._create_consultant('Consultor', self.accounting)
        self.assertEqual(employee._get_planning_weekly_hours(), 40)

    def test_ca01_secondary_specialty_matches(self):
        """CA-01: un consultor de Contabilidad con Nómina como secundaria coincide al buscar Nómina."""
        consultant = self._create_consultant('Contador', self.accounting, self.payroll | self.hr)
        other = self._create_consultant('Inventarios', self.inventory)
        wizard = self._availability(self.payroll, date(2026, 11, 2), date(2026, 11, 6))
        lines = {line.employee_id: line for line in wizard.line_ids}
        self.assertTrue(lines[consultant].specialty_match)
        self.assertFalse(lines[other].specialty_match)
        self.assertEqual(lines[other].viability, 'no_match')

    def test_ca03_assign_without_limit(self):
        """CA-03: 5 consultores a 10 h/semana del 1 al 28 de noviembre crean 5 turnos ligados a la fase."""
        employees = self.env['hr.employee']
        for index in range(5):
            employees |= self._create_consultant('Consultor %s' % index, self.accounting)
        wizard = self.env['project.task.assign.wizard'].create({
            'task_id': self.task.id,
            'employee_ids': [(6, 0, employees.ids)],
            'hours_per_week': 10,
        })
        self.assertEqual(wizard.date_from, date(2026, 11, 1))
        self.assertEqual(wizard.date_to, date(2026, 11, 28))
        wizard.action_assign()
        slots = self.task.planning_slot_ids
        self.assertEqual(len(slots), 5)
        self.assertEqual(self.task.planning_slot_count, 5)
        self.assertEqual(slots.resource_id, employees.resource_id)
        self.assertEqual(slots.project_id, self.project)
        for slot in slots:
            self.assertAlmostEqual(slot.allocated_percentage, 25)
            # 4 semanas laborales completas x 10 h
            self.assertAlmostEqual(slot.allocated_hours, 40, places=2)

    def test_assign_as_project_manager_without_hr(self):
        """Un gerente de proyecto sin permisos de RR. HH. asigna consultores desde el formulario."""
        employee = self._create_consultant('Sin RRHH', self.accounting)
        manager = new_test_user(self.env, login='pm_without_hr', groups='project.group_project_manager,planning.group_planning_manager')
        form = Form(self.env['project.task.assign.wizard'].with_user(manager).with_context(default_task_id=self.task.id))
        form.employee_ids.add(self.env['hr.employee.public'].with_user(manager).browse(employee.id))
        form.hours_per_week = 10
        form.save().action_assign()
        self.assertEqual(self.task.planning_slot_ids.resource_id, employee.resource_id)

    def test_ca04_overload_warning_allows_confirm(self):
        """CA-04: 35 h ya asignadas + 10 h más advierte 112,5 % y permite confirmar."""
        employee = self._create_consultant('Ocupado', self.accounting)
        existing = self._create_week_slot(employee, 87.5)
        self.assertAlmostEqual(existing.allocated_hours, 35, places=2)
        wizard = self.env['project.task.assign.wizard'].create({
            'task_id': self.task.id,
            'employee_ids': [(6, 0, employee.ids)],
            'hours_per_week': 10,
            'date_from': date(2026, 11, 2),
            'date_to': date(2026, 11, 6),
        })
        wizard.action_assign()
        self.assertEqual(wizard.state, 'warning')
        self.assertFalse(self.task.planning_slot_ids)
        self.assertEqual(len(wizard.overload_line_ids), 1)
        overload = wizard.overload_line_ids
        self.assertEqual(overload.week_start, date(2026, 11, 2))
        self.assertAlmostEqual(overload.occupied, 35, places=2)
        self.assertAlmostEqual(overload.new_hours, 10, places=2)
        self.assertAlmostEqual(overload.utilization, 112.5, places=2)
        # Confirmar de todas formas
        wizard.action_assign()
        self.assertEqual(len(self.task.planning_slot_ids), 1)

    def test_ca04_slot_overload_warning(self):
        employee = self._create_consultant('Ocupado', self.accounting)
        self._create_week_slot(employee, 87.5)
        slot = self._create_week_slot(employee, 25)
        self.assertIn('112.5', slot.overload_warning)
        slot.allocated_percentage = 10
        self.assertFalse(slot.overload_warning)

    def test_ca05_ranking_top3(self):
        """CA-05: capacidad, ocupadas, libres, % utilización, disponibilidad y top 3 por score."""
        free = self._create_consultant('Libre', self.inventory)
        half = self._create_consultant('Medio', self.accounting, self.inventory)
        tight = self._create_consultant('Ajustado', self.inventory)
        overloaded = self._create_consultant('Sobrecargado', self.inventory)
        no_match = self._create_consultant('Nómina', self.payroll)
        self._create_week_slot(half, 50)
        self._create_week_slot(tight, 87.5)
        self._create_week_slot(overloaded, 112.5)
        wizard = self._availability(self.inventory, date(2026, 11, 2), date(2026, 11, 6), project=self.project)
        lines = {line.employee_id: line for line in wizard.line_ids}
        self.assertEqual(lines[free].capacity, 40)
        self.assertAlmostEqual(lines[half].occupied, 20, places=2)
        self.assertAlmostEqual(lines[half].free, 20, places=2)
        self.assertAlmostEqual(lines[half].utilization, 50, places=2)
        self.assertEqual(lines[free].availability, 'available')
        self.assertEqual(lines[half].availability, 'available')
        self.assertEqual(lines[tight].availability, 'tight')
        self.assertEqual(lines[overloaded].availability, 'overloaded')
        self.assertEqual(lines[no_match].availability, 'available')
        top = wizard.line_ids.filtered('is_top').sorted('rank')
        self.assertEqual(top.employee_id, free | half | tight)
        self.assertEqual(top.mapped('employee_id.name'), ['Libre', 'Medio', 'Ajustado'])
        self.assertTrue(lines[half].continuity)
        self.assertFalse(lines[free].continuity)

    def test_ca05_score_weights(self):
        """Con peso de continuidad, el consultor que ya trabaja en el proyecto sube en el ranking."""
        free = self._create_consultant('Libre', self.inventory)
        busy = self._create_consultant('Continuidad', self.inventory)
        self._create_week_slot(busy, 25)
        self.env.company.planning_score_continuity_weight = 1000
        wizard = self._availability(self.inventory, date(2026, 11, 2), date(2026, 11, 6), project=self.project)
        ranked = wizard.line_ids.sorted('rank')
        self.assertEqual(ranked[0].employee_id, busy)
        self.assertEqual(ranked[1].employee_id, free)

    def test_ca06_leaves_reduce_capacity(self):
        """CA-06: 5 días de vacaciones aprobadas en la ventana descuentan 40 h."""
        employee = self._create_consultant('Vacaciones', self.accounting)
        capacity = employee._get_planning_capacity(date(2026, 11, 2), date(2026, 11, 27))[employee.id]
        self.assertAlmostEqual(capacity['capacity'], 160, places=2)
        self.env['resource.calendar.leaves'].create({
            'name': 'Vacaciones',
            'calendar_id': self.calendar.id,
            'resource_id': employee.resource_id.id,
            'date_from': datetime(2026, 11, 9, 5, 0),
            'date_to': datetime(2026, 11, 14, 4, 59, 59),
        })
        capacity = employee._get_planning_capacity(date(2026, 11, 2), date(2026, 11, 27))[employee.id]
        self.assertAlmostEqual(capacity['capacity'], 120, places=2)

    def test_ca06_public_holiday_reduces_capacity(self):
        employee = self._create_consultant('Festivo', self.accounting)
        self.env['resource.calendar.leaves'].create({
            'name': 'Festivo',
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 11, 16, 5, 0),
            'date_to': datetime(2026, 11, 17, 4, 59, 59),
        })
        capacity = employee._get_planning_capacity(date(2026, 11, 16), date(2026, 11, 20))[employee.id]
        self.assertAlmostEqual(capacity['capacity'], 32, places=2)

    def test_ca07_simulation_new_project(self):
        """CA-07: simular horas requeridas da utilización resultante y alerta de sobrecarga, sin crear turnos."""
        free = self._create_consultant('Libre', self.accounting)
        busy = self._create_consultant('Ocupado', self.accounting)
        self._create_week_slot(busy, 87.5)
        slot_count = self.env['planning.slot'].search_count([])
        wizard = self._availability(self.accounting, date(2026, 11, 2), date(2026, 11, 6), required_hours=30)
        lines = {line.employee_id: line for line in wizard.line_ids}
        self.assertAlmostEqual(lines[free].resulting_utilization, 75, places=2)
        self.assertFalse(lines[free].overload)
        self.assertTrue(lines[free].feasible)
        self.assertEqual(lines[free].viability, 'viable')
        self.assertAlmostEqual(lines[busy].resulting_utilization, 162.5, places=2)
        self.assertTrue(lines[busy].overload)
        self.assertFalse(lines[busy].feasible)
        self.assertEqual(lines[busy].viability, 'no_room')
        self.assertEqual(self.env['planning.slot'].search_count([]), slot_count)

    def test_ca08_field_service_counts_as_occupied(self):
        """CA-08: una visita de Servicio de Campo de 4 h cuenta como horas ocupadas."""
        user = self.env['res.users'].create({
            'name': 'Consultor Campo',
            'login': 'consultor_campo_test',
        })
        employee = self._create_consultant('Consultor Campo', self.accounting, user=user)
        fsm_project = self.env['project.project'].create({
            'name': 'Visitas',
            'is_fsm': True,
            'company_id': self.env.company.id,
        })
        visit = self.env['project.task'].create({
            'name': 'Visita presencial',
            'project_id': fsm_project.id,
            'user_ids': [(6, 0, user.ids)],
            'planned_date_begin': datetime(2026, 11, 4, 13, 0),
            'date_deadline': datetime(2026, 11, 4, 17, 0),
            'allocated_hours': 4,
        })
        self.assertTrue(visit.is_fsm)
        data = employee._get_planning_capacity(date(2026, 11, 2), date(2026, 11, 6))[employee.id]
        self.assertAlmostEqual(data['occupied'], 4, places=2)
        self.assertAlmostEqual(data['free'], 36, places=2)
        # Si la visita ya tiene turno del consultor no se cuenta dos veces
        self.env['planning.slot'].create({
            'resource_id': employee.resource_id.id,
            'project_id': fsm_project.id,
            'task_id': visit.id,
            'start_datetime': datetime(2026, 11, 4, 13, 0),
            'end_datetime': datetime(2026, 11, 4, 17, 0),
        })
        data = employee._get_planning_capacity(date(2026, 11, 2), date(2026, 11, 6))[employee.id]
        self.assertAlmostEqual(data['occupied'], 4, places=2)

    def test_slot_crossing_range_is_prorated(self):
        """Un turno que cruza el borde del rango se prorratea por días laborales."""
        employee = self._create_consultant('Prorrateo', self.accounting)
        self._create_week_slot(employee, 50)
        data = employee._get_planning_capacity(date(2026, 11, 2), date(2026, 11, 3))[employee.id]
        self.assertAlmostEqual(data['capacity'], 16, places=2)
        self.assertAlmostEqual(data['occupied'], 8, places=2)

    def test_developer_gantt_progress_bar(self):
        """El calendario de desarrolladores calcula las horas de cada desarrollador."""
        developer = new_test_user(self.env, 'desarrollador_gantt', groups='project.group_project_user')
        self._create_consultant('Desarrollador', self.accounting, user=developer)
        self.task.write({'developer_user_id': developer.id, 'user_ids': [(6, 0, developer.ids)]})
        result = self.env['project.task'].get_gantt_data(
            [('id', '=', self.task.id)], ['developer_user_id'], {'display_name': {}}, scale='week',
            start_date='2026-11-02 05:00:00', stop_date='2026-11-07 05:00:00',
            progress_bar_fields=['developer_user_id'],
        )
        progress_bar = result['progress_bars']['developer_user_id'][developer.id]
        self.assertAlmostEqual(progress_bar['max_value'], 40, places=2)
