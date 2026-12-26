# -*- coding: utf-8 -*-

import io
from datetime import date, datetime

from openpyxl import load_workbook

from odoo.tests import Form, common, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval


@tagged('post_install', '-at_install')
class TestOccupancyReport(common.TransactionCase):
    """Semana de referencia: lunes 1 al viernes 5 de marzo de 2027, de 8:00 a 17:00 hora Colombia."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = 'America/Bogota'
        cls.has_payroll = 'hr.day.off' in cls.env
        if cls.has_payroll:
            cls.env['hr.day.off'].search([('date', '>=', '2027-03-01'), ('date', '<=', '2027-03-31')]).unlink()
        cls.calendar = cls.env['resource.calendar'].create({'name': 'Horario 40 h', 'tz': 'America/Bogota'})
        cls.project = cls.env['project.project'].create({'name': 'Cliente A', 'is_fsm': True, 'company_id': cls.env.company.id})
        cls.other_project = cls.env['project.project'].create({'name': 'Cliente B', 'is_fsm': True, 'company_id': cls.env.company.id})
        cls.role = cls.env['planning.role'].create({'name': 'Consultor de prueba'})
        cls.other_role = cls.env['planning.role'].create({'name': 'Gerente de prueba'})
        cls.laura = cls._create_employee('laura', cls.role)
        cls.angie = cls._create_employee('angie', cls.role)
        cls.boss = cls._create_employee('boss', cls.other_role)

    @classmethod
    def _create_employee(cls, login, role):
        user = new_test_user(cls.env, login='occupancy_%s' % login, groups='industry_fsm.group_fsm_user', tz='America/Bogota')
        vals = {
            'name': login,
            'user_id': user.id,
            'resource_calendar_id': cls.calendar.id,
            'tz': 'America/Bogota',
        }
        if cls.has_payroll:
            # La nómina exige el contacto
            vals['partner_id'] = user.partner_id.id
        employee = cls.env['hr.employee'].create(vals)
        employee.resource_id.write({'role_ids': [(6, 0, role.ids)], 'default_role_id': role.id})
        return employee

    def _create_task(self, employees, start, end, project=None, **vals):
        """start y end: (día de marzo, hora Colombia)."""
        return self.env['project.task'].create({
            'name': 'Tarea',
            'project_id': (project or self.project).id,
            'user_ids': [(6, 0, employees.user_id.ids)],
            'planned_date_begin': datetime(2027, 3, start[0], start[1] + 5),
            'date_deadline': datetime(2027, 3, end[0], end[1] + 5),
            **vals,
        })

    def _occupancy(self, employee, first=1, last=5):
        return employee._get_occupancy(date(2027, 3, first), date(2027, 3, last))[employee.id]

    def _report(self, **vals):
        report = self.env['project.occupancy.report'].create({
            'date_from': date(2027, 3, 1), 'date_to': date(2027, 3, 5), **vals,
        })
        report.action_view_summary()
        return report

    def test_overlap_counts_once(self):
        """Dos tareas el lunes y martes: 16 h ocupadas, 32 h asignadas y 16 h cruzadas."""
        first = self._create_task(self.laura, (1, 8), (2, 17))
        second = self._create_task(self.laura, (1, 8), (2, 17), self.other_project)
        values = self._occupancy(self.laura)
        self.assertEqual(values['work_hours'], 40)
        self.assertEqual(values['assigned_hours'], 32)
        self.assertEqual(values['overlap_hours'], 16)
        self.assertEqual(values['occupied_hours'], 16)
        self.assertEqual(values['free_days'], [date(2027, 3, 3), date(2027, 3, 4), date(2027, 3, 5)])
        detail = {task['task']: task for task in values['tasks']}
        self.assertEqual(detail[first]['hours'], 16)
        self.assertEqual(detail[first]['overlap_hours'], 16)
        self.assertEqual(detail[first]['overlap_tasks'], second)

    def test_three_overlapping_tasks(self):
        """Tres tareas a la misma hora: la hora cruzada de cada tarea no se duplica."""
        for _index in range(3):
            self._create_task(self.laura, (1, 8), (1, 12))
        values = self._occupancy(self.laura)
        self.assertEqual((values['assigned_hours'], values['occupied_hours'], values['overlap_hours']), (12, 4, 8))
        self.assertEqual([task['overlap_hours'] for task in values['tasks']], [4, 4, 4])

    def test_shared_task_is_full_for_everyone(self):
        self._create_task(self.laura | self.angie, (1, 8), (1, 17))
        self.assertEqual(self._occupancy(self.laura)['occupied_hours'], 8)
        self.assertEqual(self._occupancy(self.angie)['occupied_hours'], 8)

    def test_holidays_and_schedule(self):
        """El festivo y las horas fuera del horario no cuentan; el periodo recorta la tarea."""
        if not self.has_payroll:
            self.skipTest('Sin nómina colombiana')
        year = self.env['hr.days.off.year'].search([('year', '=', '2027')]) \
            or self.env['hr.days.off.year'].create({'year': '2027'})
        self.env['hr.day.off'].create({'name': 'Festivo', 'date': '2027-03-03', 'year_id': year.id})
        self._create_task(self.laura, (3, 8), (9, 17))
        self._create_task(self.laura, (6, 8), (6, 12))
        values = self._occupancy(self.laura)
        self.assertEqual(values['work_hours'], 32)
        self.assertEqual(values['holiday_hours'], 8)
        self.assertEqual(values['absence_hours'], 0)
        self.assertEqual(values['occupied_hours'], 16)
        self.assertEqual(values['free_days'], [date(2027, 3, 1), date(2027, 3, 2)])

    def test_absences(self):
        """Descuentan las ausencias aprobadas; ni las pendientes ni las vacaciones en dinero."""
        if not self.has_payroll:
            self.skipTest('Sin nómina colombiana')
        vacation = self.env['hr.leave.type'].search([('category_type', '=', 'VAC')], limit=1)
        if not vacation:
            self.skipTest('La base no tiene tipos de ausencia de vacaciones')
        money = vacation.copy({'name': 'Vacaciones en dinero de prueba', 'code': 'TEST_VAC_MONEY'})
        money.category_type = 'VAC_MONEY'
        leave_types = {'VAC': vacation, 'VAC_MONEY': money}
        contract = self.env['hr.contract'].search([], limit=1)
        if not contract:
            self.skipTest('La base no tiene contratos')
        for day, category, state in ((1, 'VAC', 'validated'), (2, 'VAC', 'confirm'), (3, 'VAC_MONEY', 'validated')):
            leave = self.env['hr.leave'].create({
                'contract_id': contract.id,
                'employee_id': self.laura.id,
                'leave_type_id': leave_types[category].id,
                'date_start': date(2027, 3, day),
                'date_end': date(2027, 3, day),
            })
            leave.write({'state': state, 'employee_id': self.laura.id})
        values = self._occupancy(self.laura)
        self.assertEqual(values['absence_hours'], 8)
        self.assertEqual(values['work_hours'], 32)
        self.assertNotIn(date(2027, 3, 1), values['free_days'])

    def test_ignored_tasks(self):
        self._create_task(self.laura, (1, 8), (1, 17), state='1_canceled')
        values = self._occupancy(self.laura)
        self.assertEqual(values['occupied_hours'], 0)
        self.assertFalse(values['tasks'])

    def test_tags_ignored_by_role(self):
        """Una etiqueta que no ocupa al rol deja de contar y de cruzarse, pero sigue ocupando a otros roles."""
        tag = self.env['project.tags'].create({'name': 'Desarrollo de prueba'})
        visit = self._create_task(self.laura | self.boss, (1, 8), (1, 17))
        development = self._create_task(self.laura | self.boss, (1, 8), (2, 17), tag_ids=[(6, 0, tag.ids)])
        self.assertEqual(self._occupancy(self.laura)['overlap_hours'], 8)
        self.role.occupancy_ignored_tag_ids = tag
        values = self._occupancy(self.laura)
        self.assertEqual((values['assigned_hours'], values['overlap_hours'], values['occupied_hours']), (8, 0, 8))
        self.assertEqual([task['task'] for task in values['tasks']], [visit])
        self.assertEqual(values['ignored_tasks'], [{'task': development, 'hours': 16}])
        self.assertIn(date(2027, 3, 2), values['free_days'])
        self.assertEqual(self._occupancy(self.boss)['overlap_hours'], 8)
        # Con varios roles manda el principal
        self.boss.resource_id.role_ids |= self.role
        self.assertEqual(self._occupancy(self.boss)['overlap_hours'], 8)
        self.boss.resource_id.default_role_id = self.role
        self.assertEqual(self._occupancy(self.boss)['overlap_hours'], 0)
        line = self._report(employee_ids=[(6, 0, self.laura.ids)]).line_ids
        self.assertEqual((line.task_count, line.ignored_hours), (1, 16))
        self.assertIn(development.code or development.name, line.summary)

    def test_partial_day(self):
        self._create_task(self.laura, (1, 8), (1, 12))
        self.assertEqual(self._occupancy(self.laura)['partial_days'], [(date(2027, 3, 1), 4)])

    def test_report_by_role(self):
        self._create_task(self.laura, (1, 8), (1, 17))
        report = self._report(role_ids=[(6, 0, self.role.ids)])
        self.assertEqual(report.line_ids.employee_id, self.laura | self.angie)
        line = report.line_ids.filtered(lambda l: l.employee_id == self.laura)
        self.assertEqual(line.available_hours, 32)
        self.assertEqual(line.occupancy_rate, 20)
        self.assertEqual(line.free_day_count, 4)
        self.assertEqual(line.task_ids.project_id, self.project)

    def test_report_status(self):
        """Asignar más horas de las laborables es sobrecarga aunque queden días libres."""
        for _index in range(3):
            self._create_task(self.laura, (1, 8), (2, 17))
        report = self._report(employee_ids=[(6, 0, self.laura.ids)])
        self.assertEqual(report.line_ids.occupancy_rate, 40)
        self.assertEqual(report.line_ids.status, 'overloaded')

    def test_wizard_as_fsm_manager(self):
        """Un administrador de Servicio de Campo sin permisos de RR. HH. genera resumen, detalle y Excel."""
        manager = new_test_user(
            self.env, login='occupancy_manager', groups='industry_fsm.group_fsm_manager', tz='America/Bogota')
        self._create_task(self.laura, (1, 8), (1, 17))
        form = Form(self.env['project.occupancy.report'].with_user(manager))
        form.date_from, form.date_to = date(2027, 3, 1), date(2027, 3, 5)
        form.role_ids.add(self.role)
        report = form.save()
        action = report.action_view_summary()
        line_model = self.env['project.occupancy.report.line'].with_user(manager).with_context(action['context'])
        self.assertEqual(len(line_model.search(action['domain'])), 2)
        detail = line_model.action_view_detail([])
        self.assertEqual(
            self.env['project.occupancy.report.task'].with_user(manager).search_count(detail['domain']), 1)
        content, extension = self.env['ir.actions.report'].with_user(manager)._render_xlsx(
            'project_odone.report_project_occupancy_xlsx', report.ids, {})
        self.assertEqual(extension, 'xlsx')
        self.assertTrue(content)

    def test_xlsx_detail_by_person(self):
        """El detalle es una sola hoja con una sección por persona, también sin tareas, enlazada desde el resumen."""
        self._create_task(self.laura, (1, 8), (1, 17), name='Solo de Laura')
        self._create_task(self.boss, (2, 8), (2, 12), name='Solo del gerente')
        employees = self.angie | self.boss | self.laura
        report = self._report(employee_ids=[(6, 0, employees.ids)])
        content, _extension = self.env['ir.actions.report']._render_xlsx(
            'project_odone.report_project_occupancy_xlsx', report.ids, {})
        book = load_workbook(io.BytesIO(content), data_only=True)
        self.assertEqual(len(book.sheetnames), 2)
        summary, detail = book.worksheets
        starts = {
            cell.value: int(cell.hyperlink.location.rpartition('!A')[2]) for (cell,) in summary['A5:A7']
        }
        self.assertEqual(set(starts), set(employees.mapped('name')))
        for employee in employees:
            self.assertEqual(detail.cell(starts[employee.name], 1).value, employee.name)
        # Secciones en orden alfabético (angie, boss, laura), cada una solo con sus tareas
        bounds = [starts[employee.name] for employee in employees] + [detail.max_row]
        self.assertEqual(bounds, sorted(bounds))
        for index, tasks in enumerate(([], ['Solo del gerente'], ['Solo de Laura'])):
            names = [detail.cell(row, 8).value for row in range(bounds[index], bounds[index + 1])]
            self.assertEqual([name for name in names if name], tasks)
        self.assertEqual(detail.cell(detail.max_row, 3).value, 12)

    def test_reload_shows_last_report_only(self):
        """Al recargar la página la acción vuelve a su dominio propio: no debe mezclar informes."""
        self._create_task(self.laura, (1, 8), (1, 17))
        for _index in range(2):
            report = self._report(employee_ids=[(6, 0, self.laura.ids)])
        for name, records in (('line', report.line_ids), ('task', report.task_ids)):
            action = self.env['ir.actions.act_window']._for_xml_id('project_odone.action_project_occupancy_report_%s' % name)
            domain = safe_eval(action['domain'], {'uid': self.env.uid})
            self.assertEqual(self.env[action['res_model']].search(domain), records)
        detail = self.env['project.occupancy.report.line'].action_view_detail([])
        self.assertEqual(detail['domain'], [('report_id', '=', report.id)])

    def _gantt_users(self, domain):
        result = self.env['project.task'].with_context(
            fsm_mode=1, gantt_start_date='2027-03-01', gantt_scale='week',
        ).get_gantt_data(
            domain + [('planned_date_begin', '<', '2027-03-08'), ('date_deadline', '>', '2027-03-01')],
            ['user_ids'], {'display_name': {}},
        )
        self.assertEqual(result['length'], len(result['groups']))
        ids = [group['user_ids'][0] for group in result['groups'] if group['user_ids']]
        return self.env['res.users'].browse(ids)

    def test_gantt_shows_only_filtered_people(self):
        """Filtrar a Laura oculta a Angie, aunque compartan la tarea, y a los demás usuarios."""
        self._create_task(self.laura | self.angie | self.boss, (1, 8), (1, 17))
        self._create_task(self.angie, (2, 8), (2, 17))
        laura, angie, boss = self.laura.user_id, self.angie.user_id, self.boss.user_id
        self.assertLessEqual(laura | angie | boss, self._gantt_users([]))
        self.assertEqual(self._gantt_users([('user_ids', 'in', laura.ids)]), laura)
        self.assertEqual(self._gantt_users([('user_ids', 'ilike', 'occupancy_laura')]), laura)
        self.assertEqual(
            self._gantt_users([('user_ids.name', 'ilike', laura.name), ('user_ids.active', 'in', [True, False])]),
            laura)
        self.assertEqual(self._gantt_users(['|', ('user_ids', 'in', laura.ids), ('user_ids', 'in', angie.ids)]), laura | angie)
        self.assertNotIn(laura, self._gantt_users([('user_ids', 'not in', laura.ids)]))
        # Un filtro que no es de personas no oculta a nadie
        self.assertLessEqual(laura | angie | boss, self._gantt_users([('project_id', '=', self.project.id)]))

    def test_gantt_by_role(self):
        """El rol muestra a todas sus personas, también a las que no tienen tareas."""
        self._create_task(self.laura | self.boss, (1, 8), (1, 17))
        # Hay recursos sin usuario: el rol se busca por el empleado
        self.env.flush_all()
        self.env.cr.execute('UPDATE resource_resource SET user_id = NULL WHERE id = %s', [self.laura.resource_id.id])
        self.env.invalidate_all()
        expected = self.laura.user_id | self.angie.user_id
        self.assertEqual(self._gantt_users([('assignee_role_ids', 'in', self.role.ids)]), expected)
        self.assertEqual(self._gantt_users([('assignee_role_ids', 'ilike', 'Consultor de prueba')]), expected)
        users = self._gantt_users([('assignee_role_ids', 'not in', self.role.ids)])
        self.assertIn(self.boss.user_id, users)
        self.assertFalse(users & expected)

    def test_role_search(self):
        task = self._create_task(self.laura, (1, 8), (1, 17))
        self.assertEqual(task.assignee_role_ids, self.role)
        domain = [('project_id', '=', self.project.id)]
        Task = self.env['project.task']
        self.assertEqual(Task.search(domain + [('assignee_role_ids', '=', self.role.id)]), task)
        self.assertFalse(Task.search(domain + [('assignee_role_ids', '=', self.other_role.id)]))
        self.assertFalse(Task.search(domain + [('assignee_role_ids', '=', False)]))
        self.assertEqual(Task.search(domain + [('assignee_role_ids', '!=', False)]), task)
