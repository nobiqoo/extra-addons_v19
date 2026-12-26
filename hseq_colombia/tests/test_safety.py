# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged

from .common import create_employee


@tagged('post_install', '-at_install')
class TestSafetyBase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = create_employee(cls.env, {'name': 'Trabajador Prueba'})
        cls.ppe = cls.env['safety.ppe'].create({
            'name': 'Casco', 'ppe_type': 'head', 'quantity': 5, 'lifespan_days': 365})

    def test_incident_flow_and_timeline(self):
        lost_time = self.env['safety.incident'].create({
            'name': 'Caída al mismo nivel', 'incident_type': 'lost_time', 'severity': 'moderate'})
        self.assertEqual(lost_time.risk_level, 'high', 'Con incapacidad nunca puede quedar en riesgo bajo/medio')
        # El flujo se prueba con un evento sin lesionados: las localizaciones
        # agregan requisitos de cierre propios para accidentes de trabajo.
        inc = self.env['safety.incident'].create({
            'name': 'Montacargas golpea estantería', 'incident_type': 'property', 'severity': 'moderate'})
        self.assertNotEqual(inc.reference, '/')
        inc.action_investigate()
        inc.action_require_action()
        action = self.env['safety.action'].create({'name': 'Señalizar', 'incident_id': inc.id})
        with self.assertRaises(UserError):
            inc.action_resolve()  # acción abierta
        action.action_done()
        inc.action_resolve()
        with self.assertRaises(UserError):
            inc.action_close()  # faltan medidas preventivas
        inc.preventive_measures = 'Mantener pisos secos'
        inc.action_close()
        self.assertEqual(inc.state, 'closed')
        self.assertGreaterEqual(len(inc.timeline_ids), 5)

    def test_incident_future_date(self):
        with self.assertRaises(ValidationError):
            self.env['safety.incident'].create({
                'name': 'X', 'date': fields.Datetime.now() + timedelta(days=2)})

    def test_action_overdue_search(self):
        action = self.env['safety.action'].create({
            'name': 'Vencida', 'due_date': fields.Date.today() - timedelta(days=3)})
        self.assertTrue(action.is_overdue)
        self.assertIn(action, self.env['safety.action'].search([('is_overdue', '=', True)]))
        action.action_done()
        self.assertFalse(action.is_overdue)
        with self.assertRaises(UserError):
            action.action_verify()  # falta indicar eficacia
        action.effectiveness = 'effective'
        action.action_verify()
        self.assertEqual(action.state, 'verified')

    def test_ppe_assignment_signature_and_stock(self):
        form = Form(self.env['safety.ppe.assignment'])
        form.ppe_id = self.ppe
        form.employee_id = self.employee
        assignment = form.save()
        self.assertEqual(assignment.replacement_date, assignment.issue_date + timedelta(days=365))
        with self.assertRaises(UserError):
            assignment.action_assign()  # sin firma
        assignment.signature = b'iVBORw0KGgo='
        assignment.action_assign()
        self.assertEqual(self.ppe.quantity, 4)
        assignment.condition_on_return = 'good'
        assignment.action_return()
        self.assertEqual(self.ppe.quantity, 5)

    def test_ppe_insufficient_stock(self):
        assignment = self.env['safety.ppe.assignment'].create({
            'ppe_id': self.ppe.id, 'employee_id': self.employee.id, 'quantity': 10,
            'signature': b'iVBORw0KGgo='})
        with self.assertRaises(UserError):
            assignment.action_assign()

    def test_permit_checklist_and_approval(self):
        permit = self.env['permit.to.work'].create({
            'work_type': 'hot_work', 'exact_location': 'Taller de soldadura',
            'date_start': fields.Datetime.now(), 'date_end': fields.Datetime.now() + timedelta(hours=8),
            'description': 'Soldadura de soporte', 'worker_ids': [(6, 0, self.employee.ids)]})
        self.assertTrue(permit.checklist_ids, 'Debe cargar la lista de chequeo por tipo')
        permit.action_submit()
        with self.assertRaises(UserError):
            permit.action_approve()  # ítems obligatorios sin verificar
        permit.checklist_ids.write({'checked': True})
        self.assertTrue(all(permit.checklist_ids.mapped('checked_by')))
        permit.action_approve()
        self.assertEqual(permit.state, 'approved')
        with self.assertRaises(ValidationError):
            permit.date_end = permit.date_start - timedelta(hours=1)

    def test_inspection_generates_actions(self):
        tpl = self.env.ref('hseq_colombia.inspection_tpl_fire')
        inspection = self.env['safety.inspection'].create({'template_id': tpl.id})
        inspection._load_template_items()
        self.assertEqual(len(inspection.item_ids), len(tpl.line_ids))
        inspection.action_start()
        with self.assertRaises(UserError):
            inspection.action_done()  # ítems sin evaluar
        inspection.item_ids.write({'result': 'pass'})
        inspection.item_ids[0].result = 'fail'
        self.assertAlmostEqual(inspection.compliance_rate,
                               (len(tpl.line_ids) - 1) / len(tpl.line_ids) * 100)
        inspection.action_generate_actions()
        self.assertEqual(len(inspection.action_ids), 1)
        inspection.action_done()

    def test_scheduled_inspection_cron(self):
        tpl = self.env.ref('hseq_colombia.inspection_tpl_first_aid')
        tpl.write({'frequency': 'monthly', 'next_date': fields.Date.today() - timedelta(days=1)})
        before = self.env['safety.inspection'].search_count([('template_id', '=', tpl.id)])
        self.env['safety.inspection.template']._cron_generate_inspections()
        after = self.env['safety.inspection'].search_count([('template_id', '=', tpl.id)])
        self.assertEqual(after, before + 1)
        self.assertGreater(tpl.next_date, fields.Date.today())

    def test_emergency_team_stats(self):
        team = self.env['safety.emergency.team'].create({'name': 'Brigada', 'leader_id': self.employee.id})
        dispatch = self.env['emergency.dispatch'].create({
            'emergency_type': 'fire', 'description': 'Conato', 'team_id': team.id})
        dispatch.action_dispatch()
        dispatch.dispatch_time = fields.Datetime.now() - timedelta(minutes=6)
        dispatch.action_arrive()
        self.assertAlmostEqual(team.response_time_avg, 6, delta=0.2)
        self.assertIn('Brigada', team.display_name)

    def test_dashboard_data(self):
        data = self.env['safety.dashboard'].get_dashboard_data()
        self.assertEqual(len(data['incidents_by_month']), 12)
        self.assertTrue(data['kpis'])

    def test_employee_sees_only_own_incidents(self):
        user = self.env['res.users'].create({
            'name': 'Empleado', 'login': 'empleado_sst_test',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        other = self.env['safety.incident'].create({'name': 'De otro'})
        own = self.env['safety.incident'].with_user(user).create({'name': 'Mío'})
        visible = self.env['safety.incident'].with_user(user).search([])
        self.assertIn(own, visible)
        self.assertNotIn(other, visible)

    def test_location_hierarchy_and_company(self):
        Location = self.env['safety.location']
        site = Location.create({'name': 'Sede Norte'})
        area = Location.create({'name': 'Taller', 'location_type': 'area', 'parent_id': site.id})
        self.assertEqual(area.complete_name, 'Sede Norte / Taller')
        with self.assertRaises(UserError):
            site.parent_id = area  # ciclo
        self.assertEqual(self.env['safety.incident']._fields['location_id'].comodel_name, 'safety.location')
        other = self.env['res.company'].create({'name': 'Otra compañía'})
        foreign = Location.create({'name': 'Sede ajena', 'company_id': other.id})
        with self.assertRaises(UserError):
            self.env['safety.incident'].create({'name': 'X', 'location_id': foreign.id})

    def test_shared_template_with_location(self):
        tpl = self.env.ref('hseq_colombia.inspection_tpl_fire')
        self.assertFalse(tpl.company_id)
        loc = self.env['safety.location'].create({'name': 'Planta'})
        tpl.write({'location_id': loc.id, 'frequency': 'monthly',
                   'next_date': fields.Date.today() - timedelta(days=1)})
        self.env['safety.inspection.template']._cron_generate_inspections()
        created = self.env['safety.inspection'].search([('template_id', '=', tpl.id)], limit=1, order='id desc')
        self.assertEqual(created.location_id, loc)
        self.assertEqual(created.company_id, loc.company_id)

    def test_indicator_dashboard(self):
        Chart = self.env['safety.dashboard.chart']
        board = self.env['safety.dashboard.board'].create({'name': 'Pruebas'})
        for t in ('property', 'property', 'near_miss'):
            self.env['safety.incident'].create({'name': 'E', 'incident_type': t})
        f = lambda m, n: self.env['ir.model.fields']._get(m, n)
        bar = Chart.create({'name': 'Por tipo', 'board_id': board.id, 'model_name': 'safety.incident',
                            'groupby_field_id': f('safety.incident', 'incident_type').id, 'months_back': 0})
        data = bar.get_chart_data()
        totals = dict(zip(data['labels'], data['datasets'][0]['data']))
        self.assertGreaterEqual(totals.get('Daño a la propiedad', 0), 2)
        idx = data['labels'].index('Daño a la propiedad')
        drill = data['domain'] + data['datasets'][0]['domains'][idx]
        self.assertEqual(self.env['safety.incident'].search_count(drill), totals['Daño a la propiedad'])
        month = Chart.create({'name': 'Por mes', 'board_id': board.id, 'model_name': 'safety.incident',
                              'groupby_field_id': f('safety.incident', 'date').id, 'interval': 'month',
                              'series_field_id': f('safety.incident', 'incident_type').id,
                              'date_field_id': f('safety.incident', 'date').id, 'months_back': 3})
        data = month.get_chart_data()
        self.assertTrue(data['labels'])
        self.assertGreaterEqual(len(data['datasets']), 2)
        kpi = Chart.create({'name': 'Abiertos', 'board_id': board.id, 'model_name': 'safety.incident',
                            'chart_type': 'kpi', 'domain': "[('state', '=', 'draft')]", 'months_back': 0})
        self.assertGreaterEqual(kpi.get_chart_data()['value'], 3)
        total = Chart.create({'name': 'Costo', 'board_id': board.id, 'model_name': 'safety.incident',
                              'chart_type': 'kpi', 'aggregator': 'sum', 'months_back': 0,
                              'measure_field_id': f('safety.incident', 'total_cost').id})
        self.assertIn('value', total.get_chart_data())
        with self.assertRaises(ValidationError):
            Chart.create({'name': 'Sin agrupar', 'board_id': board.id, 'model_name': 'safety.action'})
        with self.assertRaises(ValidationError):
            Chart.create({'name': 'Suma sin medida', 'board_id': board.id, 'model_name': 'safety.action',
                          'chart_type': 'kpi', 'aggregator': 'sum'})
        total.action_move(-1)
        self.assertLess(total.sequence, kpi.sequence)
        self.assertEqual(len(board.get_board_data()), 4)
        self.assertIn('Pruebas', [b['name'] for b in self.env['safety.dashboard.board'].get_boards()])

    def test_indicator_dashboard_respects_access(self):
        sst_user = self.env['res.users'].create({
            'name': 'Usuario SST tablero', 'login': 'sst_tablero',
            'group_ids': [(6, 0, [self.env.ref('hseq_colombia.group_safety_user').id])]})
        chart = self.env.ref('hseq_colombia.chart_open_events')
        self.assertIn('value', chart.with_user(sst_user).get_chart_data())
        employee = self.env['res.users'].create({'name': 'Solo empleado', 'login': 'solo_emp_tablero',
                                                 'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            chart.with_user(employee).read(['name'])
