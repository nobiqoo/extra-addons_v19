# -*- coding: utf-8 -*-

from datetime import date, datetime

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import common, tagged


class PmoCommon(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True, no_reset_password=True))
        # Aislar las pruebas de los consultores y semanas que ya existan en la base
        cls.env['project.capacity.week'].search([]).unlink()
        cls.env['project.project'].search([]).active = False
        cls.env['hr.employee'].search([
            '|', ('process_id', '!=', False), ('secondary_process_ids', '!=', False),
        ]).active = False
        cls.calendar = cls.env['resource.calendar'].create({'name': 'Horario 40 h', 'tz': 'America/Bogota'})
        cls.accounting = cls.env.ref('project_odone.project_process_accounting')
        cls.payroll = cls.env.ref('project_odone.project_process_payroll')
        cls.inventory = cls.env.ref('project_odone.project_process_inventory')
        cls.project = cls.env['project.project'].create({'name': 'Proyecto Quad'})

    def _consultant(self, name, process, secondary=None):
        return self.env['hr.employee'].create({
            'name': name,
            'resource_calendar_id': self.calendar.id,
            'tz': 'America/Bogota',
            'process_id': process.id,
            'secondary_process_ids': [(6, 0, (secondary or self.env['project.process']).ids)],
        })

    def _slot(self, employee, start, end, percentage):
        return self.env['planning.slot'].create({
            'resource_id': employee.resource_id.id,
            'project_id': self.project.id,
            'start_datetime': start,
            'end_datetime': end,
            'allocated_percentage': percentage,
        })


@tagged('post_install', '-at_install')
class TestSellableCapacity(PmoCommon):

    def _cell(self, data, process, horizon):
        row = next(r for r in data['rows'] if r['process_id'] == process.id)
        return next(c for c in row['cells'] if c['horizon'] == horizon)

    @freeze_time('2026-11-02 15:00:00')
    def test_ca17_sellable_hours_by_specialty(self):
        """CA-17: dos consultores de Contabilidad con 60 h libres en 4 semanas: la celda muestra 60 h."""
        ana = self._consultant('Ana', self.accounting)
        luis = self._consultant('Luis', self.inventory, self.accounting)
        # 2 al 27 de noviembre (4 semanas, 160 h cada uno): Ana 130 h y Luis 130 h planificadas
        for employee in (ana, luis):
            self._slot(employee, datetime(2026, 11, 2, 5, 0), datetime(2026, 11, 28, 4, 59, 59), 81.25)
        self.env['project.capacity.week']._cron_refresh()
        data = self.env['project.capacity.week'].get_sellable_capacity()
        self.assertEqual(data['horizons'], [4, 8, 12])
        cell = self._cell(data, self.accounting, 4)
        self.assertAlmostEqual(cell['free'], 60, places=1)
        # 60 h libres de 320 h de capacidad neta (18,75 %)
        self.assertEqual(cell['status'], 'medium')
        row = next(r for r in data['rows'] if r['process_id'] == self.accounting.id)
        self.assertEqual(row['consultants'], 2)
        # A 8 semanas se suman 4 semanas libres de cada uno: 60 + 2 x 160
        self.assertAlmostEqual(self._cell(data, self.accounting, 8)['free'], 380, places=1)
        self.assertEqual(self._cell(data, self.accounting, 8)['status'], 'high')
        # Inventarios solo tiene a Luis
        self.assertAlmostEqual(self._cell(data, self.inventory, 4)['free'], 30, places=1)
        self.assertFalse([r for r in data['rows'] if r['process_id'] == self.payroll.id])

    @freeze_time('2026-11-02 15:00:00')
    def test_overloaded_week_does_not_subtract(self):
        ana = self._consultant('Ana', self.accounting)
        self._slot(ana, datetime(2026, 11, 2, 5, 0), datetime(2026, 11, 7, 4, 59, 59), 150)
        self.env['project.capacity.week']._cron_refresh()
        cell = self._cell(self.env['project.capacity.week'].get_sellable_capacity(), self.accounting, 4)
        # Semana 1 en sobrecarga aporta 0 (no -20); las otras 3 semanas, 120 h libres
        self.assertAlmostEqual(cell['free'], 120, places=1)


