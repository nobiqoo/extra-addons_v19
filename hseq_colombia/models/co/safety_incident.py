# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .hr import LEAVE_VALID_STATES
from .utils import add_business_days, to_local_date


class SafetyIncident(models.Model):
    _inherit = 'safety.incident'

    hse_event_class = fields.Selection([
        ('incident', 'Incidente'),
        ('work_accident', 'Accidente de trabajo'),
        ('occupational_disease', 'Enfermedad laboral'),
    ], string='Clasificación legal', compute='_compute_hse_event_class', store=True, readonly=False,
        tracking=True)
    hse_at_severity = fields.Selection([
        ('mild', 'Leve'), ('serious', 'Grave'), ('fatal', 'Mortal'),
    ], string='Gravedad del AT', compute='_compute_hse_at_severity', store=True, readonly=False,
        tracking=True,
        help='Grave según la Res. 1401 de 2007: lesiones como amputaciones, fracturas de huesos largos, '
             'trauma craneoencefálico, quemaduras de tercer grado, lesiones severas de mano, columna, '
             'ojo o pérdida auditiva, entre otras definidas en la norma.')
    hse_employee_id = fields.Many2one('hr.employee', 'Trabajador afectado', tracking=True)
    hse_work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo',
                                         compute='_compute_hse_employee_data', store=True, readonly=False)
    hse_arl_id = fields.Many2one('res.partner', 'ARL', compute='_compute_hse_employee_data', store=True,
                                 readonly=False, domain=[('hse_is_arl', '=', True)])
    hse_at_type = fields.Selection([
        ('own_work', 'Propio del trabajo'), ('sport', 'Deportivo'),
        ('recreational', 'Recreativo o cultural'), ('violence', 'Violencia'),
        ('traffic', 'De tránsito'), ('other', 'Otro'),
    ], string='Tipo de accidente')
    hse_in_usual_work = fields.Boolean('Realizaba su labor habitual')
    hse_injury_type = fields.Char('Tipo de lesión')
    hse_body_part = fields.Char('Parte del cuerpo afectada')
    hse_agent = fields.Char('Agente del accidente')
    hse_mechanism = fields.Char('Mecanismo o forma del accidente')

    # Reportes
    hse_furat_number = fields.Char('N.º de radicado FURAT/FUREL', tracking=True)
    hse_arl_report_date = fields.Date('Reporte a la ARL', tracking=True)
    hse_eps_report_date = fields.Date('Reporte a la EPS', tracking=True)
    hse_report_deadline = fields.Date('Plazo de reporte', compute='_compute_hse_deadlines', store=True,
                                      help='Dos días hábiles siguientes al evento o al diagnóstico. '
                                           'Cargue los festivos en Ausencias para que se descuenten.')
    hse_report_overdue = fields.Boolean('Reporte vencido', compute='_compute_hse_overdue',
                                        search='_search_hse_report_overdue')
    hse_mintrabajo_required = fields.Boolean('Requiere reporte a la Dirección Territorial',
                                             compute='_compute_hse_deadlines', store=True)
    hse_mintrabajo_report_date = fields.Date('Reporte a la Dirección Territorial', tracking=True)

    # Investigación (Res. 1401 de 2007)
    hse_investigation_deadline = fields.Date('Plazo de investigación', compute='_compute_hse_deadlines',
                                             store=True, help='15 días calendario siguientes al evento.')
    hse_inv_supervisor_id = fields.Many2one('hr.employee', 'Jefe inmediato o supervisor')
    hse_inv_copasst_id = fields.Many2one('hr.employee', 'Representante del COPASST o vigía')
    hse_inv_sst_id = fields.Many2one('hr.employee', 'Encargado del SG-SST')
    hse_inv_professional = fields.Char('Profesional con licencia en SST',
                                       help='Obligatorio en accidentes graves o mortales.')
    hse_immediate_acts = fields.Text('Causas inmediatas: actos subestándar')
    hse_immediate_conditions = fields.Text('Causas inmediatas: condiciones subestándar')
    hse_basic_personal = fields.Text('Causas básicas: factores personales')
    hse_basic_job = fields.Text('Causas básicas: factores del trabajo')
    hse_arl_investigation_date = fields.Date('Investigación remitida a la ARL',
                                             help='Accidentes graves y mortales.')

    # Días perdidos
    hse_leave_ids = fields.One2many('hr.leave', 'hse_incident_id', 'Incapacidades',
                                    groups='hr_payroll_co.manager_payslip')
    hse_leave_days = fields.Float('Días de incapacidad (Ausencias, calendario)', compute='_compute_hse_days', store=True)
    hse_manual_days = fields.Float('Días de incapacidad (manual)',
                                   help='Use este campo si la incapacidad no está registrada en Ausencias.')
    hse_incapacity_days = fields.Float('Total días de incapacidad', compute='_compute_hse_days', store=True)
    hse_charged_days = fields.Float('Días cargados',
                                    help='Días cargados por muerte o lesiones permanentes según la tabla '
                                         'de días cargados (se suman en el indicador de severidad).')

    # Enfermedad laboral
    hse_el_status = fields.Selection([
        ('in_study', 'En estudio'),
        ('occupational', 'Calificada de origen laboral'),
        ('common', 'Calificada de origen común'),
    ], string='Estado de calificación', tracking=True)
    hse_el_qualification_date = fields.Date('Fecha de calificación')
    hse_el_qualifier = fields.Selection([
        ('eps', 'EPS'), ('arl', 'ARL'), ('regional_board', 'Junta regional'),
        ('national_board', 'Junta nacional'),
    ], string='Calificada por')

    @api.depends('incident_type')
    def _compute_hse_event_class(self):
        for rec in self:
            if rec.hse_event_class == 'occupational_disease':
                continue
            if rec.incident_type in ('medical_treatment', 'lost_time', 'fatality'):
                rec.hse_event_class = 'work_accident'
            else:
                rec.hse_event_class = 'incident'

    @api.depends('incident_type', 'hse_event_class')
    def _compute_hse_at_severity(self):
        for rec in self:
            if rec.hse_event_class != 'work_accident':
                rec.hse_at_severity = False
            elif rec.incident_type == 'fatality':
                rec.hse_at_severity = 'fatal'
            elif not rec.hse_at_severity:
                rec.hse_at_severity = 'mild'

    @api.depends('hse_employee_id', 'location_id')
    def _compute_hse_employee_data(self):
        for rec in self:
            employee = rec.hse_employee_id.sudo()
            center = employee.hse_work_center_id or (
                rec.location_id._hse_effective_work_center() if rec.location_id else False)
            if center:
                rec.hse_work_center_id = center
            if employee.hse_arl_id or center:
                rec.hse_arl_id = employee.hse_arl_id or center.arl_id

    @api.depends('date', 'hse_event_class', 'hse_at_severity', 'hse_el_qualification_date',
                 'hse_el_status', 'company_id')
    def _compute_hse_deadlines(self):
        for rec in self:
            rec.hse_report_deadline = False
            rec.hse_investigation_deadline = False
            rec.hse_mintrabajo_required = False
            event_day = to_local_date(rec.company_id, rec.date)
            if rec.hse_event_class == 'work_accident' and event_day:
                rec.hse_report_deadline = add_business_days(rec.env, rec.company_id, event_day, 2)
                rec.hse_investigation_deadline = event_day + timedelta(days=15)
                rec.hse_mintrabajo_required = rec.hse_at_severity in ('serious', 'fatal')
            elif rec.hse_event_class == 'occupational_disease' and rec.hse_el_status == 'occupational' \
                    and rec.hse_el_qualification_date:
                rec.hse_report_deadline = add_business_days(
                    rec.env, rec.company_id, rec.hse_el_qualification_date, 2)
                rec.hse_mintrabajo_required = True
            elif rec.hse_event_class == 'incident' and event_day:
                rec.hse_investigation_deadline = event_day + timedelta(days=15)

    def _compute_hse_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.hse_report_overdue = bool(rec.hse_report_deadline and not rec.hse_arl_report_date
                                          and rec.hse_report_deadline < today
                                          and rec.state != 'cancelled')

    def _search_hse_report_overdue(self, operator, value):
        if operator != '=' or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        today = fields.Date.context_today(self)
        domain = [('hse_report_deadline', '<', today), ('hse_arl_report_date', '=', False),
                  ('state', '!=', 'cancelled')]
        return domain if value else ['!'] + ['&', '&'] + domain

    @api.depends('hse_leave_ids.date_start', 'hse_leave_ids.date_end', 'hse_leave_ids.state', 'hse_manual_days')
    def _compute_hse_days(self):
        # Las incapacidades se expiden y se cuentan en días calendario (incluyen fines de semana y
        # festivos). sudo: las ausencias de la nómina solo las leen los gestores de nómina.
        for rec in self:
            leaves = rec.sudo().hse_leave_ids.filtered(lambda l: l.state in LEAVE_VALID_STATES)
            leave_days = sum(leave._hse_calendar_days() for leave in leaves)
            rec.hse_leave_days = leave_days
            rec.hse_incapacity_days = leave_days + rec.hse_manual_days

    def _check_can_close(self):
        super()._check_can_close()
        for rec in self:
            if rec.hse_event_class in ('work_accident', 'occupational_disease') and not rec.hse_arl_report_date:
                raise UserError(_('Registre la fecha de reporte a la ARL antes de cerrar %s.', rec.display_name))
            if rec.hse_event_class == 'work_accident':
                missing = []
                if not rec.hse_employee_id:
                    missing.append(_('trabajador afectado'))
                if not rec.hse_inv_supervisor_id:
                    missing.append(_('jefe inmediato en el equipo investigador'))
                if not rec.hse_inv_copasst_id:
                    missing.append(_('representante del COPASST o vigía'))
                if not rec.hse_inv_sst_id:
                    missing.append(_('encargado del SG-SST'))
                if rec.hse_at_severity in ('serious', 'fatal'):
                    if not rec.hse_inv_professional:
                        missing.append(_('profesional con licencia en SST'))
                    if not rec.hse_arl_investigation_date:
                        missing.append(_('fecha de envío de la investigación a la ARL'))
                    if not rec.hse_mintrabajo_report_date:
                        missing.append(_('fecha de reporte a la Dirección Territorial'))
                if not (rec.hse_immediate_acts or rec.hse_immediate_conditions):
                    missing.append(_('causas inmediatas'))
                if not (rec.hse_basic_personal or rec.hse_basic_job):
                    missing.append(_('causas básicas'))
                if missing:
                    raise UserError(_('Para cerrar el accidente %s falta: %s.',
                                      rec.display_name, ', '.join(missing)))

    @api.model
    def _cron_hse_report_reminder(self):
        for rec in self.search([('hse_report_overdue', '=', True)]):
            if rec.activity_ids:
                continue
            user = rec.company_id.hse_responsible_id.user_id or rec.reporter_id
            rec.activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=fields.Date.context_today(rec),
                summary=_('Reporte a la ARL vencido'),
                user_id=user.id,
            )
