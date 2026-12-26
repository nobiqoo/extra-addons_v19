# -*- coding: utf-8 -*-
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# Tipo de pregunta -> tipos de campo de la requisición a los que se puede mapear (RN-27)
COMPATIBLE_TTYPES = {
    'char_box': ('char', 'text', 'html'),
    'text_box': ('char', 'text', 'html'),
    'numerical_box': ('integer', 'float', 'monetary'),
    'date': ('date',),
    'simple_choice': ('selection', 'many2one'),
    'multiple_choice': ('many2many',),
}
MAPPABLE_TTYPES = sorted({ttype for ttypes in COMPATIBLE_TTYPES.values() for ttype in ttypes})

# Campos del flujo que nunca se diligencian desde el formulario
NON_MAPPABLE_FIELDS = (
    'name', 'state', 'stage_id', 'origin', 'ticket_id', 'survey_user_input_id', 'extra_info',
    'recruitment_job_id', 'final_start_date', 'submitted_by_id', 'reject_reason', 'final_approval_mode',
    'form_code', 'form_version', 'form_validity_date', 'request_date', 'candidate_name',
    'requester_job_id', 'manager_id', 'hr_approver_id', 'currency_id', 'is_new_job',
    'message_main_attachment_id', 'activity_user_id', 'activity_type_id',
    'requisition_reason', 'parent_id', 'is_distributed', 'approved_wage',
)

# RN-27 / regla 4 del formulario: preguntas obligatorias que debe tener el formulario.
# El resto las completa RH (la requisición ya no exige más datos para enviarse).
MINIMUM_FIELDS = {
    'requester_email': 'Correo del solicitante',
    'requester_document': 'Documento del solicitante',
    'department_id': 'Área',
    'job_id': 'Cargo a desempeñar',
}


class SurveySurvey(models.Model):
    _inherit = 'survey.survey'

    is_requisition_form = fields.Boolean(
        string='Formulario de requisición',
        help='Al finalizar el formulario se crean un ticket de Mesa de ayuda y una requisición de personal '
             'en Borrador con las respuestas mapeadas.')
    requisition_team_id = fields.Many2one(
        'helpdesk.team', string='Equipo de Mesa de ayuda', domain=[('use_personnel_requisition', '=', True)])

    @api.model
    def _init_requisition_form_template(self):
        """Marca la encuesta plantilla como formulario de requisición (datos
        iniciales). No toca una plantilla que el cliente ya configuró."""
        survey = self.env.ref('hr_payroll_co_recruitment.survey_personnel_requisition', raise_if_not_found=False)
        team = self.env.ref('hr_payroll_co_recruitment.helpdesk_team_personnel_requisition', raise_if_not_found=False)
        if survey and team and not survey.requisition_team_id:
            survey.write({'is_requisition_form': True, 'requisition_team_id': team.id})

    @api.constrains('is_requisition_form', 'requisition_team_id', 'question_and_page_ids')
    def _check_requisition_form(self):
        for survey in self.filtered('is_requisition_form'):
            if not survey.requisition_team_id:
                raise ValidationError(_('Indique el equipo de Mesa de ayuda del formulario de requisición.'))
            mapped = survey.question_ids.filtered('constr_mandatory').requisition_field_id.mapped('name')
            missing = [label for name, label in MINIMUM_FIELDS.items() if name not in mapped]
            if missing:
                raise ValidationError(_(
                    'Para marcar la encuesta como formulario de requisición debe tener preguntas obligatorias '
                    'mapeadas a: %s.', ', '.join(missing)))


