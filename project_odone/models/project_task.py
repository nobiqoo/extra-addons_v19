# -*- coding: utf-8 -*-

from odoo import models, fields, _, api, Command
from odoo.exceptions import ValidationError, UserError
from odoo.fields import Domain
from odoo.tools import is_html_empty
import logging
from pytz import utc
_logger = logging.getLogger(__name__)

FSM_CALENDAR_SYNC_FIELDS = {
    'planned_date_begin', 'date_deadline', 'user_ids', 'state', 'partner_id', 'name', 'project_id', 'active',
}

PHASE_STATE_SELECTION = [
    ('planned', 'Planificado'),
    ('in_progress', 'En curso'),
    ('delayed', 'Retrasado'),
    ('paused', 'Pausado'),
    ('done', 'Completado'),
    ('canceled', 'Cancelado'),
]

class ProjectTask(models.Model):
    _inherit = 'project.task'

    developer_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Desarrollador',
        tracking=True,
    )
    consultant_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Consultor',
        tracking=True,
    )
    consultant_allocated_hours = fields.Float(
        string='Tiempo estimado pruebas'
    )
    developer_allocated_hours = fields.Float(
        string='Horas desarrollo',
        tracking=True,
        help='Horas estimadas para el desarrollo de la tarea.',
    )
    required_date = fields.Date(
        string='Fecha requerida',
        tracking=True,
        help='Fecha en la que se necesita la tarea terminada.',
    )
    color = fields.Integer(
        compute='_compute_color'
    )
    project_template_id = fields.Many2one(
        comodel_name='project.task.template',
        string='Plantilla de tarea'
    )
    is_in_execution = fields.Boolean(
        string='En ejecución',
        compute='_compute_is_in_execution'
    )
    allow_modify_description = fields.Boolean(
        string='Permite modificar descripción',
        compute='_compute_allow_modify_description',
    )
    can_load_template = fields.Boolean(
        string='Puede cargar plantilla',
        compute='_compute_can_load_template',
    )
    sign_request_id = fields.Many2one(
        comodel_name='sign.request',
        string='Solicitud de Firma',
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    sign_request_state = fields.Selection(
        related='sign_request_id.state',
        string='Estado de Firma',
        store=False,
    )
    can_send_for_signature = fields.Boolean(
        string='Puede enviar para firma',
        compute='_compute_can_send_for_signature',
    )
    survey_input_id = fields.Many2one(
        comodel_name='survey.user_input',
        string='Respuesta de encuesta de satisfacción',
        readonly=True,
        copy=False,
    )
    enable_satisfaction_survey = fields.Boolean(
        related='stage_id.enable_satisfaction_survey',
        string='Encuesta habilitada',
        store=False,
    )
    client_planned_date_begin = fields.Datetime(
        string='Fecha inicial planeada cliente',
        tracking=True,
    )
    client_date_deadline = fields.Datetime(
        string='Fecha fin planeada cliente',
        tracking=True,
    )
    gap_development = fields.Boolean(
        string='GAP Desarrollo',
        tracking=True,
    )
    gap_model_id = fields.Many2one(
        comodel_name='ir.model',
        string='Modelo',
        ondelete='set null',
        tracking=True,
    )
    gap_process_id = fields.Many2one(
        comodel_name='project.process',
        string='Proceso',
        tracking=True,
    )
    gap_standard_functionality = fields.Html(
        string='Funcionalidad Estándar',
    )
    gap_description = fields.Html(
        string='GAP',
    )
    gap_proposed_solution = fields.Html(
        string='Solución Propuesta',
    )
    gap_consultant_id = fields.Many2one(
        comodel_name='res.users',
        string='Consultor Responsable',
        default=lambda self: self.env.user,
        tracking=True,
    )
    planning_slot_ids = fields.One2many(
        comodel_name='planning.slot',
        inverse_name='task_id',
        string='Turnos de planificación',
    )
    planning_slot_count = fields.Integer(
        string='Turnos',
        compute='_compute_planning_slot_count',
    )
    is_phase = fields.Boolean(
        string='Es fase',
        index=True,
    )
    project_phase_id = fields.Many2one(
        comodel_name='project.project.stage',
        string='Fase',
        domain=[('is_phase', '=', True)],
        tracking=True,
    )
    phase_priority = fields.Selection(
        selection=[
            ('0', 'Baja'),
            ('1', 'Media'),
            ('2', 'Alta'),
        ],
        string='Prioridad de la fase',
        default='1',
    )
    phase_paused = fields.Boolean(
        string='Fase pausada',
        tracking=True,
    )
    phase_state = fields.Selection(
        selection=PHASE_STATE_SELECTION,
        string='Estado de la fase',
        compute='_compute_phase_state',
        store=True,
    )
    phase_effective_hours = fields.Float(
        string='Horas registradas de la fase',
        compute='_compute_phase_hours',
        help='Horas registradas en la tarea de fase, sus subtareas y las tareas del proyecto asociadas a la fase.',
    )
    phase_progress = fields.Float(
        string='% avance de la fase',
        compute='_compute_phase_hours',
    )
    planned_slot_hours = fields.Float(
        string='Horas planificadas en turnos',
        compute='_compute_planned_slot_hours',
    )
    planned_real_ratio = fields.Float(
        string='Real ÷ planificado',
        compute='_compute_planned_slot_hours',
        digits=(16, 2),
    )
    phase_done_date = fields.Datetime(
        string='Fin real de la fase',
        copy=False,
        readonly=True,
    )
    baseline_line_id = fields.Many2one(
        comodel_name='project.baseline.line',
        string='Línea base',
        compute='_compute_baseline_values',
    )
    baseline_date_begin = fields.Datetime(
        string='Inicio (línea base)',
        compute='_compute_baseline_values',
    )
    baseline_date_deadline = fields.Datetime(
        string='Fin (línea base)',
        compute='_compute_baseline_values',
    )
    baseline_hours = fields.Float(
        string='Horas (línea base)',
        compute='_compute_baseline_values',
    )
    estimation_deviation = fields.Float(
        string='Desviación de estimación',
        compute='_compute_baseline_values',
        digits=(16, 2),
        help='Horas registradas ÷ horas requeridas de la fase (de la línea base si existe). Meta entre 0,9 y 1,1.',
    )
    estimation_ok = fields.Boolean(
        string='Estimación en meta',
        compute='_compute_baseline_values',
    )
    phase_delay_days = fields.Integer(
        string='Días de retraso',
        compute='_compute_baseline_values',
        help='Días entre el fin de la línea base y el fin real (o hoy, si la fase sigue abierta).',
    )
    assignee_role_ids = fields.Many2many(
        comodel_name='planning.role',
        string='Rol del asignado',
        compute='_compute_assignee_role_ids',
        search='_search_assignee_role_ids',
        help='Roles de planificación de las personas asignadas. Se configuran en Servicio de campo → '
             'Configuración → Roles.',
    )
    calendar_event_id = fields.Many2one(
        comodel_name='calendar.event',
        string='Evento de calendario',
        readonly=True,
        copy=False,
        ondelete='set null',
    )

    _client_planned_dates_check = models.Constraint(
        'CHECK ((client_planned_date_begin <= client_date_deadline))',
        'La fecha inicial planeada cliente debe ser anterior a la fecha final planeada cliente.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('parent_id'):
                # Una subtarea nunca es fase (no hereda el default_is_phase de la acción de fases)
                # y queda en la fase de su tarea padre
                vals['is_phase'] = False
                parent = self.browse(vals['parent_id']).sudo()
                if parent.project_phase_id and not vals.get('project_phase_id'):
                    vals['project_phase_id'] = parent.project_phase_id.id
            if 'project_phase_id' not in vals and not vals.get('is_phase') and vals.get('project_id'):
                # Los requerimientos nuevos quedan en la fase en curso del proyecto
                project = self.env['project.project'].browse(vals['project_id']).sudo()
                if project.phase_tracking and project.stage_id.is_phase:
                    vals['project_phase_id'] = project.stage_id.id
        tasks = super().create(vals_list)
        tasks.filtered('is_phase').project_id._sync_stage_from_phases()
        tasks.filtered('is_fsm')._sync_calendar_event()
        return tasks

    def write(self, vals):
        if 'stage_id' in vals:
            stage = self.env['project.task.type'].browse(vals['stage_id'])
            if stage and stage.stage_type:
                if stage.stage_type in ('test', 'done', 'production') and not self.timesheet_ids:
                    raise ValidationError('Por favor llene el registro de horas para avanzar a la siguiente etapa.')
        res = super().write(vals)
        if {'stage_id', 'state', 'is_phase', 'project_phase_id', 'phase_paused'} & set(vals):
            self.filtered('is_phase')._update_phase_done_date()
            self.filtered('is_phase').project_id._sync_stage_from_phases()
        if FSM_CALENDAR_SYNC_FIELDS & set(vals):
            self.filtered(lambda t: t.is_fsm or t.calendar_event_id)._sync_calendar_event()
        return res

    def _should_have_calendar_event(self):
        self.ensure_one()
        has_calendar_slot = self.env['planning.slot'].search_count([
            ('task_id', '=', self.id),
            ('send_to_calendar', '=', True),
        ], limit=1)
        return bool(
            self.active and self.is_fsm and self.state != '1_canceled' and not has_calendar_slot
            and self.planned_date_begin and self.date_deadline and self.user_ids
        )

    def _sync_calendar_event(self):
        """Mantiene un evento por visita de Servicio de Campo, con los técnicos como asistentes."""
        Event = self.env['calendar.event']
        if not Event._planning_bridge_enabled():
            return
        for task in self.exists():
            event = task.calendar_event_id
            if task._should_have_calendar_event():
                partner = task.partner_id or task.project_id.partner_id
                values = Event._planning_bridge_values(
                    name_parts=[partner.name, task.project_id.name, task.name, _('Presencial')],
                    organizer=task.project_id.user_id or self.env.user,
                    users=task.user_ids,
                    start=task.planned_date_begin,
                    stop=task.date_deadline,
                    onsite=True,
                    partner=partner,
                    record=task,
                )
                values['fsm_task_id'] = task.id
                event = Event._planning_bridge_upsert(event, values)
                if task.calendar_event_id != event:
                    task.calendar_event_id = event
            elif event:
                task.calendar_event_id = False
                Event._planning_bridge_remove(event)

    @api.depends('planning_slot_ids.allocated_hours')
    def _compute_planned_slot_hours(self):
        for task in self:
            planned = sum(task.planning_slot_ids.mapped('allocated_hours'))
            task.planned_slot_hours = planned
            real = task.phase_effective_hours if task.is_phase else task.effective_hours
            task.planned_real_ratio = real / planned if planned else 0.0

    def _update_phase_done_date(self):
        for phase in self:
            if phase.phase_state == 'done' and not phase.phase_done_date:
                phase.phase_done_date = fields.Datetime.now()
            elif phase.phase_state != 'done' and phase.phase_done_date:
                phase.phase_done_date = False

    def _get_phase_real_fraction(self):
        """Avance real de la fase entre 0 y 1: completa = 1; si no, horas registradas ÷ requeridas."""
        self.ensure_one()
        if self.phase_state == 'done':
            return 1.0
        return min(self.phase_progress, 100.0) / 100.0

    def _compute_baseline_values(self):
        now = fields.Datetime.now()
        for task in self:
            line = task.project_id.baseline_id.line_ids.filtered(lambda l: l.task_id == task._origin)[:1] \
                if task.is_phase else self.env['project.baseline.line']
            task.baseline_line_id = line
            task.baseline_date_begin = line.planned_date_begin
            task.baseline_date_deadline = line.date_deadline
            task.baseline_hours = line.allocated_hours
            required = line.allocated_hours or task.allocated_hours
            task.estimation_deviation = task.phase_effective_hours / required if task.is_phase and required else 0.0
            task.estimation_ok = 0.9 <= task.estimation_deviation <= 1.1
            deadline = line.date_deadline or (task.date_deadline if task.is_phase else False)
            end = task.phase_done_date or (now if task.phase_state not in ('done', 'canceled') else False)
            task.phase_delay_days = max((end - deadline).days, 0) if deadline and end else 0

    @api.constrains('is_phase', 'project_phase_id', 'project_id')
    def _check_unique_phase(self):
        for record in self.filtered(lambda t: t.is_phase and t.project_id):
            if not record.project_phase_id:
                raise ValidationError('La tarea de fase "%s" debe tener una fase.' % record.name)
            duplicated = self.search_count([
                ('id', '!=', record.id),
                ('project_id', '=', record.project_id.id),
                ('is_phase', '=', True),
                ('project_phase_id', '=', record.project_phase_id.id),
            ])
            if duplicated:
                raise ValidationError(
                    'El proyecto %s ya tiene la fase %s.' % (record.project_id.name, record.project_phase_id.name)
                )

    @api.depends('is_phase', 'state', 'stage_id', 'phase_paused', 'planned_date_begin', 'date_deadline')
    def _compute_phase_state(self):
        now = fields.Datetime.now()
        for record in self:
            stage_type = record.stage_id.stage_type
            if not record.is_phase:
                record.phase_state = False
            elif record.state == '1_canceled':
                record.phase_state = 'canceled'
            elif record.state == '1_done' or stage_type in ('done', 'production'):
                record.phase_state = 'done'
            elif record.phase_paused:
                record.phase_state = 'paused'
            elif record.date_deadline and record.date_deadline < now:
                record.phase_state = 'delayed'
            elif (record.planned_date_begin and record.planned_date_begin <= now) \
                    or stage_type in ('progress', 'test', 'returned'):
                record.phase_state = 'in_progress'
            else:
                record.phase_state = 'planned'

    def _compute_phase_hours(self):
        for record in self:
            record.phase_effective_hours = 0.0
            record.phase_progress = 0.0
            if not record.is_phase or not record._origin:
                continue
            tasks = record._origin | record._origin._get_all_subtasks()
            if record.project_phase_id:
                tasks |= self.search([
                    ('project_id', '=', record.project_id.id),
                    ('project_phase_id', '=', record.project_phase_id.id),
                    ('is_phase', '=', False),
                ])
            hours = sum(tasks.sudo().mapped('effective_hours'))
            record.phase_effective_hours = hours
            if record.allocated_hours:
                record.phase_progress = round(100.0 * hours / record.allocated_hours, 2)

    @api.model
    def _cron_update_phase_state(self):
        """El estado de la fase depende de la fecha de hoy: se recalcula a diario para marcar las retrasadas."""
        phases = self.search([
            ('is_phase', '=', True),
            ('phase_state', 'in', ('planned', 'in_progress', 'delayed')),
        ])
        already_delayed = phases.filtered(lambda t: t.phase_state == 'delayed')
        self.env.add_to_compute(self._fields['phase_state'], phases)
        phases.flush_recordset(['phase_state'])
        phases.project_id._sync_stage_from_phases()
        for phase in phases.filtered(lambda t: t.phase_state == 'delayed') - already_delayed:
            manager = phase.project_id.user_id
            if manager:
                phase.sudo().activity_schedule(
                    'mail.mail_activity_data_todo',
                    user_id=manager.id,
                    summary=_('Fase retrasada: %s') % phase.name,
                    note=_('La fase %(phase)s del proyecto %(project)s venció el %(date)s y no está completada.') % {
                        'phase': phase.name,
                        'project': phase.project_id.name,
                        'date': fields.Date.to_string(phase.date_deadline.date()),
                    },
                )

    @api.constrains(
        'gap_development', 'gap_model_id', 'gap_process_id',
        'gap_standard_functionality', 'gap_description',
        'gap_proposed_solution', 'gap_consultant_id',
    )
    def _check_gap_required_fields(self):
        for record in self:
            if not record.gap_development:
                continue
            missing = []
            if not record.gap_model_id:
                missing.append('Modelo')
            if not record.gap_process_id:
                missing.append('Proceso')
            if is_html_empty(record.gap_standard_functionality):
                missing.append('Funcionalidad Estándar')
            if is_html_empty(record.gap_description):
                missing.append('GAP')
            if is_html_empty(record.gap_proposed_solution):
                missing.append('Solución Propuesta')
            if not record.gap_consultant_id:
                missing.append('Consultor Responsable')
            if missing:
                raise ValidationError(
                    'Con el check "GAP Desarrollo" activo, los siguientes campos '
                    'son obligatorios: %s.' % ', '.join(missing)
                )

    @api.onchange('client_date_deadline')
    def _onchange_client_date_deadline(self):
        if not self.client_date_deadline:
            self.client_planned_date_begin = False

    @api.depends('planning_slot_ids')
    def _compute_planning_slot_count(self):
        slot_data = self.env['planning.slot']._read_group(
            [('task_id', 'in', self.ids)],
            ['task_id'],
            ['__count'],
        )
        counts = {task.id: count for task, count in slot_data}
        for record in self:
            record.planning_slot_count = counts.get(record.id, 0)

    def action_open_planning_assign_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Asignar consultores'),
            'res_model': 'project.task.assign.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_task_id': self.id},
        }

    def action_view_planning_slots(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Turnos de %s') % self.name,
            'res_model': 'planning.slot',
            'view_mode': 'gantt,list,form',
            'domain': [('task_id', '=', self.id)],
            'context': {
                'default_task_id': self.id,
                'default_project_id': self.project_id.id,
            },
        }

    def load_template(self):
        for record in self:
            if not record.stage_id.allow_load_template:
                raise ValidationError(
                    'Esta etapa no permite cargar plantillas. '
                    'Active "Permitir cargar plantilla de proyecto" en la etapa o mueva la tarea a la etapa correcta.'
                )
            if not record.project_template_id:
                raise ValidationError('Por favor seleccione una plantilla de tarea.')
            # Usar ORM para actualizar la descripción de forma segura
            record.write({
                'description': record.project_template_id.template
            })

    def action_send_scope_for_signature(self):
        """Genera un PDF del alcance de la tarea y crea una solicitud de firma."""
        self.ensure_one()
        if not self.description:
            raise UserError('La tarea no tiene descripción. Por favor complete la descripción antes de enviar.')

        # Determinar el partner del cliente (desde el proyecto o desde el socio del proyecto)
        partner = self.project_id.partner_id if self.project_id else False
        if not partner:
            raise UserError(
                'El proyecto no tiene un cliente asociado. '
                'Por favor asigne un cliente al proyecto antes de enviar el documento para firma.'
            )

        # Generar el PDF del reporte de alcance
        report = self.env.ref('project_odone.action_report_project_task_scope')
        pdf_content, _content_type = self.env['ir.actions.report'].sudo()._render_qweb_pdf(
            report, res_ids=self.ids
        )

        # Crear el attachment con el PDF
        attachment = self.env['ir.attachment'].sudo().create({
            'name': f'Alcance - {self.name}.pdf',
            'type': 'binary',
            'datas': __import__('base64').b64encode(pdf_content),
            'mimetype': 'application/pdf',
            'res_model': self._name,
            'res_id': self.id,
        })

        # Crear el sign.template desde el attachment
        sign_template = self.env['sign.template'].sudo().create({
            'attachment_id': attachment.id,
            'name': f'Alcance - {self.name}',
        })

        # Agregar campo de firma al final del documento
        signature_type = self.env['sign.item.type'].sudo().search(
            [('item_type', '=', 'signature')], limit=1
        )
        default_role = self.env.ref('sign.sign_item_role_default', raise_if_not_found=False)
        if signature_type and default_role:
            self.env['sign.item'].sudo().create({
                'template_id': sign_template.id,
                'type_id': signature_type.id,
                'responsible_id': default_role.id,
                'page': sign_template.num_pages or 1,
                'posX': 0.05,
                'posY': 0.22,
                'width': 0.35,
                'height': 0.06,
            })

        # Crear la solicitud de firma (forzar idioma es_CO para los correos)
        sign_request = self.env['sign.request'].with_context(lang='es_CO').sudo().create({
            'template_id': sign_template.id,
            'reference': f'Alcance aprobado: {self.name}',
            'subject': f'Documento de Alcance para firma: {self.name}',
            'request_item_ids': [Command.create({
                'partner_id': partner.id,
                'role_id': default_role.id if default_role else False,
                'signer_email': partner.email or '',
            })],
        })

        # Vincular la solicitud de firma a la tarea
        self.write({
            'sign_request_id': sign_request.id,
        })

        # Registrar en el chatter de la tarea
        self.message_post(
            body=_('Se creó solicitud de firma para el alcance de la tarea. Cliente: %s') % partner.name,
        )

        # Abrir la solicitud de firma para revisar y enviar
        return {
            'type': 'ir.actions.act_window',
            'name': 'Solicitud de Firma - Alcance',
            'res_model': 'sign.request',
            'res_id': sign_request.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_satisfaction_survey(self):
        """Crea o abre la respuesta de encuesta de satisfacción para esta tarea."""
        self.ensure_one()
        if not self.stage_id.enable_satisfaction_survey:
            raise UserError('La etapa actual no tiene habilitada la encuesta de satisfacción.')

        satisfaction_survey = self.env.ref(
            'project_odone.survey_task_satisfaction', raise_if_not_found=False
        )
        if not satisfaction_survey:
            raise UserError('No se encontró la encuesta de satisfacción. Contacte al administrador.')

        # Una sola respuesta por tarea
        if self.survey_input_id:
            # Abrir la respuesta ya existente
            return {
                'type': 'ir.actions.act_url',
                'url': self.survey_input_id.get_start_url(),
                'target': 'self',
            }

        # Crear nueva respuesta
        survey_input = self.env['survey.user_input'].create({
            'survey_id': satisfaction_survey.id,
            'partner_id': self.env.user.partner_id.id,
        })
        self.write({'survey_input_id': survey_input.id})

        return {
            'type': 'ir.actions.act_url',
            'url': survey_input.get_start_url(),
            'target': 'self',
        }

    def _compute_can_send_for_signature(self):
        for record in self:
            # Mostrar botón si: no hay solicitud vinculada, o la existente fue cancelada/rechazada/eliminada
            request = record.sign_request_id
            if not request:
                record.can_send_for_signature = True
            else:
                record.can_send_for_signature = request.state in ('canceled', 'refused')

    def action_open_sign_request(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Solicitud de Firma',
            'res_model': 'sign.request',
            'res_id': self.sign_request_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _compute_allow_modify_description(self):
        for record in self:
            record.allow_modify_description = bool(record.stage_id.allow_load_template)

    def _compute_can_load_template(self):
        for record in self:
            record.can_load_template = bool(
                record.stage_id.allow_load_template and record.project_template_id
            )

    def _compute_is_in_execution(self):
        for record in self:
            record.is_in_execution = True if record.stage_id.stage_type else False

    @api.depends('user_ids')
    def _compute_assignee_role_ids(self):
        roles_by_user = {}
        for employee in self.env['hr.employee'].sudo().search([('user_id', 'in', self.user_ids.ids)]):
            roles_by_user.setdefault(employee.user_id.id, self.env['planning.role'])
            roles_by_user[employee.user_id.id] |= employee.resource_id.role_ids
        for task in self:
            task.assignee_role_ids = self.env['planning.role'].union(
                *(roles_by_user.get(user.id, self.env['planning.role']) for user in task.user_ids)
            )

    @api.model
    def _get_users_with_role(self, operator, value):
        # Por el empleado: el usuario del recurso puede estar vacío o desactualizado
        return self.env['hr.employee'].sudo().search([
            ('resource_id.role_ids', operator, value), ('user_id', '!=', False),
        ]).user_id

    @api.model
    def _get_users_domain_by_role(self, operator, value):
        """Dominio de res.users equivalente a filtrar por el rol de planificación de la persona."""
        negative = operator in Domain.NEGATIVE_OPERATORS
        if negative:
            operator = Domain.NEGATIVE_OPERATORS[operator]
        if operator == '=' or (operator == 'in' and (isinstance(value, int) or value is None)):
            operator, value = 'in', [value]
        if operator == 'in':
            values = list(value or [])
            role_ids = [item for item in values if item]
            result = Domain.FALSE
            if role_ids:
                result |= Domain('id', 'in', self._get_users_with_role('in', role_ids).ids)
            if len(role_ids) != len(values):
                # Sin rol
                result |= Domain('id', 'not in', self._get_users_with_role('!=', False).ids)
        else:
            result = Domain('id', 'in', self._get_users_with_role(operator, value).ids)
        return ~result if negative else result

    @api.model
    def _search_assignee_role_ids(self, operator, value):
        users = self.env['res.users'].sudo().with_context(active_test=False).search(
            self._get_users_domain_by_role(operator, value)
        )
        return [('user_ids', 'in', users.ids)]

    @api.model
    def _get_assignee_filter_domain(self, domain):
        """Extrae de un dominio de tareas lo que filtra por persona o por rol, como dominio de
        res.users. Devuelve None si el dominio no filtra por ninguno de los dos."""
        found = False

        def convert_condition(condition):
            """Condición sobre res.users, o None si no habla de personas."""
            field, operator, value = condition.field_expr, condition.operator, condition.value
            path = field.split('.')
            if path[0] == 'assignee_role_ids':
                return self._get_users_domain_by_role(operator, value)
            if path[0] != 'user_ids':
                return None
            if len(path) > 1:
                return Domain('.'.join(path[1:]), operator, value)
            if operator in ('any', 'any!', 'not any', 'not any!'):
                users_domain = Domain(value)
                return ~users_domain if operator.startswith('not') else users_domain
            if isinstance(value, str):
                return Domain('name', operator, value)
            negative = operator in Domain.NEGATIVE_OPERATORS
            ids = [value] if isinstance(value, int) else list(value or [])
            if not any(ids):
                # Sin asignar / con alguien asignado
                return Domain.TRUE if negative else Domain.FALSE
            return Domain('id', 'not in' if negative else 'in', [item for item in ids if item])

        def convert(node):
            nonlocal found
            if hasattr(node, 'children'):
                children = [convert(child) for child in node.children]
                return Domain.AND(children) if node.OPERATOR == '&' else Domain.OR(children)
            negated = hasattr(node, 'child')
            condition = node.child if negated else node
            result = convert_condition(condition) if hasattr(condition, 'field_expr') else None
            if result is None:
                # Lo que no habla de personas no descarta a nadie
                return Domain.TRUE
            found = True
            return ~result if negated else result

        users_domain = convert(Domain(domain))
        return users_domain if found else None

    @api.model
    def _group_expand_user_ids(self, users, domain):
        """Servicio de Campo agrega a todos sus usuarios aunque se filtre por persona: aquí solo
        quedan los que cumplen el filtro, más los del rol buscado que no tengan tareas."""
        res = super()._group_expand_user_ids(users, domain)
        users_domain = self._get_assignee_filter_domain(domain) if self.env.context.get('fsm_mode') else None
        if users_domain is None:
            return res
        with_role = self._get_users_with_role('!=', False)
        return self.env['res.users'].search(Domain.AND([
            users_domain,
            [('id', 'in', (res | with_role).ids), ('company_id', 'in', self.env.companies.ids)],
        ]))

    @api.model
    def get_gantt_data(self, domain, groupby, read_specification, limit=None, offset=0, **kwargs):
        """En Servicio de Campo, al filtrar por persona o rol, oculta las filas de los demás
        asignados de las mismas tareas."""
        result = super().get_gantt_data(domain, groupby, read_specification, limit=limit, offset=offset, **kwargs)
        if not self.env.context.get('fsm_mode') or 'user_ids' not in groupby:
            return result
        users_domain = self._get_assignee_filter_domain(domain)
        if users_domain is None:
            return result
        group_user_ids = [group['user_ids'][0] for group in result['groups'] if group['user_ids']]
        visible_ids = set(self.env['res.users'].with_context(active_test=False).search(
            Domain.AND([users_domain, [('id', 'in', group_user_ids)]])
        ).ids)
        groups = [
            group for group in result['groups']
            if (group['user_ids'][0] in visible_ids if group['user_ids'] else group['__record_ids'])
        ]
        record_ids = {record_id for group in groups for record_id in group['__record_ids']}
        result['length'] -= len(result['groups']) - len(groups)
        result['groups'] = groups
        result['records'] = [record for record in result['records'] if record['id'] in record_ids]
        return result

    def _gantt_progress_bar(self, field, res_ids, start, stop):
        if field == 'developer_user_id':
            start, stop = utc.localize(start), utc.localize(stop)
            return dict(
                self._gantt_progress_bar_user_ids(res_ids, start, stop),
                warning=_("This user isn't expected to have any tasks assigned during this period because they don't have any running contract. Planned hours :"),
            )
        return super()._gantt_progress_bar(field, res_ids, start, stop)

    def _compute_color(self):
        for record in self:
            if record.stage_id.stage_type == 'returned':
                record.color = 1
            elif record.stage_id.stage_type == 'progress':
                record.color = 2
            elif record.stage_id.stage_type == 'done':
                record.color = 4
            elif record.stage_id.stage_type == 'test':
                record.color = 7
            elif record.stage_id.stage_type == 'production':
                record.color = 10
            else:
                record.color = False

    def unlink(self):
        if not self.env.user.has_group('project_odone.group_delete_tasks'):
            raise ValidationError('¡No se pueden eliminar tareas!')
        events = self.calendar_event_id
        res = super().unlink()
        self.env['calendar.event']._planning_bridge_remove(events)
        return res

    @api.onchange('stage_id')
    def _onchange_stage_id(self):
        self._send_telegram_notification()

    def _build_telegram_message(self):
        self.ensure_one()
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')

        task_url = (
            f"{base_url}/web#"
            f"id={self._origin.id}"
            f"&model=project.task"
            f"&view_type=form"
        )

        message = f"🔔 *Tarea por planificar*\n\n"
        message += f"📝 *Tarea:* {self.name}\n"
        message += f"📂 *Proyecto:* {self.project_id.name}\n"
        message += f"🔗 *Enlace a la Tarea:* [Abrir Tarea]({task_url})\n"
        return message

    def _send_telegram_notification(self):
        self.ensure_one()
        company = self.env.company
        if not company._check_telegram_configuration() or self.stage_id.stage_type != 'by_planned' or self.env.user.id not in self.user_ids.ids:
            return
        import requests
        message = self._build_telegram_message()
        url = f"https://api.telegram.org/bot{company.telegram_task_bot_token}/sendMessage"
        payload = {
            'chat_id': company.telegram_task_chat_id,
            'text': message,
            'parse_mode': 'Markdown',
            'disable_web_page_preview': True,
        }
        response = requests.post(url, data=payload)
        if not response.ok:
            _logger.error('Error sending Telegram notification: %s', response.text)
