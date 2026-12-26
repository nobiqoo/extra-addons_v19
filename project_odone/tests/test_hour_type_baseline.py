# -*- coding: utf-8 -*-

from datetime import date, datetime

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import common, tagged


class HourTypeCommon(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True, no_reset_password=True))
        cls.env.company.project_auto_phases = False
        cls.calendar = cls.env['resource.calendar'].create({'name': 'Horario 40 h', 'tz': 'America/Bogota'})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Consultora Ana',
            'resource_calendar_id': cls.calendar.id,
            'tz': 'America/Bogota',
            'process_id': cls.env.ref('project_odone.project_process_accounting').id,
        })
        cls.customer = cls.env['res.partner'].create({'name': 'Cliente Argos'})
        cls.client_project = cls.env['project.project'].create({
            'name': 'Implementación Argos',
            'partner_id': cls.customer.id,
        })
        cls.internal_project = cls.env['project.project'].create({'name': 'Interno Od.One'})

    def _timesheet(self, project, hours, day=date(2026, 11, 3), **vals):
        return self.env['account.analytic.line'].create({
            'name': '/',
            'project_id': project.id,
            'employee_id': self.employee.id,
            'date': day,
            'unit_amount': hours,
            **vals,
        })


@tagged('post_install', '-at_install')
class TestHourType(HourTypeCommon):

    def test_default_hour_type(self):
        self.assertEqual(self._timesheet(self.client_project, 1).hour_type, 'billable')
        self.assertEqual(self._timesheet(self.internal_project, 1).hour_type, 'internal')
        self.internal_project.default_hour_type = 'training'
        self.assertEqual(self._timesheet(self.internal_project, 1).hour_type, 'training')
        line = self._timesheet(self.client_project, 1, hour_type='presales')
        self.assertEqual(line.hour_type, 'presales', 'El consultor puede cambiar el tipo de hora')

    def test_ticket_hours_are_support(self):
        team = self.env['helpdesk.team'].create({
            'name': 'Soporte',
            'use_helpdesk_timesheet': True,
            'project_id': self.client_project.id,
        })
        ticket = self.env['helpdesk.ticket'].create({
            'name': 'Error en factura',
            'team_id': team.id,
            'partner_id': self.customer.id,
        })
        line = self._timesheet(self.client_project, 2, helpdesk_ticket_id=ticket.id)
        self.assertEqual(line.hour_type, 'support')

    def test_ca14_billability_and_utilization(self):
        """CA-14: 30 h en proyectos de cliente y 6 h internas sobre 40 h: facturabilidad 75 %, utilización 90 %."""
        self.env['planning.slot'].create({
            'resource_id': self.employee.resource_id.id,
            'project_id': self.client_project.id,
            'start_datetime': datetime(2026, 11, 2, 5, 0),
            'end_datetime': datetime(2026, 11, 7, 4, 59, 59),
            'allocated_percentage': 75,
        })
        self._timesheet(self.client_project, 30)
        self._timesheet(self.internal_project, 6)
        week = self.env['project.capacity.week']._refresh(date(2026, 11, 2), date(2026, 11, 2), employees=self.employee)
        self.assertAlmostEqual(week.billability_rate, 75, places=2)
        self.assertAlmostEqual(week.utilization_rate, 90, places=2)
        self.assertAlmostEqual(week.billable_hours, 30, places=2)
        # Las 6 h internas no tenían turno: carga no planificada 6 ÷ 36
        self.assertAlmostEqual(week.unplanned_hours, 6, places=2)
        self.assertAlmostEqual(week.unplanned_rate, 100 * 6 / 36, places=2)