class SurveyQuestion(models.Model):
    _inherit = 'survey.question'

    requisition_field_id = fields.Many2one(
        'ir.model.fields', string='Campo de la requisición', ondelete='set null',
        domain=lambda self: [
            ('model', '=', 'hr.personnel.requisition'),
            ('ttype', 'in', MAPPABLE_TTYPES),
            ('store', '=', True),
            ('name', 'not in', NON_MAPPABLE_FIELDS),
        ],
        help='La respuesta se guarda en este campo de la requisición. Sin campo, queda en Información adicional.')
    requisition_field_ttype = fields.Selection(related='requisition_field_id.ttype')

    @api.constrains('requisition_field_id', 'question_type', 'survey_id')
    def _check_requisition_field(self):
        for question in self.filtered('requisition_field_id'):
            field = question.requisition_field_id
            if field.ttype not in COMPATIBLE_TTYPES.get(question.question_type, ()):
                raise ValidationError(_('El campo %(field)s no es compatible con el tipo de pregunta de "%(question)s".',
                                        field=field.field_description, question=question.title))
            duplicates = question.survey_id.question_ids.filtered(
                lambda q: q != question and q.requisition_field_id == field)
            if duplicates:
                raise ValidationError(_('El campo %s ya está mapeado en otra pregunta de la encuesta.',
                                        field.field_description))
        # RN-27: no se puede quitar el mapeo mínimo de un formulario de requisición activo
        self.survey_id.filtered('is_requisition_form')._check_requisition_form()

    def _get_requisition_catalog(self):
        """Registros activos del catálogo (Many2one/Many2many) para las opciones."""
        self.ensure_one()
        field = self.requisition_field_id
        Model = self.env[field.relation].sudo()
        domain = []
        company = self.survey_id.requisition_team_id.company_id
        if company and 'company_id' in Model._fields:
            domain = [('company_id', 'in', [company.id, False])]
        return Model.search(domain)

    def action_load_requisition_options(self):
        """Crea una opción por cada valor del catálogo (o de la lista de selección)
        y quita las que ya no existen, si no se han usado en respuestas."""
        for question in self:
            field = question.requisition_field_id
            if not field or field.ttype not in ('selection', 'many2one', 'many2many'):
                raise UserError(_('La pregunta "%s" no está mapeada a un campo de selección o de catálogo.',
                                  question.title))
            Answer = self.env['survey.question.answer']
            answers = question.suggested_answer_ids
            if field.ttype == 'selection':
                selection = self.env['hr.personnel.requisition']._fields[field.name]._description_selection(self.env)
                existing = set(answers.mapped('requisition_selection_value'))
                Answer.create([{
                    'question_id': question.id,
                    'value': label,
                    'requisition_selection_value': key,
                } for key, label in selection if key not in existing])
                valid = {key for key, _label in selection}
                obsolete = answers.filtered(lambda a: a.requisition_selection_value not in valid)
            else:
                records = question._get_requisition_catalog()
                existing = set(answers.filtered(
                    lambda a: a.requisition_res_model == field.relation).mapped('requisition_res_id'))
                Answer.create([{
                    'question_id': question.id,
                    'value': record.display_name,
                    'requisition_res_id': record.id,
                } for record in records if record.id not in existing])
                obsolete = answers.filtered(lambda a: a.requisition_res_id not in records.ids)
            used = self.env['survey.user_input.line'].sudo().search([('suggested_answer_id', 'in', obsolete.ids)])
            (obsolete - used.suggested_answer_id).unlink()
        return True

    @api.model
    def _migrate_requisition_reason_questions(self):
        """El motivo pasó de lista fija (requisition_reason) a catálogo (reason_id):
        las preguntas mapeadas al campo anterior pasan al nuevo y cada opción
        apunta al motivo base equivalente."""
        Fields = self.env['ir.model.fields'].sudo()
        old_field = Fields._get('hr.personnel.requisition', 'requisition_reason')
        new_field = Fields._get('hr.personnel.requisition', 'reason_id')
        questions = self.sudo().with_context(active_test=False).search([('requisition_field_id', '=', old_field.id)])
        for question in questions:
            answers = question.suggested_answer_ids
            question.requisition_field_id = new_field
            for answer in answers.filtered('requisition_selection_value'):
                reason = self.env.ref('hr_payroll_co_recruitment.requisition_reason_%s'
                                      % answer.requisition_selection_value, raise_if_not_found=False)
                answer.write({'requisition_res_id': reason.id if reason else False,
                              'requisition_selection_value': False})

    @api.model
    def _load_empty_requisition_options(self):
        """Carga las opciones de las preguntas de catálogo que aún no tienen (datos iniciales)."""
        questions = self.sudo().search([
            ('survey_id.is_requisition_form', '=', True),
            ('requisition_field_id.ttype', 'in', ('selection', 'many2one', 'many2many')),
            ('suggested_answer_ids', '=', False),
        ])
        questions.action_load_requisition_options()


