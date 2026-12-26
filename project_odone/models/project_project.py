# -*- coding: utf-8 -*-

from odoo import models, fields, _, api

from .account_analytic_line import HOUR_TYPE_SELECTION


class ProjectProject(models.Model):
    _inherit = 'project.project'

    implementation_version = fields.Integer(
        string='Versión de Implementación',
        tracking=True,
    )
    gap_task_count = fields.Integer(
        string='Tareas GAP Desarrollo',
        compute='_compute_gap_task_count',
    )
    default_hour_type = fields.Selection(
        selection=HOUR_TYPE_SELECTION,
        string='Tipo de hora por defecto',
        help='Si se deja vacío: Facturable si el proyecto tiene cliente; si no, Interno. '
             'Las horas de tickets siempre quedan como Soporte.',
    )
    phase_tracking = fields.Boolean(
        string='Seguimiento por fases',
        copy=False,
        help='La etapa del proyecto avanza sola a la primera fase que no esté completada.',
    )
    baseline_id = fields.Many2one(
        comodel_name='project.baseline',
        string='Línea base vigente',
        readonly=True,
        copy=False,
    )
    baseline_ids = fields.One2many(
        comodel_name='project.baseline',
        inverse_name='project_id',
        string='Líneas base',
    )
    baseline_count = fields.Integer(
        string='Líneas base',
        compute='_compute_schedule_performance',
    )
    planned_progress = fields.Float(
        string='% avance planeado',
        compute='_compute_schedule_performance',
        help='Avance que la línea base esperaba a hoy, ponderado por las horas de cada fase.',
    )
    real_progress = fields.Float(
        string='% avance real',
        compute='_compute_schedule_performance',
    )
    spi = fields.Float(
        string='SPI',
        compute='_compute_schedule_performance',
        digits=(16, 2),
        help='Desempeño del cronograma: % avance real ÷ % avance planeado a la fecha. Meta ≥ 0,95.',
    )
    phases_on_time_rate = fields.Float(
        string='% fases a tiempo',
        compute='_compute_schedule_performance',
        help='Fases completadas en o antes de su fin según la línea base ÷ fases completadas.',
    )
    average_delay_days = fields.Float(
        string='Días de retraso promedio',
        compute='_compute_schedule_performance',
        digits=(16, 1),
        help='Promedio de días entre el fin real y el fin de la línea base en las fases completadas tarde.',
    )
    invoiced_amount = fields.Monetary(
        string='Facturado',
        compute='_compute_profitability',
        help='Facturas de cliente publicadas en la cuenta analítica del proyecto (menos notas crédito).',
    )
    timesheet_cost = fields.Monetary(
        string='Costo de horas',
        compute='_compute_profitability',
        help='Horas registradas × costo por hora del consultor.',
    )
    margin_rate = fields.Float(
        string='% margen',
        compute='_compute_profitability',
        help='(Facturado − costo de horas) ÷ facturado.',
    )
    sold_hours = fields.Float(
        string='Horas vendidas',
        compute='_compute_profitability',
        help='Horas de servicio de los pedidos de venta confirmados con la cuenta analítica del proyecto.',
    )
    consumed_hours = fields.Float(
        string='Horas consumidas',
        compute='_compute_profitability',
    )
    consumed_sold_ratio = fields.Float(
        string='Consumidas ÷ vendidas',
        compute='_compute_profitability',
        digits=(16, 2),
        help='Meta ≤ 1.',
    )
    cpi = fields.Float(
        string='CPI',
        compute='_compute_profitability',
        digits=(16, 2),
        help='Desempeño de costo: valor ganado (avance real × horas de la línea base) ÷ horas registradas. Meta ≥ 1.',
    )
    phase_task_ids = fields.One2many(
        comodel_name='project.task',
        inverse_name='project_id',
        string='Fases',
        domain=[('is_phase', '=', True)],
    )
    phase_count = fields.Integer(
        string='Fases',
        compute='_compute_phase_count',
    )
    delayed_phase_count = fields.Integer(
        string='Fases retrasadas',
        compute='_compute_phase_count',
    )

    def _compute_gap_task_count(self):
        task_data = self.env['project.task']._read_group(
            [('project_id', 'in', self.ids), ('gap_development', '=', True)],
            ['project_id'],
            ['__count'],
        )
        counts = {project.id: count for project, count in task_data}
        for record in self:
            record.gap_task_count = counts.get(record.id, 0)

    @api.depends('phase_task_ids.phase_state')
    def _compute_phase_count(self):
        phase_data = self.env['project.task']._read_group(
            [('project_id', 'in', self.ids), ('is_phase', '=', True)],
            ['project_id', 'phase_state'],
            ['__count'],
        )
        counts = {}
        for project, phase_state, count in phase_data:
            counts.setdefault(project.id, {})[phase_state] = count
        for record in self:
            project_counts = counts.get(record.id, {})
            record.phase_count = sum(project_counts.values())
            record.delayed_phase_count = project_counts.get('delayed', 0)

    def _compute_schedule_performance(self):
        now = fields.Datetime.now()
        for project in self:
            project.baseline_count = len(project.baseline_ids)
            lines = project.baseline_id.line_ids.filtered('task_id')
            weights = {line: line.allocated_hours for line in lines}
            if not any(weights.values()):
                weights = {line: 1.0 for line in lines}
            total = sum(weights.values())
            planned = real = 0.0
            for line, weight in weights.items():
                planned += weight * line._planned_fraction(now)
                real += weight * line.task_id._get_phase_real_fraction()
            project.planned_progress = planned / total * 100.0 if total else 0.0
            project.real_progress = real / total * 100.0 if total else 0.0
            project.spi = real / planned if planned else 0.0
            done = project.phase_task_ids.filtered(lambda t: t.phase_state == 'done' and t.baseline_date_deadline)
            late = done.filtered(lambda t: t.phase_delay_days > 0)
            project.phases_on_time_rate = (len(done) - len(late)) / len(done) * 100.0 if done else 0.0
            project.average_delay_days = sum(late.mapped('phase_delay_days')) / len(late) if late else 0.0

    def _compute_profitability(self):
        Line = self.env['account.analytic.line'].sudo()
        for project in self:
            account = project.account_id
            invoiced = 0.0
            if account:
                invoiced = sum(Line.search([
                    ('account_id', '=', account.id),
                    ('category', '=', 'invoice'),
                ]).mapped('amount'))
            timesheets = Line.search([('project_id', '=', project.id)])
            cost = -sum(timesheets.mapped('amount'))
            consumed = sum(timesheets.mapped('unit_amount'))
            orders = self.env['sale.order'].sudo().search([
                ('project_account_id', '=', account.id),
                ('state', '=', 'sale'),
            ]) if account else self.env['sale.order']
            sold = sum(orders.mapped('planning_required_hours'))
            phases = project.phase_task_ids
            baseline_lines = project.baseline_id.line_ids.filtered('task_id')
            budget = sum(baseline_lines.mapped('allocated_hours')) if baseline_lines else sum(phases.mapped('allocated_hours'))
            project.invoiced_amount = invoiced
            project.timesheet_cost = cost
            project.margin_rate = (invoiced - cost) / invoiced * 100.0 if invoiced else 0.0
            project.sold_hours = sold
            project.consumed_hours = consumed
            project.consumed_sold_ratio = consumed / sold if sold else 0.0
            earned = budget * project.real_progress / 100.0 if budget else 0.0
            project.cpi = earned / consumed if consumed else 0.0

    def write(self, vals):
        res = super().write(vals)
        if vals.get('stage_id'):
            stage = self.env['project.project.stage'].browse(vals['stage_id'])
            if stage.take_baseline:
                self.filtered(lambda p: p.phase_tracking and not p.baseline_id)._create_baseline(
                    _('Automática al pasar a %s') % stage.name
                )
        return res

    def _create_baseline(self, reason):
        """Congela fechas y horas de las fases del proyecto."""
        Baseline = self.env['project.baseline'].sudo()
        for project in self:
            phases = project.phase_task_ids.sorted(lambda t: (t.project_phase_id.sequence, t.project_phase_id.id, t.id))
            baseline = Baseline.create({
                'name': _('%(project)s · línea base %(number)s') % {
                    'project': project.name,
                    'number': len(project.baseline_ids) + 1,
                },
                'project_id': project.id,
                'reason': reason,
                'line_ids': [fields.Command.create({
                    'task_id': phase.id,
                    'project_phase_id': phase.project_phase_id.id,
                    'sequence': index,
                    'planned_date_begin': phase.planned_date_begin,
                    'date_deadline': phase.date_deadline,
                    'allocated_hours': phase.allocated_hours,
                }) for index, phase in enumerate(phases)],
            })
            project.sudo().baseline_id = baseline
            project.message_post(body=_('Se aprobó la línea base del cronograma: %s') % (reason or ''))

    def action_open_baseline_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Aprobar línea base'),
            'res_model': 'project.baseline.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    def action_view_baselines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Líneas base de %s') % self.name,
            'res_model': 'project.baseline',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    @api.model_create_multi
    def create(self, vals_list):
        projects = super().create(vals_list)
        if not self.env.context.get('project_skip_auto_phases'):
            projects.filtered(
                lambda p: p.company_id.project_auto_phases if p.company_id else self.env.company.project_auto_phases
            ).filtered(lambda p: not p.is_fsm)._generate_phases()
        return projects

    def copy(self, default=None):
        # Las fases del proyecto original se copian con sus tareas
        return super(ProjectProject, self.with_context(project_skip_auto_phases=True)).copy(default)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        for project, vals in zip(self, vals_list):
            vals.setdefault('phase_tracking', project.phase_tracking)
        return vals_list

    def _get_phase_stages(self):
        self.ensure_one()
        return self.env['project.project.stage'].search([
            ('is_phase', '=', True),
            ('company_id', 'in', [False, self.company_id.id or self.env.company.id]),
        ])

    def _generate_phases(self):
        """Crea las tareas de fase que le falten al proyecto y activa el seguimiento por fases."""
        vals_list = []
        for project in self:
            existing_phases = project.phase_task_ids.project_phase_id
            task_stage = project.type_ids.filtered(lambda s: s.stage_type == 'planned')[:1] or project.type_ids[:1]
            # En un proyecto en curso, las fases anteriores a su etapa actual se crean completadas
            current_stage = project.sudo().stage_id if project.sudo().stage_id.is_phase else False
            for phase in project._get_phase_stages() - existing_phases:
                passed = current_stage and (phase.sequence, phase.id) < (current_stage.sequence, current_stage.id)
                vals_list.append({
                    'name': phase.name,
                    'project_id': project.id,
                    'is_phase': True,
                    'project_phase_id': phase.id,
                    'stage_id': task_stage.id,
                    'phase_priority': '1',
                    'user_ids': False,
                    'state': '1_done' if passed else '01_in_progress',
                })
        if vals_list:
            self.env['project.task'].with_context(mail_create_nolog=True).create(vals_list)
        self.phase_tracking = True
        self._sync_stage_from_phases()

    def _sync_stage_from_phases(self):
        """Lleva la etapa del proyecto a la primera fase que no esté completada ni cancelada."""
        for project in self.filtered('phase_tracking'):
            open_phases = project.phase_task_ids.filtered(
                lambda t: t.phase_state not in ('done', 'canceled') and t.project_phase_id
            ).sorted(lambda t: (t.project_phase_id.sequence, t.project_phase_id.id))
            current_phase = open_phases[:1].project_phase_id
            if current_phase and project.sudo().stage_id != current_phase:
                project.sudo().stage_id = current_phase

    def action_generate_phases(self):
        self._generate_phases()
        return self.action_view_phases()

    def action_view_phases(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('project_odone.action_project_phase_task')
        action['name'] = _('Fases de %s') % self.name
        action['domain'] = [('project_id', '=', self.id), ('is_phase', '=', True)]
        action['context'] = {
            'default_project_id': self.id,
            'default_is_phase': True,
        }
        return action

    def action_view_gap_tasks(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('GAP Desarrollo'),
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'views': [
                (self.env.ref('project_odone.project_task_gap_view_tree').id, 'list'),
                (False, 'form'),
            ],
            'search_view_id': self.env.ref('project_odone.project_task_gap_view_search').id,
            'domain': [('project_id', '=', self.id), ('gap_development', '=', True)],
            'context': {
                'default_project_id': self.id,
                'default_gap_development': True,
            },
        }

    def action_open_resource_availability(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Disponibilidad de recursos'),
            'res_model': 'project.resource.availability.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_project_id': self.id},
        }