@tagged('post_install', '-at_install')
class TestPmoDashboard(PmoCommon):

    @freeze_time('2026-11-10 15:00:00')
    def test_ca12_dashboard(self):
        """CA-12: las fases vencidas sin completar aparecen retrasadas, con la utilización de cada consultor."""
        self.env.company.project_auto_phases = False
        manager = self.env['res.users'].create({'name': 'Gerente PMO', 'login': 'gerente_pmo'})
        other_manager = self.env['res.users'].create({'name': 'Otro gerente', 'login': 'otro_pmo'})
        stage = self.env['project.project.stage'].create({'name': 'Fase PMO'})
        project = self.env['project.project'].create({'name': 'Implementación Argos', 'user_id': manager.id})
        delayed = self.env['project.task'].create({
            'name': 'Configuración',
            'project_id': project.id,
            'is_phase': True,
            'project_phase_id': stage.id,
            'planned_date_begin': datetime(2026, 11, 2, 13, 0),
            'date_deadline': datetime(2026, 11, 6, 22, 0),
        })
        other_project = self.env['project.project'].create({'name': 'Implementación Quad', 'user_id': other_manager.id})
        self.env['project.task'].create({
            'name': 'Análisis',
            'project_id': other_project.id,
            'is_phase': True,
            'project_phase_id': stage.id,
            'planned_date_begin': datetime(2026, 11, 9, 13, 0),
            'date_deadline': datetime(2026, 11, 20, 22, 0),
        })
        ana = self._consultant('Ana', self.accounting)
        self._slot(ana, datetime(2026, 11, 9, 5, 0), datetime(2026, 11, 14, 4, 59, 59), 112.5)
        self.env['project.capacity.week']._cron_refresh()
        data = self.env['project.capacity.week'].get_pmo_dashboard()
        kpis = {kpi['key']: kpi for kpi in data['kpis']}
        self.assertEqual(kpis['delayed']['value'], 1)
        self.assertTrue(kpis['delayed']['danger'])
        self.assertEqual(kpis['in_progress']['value'], 1)
        self.assertGreaterEqual(kpis['projects']['value'], 2)
        self.assertEqual(kpis['overloaded']['value'], 1)
        self.assertEqual([p['id'] for p in data['delayed_phases']], [delayed.id])
        self.assertEqual(data['delayed_phases'][0]['days_late'], 3)
        consultant = next(c for c in data['consultants'] if c['name'] == 'Ana')
        self.assertEqual(consultant['rate'], 112.5)
        self.assertEqual(consultant['status'], 'overloaded')
        # Cada cifra abre su detalle
        action = kpis['delayed']['action']
        self.assertEqual(self.env[action['res_model']].search(action['domain']), delayed)
        # Filtro por gerente
        filtered = self.env['project.capacity.week'].get_pmo_dashboard(manager_id=other_manager.id)
        self.assertEqual({k['key']: k['value'] for k in filtered['kpis']}['delayed'], 0)
        self.assertIn(manager.id, [m['id'] for m in data['managers']])