class SurveyQuestionAnswer(models.Model):
    _inherit = 'survey.question.answer'

    requisition_selection_value = fields.Char(
        string='Valor en la requisición', help='Valor técnico de la lista de selección que representa la opción.')
    requisition_res_model = fields.Char(
        related='question_id.requisition_field_id.relation', string='Modelo del registro', store=True)
    requisition_res_id = fields.Many2oneReference(
        string='Registro', model_field='requisition_res_model',
        help='Registro del catálogo (área, cargo, tipo de contrato...) que representa la opción.')
    requisition_record_name = fields.Char(string='Registro de la requisición', compute='_compute_requisition_record_name')

    @api.depends('requisition_res_model', 'requisition_res_id', 'requisition_selection_value')
    def _compute_requisition_record_name(self):
        for answer in self:
            if answer.requisition_res_model and answer.requisition_res_id:
                record = self.env[answer.requisition_res_model].sudo().browse(answer.requisition_res_id).exists()
                answer.requisition_record_name = record.display_name if record else _('(eliminado)')
            else:
                answer.requisition_record_name = answer.requisition_selection_value or False


class SurveyUserInput(models.Model):
    _inherit = 'survey.user_input'

    requisition_ids = fields.One2many('hr.personnel.requisition', 'survey_user_input_id', string='Requisiciones')

    def _mark_done(self):
        res = super()._mark_done()
        for user_input in self.filtered(lambda i: i.survey_id.is_requisition_form and not i.requisition_ids):
            user_input.sudo()._create_personnel_requisition()
        return res

    # -------------------------------------------------------------------------
    # Radicación
    # -------------------------------------------------------------------------

    @api.model
    def _get_line_display_value(self, line):
        if line.suggested_answer_id:
            return line.suggested_answer_id.value
        if line.answer_type == 'date' and line.value_date:
            return fields.Date.to_string(line.value_date)
        if line.answer_type == 'numerical_box':
            return ('%f' % line.value_numerical_box).rstrip('0').rstrip('.')
        return line.value_char_box or line.value_text_box or ''

    @api.model
    def _get_line_requisition_value(self, line):
        """Valor de la línea para el campo mapeado. Devuelve (valor, ok)."""
        field = line.question_id.requisition_field_id
        ttype = field.ttype
        if ttype in ('char', 'text', 'html'):
            value = line.value_char_box or line.value_text_box
            if ttype == 'html' and value:
                value = Markup('<p>%s</p>') % escape(value)
            return value, bool(value)
        if ttype in ('integer', 'float', 'monetary'):
            value = line.value_numerical_box
            return (int(value) if ttype == 'integer' else value), True
        if ttype == 'date':
            return line.value_date, bool(line.value_date)
        answer = line.suggested_answer_id
        if ttype == 'selection':
            return answer.requisition_selection_value, bool(answer.requisition_selection_value)
        if ttype in ('many2one', 'many2many'):
            if answer.requisition_res_model != field.relation or not answer.requisition_res_id:
                return False, False
            record = self.env[field.relation].sudo().browse(answer.requisition_res_id).exists()
            return record.id, bool(record)
        return False, False

    def _prepare_requisition_from_answers(self):
        """Valores mapeados y filas de información adicional (pregunta, respuesta, sin mapear)."""
        self.ensure_one()
        vals = {}
        extra_rows = []
        unmapped = False
        lines = self.user_input_line_ids.filtered(lambda l: not l.skipped).sorted(
            lambda l: (l.question_id.sequence, l.question_id.id, l.id))
        for line in lines:
            question = line.question_id
            field = question.requisition_field_id
            if not field:
                extra_rows.append((question.title, self._get_line_display_value(line), False))
                continue
            value, ok = self._get_line_requisition_value(line)
            if not ok:
                unmapped = unmapped or bool(line.suggested_answer_id)
                if line.suggested_answer_id:
                    extra_rows.append((question.title, self._get_line_display_value(line), True))
                continue
            if field.ttype == 'many2many':
                vals.setdefault(field.name, [(6, 0, [])])[0][2].append(value)
            else:
                vals[field.name] = value
        return vals, extra_rows, unmapped

    def _find_requester_employee(self, company, document, email):
        Employee = self.env['hr.employee'].sudo()
        employee = Employee
        if document:
            employee = Employee.search([('identification_id', '=', document.strip()),
                                        ('company_id', '=', company.id)], limit=1)
        if not employee and email:
            email = email.strip()
            employee = Employee.search([
                ('company_id', '=', company.id),
                '|', '|', ('work_email', '=ilike', email), ('private_email', '=ilike', email),
                ('user_id.login', '=ilike', email),
            ], limit=1)
        return employee

    def _create_personnel_requisition(self):
        self.ensure_one()
        survey = self.survey_id
        team = survey.requisition_team_id
        company = team.company_id or self.env.company
        mapped_vals, extra_rows, unmapped = self._prepare_requisition_from_answers()
        employee = self._find_requester_employee(
            company, mapped_vals.get('requester_document'), mapped_vals.get('requester_email'))

        base_vals = {
            'origin': 'helpdesk',
            'company_id': company.id,
            'survey_user_input_id': self.id,
            'requester_employee_id': employee.id,
            'hr_approver_id': False,
        }
        Requisition = self.env['hr.personnel.requisition'].sudo().with_company(company)
        try:
            with self.env.cr.savepoint():
                requisition = Requisition.create(dict(mapped_vals, **base_vals))
        except (UserError, ValidationError) as error:
            # Un valor inválido no impide la radicación: todo queda en Información adicional
            _logger.warning('Requisición desde la encuesta %s sin valores mapeados: %s', self.id, error)
            extra_rows = [(line.question_id.title, self._get_line_display_value(line), False)
                          for line in self.user_input_line_ids.filtered(lambda l: not l.skipped)]
            unmapped = True
            keep = {key: mapped_vals[key] for key in ('requester_name', 'requester_email', 'requester_document')
                    if key in mapped_vals}
            requisition = Requisition.create(dict(keep, **base_vals))

        if extra_rows:
            rows = Markup('').join(
                Markup('<tr><td><strong>%s</strong></td><td>%s</td></tr>') % (title, answer)
                for title, answer, _unmapped in extra_rows)
            requisition.extra_info = Markup('<table class="table table-sm">%s</table>') % rows

        requester_name = mapped_vals.get('requester_name') or employee.name or mapped_vals.get('requester_email')
        job_name = requisition.new_job_name or requisition.job_id.name
        ticket = self.env['helpdesk.ticket'].sudo().with_company(company).create({
            'name': _('Requisición de personal %(name)s%(job)s', name=requisition.name,
                      job=(' - %s' % job_name) if job_name else ''),
            'team_id': team.id,
            'partner_name': requester_name,
            'partner_email': mapped_vals.get('requester_email'),
            'description': Markup(_('<p>Requisición radicada desde el formulario %(survey)s.</p>')) % {
                'survey': survey.title} + (requisition.extra_info or Markup('')),
            'requisition_id': requisition.id,
            'requester_to_verify': not employee,
        })
        requisition.ticket_id = ticket
        requisition._sync_ticket()

        responsible = ticket.user_id or company.requisition_recruiter_id
        notes = []
        if not employee:
            notes.append(_('El documento o correo de quien radicó no corresponde a un empleado activo: '
                           'identifique al empleado solicitante.'))
        if unmapped:
            notes.append(_('Algunas respuestas no se pudieron llevar a la requisición y quedaron en '
                           'Información adicional.'))
        if notes and responsible:
            requisition.activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                user_id=responsible.id,
                summary=_('Revisar requisición radicada por Mesa de ayuda'),
                note=' '.join(notes),
            )
        return requisition
