# -*- coding: utf-8 -*-

from datetime import datetime

from lxml import etree

from odoo.tests import common, tagged


@tagged('post_install', '-at_install')
class TestPlanningAnalysisReport(common.TransactionCase):

    def test_search_view_fields_exist(self):
        """La búsqueda hereda de la de asignaciones: el navegador falla si un campo no está en el informe."""
        report = self.env['planning.analysis.report']
        action = self.env.ref('planning.planning_report_action_analysis')
        views = report.get_views([(action.search_view_id.id, 'search')])
        arch = etree.fromstring(views['views']['search']['arch'])
        names = {node.get('name') for node in arch.iter('field')}
        self.assertIn('task_id', names)
        self.assertFalse(names - set(report._fields))

    def test_group_by_task_and_state(self):
        project = self.env['project.project'].create({'name': 'Cliente'})
        task = self.env['project.task'].create({'name': 'Fase', 'project_id': project.id})
        slot = self.env['planning.slot'].create({
            'project_id': project.id,
            'task_id': task.id,
            'start_datetime': datetime(2026, 11, 3, 13, 0),
            'end_datetime': datetime(2026, 11, 3, 22, 0),
        })
        self.env.flush_all()
        report = self.env['planning.analysis.report'].search([('task_id', '=', task.id)])
        self.assertEqual(len(report), 1)
        self.assertEqual(report.assignment_state, slot.assignment_state)
        self.assertEqual(report.allocated_hours, slot.allocated_hours)
        groups = self.env['planning.analysis.report']._read_group(
            [('project_id', '=', project.id)], ['task_id', 'assignment_state'], ['__count'])
        self.assertEqual(groups, [(task, slot.assignment_state, 1)])
