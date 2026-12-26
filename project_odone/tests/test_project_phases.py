# -*- coding: utf-8 -*-

from datetime import datetime

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import common, tagged

PHASES = [
    'Planificación',
    'Levantamiento de Información',
    'Configuración y Desarrollo',
    'Pruebas Integrales',
    'Capacitación',
    'Puesta en Producción',
    'Soporte',
]


@tagged('post_install', '-at_install')
class TestProjectPhases(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ProjectStage = cls.env['project.project.stage']
        ProjectStage.search([]).active = False
        cls.phase_stages = ProjectStage.create([
            {'name': name, 'sequence': sequence} for sequence, name in enumerate(PHASES)
        ])
        cls.closed_stages = ProjectStage.create([
            {'name': 'Terminado', 'sequence': 7, 'fold': True},
            {'name': 'Cancelado', 'sequence': 8, 'fold': True},
        ])
        TaskStage = cls.env['project.task.type']
        cls.task_stages = TaskStage.create([
            {'name': 'Backlog', 'sequence': 0},
            {'name': 'Por planificar', 'sequence': 1, 'stage_type': 'by_planned'},
            {'name': 'Planificado!', 'sequence': 2, 'stage_type': 'planned'},
            {'name': 'En Progreso', 'sequence': 3, 'stage_type': 'progress'},
            {'name': 'Terminado', 'sequence': 6, 'stage_type': 'done'},
        ])
        cls.stage_planned = cls.task_stages[2]
        cls.stage_progress = cls.task_stages[3]
        cls.env.company.project_auto_phases = True

    def _create_project(self, name='Implementación', **vals):
        return self.env['project.project'].create({
            'name': name,
            'type_ids': [(6, 0, self.task_stages.ids)],
            **vals,
        })

    def _phase(self, project, name):
        return project.phase_task_ids.filtered(lambda t: t.project_phase_id.name == name)

    def test_closed_stages_are_not_phases(self):
        self.assertTrue(all(self.phase_stages.mapped('is_phase')))
        self.assertFalse(any(self.closed_stages.mapped('is_phase')))

    def test_ca02_new_project_creates_phases(self):
        """CA-02: un proyecto nuevo nace con sus fases en Planificado, con horas y prioridad editables."""
        project = self._create_project()
        phases = project.phase_task_ids
        self.assertEqual(len(phases), 7)
        self.assertEqual(project.phase_count, 7)
        self.assertEqual(phases.project_phase_id, self.phase_stages)
        self.assertEqual(phases.stage_id, self.stage_planned)
        self.assertEqual(set(phases.mapped('phase_priority')), {'1'})
        self.assertEqual(set(phases.mapped('phase_state')), {'planned'})
        self.assertFalse(phases.user_ids)
        self.assertTrue(project.phase_tracking)
        self.assertEqual(project.stage_id.name, 'Planificación')
        phase = self._phase(project, 'Capacitación')
        phase.write({'allocated_hours': 40, 'phase_priority': '2'})
        self.assertEqual(phase.allocated_hours, 40)
        self.assertEqual(phase.phase_priority, '2')

    def test_generate_phases_on_running_project(self):
        """En un proyecto en curso el botón crea solo las fases que faltan."""
        self.env.company.project_auto_phases = False
        project = self._create_project()
        self.assertFalse(project.phase_task_ids)
        self.assertFalse(project.phase_tracking)
        project.action_generate_phases()
        self.assertEqual(len(project.phase_task_ids), 7)
        project.action_generate_phases()
        self.assertEqual(len(project.phase_task_ids), 7)

    def test_generate_phases_keeps_current_stage(self):
        """Un proyecto que ya va en Capacitación no se devuelve a Planificación al generar fases."""
        self.env.company.project_auto_phases = False
        training = self.phase_stages.filtered(lambda s: s.name == 'Capacitación')
        project = self._create_project(stage_id=training.id)
        project.action_generate_phases()
        self.assertEqual(project.stage_id, training)
        done = project.phase_task_ids.filtered(lambda t: t.phase_state == 'done')
        self.assertEqual(
            sorted(done.mapped('project_phase_id.name')),
            sorted(['Planificación', 'Levantamiento de Información', 'Configuración y Desarrollo', 'Pruebas Integrales']),
        )

    def test_unique_phase_per_project(self):
        project = self._create_project()
        with self.assertRaises(ValidationError):
            self.env['project.task'].create({
                'name': 'Duplicada',
                'project_id': project.id,
                'is_phase': True,
                'project_phase_id': self.phase_stages[0].id,
            })

    def test_fsm_project_has_no_phases(self):
        project = self._create_project(is_fsm=True, company_id=self.env.company.id)
        self.assertFalse(project.phase_task_ids)

    def test_copy_project_keeps_phases_once(self):
        project = self._create_project()
        copy = project.copy()
        self.assertEqual(len(copy.phase_task_ids), 7)
        self.assertTrue(copy.phase_tracking)

    def test_ca12_phase_state(self):
        """CA-12: una fase con fecha fin vencida y sin completar queda retrasada automáticamente."""
        project = self._create_project()
        phase = self._phase(project, 'Planificación')
        with freeze_time('2026-11-10 15:00:00'):
            phase.write({
                'planned_date_begin': datetime(2026, 11, 2, 13, 0),
                'date_deadline': datetime(2026, 11, 6, 22, 0),
            })
            self.assertEqual(phase.phase_state, 'delayed')
            self.assertEqual(project.delayed_phase_count, 1)
            phase.phase_paused = True
            self.assertEqual(phase.phase_state, 'paused')
            phase.phase_paused = False
            phase.state = '1_done'
            self.assertEqual(phase.phase_state, 'done')

    def test_ca12_cron_marks_delayed(self):
        project = self._create_project()
        phase = self._phase(project, 'Planificación')
        with freeze_time('2026-11-03 15:00:00'):
            phase.write({
                'planned_date_begin': datetime(2026, 11, 2, 13, 0),
                'date_deadline': datetime(2026, 11, 6, 22, 0),
            })
            self.assertEqual(phase.phase_state, 'in_progress')
        with freeze_time('2026-11-09 15:00:00'):
            self.env['project.task']._cron_update_phase_state()
            self.assertEqual(phase.phase_state, 'delayed')

    def test_in_progress_by_task_stage(self):
        project = self._create_project()
        phase = self._phase(project, 'Planificación')
        phase.stage_id = self.stage_progress
        self.assertEqual(phase.phase_state, 'in_progress')

    def test_project_stage_follows_phases(self):
        project = self._create_project()
        self._phase(project, 'Planificación').state = '1_done'
        self.assertEqual(project.stage_id.name, 'Levantamiento de Información')
        self._phase(project, 'Levantamiento de Información').state = '1_canceled'
        self.assertEqual(project.stage_id.name, 'Configuración y Desarrollo')

    def test_requirement_defaults_to_current_phase(self):
        project = self._create_project()
        self._phase(project, 'Planificación').state = '1_done'
        task = self.env['project.task'].create({
            'name': 'Requerimiento',
            'project_id': project.id,
        })
        self.assertEqual(task.project_phase_id.name, 'Levantamiento de Información')
        self.assertFalse(task.is_phase)

    def test_subtask_from_phases_action_is_not_phase(self):
        project = self._create_project()
        phase = self._phase(project, 'Levantamiento de Información')
        context = project.action_view_phases()['context']
        subtask = self.env['project.task'].with_context(**context).create({
            'name': 'Compras',
            'project_id': project.id,
            'parent_id': phase.id,
        })
        self.assertFalse(subtask.is_phase)
        self.assertEqual(subtask.project_phase_id, phase.project_phase_id)

    def test_phase_hours_and_progress(self):
        """Las horas de la fase suman la tarea de fase y los requerimientos asociados a ella."""
        project = self._create_project()
        phase = self._phase(project, 'Planificación')
        phase.allocated_hours = 20
        employee = self.env['hr.employee'].create({'name': 'Consultor horas'})
        requirement = self.env['project.task'].create({
            'name': 'Requerimiento',
            'project_id': project.id,
            'project_phase_id': phase.project_phase_id.id,
        })
        other = self.env['project.task'].create({
            'name': 'Otro',
            'project_id': project.id,
            'project_phase_id': self.phase_stages[2].id,
        })
        Line = self.env['account.analytic.line']
        for task, hours in ((phase, 2), (requirement, 3), (other, 7)):
            Line.create({
                'name': '/',
                'project_id': project.id,
                'task_id': task.id,
                'employee_id': employee.id,
                'unit_amount': hours,
            })
        phase.invalidate_recordset(['phase_effective_hours', 'phase_progress'])
        self.assertAlmostEqual(phase.phase_effective_hours, 5)
        self.assertAlmostEqual(phase.phase_progress, 25)