@tagged('post_install', '-at_install')
class TestBaseline(HourTypeCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stage = cls.env['project.project.stage'].create({'name': 'Configuración prueba'})
        cls.project = cls.env['project.project'].create({
            'name': 'Implementación Quad',
            'partner_id': cls.customer.id,
            'phase_tracking': True,
        })
        cls.phase = cls.env['project.task'].create({
            'name': 'Configuración',
            'project_id': cls.project.id,
            'is_phase': True,
            'project_phase_id': cls.stage.id,
            'planned_date_begin': datetime(2026, 11, 2, 13, 0),
            'date_deadline': datetime(2026, 11, 12, 13, 0),
            'allocated_hours': 100,
        })

    def test_ca15_estimation_deviation(self):
        """CA-15: 100 h requeridas y 120 h registradas al cerrar: desviación 1,2, fuera de meta."""
        self.project._create_baseline('Inicial')
        self._timesheet(self.project, 120, task_id=self.phase.id)
        self.phase.state = '1_done'
        self.assertEqual(self.phase.phase_state, 'done')
        self.assertTrue(self.phase.phase_done_date)
        self.assertAlmostEqual(self.phase.estimation_deviation, 1.2, places=2)
        self.assertFalse(self.phase.estimation_ok)

    def test_ca16_spi(self):
        """CA-16: con línea base aprobada, 40 % de avance real cuando el plan decía 50 %: SPI 0,8."""
        self.project._create_baseline('Inicial')
        self._timesheet(self.project, 40, task_id=self.phase.id)
        with freeze_time('2026-11-07 13:00:00'):
            self.project.invalidate_recordset(['spi', 'planned_progress', 'real_progress'])
            self.assertAlmostEqual(self.project.planned_progress, 50, places=1)
            self.assertAlmostEqual(self.project.real_progress, 40, places=1)
            self.assertAlmostEqual(self.project.spi, 0.8, places=2)

    def test_baseline_is_frozen_and_history(self):
        self.project._create_baseline('Inicial')
        first = self.project.baseline_id
        self.phase.write({'date_deadline': datetime(2026, 11, 20, 13, 0), 'allocated_hours': 150})
        self.assertEqual(self.phase.baseline_date_deadline, datetime(2026, 11, 12, 13, 0))
        self.assertEqual(self.phase.baseline_hours, 100)
        wizard = self.env['project.baseline.wizard'].create({'project_id': self.project.id})
        with self.assertRaises(UserError):
            wizard.action_approve()
        wizard.reason = 'El cliente movió el go-live'
        wizard.action_approve()
        self.assertNotEqual(self.project.baseline_id, first)
        self.assertEqual(self.project.baseline_count, 2)
        self.assertEqual(self.phase.baseline_hours, 150)

    def test_automatic_baseline_on_stage(self):
        stage = self.env['project.project.stage'].create({'name': 'Desarrollo prueba', 'take_baseline': True})
        self.assertFalse(self.project.baseline_id)
        self.project.stage_id = stage
        self.assertTrue(self.project.baseline_id)
        self.assertIn('Desarrollo prueba', self.project.baseline_id.reason)

    def test_delay_and_on_time(self):
        other_stage = self.env['project.project.stage'].create({'name': 'Capacitación prueba'})
        on_time = self.env['project.task'].create({
            'name': 'Capacitación',
            'project_id': self.project.id,
            'is_phase': True,
            'project_phase_id': other_stage.id,
            'planned_date_begin': datetime(2026, 11, 2, 13, 0),
            'date_deadline': datetime(2026, 11, 30, 13, 0),
        })
        self.project._create_baseline('Inicial')
        with freeze_time('2026-11-15 13:00:00'):
            self.phase.state = '1_done'
            on_time.state = '1_done'
        self.assertEqual(self.phase.phase_delay_days, 3)
        self.assertEqual(on_time.phase_delay_days, 0)
        self.assertAlmostEqual(self.project.phases_on_time_rate, 50)
        self.assertAlmostEqual(self.project.average_delay_days, 3)


@tagged('post_install', '-at_install')
class TestProfitability(HourTypeCommon):

    def test_margin_sold_hours_and_cpi(self):
        self.employee.hourly_cost = 50000
        project = self.client_project
        stage = self.env['project.project.stage'].create({'name': 'Fase rentabilidad'})
        phase = self.env['project.task'].create({
            'name': 'Configuración',
            'project_id': project.id,
            'is_phase': True,
            'project_phase_id': stage.id,
            'allocated_hours': 100,
        })
        project.phase_tracking = True
        project._create_baseline('Inicial')
        # 40 h registradas: costo 2.000.000 y 40 % de avance de la fase
        self._timesheet(project, 40, task_id=phase.id)
        # Factura publicada de 5.000.000 en la cuenta analítica del proyecto
        self.env['account.analytic.line'].create({
            'name': 'Factura',
            'account_id': project.account_id.id,
            'amount': 5000000,
            'category': 'invoice',
        })
        hour = self.env.ref('uom.product_uom_hour')
        service = self.env['product.product'].create({
            'name': 'Horas de implementación', 'type': 'service', 'uom_id': hour.id,
        })
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'project_id': project.id,
            'order_line': [(0, 0, {'product_id': service.id, 'product_uom_qty': 80})],
        })
        order.action_confirm()
        project.invalidate_recordset()
        self.assertAlmostEqual(project.timesheet_cost, 2000000)
        self.assertAlmostEqual(project.invoiced_amount, 5000000)
        self.assertAlmostEqual(project.margin_rate, 60)
        self.assertAlmostEqual(project.sold_hours, 80)
        self.assertAlmostEqual(project.consumed_hours, 40)
        self.assertAlmostEqual(project.consumed_sold_ratio, 0.5)
        # Valor ganado 40 h (40 % de 100 h) ÷ 40 h registradas
        self.assertAlmostEqual(project.cpi, 1.0, places=2)