@tagged('post_install', '-at_install')
class TestSimulateAvailability(PmoCommon):

    def test_ca07_simulate_from_opportunity(self):
        """CA-07: una oportunidad con fechas, 350 h y Contabilidad da los 3 candidatos sin crear turnos."""
        consultants = [self._consultant('Contable %s' % i, self.accounting) for i in range(4)]
        self._slot(consultants[0], datetime(2026, 11, 2, 5, 0), datetime(2026, 12, 19, 4, 59, 59), 50)
        self._consultant('Nómina', self.payroll)
        salesman = self.env['res.users'].create({
            'name': 'Comercial',
            'login': 'comercial_pmo',
            'group_ids': [(6, 0, [self.env.ref('sales_team.group_sale_salesman').id])],
        })
        lead = self.env['crm.lead'].with_user(salesman).create({
            'name': 'Implementación Contable',
            'type': 'opportunity',
            'planning_process_id': self.accounting.id,
            'planning_date_from': date(2026, 11, 2),
            'planning_date_to': date(2026, 12, 18),
            'planning_required_hours': 350,
        })
        slots_before = self.env['planning.slot'].search_count([])
        action = lead.action_simulate_availability()
        self.assertEqual(action['res_model'], 'project.resource.availability.wizard')
        wizard = self.env['project.resource.availability.wizard'].browse(action['res_id'])
        top = wizard.line_ids.filtered('is_top').sorted('rank')
        self.assertEqual(len(top), 3)
        self.assertNotIn(consultants[0], top.employee_id)
        # 7 semanas = 280 h de capacidad: 350 h superan la capacidad de un consultor libre
        self.assertAlmostEqual(top[0].capacity, 280, places=1)
        self.assertAlmostEqual(top[0].resulting_utilization, 125, places=1)
        self.assertTrue(top[0].overload)
        self.assertEqual(top[0].viability, 'no_room')
        self.assertEqual(self.env['planning.slot'].search_count([]), slots_before)

    def test_simulation_requires_data(self):
        lead = self.env['crm.lead'].create({'name': 'Sin datos', 'type': 'opportunity'})
        with self.assertRaises(UserError):
            lead.action_simulate_availability()

    def test_simulate_from_quotation(self):
        hour = self.env.ref('uom.product_uom_hour')
        service = self.env['product.product'].create({
            'name': 'Horas de implementación',
            'type': 'service',
            'uom_id': hour.id,
        })
        goods = self.env['product.product'].create({'name': 'Licencia', 'type': 'consu'})
        order = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Cliente'}).id,
            'order_line': [
                (0, 0, {'product_id': service.id, 'product_uom_qty': 120}),
                (0, 0, {'product_id': goods.id, 'product_uom_qty': 3}),
            ],
        })
        self.assertAlmostEqual(order.planning_required_hours, 120)
        self._consultant('Contable', self.accounting)
        order.write({
            'planning_process_id': self.accounting.id,
            'planning_date_from': date(2026, 11, 2),
            'planning_date_to': date(2026, 11, 27),
        })
        wizard = self.env['project.resource.availability.wizard'].browse(order.action_simulate_availability()['res_id'])
        self.assertAlmostEqual(wizard.required_hours, 120)
        line = wizard.line_ids.filtered('is_top')
        self.assertAlmostEqual(line.resulting_utilization, 75, places=1)
        self.assertEqual(line.viability, 'viable')


@tagged('post_install', '-at_install')
class TestPmoDashboardUi(common.HttpCase):

    def test_pmo_dashboard_renders(self):
        code = """
            const deadline = Date.now() + 20000;
            const check = () => {
                const kpis = document.querySelectorAll('.o_pmo_dashboard .o_pmo_kpi');
                const sellable = document.querySelector('.o_pmo_dashboard .o_sellable_table');
                if (kpis.length === 7 && sellable) {
                    console.log('test successful');
                } else if (Date.now() > deadline) {
                    console.error('pmo dashboard not rendered');
                } else {
                    setTimeout(check, 250);
                }
            };
            check();
        """
        self.browser_js('/web#action=project_odone.action_project_pmo_dashboard', code, login='admin', timeout=60)

    def test_sellable_capacity_renders(self):
        code = """
            const deadline = Date.now() + 20000;
            const check = () => {
                const root = document.querySelector('.o_pmo_dashboard');
                if (root && root.querySelector('.o_sellable_table') && !root.querySelector('.o_pmo_kpis')) {
                    console.log('test successful');
                } else if (Date.now() > deadline) {
                    console.error('sellable capacity not rendered');
                } else {
                    setTimeout(check, 250);
                }
            };
            check();
        """
        self.browser_js('/web#action=project_odone.action_project_sellable_capacity', code, login='admin', timeout=60)
