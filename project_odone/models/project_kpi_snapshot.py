# -*- coding: utf-8 -*-

from datetime import datetime, time, timedelta

from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import format_date


class ProjectKpiSnapshot(models.Model):
    _name = 'project.kpi.snapshot'
    _description = 'Foto semanal de indicadores'
    _order = 'week_start desc, snapshot_type, id'

    snapshot_type = fields.Selection(
        selection=[
            ('consultant', 'Consultor'),
            ('project', 'Proyecto'),
            ('process', 'Especialidad'),
        ],
        string='Tipo',
        required=True,
        index=True,
    )
    week_start = fields.Date(
        string='Semana',
        required=True,
        index=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Compañía',
        required=True,
        default=lambda self: self.env.company,
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Consultor',
        index=True,
    )
    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyecto',
        index=True,
    )
    manager_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Gerente / jefe',
    )
    process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad',
    )
    # Asignación (1-5)
    net_capacity = fields.Float(string='Capacidad neta (h)')
    planned_hours = fields.Float(string='Horas planificadas')
    allocation_rate = fields.Float(string='1. % asignación', aggregator='avg')
    is_overloaded = fields.Boolean(string='2. Sobrecargado')
    is_bench = fields.Boolean(string='3. En banca')
    project_count = fields.Integer(string='4. Proyectos simultáneos', aggregator='max')
    demand_hours = fields.Float(string='Horas demandadas (12 semanas)')
    free_hours = fields.Float(string='Horas libres (12 semanas)')
    gap_hours = fields.Float(string='5. Brecha por especialidad (h)')
    # Productividad (6-9)
    registered_hours = fields.Float(string='Horas registradas')
    utilization_rate = fields.Float(string='6. % utilización real', aggregator='avg')
    billability_rate = fields.Float(string='7. % facturabilidad', aggregator='avg')
    unplanned_rate = fields.Float(string='8. % carga no planificada', aggregator='avg')
    registration_ok = fields.Boolean(string='9. Registro de horas al día')
    # Eficiencia (10-12)
    estimation_deviation = fields.Float(string='10. Desviación de estimación', digits=(16, 2), aggregator='avg')
    plan_compliance_rate = fields.Float(string='11. % cumplimiento del plan', aggregator='avg')
    reschedule_rate = fields.Float(string='12. % reprogramación', aggregator='avg')
    # Cronograma (13-15)
    spi = fields.Float(string='13. SPI', digits=(16, 2), aggregator='avg')
    phases_on_time_rate = fields.Float(string='14. % fases a tiempo', aggregator='avg')
    average_delay_days = fields.Float(string='15. Días de retraso promedio', digits=(16, 1), aggregator='avg')
    delayed_phase_count = fields.Integer(string='Fases retrasadas')
    # Rentabilidad (16-18)
    cpi = fields.Float(string='16. CPI', digits=(16, 2), aggregator='avg')
    margin_rate = fields.Float(string='17. % margen', aggregator='avg')
    consumed_sold_ratio = fields.Float(string='18. Horas consumidas ÷ vendidas', digits=(16, 2), aggregator='avg')

    _snapshot_uniq = models.Constraint(
        'UNIQUE (snapshot_type, week_start, employee_id, project_id, process_id)',
        'La foto de esta semana ya existe.',
    )

    @api.depends('snapshot_type', 'week_start', 'employee_id', 'project_id', 'process_id')
    def _compute_display_name(self):
        for record in self:
            subject = record.employee_id or record.project_id or record.process_id
            record.display_name = '%s · %s' % (
                subject.display_name or '',
                format_date(self.env, record.week_start) if record.week_start else '',
            )

    def write(self, vals):
        if not self.env.context.get('kpi_snapshot_write'):
            raise UserError(_('La foto semanal no se puede modificar.'))
        return super().write(vals)

    @api.model
    def _take(self, week_start):
        """Congela los indicadores de la semana (lunes a domingo). Si ya existe, no la cambia."""
        Week = self.env['project.capacity.week'].sudo()
        week_end = week_start + timedelta(days=6)
        existing = self.sudo().search([('week_start', '=', week_start)])
        done = {
            (r.snapshot_type, (r.employee_id or r.project_id or r.process_id).id)
            if r.snapshot_type != 'process' else (r.snapshot_type, r.process_id.id)
            for r in existing
        }
        vals_list = []

        rows = Week._refresh(week_start, week_end)
        # La capacidad vendible y la brecha miran 12 semanas adelante
        Week._refresh(week_start + timedelta(weeks=1), week_start + timedelta(weeks=12))
        # El estado de las fases depende de la fecha: se actualiza antes de congelarlo
        open_phases = self.env['project.task'].sudo().search([
            ('is_phase', '=', True),
            ('phase_state', 'in', ('planned', 'in_progress', 'delayed')),
        ])
        self.env.add_to_compute(self.env['project.task']._fields['phase_state'], open_phases)
        open_phases.flush_recordset(['phase_state'])
        threshold = self.env.company.planning_overload_threshold
        for row in rows:
            if ('consultant', row.employee_id.id) in done:
                continue
            vals_list.append({
                'snapshot_type': 'consultant',
                'week_start': week_start,
                'company_id': row.company_id.id,
                'employee_id': row.employee_id.id,
                'manager_user_id': row.manager_user_id.id,
                'process_id': row.process_id.id,
                'net_capacity': row.net_capacity,
                'planned_hours': row.planned_hours,
                'allocation_rate': row.allocation_rate,
                'is_overloaded': row.allocation_rate > threshold,
                'is_bench': row.allocation_rate < 40,
                'project_count': row.project_count,
                'registered_hours': row.registered_hours,
                'utilization_rate': row.utilization_rate,
                'billability_rate': row.billability_rate,
                'unplanned_rate': row.unplanned_rate,
                'registration_ok': row.registration_ok,
                'plan_compliance_rate': row.plan_compliance_rate,
            })

        start_dt = datetime.combine(week_start, time.min)
        end_dt = datetime.combine(week_end + timedelta(days=1), time.min)
        projects = self.env['project.project'].sudo().search([('phase_tracking', '=', True)])
        for project in projects:
            if ('project', project.id) in done:
                continue
            phases = project.phase_task_ids
            required = sum(phases.mapped(lambda t: t.baseline_hours or t.allocated_hours))
            registered = sum(phases.mapped('phase_effective_hours'))
            slots = self.env['planning.slot'].sudo().search([
                ('project_id', '=', project.id),
                ('start_datetime', '<', end_dt),
                ('end_datetime', '>', start_dt),
            ])
            sessions = slots.filtered('calendar_event_id')
            rescheduled = sessions.filtered(
                lambda s: s.reschedule_count or 'declined' in s.calendar_event_id.attendee_ids.mapped('state')
            )
            vals_list.append({
                'snapshot_type': 'project',
                'week_start': week_start,
                'company_id': project.company_id.id or self.env.company.id,
                'project_id': project.id,
                'manager_user_id': project.user_id.id,
                'estimation_deviation': registered / required if required else 0.0,
                'reschedule_rate': len(rescheduled) / len(sessions) * 100.0 if sessions else 0.0,
                'spi': project.spi,
                'phases_on_time_rate': project.phases_on_time_rate,
                'average_delay_days': project.average_delay_days,
                'delayed_phase_count': len(phases.filtered(lambda t: t.phase_state == 'delayed')),
                'cpi': project.cpi,
                'margin_rate': project.margin_rate,
                'consumed_sold_ratio': project.consumed_sold_ratio,
            })

        horizon_end = datetime.combine(week_start + timedelta(weeks=12), time.min)
        sellable = {row['process_id']: row for row in Week.get_sellable_capacity(horizons=(12,))['rows']}
        for process in self.env['project.process'].sudo().search([]):
            if ('process', process.id) in done:
                continue
            demand = sum(self.env['planning.slot'].sudo().search([
                ('resource_id', '=', False),
                ('role_id.process_id', '=', process.id),
                ('start_datetime', '<', horizon_end),
                ('end_datetime', '>', start_dt),
            ]).mapped('allocated_hours'))
            free = sellable[process.id]['cells'][0]['free'] if process.id in sellable else 0.0
            if not demand and process.id not in sellable:
                continue
            vals_list.append({
                'snapshot_type': 'process',
                'week_start': week_start,
                'process_id': process.id,
                'demand_hours': demand,
                'free_hours': free,
                'gap_hours': demand - free,
            })
        return self.sudo().create(vals_list)

    @api.model
    def _cron_take_snapshot(self):
        """Viernes al cierre: foto de la semana en curso."""
        today = fields.Date.context_today(self)
        return self._take(today - timedelta(days=today.weekday()))

    # ------------------------------------------------------------------ #
    # Resumen del lunes
    # ------------------------------------------------------------------ #

    @api.model
    def _get_out_of_target(self, snapshots):
        """Cifras fuera de meta de una foto semanal, según las metas de la tarea."""
        consultants, projects = [], []
        for row in snapshots.filtered(lambda r: r.snapshot_type == 'consultant'):
            issues = []
            if row.is_overloaded:
                issues.append(_('sobrecarga %.1f %%') % row.allocation_rate)
            if row.is_bench and row.net_capacity:
                issues.append(_('en banca %.1f %%') % row.allocation_rate)
            if row.net_capacity and not row.registration_ok:
                issues.append(_('registro de horas incompleto (%.1f h)') % row.registered_hours)
            if row.net_capacity and row.billability_rate < 70:
                issues.append(_('facturabilidad %.1f %%') % row.billability_rate)
            if issues:
                consultants.append({'name': row.employee_id.name, 'manager': row.manager_user_id, 'issues': issues})
        for row in snapshots.filtered(lambda r: r.snapshot_type == 'project'):
            issues = []
            if row.spi and row.spi < 0.95:
                issues.append(_('SPI %.2f') % row.spi)
            if row.cpi and row.cpi < 1:
                issues.append(_('CPI %.2f') % row.cpi)
            if row.delayed_phase_count:
                issues.append(_('%s fases retrasadas') % row.delayed_phase_count)
            if row.consumed_sold_ratio > 1:
                issues.append(_('horas consumidas %.2f veces las vendidas') % row.consumed_sold_ratio)
            if row.estimation_deviation > 1.1:
                issues.append(_('desviación de estimación %.2f') % row.estimation_deviation)
            if issues:
                projects.append({'name': row.project_id.name, 'manager': row.manager_user_id, 'issues': issues})
        return consultants, projects

    @api.model
    def _send_weekly_summary(self, week_start):
        snapshots = self.sudo().search([('week_start', '=', week_start)])
        if not snapshots:
            return self.env['mail.mail']
        consultants, projects = self._get_out_of_target(snapshots)
        base_url = self.get_base_url()
        action = self.env.ref('project_odone.action_project_pmo_dashboard')
        link = '%s/web#action=%s' % (base_url, action.id)
        recipients = {user: (consultants, projects) for user in self.env.company.pmo_summary_user_ids}
        for user in {p['manager'] for p in projects} | {c['manager'] for c in consultants}:
            if user and user not in recipients:
                recipients[user] = (
                    [c for c in consultants if c['manager'] == user],
                    [p for p in projects if p['manager'] == user],
                )
        mails = self.env['mail.mail']
        week_label = format_date(self.env, week_start)
        for user, (user_consultants, user_projects) in recipients.items():
            if not user.email or not (user_consultants or user_projects):
                continue
            body = self.env['ir.qweb']._render('project_odone.pmo_weekly_summary_mail', {
                'user': user,
                'week_label': week_label,
                'consultants': user_consultants,
                'projects': user_projects,
                'link': link,
            })
            mails |= self.env['mail.mail'].sudo().create({
                'subject': _('Resumen semanal PMO: semana del %s') % week_label,
                'body_html': body,
                'email_to': user.email_formatted,
                'email_from': self.env.company.email_formatted or self.env.user.email_formatted,
                'auto_delete': True,
            })
        return mails

    @api.model
    def _cron_weekly_summary(self):
        """Lunes temprano: resumen de la semana anterior con las cifras fuera de meta."""
        today = fields.Date.context_today(self)
        return self._send_weekly_summary(today - timedelta(days=today.weekday()) - timedelta(weeks=1))
