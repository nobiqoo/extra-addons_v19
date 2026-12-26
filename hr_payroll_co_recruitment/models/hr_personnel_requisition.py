# -*- coding: utf-8 -*-
import logging

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .hr_department import APPROVAL_MODES
from .hr_personnel_requisition_reason import REASON_BEHAVIORS

_logger = logging.getLogger(__name__)

STATES = [
    ('draft', 'Borrador'),
    ('distributed', 'Distribuida'),
    ('to_approve_hr', 'Aprobación RH'),
    ('to_approve_final', 'Aprobación final'),
    ('recruiting', 'En reclutamiento'),
    ('done', 'Cubierta'),
    ('rejected', 'Rechazada'),
    ('cancel', 'Cancelada'),
]
FINAL_STATES = ('done', 'rejected', 'cancel')

HIRING_TYPES = [
    ('payroll', 'Nómina'),
    ('fees', 'Honorarios'),
]

GENDERS = [
    ('female', 'Femenino'),
    ('male', 'Masculino'),
    ('mixed', 'Mixto'),
]

APPRENTICE_STAGES = [
    ('teaching', 'Lectiva'),
    ('productive', 'Productiva'),
]

# Tipo de cotizante PILA con el que la localización identifica la etapa del aprendiz
APPRENTICE_FISCAL_TYPE_CODES = {
    'teaching': '12',
    'productive': '19',
}

# Porcentaje del SMMLV del apoyo de sostenimiento por etapa (Ley 2466 de 2025,
# el mismo que aplica hr_payroll_co desde la reforma laboral)
APPRENTICE_WAGE_RATES = {
    'teaching': 0.75,
    'productive': 1.0,
}

# Salario integral: 10 SMMLV más 30 % de factor prestacional
INTEGRAL_WAGE_SMMLV = 13

# Campos que el solicitante puede seguir editando solo en Borrador; el resto
# de cambios después de enviar los hace el flujo (con sudo) o el administrador
APPROVED_EDITABLE_FIELDS = {'final_start_date', 'stage_id'}

# Campos que el aprobador de RH completa o ajusta en "Aprobación RH"
HR_APPROVAL_EDITABLE_FIELDS = {'approved_wage', 'arl_risk_id'}

# Datos de la requisición que se copian a las requisiciones hijas
SPLIT_EXCLUDED_FIELDS = {
    'name', 'state', 'stage_id', 'vacancy_qty', 'parent_id', 'child_ids', 'origin',
    'ticket_id', 'survey_user_input_id', 'approval_ids', 'final_approver_line_ids',
    'applicant_ids', 'contract_ids', 'message_ids', 'message_follower_ids', 'activity_ids',
    'website_message_ids', 'rating_ids',
}


class HrPersonnelRequisition(models.Model):
    _name = 'hr.personnel.requisition'
    _description = 'Requisición de personal'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'request_date desc, id desc'
    _check_company_auto = True

    # Encabezado y control
    name = fields.Char(
        string='Número', required=True, copy=False, readonly=True,
        default=lambda self: _('Nueva'), tracking=True)
    state = fields.Selection(
        STATES, string='Estado', default='draft', required=True,
        copy=False, tracking=True, index=True)
    stage_id = fields.Many2one(
        'hr.personnel.requisition.stage', string='Etapa', copy=False, index=True,
        tracking=True, ondelete='restrict',
        compute='_compute_stage_id', store=True, readonly=False,
        group_expand='_read_group_stage_ids')
    company_id = fields.Many2one(
        'res.company', string='Contratación directa con', required=True,
        default=lambda self: self.env.company,
        domain=lambda self: [('id', 'in', self.env.companies.ids)])
    currency_id = fields.Many2one(related='company_id.currency_id')
    request_date = fields.Date(
        string='Fecha de solicitud', required=True, copy=False,
        default=fields.Date.context_today)
    hiring_type = fields.Selection(
        HIRING_TYPES, string='Tipo de contratación', default='payroll', tracking=True)
    requested_start_date = fields.Date(
        string='Fecha de ingreso solicitada', tracking=True)
    final_start_date = fields.Date(
        string='Fecha de ingreso definitiva', copy=False, tracking=True)
    form_code = fields.Char(
        string='Código del formato', required=True,
        default=lambda self: self.env.company.requisition_form_code or 'RH-F-008')
    form_version = fields.Char(
        string='Versión del formato', required=True,
        default=lambda self: self.env.company.requisition_form_version or '3')
    form_validity_date = fields.Date(
        string='Fecha de vigencia del formato', required=True,
        default=lambda self: self.env.company.requisition_form_validity_date)

    # Solicitante y cargo
    requester_employee_id = fields.Many2one(
        'hr.employee', string='Vinculación solicitada por',
        default=lambda self: self.env.user.employee_id, tracking=True,
        check_company=False)
    requester_user_id = fields.Many2one(
        related='requester_employee_id.user_id', string='Usuario solicitante')
    requester_job_id = fields.Many2one(
        'hr.job', string='Cargo del solicitante',
        compute='_compute_requester_job_id', store=True, readonly=False)
    department_id = fields.Many2one(
        'hr.department', string='Área',
        compute='_compute_department_id', store=True, readonly=False,
        tracking=True, index=True)
    job_id = fields.Many2one(
        'hr.job', string='Cargo a desempeñar', tracking=True,
        domain="[('company_id', 'in', [company_id, False]), "
               "'|', ('department_id', '=', False), ('department_id', '=', department_id)]")
    is_new_job = fields.Boolean(
        string='Cargo nuevo', compute='_compute_is_new_job', store=True)
    new_job_name = fields.Char(string='Nombre del cargo nuevo')
    manager_id = fields.Many2one(
        'hr.employee', string='Jefe inmediato',
        compute='_compute_manager_id', store=True, readonly=False, check_company=False)
    candidate_name = fields.Char(
        string='Nombre del aspirante', compute='_compute_candidate_name',
        help='Contratados de la requisición o, mientras no haya, sus postulados. Se imprime en el formato.')
    vacancy_qty = fields.Integer(string='Cantidad de personas', default=1, required=True)
    parent_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición origen', copy=False, readonly=True,
        index='btree_not_null', ondelete='restrict')
    child_ids = fields.One2many('hr.personnel.requisition', 'parent_id', string='Requisiciones hijas')
    child_count = fields.Integer(string='Número de requisiciones hijas', compute='_compute_child_stats')
    child_vacancy_qty = fields.Integer(string='Personas distribuidas', compute='_compute_child_stats')
    child_hired_qty = fields.Integer(string='Contratados en hijas', compute='_compute_child_stats')
    is_distributed = fields.Boolean(
        string='Distribuida', compute='_compute_is_distributed', store=True,
        help='La requisición se distribuyó en requisiciones hijas: queda como referencia y cada hija '
             'sigue su propio flujo de aprobación.')
    origin = fields.Selection(
        [('internal', 'Interno'), ('helpdesk', 'Mesa de ayuda')], string='Origen', default='internal',
        required=True, readonly=True)

    # Motivo
    reason_id = fields.Many2one(
        'hr.personnel.requisition.reason', string='Motivo de la requisición', tracking=True,
        ondelete='restrict', domain="[('company_id', 'in', [company_id, False])]")
    requisition_reason = fields.Selection(
        string='Comportamiento del motivo', related='reason_id.behavior', store=True)
    reason_requires_detail = fields.Boolean(related='reason_id.requires_detail')
    replaced_employee_id = fields.Many2one(
        'hr.employee', string='Empleado a reemplazar', check_company=False,
        domain="[('company_id', '=', company_id), ('active', 'in', [True, False]), "
               "'|', ('department_id', '=', False), ('department_id', '=', department_id), "
               "'|', ('job_id', '=', False), ('job_id', '=', job_id)]",
        context={'active_test': False})
    reason_detail = fields.Text(string='Justificación')

    # Condiciones del contrato
    contract_type_id = fields.Many2one(
        'hr.contract.type', string='Tipo de contrato', tracking=True,
        domain="[('company_id', 'in', [company_id, False]), ('term', '!=', False)]")
    contract_term = fields.Selection(related='contract_type_id.term')
    is_integral = fields.Boolean(
        string='Salario integral', compute='_compute_contract_flags',
        help='Se deduce de la clase del tipo de contrato (Integral).')
    is_apprenticeship = fields.Boolean(
        string='Contrato de aprendizaje', compute='_compute_contract_flags')
    requires_duration = fields.Boolean(compute='_compute_contract_flags')
    requires_work_description = fields.Boolean(compute='_compute_contract_flags')
    service_duration = fields.Integer(string='Duración')
    service_duration_unit = fields.Selection(
        [('days', 'Días'), ('months', 'Meses')], string='Unidad', default='months')
    work_description = fields.Html(string='Descripción de obra o labor a contratar')
    wage = fields.Monetary(
        string='Salario', tracking=True,
        groups='hr_payroll_co_recruitment.group_requisition_user')
    allowance = fields.Monetary(
        string='Auxilio o bono', tracking=True,
        groups='hr_payroll_co_recruitment.group_requisition_user',
        help='Se lleva al campo Bono del contrato.')
    allowance_type_id = fields.Many2one(
        'hr.personnel.requisition.allowance', string='Tipo de bono o auxilio', tracking=True,
        ondelete='restrict', domain="[('company_id', 'in', [company_id, False])]")
    approved_wage = fields.Monetary(
        string='Salario aprobado', tracking=True, copy=False,
        groups='hr_payroll_co_recruitment.group_requisition_user',
        help='Lo diligencia RH en la aprobación. Si tiene valor, es el salario que se propone al '
             'candidato y se registra en el contrato.')
    show_arthome_fields = fields.Boolean(related='company_id.requisition_arthome_fields')
    city_id = fields.Many2one(
        'res.city', string='Ciudad',
        help='Se lleva a la Ciudad de desempeño y a la Ciudad de contrato del contrato.')
    work_address = fields.Char(
        string='Dirección', help='Dirección del lugar de trabajo. Se lleva al Centro de trabajo del contrato.')
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Cuenta analítica', check_company=False,
        domain="[('company_id', 'in', [company_id, False])]",
        help='Se lleva al Cecos principal y a la distribución analítica (100 %) del contrato.')
    gender = fields.Selection(
        GENDERS, string='Género',
        help='Perfil solicitado. Al contratar, Femenino o Masculino se registra en el empleado.')
    work_location_id = fields.Many2one('hr.work.location', string='Trabajo en')
    location_requires_detail = fields.Boolean(related='work_location_id.requires_detail')
    work_location_detail = fields.Char(string='Indique dónde')
    arl_risk_id = fields.Many2one(
        'hr.contract.risk', string='Clase de riesgo ARL',
        compute='_compute_arl_risk_id', store=True, readonly=False)
    apprentice_stage = fields.Selection(
        APPRENTICE_STAGES, string='Etapa del aprendiz (SENA)')
    project_id = fields.Many2one(
        'project.project', string='Proyecto', tracking=True, index='btree_not_null',
        check_company=False, domain="[('company_id', 'in', [company_id, False])]",
        help='Proyecto para el que se solicita el personal.')

    # Aprobaciones y trazabilidad
    approval_ids = fields.One2many(
        'hr.requisition.approval', 'requisition_id', string='Aprobaciones', readonly=True)
    hr_approver_id = fields.Many2one(
        'res.users', string='Gerente Administrativo y de RH', tracking=True)
    final_approver_line_ids = fields.One2many(
        'hr.requisition.final.approver', 'requisition_id',
        string='Aprueban la contratación', copy=False)
    final_approver_ids = fields.Many2many(
        'res.users', 'hr_personnel_requisition_final_user_rel', 'requisition_id', 'user_id',
        string='Aprobadores finales', compute='_compute_final_approver_ids', store=True)
    final_approval_mode = fields.Selection(
        APPROVAL_MODES, string='Modo de aprobación final', copy=False)
    pending_approver_ids = fields.Many2many(
        'res.users', 'hr_personnel_requisition_pending_user_rel', 'requisition_id', 'user_id',
        string='Aprobadores pendientes', compute='_compute_pending_approver_ids', store=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')
    submitted_by_id = fields.Many2one('res.users', string='Enviada por', copy=False, readonly=True)
    reject_reason = fields.Text(string='Motivo de devolución / rechazo', copy=False, readonly=True)
    recruitment_job_id = fields.Many2one(
        'hr.job', string='Vacante generada', copy=False, readonly=True)
    applicant_ids = fields.One2many('hr.applicant', 'requisition_id', string='Candidatos')
    applicant_count = fields.Integer(compute='_compute_applicant_count')
    hired_employee_ids = fields.Many2many(
        'hr.employee', string='Empleados contratados', compute='_compute_hired_employee_ids')
    hired_qty = fields.Integer(string='Contratados', compute='_compute_hired_qty', store=True)
    contract_ids = fields.One2many('hr.contract', 'requisition_id', string='Contratos')
    contract_count = fields.Integer(compute='_compute_contract_count')

    _name_company_uniq = models.Constraint(
        'UNIQUE (company_id, name)',
        'Ya existe una requisición con este número en la compañía.',
    )

    # -------------------------------------------------------------------------
    # Compute / onchange
    # -------------------------------------------------------------------------

    @api.depends('state')
    def _compute_stage_id(self):
        """La etapa sigue al estado del flujo: si la etapa actual no corresponde
        al estado se toma la primera etapa (por orden) de ese estado."""
        stages = self.env['hr.personnel.requisition.stage'].search([])
        for requisition in self:
            if requisition.stage_id.state == requisition.state:
                continue
            requisition.stage_id = stages.filtered(lambda s: s.state == requisition.state)[:1]

    @api.model
    def _read_group_stage_ids(self, stages, domain):
        return stages.search([])

    @api.model
    def _assign_missing_stages(self):
        """Requisiciones sin etapa (creadas antes de existir las etapas)."""
        requisitions = self.sudo().with_context(active_test=False).search([('stage_id', '=', False)])
        if requisitions:
            requisitions._compute_stage_id()

    @api.model
    def _assign_missing_reasons(self):
        """Requisiciones creadas cuando el motivo era una lista fija: toman el
        motivo base del catálogo con el mismo comportamiento. Por SQL para no
        pasar por el bloqueo de edición de requisiciones enviadas."""
        for behavior in ('replacement', 'new_position', 'headcount_increase'):
            reason = self.env.ref('hr_payroll_co_recruitment.requisition_reason_%s' % behavior,
                                  raise_if_not_found=False)
            if not reason:
                continue
            self.env.cr.execute("""
                UPDATE hr_personnel_requisition
                   SET reason_id = %s
                 WHERE reason_id IS NULL AND requisition_reason = %s
            """, (reason.id, behavior))
        self.invalidate_model(['reason_id'])

    @api.depends('applicant_ids.date_closed', 'applicant_ids.partner_name')
    def _compute_candidate_name(self):
        for requisition in self:
            applicants = requisition.sudo().applicant_ids
            names = (applicants.filtered('date_closed') or applicants).mapped(
                lambda applicant: applicant.partner_name or applicant.partner_id.name)
            requisition.candidate_name = ', '.join(name for name in names if name)

    @api.depends('requester_employee_id')
    def _compute_requester_job_id(self):
        for requisition in self:
            requisition.requester_job_id = requisition.requester_employee_id.job_id

    @api.depends('requester_employee_id')
    def _compute_department_id(self):
        for requisition in self:
            if not requisition.department_id:
                requisition.department_id = requisition.requester_employee_id.department_id

    @api.depends('department_id')
    def _compute_manager_id(self):
        for requisition in self:
            requisition.manager_id = requisition.department_id.manager_id

    @api.depends('child_ids.vacancy_qty', 'child_ids.hired_qty')
    def _compute_child_stats(self):
        for requisition in self:
            children = requisition.child_ids
            requisition.child_count = len(children)
            requisition.child_vacancy_qty = sum(children.mapped('vacancy_qty'))
            requisition.child_hired_qty = sum(children.mapped('hired_qty'))

    @api.depends('child_ids')
    def _compute_is_distributed(self):
        for requisition in self:
            requisition.is_distributed = bool(requisition.child_ids)

    @api.depends('requisition_reason')
    def _compute_is_new_job(self):
        for requisition in self:
            requisition.is_new_job = requisition.requisition_reason == 'new_position'

    @api.depends('job_id')
    def _compute_arl_risk_id(self):
        for requisition in self:
            if requisition.job_id.arl_risk_id:
                requisition.arl_risk_id = requisition.job_id.arl_risk_id

    @api.depends('hiring_type', 'contract_type_id.type_class', 'contract_type_id.term')
    def _compute_contract_flags(self):
        for requisition in self:
            fees = requisition.hiring_type == 'fees'
            contract_type = requisition.contract_type_id
            requisition.is_integral = not fees and contract_type.type_class == 'int'
            requisition.is_apprenticeship = not fees and contract_type.type_class == 'apr'
            requisition.requires_duration = fees or contract_type.term in ('fijo', 'obra-labor')
            requisition.requires_work_description = fees or contract_type.term == 'obra-labor'

    @api.depends('final_approver_line_ids.user_id')
    def _compute_final_approver_ids(self):
        for requisition in self:
            requisition.final_approver_ids = requisition.final_approver_line_ids.user_id

    @api.depends('state', 'hr_approver_id', 'final_approval_mode',
                 'final_approver_line_ids.user_id', 'final_approver_line_ids.approved')
    def _compute_pending_approver_ids(self):
        for requisition in self:
            requisition.pending_approver_ids = requisition._get_pending_approvers()

    @api.depends_context('uid')
    @api.depends('pending_approver_ids')
    def _compute_can_approve(self):
        for requisition in self:
            requisition.can_approve = requisition._user_can_approve(self.env.user)

    @api.depends('applicant_ids')
    def _compute_applicant_count(self):
        for requisition in self:
            requisition.applicant_count = len(requisition.applicant_ids)

    @api.depends('applicant_ids.date_closed')
    def _compute_hired_qty(self):
        for requisition in self:
            requisition.hired_qty = len(requisition.applicant_ids.filtered('date_closed'))

    @api.depends('applicant_ids.date_closed', 'applicant_ids.employee_id')
    def _compute_hired_employee_ids(self):
        for requisition in self:
            requisition.hired_employee_ids = requisition.applicant_ids.filtered('date_closed').employee_id

    def _compute_contract_count(self):
        # hr.contract solo lo lee Jefe de Nómina: el conteo no debe impedir abrir la requisición
        counts = dict(self.env['hr.contract'].sudo()._read_group(
            [('requisition_id', 'in', self.ids)], ['requisition_id'], ['__count']))
        for requisition in self:
            requisition.contract_count = counts.get(requisition, 0)

    @api.onchange('hiring_type')
    def _onchange_hiring_type(self):
        if self.hiring_type == 'fees':
            self.contract_type_id = False
            self.apprentice_stage = False

    @api.onchange('contract_type_id')
    def _onchange_contract_type_id(self):
        if not self.is_apprenticeship:
            self.apprentice_stage = False

    @api.onchange('reason_id')
    def _onchange_requisition_reason(self):
        if self.requisition_reason == 'new_position':
            self.job_id = False
        else:
            self.new_job_name = False
        if self.requisition_reason != 'replacement':
            self.replaced_employee_id = False

    @api.onchange('department_id')
    def _onchange_department_id_concordance(self):
        if self.job_id.department_id and self.job_id.department_id != self.department_id:
            self.job_id = False
        if self.replaced_employee_id.department_id and self.replaced_employee_id.department_id != self.department_id:
            self.replaced_employee_id = False

    @api.onchange('replaced_employee_id')
    def _onchange_replaced_employee_id(self):
        employee = self.replaced_employee_id.sudo()
        if not employee:
            return
        self.department_id = employee.department_id.id or self.department_id
        self.job_id = employee.job_id.id or self.job_id
        self.manager_id = employee.parent_id.id or self.manager_id
        if employee.company_id != self.company_id:
            return {'warning': {
                'title': _('Compañía diferente'),
                'message': _('%(employee)s pertenece a %(company)s, no a la compañía de la requisición.',
                             employee=employee.name, company=employee.company_id.name),
            }}
        if employee.active:
            return {'warning': {
                'title': _('Empleado activo'),
                'message': _('%s sigue activo. Verifique que tenga un retiro programado.', employee.name),
            }}

    @api.onchange('wage', 'apprentice_stage', 'contract_type_id', 'requested_start_date')
    def _onchange_apprentice_wage(self):
        if not (self.is_apprenticeship and self.apprentice_stage and self.wage):
            return
        expected = self._get_smmlv(raise_if_missing=False) * APPRENTICE_WAGE_RATES[self.apprentice_stage]
        if expected and self.currency_id.compare_amounts(self.wage, expected) != 0:
            return {'warning': {
                'title': _('Apoyo de sostenimiento'),
                'message': _(
                    'Para la etapa %(stage)s el apoyo de sostenimiento es el %(rate)s %% del SMMLV: %(amount)s.',
                    stage=dict(APPRENTICE_STAGES)[self.apprentice_stage],
                    rate=int(APPRENTICE_WAGE_RATES[self.apprentice_stage] * 100),
                    amount=self._format_amount(expected)),
            }}

    @api.constrains('vacancy_qty')
    def _check_vacancy_qty(self):
        for requisition in self:
            if requisition.vacancy_qty < 1:
                raise ValidationError(_('La cantidad de personas debe ser al menos 1.'))

    @api.constrains('vacancy_qty', 'parent_id')
    def _check_children_vacancy_qty(self):
        for parent in (self.parent_id | self.filtered('child_ids')):
            if parent.child_vacancy_qty > parent.vacancy_qty:
                raise ValidationError(_(
                    'Las requisiciones hijas de %(name)s suman %(children)s personas y la requisición '
                    'solicita %(qty)s.', name=parent.name, children=parent.child_vacancy_qty,
                    qty=parent.vacancy_qty))

    # -------------------------------------------------------------------------
    # ORM
    # -------------------------------------------------------------------------

    @api.model
    def _get_sequence(self, company):
        sequence = self.env['ir.sequence'].sudo().search([
            ('code', '=', 'hr.personnel.requisition'),
            ('company_id', 'in', [company.id, False]),
        ], order='company_id', limit=1)
        if not sequence:
            raise UserError(_('No existe el consecutivo de requisiciones de personal.'))
        return sequence

    @api.model
    def _convert_reason_vals(self, vals, company=None):
        """Compatibilidad: el motivo era una lista fija (requisition_reason). Si llega
        ese valor (encuestas antiguas, integraciones) se traduce al motivo del catálogo."""
        if 'requisition_reason' not in vals:
            return vals
        behavior = vals.pop('requisition_reason')
        if 'reason_id' in vals:
            return vals
        reason = self.env['hr.personnel.requisition.reason']
        if behavior:
            domain = [('behavior', '=', behavior)]
            if company:
                domain.append(('company_id', 'in', [company.id, False]))
            reason = reason.sudo().search(domain, limit=1)
            if not reason:
                raise UserError(_('No existe un motivo de requisición activo de tipo "%s".',
                                  dict(REASON_BEHAVIORS).get(behavior, behavior)))
        vals['reason_id'] = reason.id
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
            self._convert_reason_vals(vals, company)
            if not vals.get('name') or vals['name'] == _('Nueva'):
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['name'] = self.env['ir.sequence'].with_company(company).next_by_code(
                    'hr.personnel.requisition') or _('Nueva')
        return super().create(vals_list)

    def write(self, vals):
        self._convert_reason_vals(vals, self.company_id[:1])
        if not self.env.su and not self._is_requisition_manager():
            locked = self.filtered(lambda r: r.state != 'draft')
            editable = set(APPROVED_EDITABLE_FIELDS)
            if locked and all(r.state == 'to_approve_hr' and r._user_can_approve(self.env.user) for r in locked):
                editable |= HR_APPROVAL_EDITABLE_FIELDS
            if locked and set(vals) - editable:
                raise AccessError(_(
                    'La requisición %s ya fue enviada: solo se edita si se devuelve a Borrador.',
                    locked[0].name))
            if 'final_start_date' in vals:
                raise AccessError(_('Solo Recursos Humanos edita la fecha de ingreso definitiva.'))
        if vals.get('stage_id') and 'state' not in vals:
            stage = self.env['hr.personnel.requisition.stage'].browse(vals['stage_id'])
            for requisition in self:
                if stage.state != requisition.state:
                    raise UserError(_(
                        'La requisición %(name)s no se puede mover a la etapa "%(stage)s": el paso entre '
                        'estados del flujo se hace con los botones (Enviar a aprobación, Aprobar, Devolver...).',
                        name=requisition.name, stage=stage.name))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_not_draft(self):
        if any(requisition.state != 'draft' for requisition in self):
            raise UserError(_('Solo se pueden eliminar requisiciones en Borrador; las demás se cancelan.'))

    def unlink(self):
        parents = self.parent_id - self
        res = super().unlink()
        # Sin hijas, la requisición distribuida vuelve a Borrador
        parents.exists().filtered(lambda p: p.state == 'distributed' and not p.child_ids)._undo_distribution()
        return res

    def _undo_distribution(self):
        self.sudo().write({'state': 'draft'})
        for requisition in self.sudo():
            requisition.message_post(body=_('Se eliminaron sus requisiciones hijas: vuelve a Borrador.'))

    @api.model
    def _migrate_distributed_state(self):
        """Requisiciones distribuidas antes de existir el estado Distribuida."""
        requisitions = self.sudo().with_context(active_test=False).search([
            ('state', '=', 'draft'), ('is_distributed', '=', True)])
        if requisitions:
            requisitions.write({'state': 'distributed'})

    # -------------------------------------------------------------------------
    # Utilidades
    # -------------------------------------------------------------------------

    def _is_requisition_manager(self, user=None):
        user = user or self.env.user
        return user.has_group('hr_payroll_co_recruitment.group_requisition_manager')

    def _can_self_approve(self, user=None):
        user = user or self.env.user
        return user.has_group('hr_payroll_co_recruitment.group_requisition_self_approve')

    def _format_amount(self, amount):
        return '{:,.0f}'.format(amount).replace(',', '.')

    def _get_smmlv(self, raise_if_missing=True):
        self.ensure_one()
        date_ref = self.requested_start_date or self.request_date or fields.Date.context_today(self)
        try:
            return self.env['economic.variable'].sudo().with_company(self.company_id).get_value_by_date(
                'SMMLV', date_ref)
        except ValidationError:
            if raise_if_missing:
                raise
            return 0.0

    def _get_pending_approvers(self):
        self.ensure_one()
        users = self.env['res.users']
        if self.state == 'to_approve_hr':
            return self.hr_approver_id
        if self.state != 'to_approve_final':
            return users
        pending = self.final_approver_line_ids.filtered(lambda line: not line.approved).sorted('sequence')
        if self.final_approval_mode == 'sequence':
            return pending[:1].user_id
        return pending.user_id

    def _user_can_approve(self, user):
        """RN-11 / RN-25: nadie aprueba su propia requisición. Si el aprobador
        del nivel es el solicitante (o el agente que la envió, en el nivel RH),
        ese nivel lo aprueba el administrador de requisiciones. Excepción: los
        usuarios del grupo "Aprobar sus propias requisiciones" aprueban el nivel
        donde son aprobadores aunque la hayan solicitado o enviado."""
        self.ensure_one()
        if self.state not in ('to_approve_hr', 'to_approve_final'):
            return False
        if self._can_self_approve(user):
            if self.state == 'to_approve_hr':
                return user == self.hr_approver_id
            return user in self.pending_approver_ids
        requester = self.requester_user_id
        if user == requester:
            return False
        if self.state == 'to_approve_hr':
            blocked = requester | self.submitted_by_id
            if self.hr_approver_id in blocked:
                return self._is_requisition_manager(user) and user not in blocked
            return user == self.hr_approver_id
        return user in self.pending_approver_ids

    def _check_can_approve(self):
        for requisition in self:
            if (self.env.user == requisition.requester_user_id
                    and not requisition._can_self_approve(self.env.user)):
                raise UserError(_('No puede aprobar una requisición que usted solicitó.'))
            if not requisition._user_can_approve(self.env.user):
                raise UserError(_('No es aprobador del nivel en curso de la requisición %s.', requisition.name))

    def _add_approval_line(self, level, decision, comment=False, user=None, employee=None):
        self.ensure_one()
        user = (user if user is not None else self.env.user).sudo()
        employee = (employee if employee is not None else user.employee_id).sudo()
        self.env['hr.requisition.approval'].sudo().create({
            'requisition_id': self.id,
            'level': level,
            'decision': decision,
            'user_id': user.id,
            'employee_id': employee.id,
            'approver_name': employee.name or user.name,
            'job_title': (employee.job_title or employee.job_id.name) if employee else user._requisition_job_title(),
            'comment': comment,
        })

    def _schedule_approval_activities(self, users):
        activity_type = self.env.ref('hr_payroll_co_recruitment.mail_activity_requisition_approve')
        for requisition in self:
            for user in users:
                requisition.sudo().activity_schedule(
                    act_type_xmlid='hr_payroll_co_recruitment.mail_activity_requisition_approve',
                    user_id=user.id,
                    summary=activity_type.summary,
                    date_deadline=fields.Date.context_today(self),
                )

    def _close_approval_activities(self, user=None, feedback=False, only_mine=False):
        """Marca como hecha la actividad del aprobador actual y, salvo
        only_mine, elimina las de los demás (ya no les toca actuar)."""
        activity_type = self.env.ref('hr_payroll_co_recruitment.mail_activity_requisition_approve')
        activities = self.sudo().activity_ids.filtered(lambda a: a.activity_type_id == activity_type)
        mine = activities.filtered(lambda a: user and a.user_id == user)
        if mine:
            mine.action_feedback(feedback=feedback)
        if not only_mine:
            (activities - mine).exists().unlink()

    def _notify_requester(self, body):
        for requisition in self:
            partners = requisition.requester_user_id.partner_id
            requisition.sudo().message_post(
                body=body,
                partner_ids=partners.ids,
                subtype_xmlid='mail.mt_note',
            )

    # -------------------------------------------------------------------------
    # Validaciones de envío
    # -------------------------------------------------------------------------

    def _check_submit(self):
        """Solo se exige lo que el flujo necesita para abrir la vacante (área,
        cargo, cantidad y Gerente de RH): quien solicita no siempre conoce las
        condiciones del contrato. Las reglas de valor se aplican solo a los
        campos diligenciados."""
        self.ensure_one()
        if self.is_distributed:
            raise UserError(_('La requisición %s se distribuyó en requisiciones hijas: cada hija se envía a '
                              'aprobación por separado.', self.name))
        required = [
            ('requester_employee_id', _('Vinculación solicitada por')),
            ('department_id', _('Área')),
            ('vacancy_qty', _('Cantidad de personas')),
            ('hr_approver_id', _('Gerente Administrativo y de RH')),
        ]
        if self.is_new_job:
            required.append(('new_job_name', _('Nombre del cargo nuevo')))
        else:
            required.append(('job_id', _('Cargo a desempeñar')))
        if self.reason_requires_detail:
            required.append(('reason_detail', _('Justificación')))

        sudo_self = self.sudo()
        missing = [label for field, label in required if not sudo_self[field]]
        if missing:
            raise UserError(_('Complete los siguientes campos antes de enviar a aprobación:\n- %s',
                              '\n- '.join(missing)))

        # RN-01
        if self.hiring_type == 'fees' and self.contract_type_id:
            raise UserError(_('El tipo de contrato no corresponde al tipo de contratación.'))
        # RN-02
        if self.service_duration < 0:
            raise UserError(_('El tiempo de servicio no puede ser negativo.'))
        # RN-07
        if self.requested_start_date and self.requested_start_date < self.request_date:
            raise UserError(_('La fecha de ingreso no puede ser anterior a la solicitud.'))
        # RN-17
        if self.is_new_job and self.job_id:
            raise UserError(_('Para un cargo nuevo indique el nombre del cargo; para reemplazo o '
                              'incremento elija un cargo existente.'))
        # RN-18
        if self.requisition_reason == 'replacement' and self.vacancy_qty != 1:
            raise UserError(_('Una requisición por reemplazo es para una sola persona.'))
        self._check_concordance()
        # RN-05 / RN-23
        wage = sudo_self.wage
        if not wage:
            return
        if wage < 0:
            raise UserError(_('El salario debe ser mayor que cero.'))
        if self.hiring_type == 'payroll' and not self.is_apprenticeship:
            smmlv = self._get_smmlv()
            if self.currency_id.compare_amounts(wage, smmlv) < 0:
                raise UserError(_('El salario no puede ser menor al SMMLV vigente (%s).',
                                  self._format_amount(smmlv)))
            minimum_integral = smmlv * INTEGRAL_WAGE_SMMLV
            if self.is_integral and self.currency_id.compare_amounts(wage, minimum_integral) < 0:
                raise UserError(_('El salario integral no puede ser inferior a %(qty)s SMMLV (%(amount)s).',
                                  qty=INTEGRAL_WAGE_SMMLV, amount=self._format_amount(minimum_integral)))

    def _check_concordance(self):
        """Área, cargo, empleado a reemplazar y compañía deben corresponder entre sí."""
        self.ensure_one()
        job = self.job_id.sudo()
        if job:
            if job.company_id and job.company_id != self.company_id:
                raise UserError(_('El cargo %(job)s no pertenece a la compañía %(company)s.',
                                  job=job.name, company=self.company_id.name))
            if job.department_id and job.department_id != self.department_id:
                raise UserError(_('El cargo %(job)s pertenece al área %(job_department)s y la requisición es '
                                  'del área %(department)s.', job=job.name,
                                  job_department=job.department_id.display_name,
                                  department=self.department_id.display_name))
        employee = self.replaced_employee_id.sudo()
        if not employee:
            return
        if employee.company_id != self.company_id:
            raise UserError(_('El empleado a reemplazar %(employee)s no pertenece a la compañía %(company)s.',
                              employee=employee.name, company=self.company_id.name))
        if employee.department_id and employee.department_id != self.department_id:
            raise UserError(_('El empleado a reemplazar %(employee)s es del área %(employee_department)s y la '
                              'requisición es del área %(department)s.', employee=employee.name,
                              employee_department=employee.department_id.display_name,
                              department=self.department_id.display_name))
        if employee.job_id and job and employee.job_id != job:
            raise UserError(_('El empleado a reemplazar %(employee)s tiene el cargo %(employee_job)s y la '
                              'requisición es para %(job)s.', employee=employee.name,
                              employee_job=employee.job_id.name, job=job.name))

    def _get_submit_comment(self):
        """Comentario de la línea "Solicitante" cuando envía alguien distinto al solicitante."""
        self.ensure_one()
        if self.env.user != self.requester_user_id:
            return _('Enviada por %s', self.env.user.name)
        return False

    def _resolve_final_approvers(self):
        """Aprobadores del área, del área padre o el responsable del área,
        sin incluir al solicitante (salvo que pueda aprobar sus propias requisiciones)."""
        self.ensure_one()
        requester = self.requester_user_id
        if requester and self._can_self_approve(requester):
            requester = self.env['res.users']
        lines, mode = self.department_id.sudo()._get_requisition_approvers(exclude_user=requester)
        if lines:
            return [(line.user_id, line.sequence) for line in lines], mode
        manager_user = self.department_id.sudo().manager_id.user_id
        if manager_user and manager_user != requester:
            return [(manager_user, 1)], 'all'
        raise UserError(_('No hay aprobadores de la contratación para el área %s: configure los '
                          'aprobadores de requisición del área (o de un área superior) o su responsable.',
                          self.department_id.display_name))

    # -------------------------------------------------------------------------
    # Acciones del flujo
    # -------------------------------------------------------------------------

    def action_submit(self):
        for requisition in self:
            if requisition.state == 'distributed':
                requisition._check_submit()
            if requisition.state != 'draft':
                raise UserError(_('La requisición %(name)s está en estado %(state)s: solo se envían a aprobación '
                                  'requisiciones en Borrador.', name=requisition.name,
                                  state=dict(STATES)[requisition.state]))
            requisition._check_submit()
            approvers, mode = requisition._resolve_final_approvers()
            requester_employee = requisition.requester_employee_id
            requisition.sudo().write({
                'state': 'to_approve_hr',
                'submitted_by_id': self.env.user.id,
                'reject_reason': False,
                'final_approval_mode': mode,
                'final_approver_line_ids': [(5, 0, 0)] + [
                    (0, 0, {'user_id': user.id, 'sequence': sequence,
                            'job_title': user._requisition_job_title()})
                    for user, sequence in approvers
                ],
            })
            requisition._add_approval_line(
                'requester', 'submitted', comment=requisition._get_submit_comment(),
                user=requisition.requester_user_id, employee=requester_employee)
            if requisition.requester_user_id:
                requisition.sudo().message_subscribe(partner_ids=requisition.requester_user_id.partner_id.ids)
            requisition._schedule_approval_activities(requisition.hr_approver_id)
        return True

    def _submit_batch(self):
        """Envía cada requisición en su propio savepoint: las que no pasan las
        validaciones no impiden el envío de las demás. Devuelve (enviadas, [(requisición, motivo)])."""
        sent = self.browse()
        failed = []
        for requisition in self:
            try:
                with self.env.cr.savepoint():
                    requisition.action_submit()
                sent |= requisition
            except (UserError, ValidationError, AccessError) as error:
                failed.append((requisition, error.args[0] if error.args else str(error)))
        return sent, failed

    def action_approve(self):
        for requisition in self:
            requisition._check_can_approve()
            user = self.env.user
            if requisition.state == 'to_approve_hr':
                requisition._add_approval_line('hr', 'approved')
                requisition._close_approval_activities(user)
                requisition.sudo().write({'state': 'to_approve_final'})
                requisition._schedule_approval_activities(requisition.pending_approver_ids)
                requisition._notify_requester(_('La requisición fue aprobada por RH y pasó a aprobación final.'))
                continue

            requisition._add_approval_line('final', 'approved')
            requisition.final_approver_line_ids.filtered(
                lambda line: line.user_id == user and not line.approved).sudo().write({'approved': True})
            pending = requisition._get_pending_approvers()
            if requisition.final_approval_mode == 'any' or not pending:
                requisition._close_approval_activities(user)
                requisition._complete_final_approval()
            else:
                requisition._close_approval_activities(user, only_mine=True)
                if requisition.final_approval_mode == 'sequence':
                    requisition._schedule_approval_activities(pending)
        return True

    def _complete_final_approval(self):
        """Aprobación final cumplida: genera la vacante en la misma
        transacción. Si falla, se revierte también la aprobación."""
        self.ensure_one()
        self._generate_vacancy()
        self._attach_report()
        self._notify_requester(Markup(_('La requisición fue aprobada y la vacante %s quedó abierta en '
                                        'Reclutamiento.')) % self.recruitment_job_id.name)

    def _action_return(self, reason):
        for requisition in self:
            requisition._check_can_approve()
            level = 'hr' if requisition.state == 'to_approve_hr' else 'final'
            requisition._add_approval_line(level, 'returned', comment=reason)
            requisition._close_approval_activities(self.env.user, feedback=reason)
            requisition.sudo().write({'state': 'draft', 'reject_reason': reason})
            requisition.final_approver_line_ids.sudo().write({'approved': False})
            requisition._notify_requester(Markup(_('La requisición fue devuelta a Borrador.<br/>Motivo: %s'))
                                          % reason)

    def _action_reject(self, reason):
        for requisition in self:
            requisition._check_can_approve()
            level = 'hr' if requisition.state == 'to_approve_hr' else 'final'
            requisition._add_approval_line(level, 'rejected', comment=reason)
            requisition._close_approval_activities(self.env.user, feedback=reason)
            requisition.sudo().write({'state': 'rejected', 'reject_reason': reason})
            requisition._notify_requester(Markup(_('La requisición fue rechazada.<br/>Motivo: %s')) % reason)

    def _open_reject_wizard(self, action):
        self.ensure_one()
        self._check_can_approve()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Devolver requisición') if action == 'return' else _('Rechazar requisición'),
            'res_model': 'hr.requisition.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_requisition_id': self.id, 'default_action': action},
        }

    def action_return(self):
        return self._open_reject_wizard('return')

    def action_reject(self):
        return self._open_reject_wizard('reject')

    def action_cancel(self):
        for requisition in self:
            if requisition.state in FINAL_STATES:
                raise UserError(_('La requisición %s ya está finalizada.', requisition.name))
            is_manager = self._is_requisition_manager()
            is_requester = self.env.user in (requisition.requester_user_id | requisition.create_uid)
            if not is_manager and not (requisition.state in ('draft', 'distributed') and is_requester):
                raise UserError(_('Solo Recursos Humanos cancela una requisición enviada.'))
            if requisition.state == 'recruiting':
                requisition._release_vacancies()
            requisition._close_approval_activities()
            requisition.sudo().write({'state': 'cancel'})
            requisition._notify_requester(_('La requisición fue cancelada.'))
        return True

    def action_draft(self):
        if not self._is_requisition_manager():
            raise UserError(_('Solo el administrador de requisiciones puede volver a Borrador.'))
        for requisition in self:
            if requisition.state != 'cancel':
                raise UserError(_('Solo se vuelven a Borrador requisiciones canceladas.'))
        distributed = self.filtered('is_distributed')
        distributed.sudo().write({'state': 'distributed'})
        (self - distributed).sudo().write({'state': 'draft'})
        return True

    def _release_vacancies(self):
        """RN-14: al cancelar en reclutamiento se restan los cupos pendientes del puesto."""
        self.ensure_one()
        job = self.recruitment_job_id.sudo()
        pending = max(self.vacancy_qty - self.hired_qty, 0)
        if job and pending:
            job.no_of_recruitment = max(job.no_of_recruitment - pending, 0)
            job.message_post(body=_('Se cancelaron %(qty)s cupos de la requisición %(name)s.',
                                    qty=pending, name=self.name))

    def _check_covered(self):
        """Pasa a Cubierta cuando se contratan todos los cupos."""
        for requisition in self.filtered(lambda r: r.state == 'recruiting'):
            if requisition.hired_qty >= requisition.vacancy_qty:
                requisition.sudo().write({'state': 'done'})
                requisition._update_final_start_date()
                body = _('Requisición cubierta.')
                if requisition.final_start_date:
                    body = _('Requisición cubierta. Fecha de ingreso definitiva: %s.',
                             fields.Date.to_string(requisition.final_start_date))
                requisition._notify_requester(body)

    def _update_final_start_date(self):
        for requisition in self:
            dates = requisition.sudo().contract_ids.filtered('date_start').mapped('date_start')
            if dates:
                requisition.sudo().final_start_date = max(dates)

    # -------------------------------------------------------------------------
    # Vacante
    # -------------------------------------------------------------------------

    def _get_job_description_block(self):
        self.ensure_one()
        sudo_self = self.sudo()
        rows = [
            (_('Requisición'), escape(self.name)),
            (_('Tipo de contratación'), escape(dict(HIRING_TYPES).get(self.hiring_type, ''))),
            (_('Tipo de contrato'), escape(self.contract_type_id.name or '')),
        ]
        if self.service_duration:
            unit = dict(self._fields['service_duration_unit'].selection).get(self.service_duration_unit, '')
            rows.append((_('Tiempo de servicio'), escape('%s %s' % (self.service_duration, unit))))
        if sudo_self.work_description and sudo_self.work_description.striptags().strip():
            rows.append((_('Obra o labor'), sudo_self.work_description))
        if self.requested_start_date:
            rows.append((_('Fecha de ingreso solicitada'),
                         escape(fields.Date.to_string(self.requested_start_date))))
        items = Markup('').join(Markup('<li><strong>%s:</strong> %s</li>') % (label, value)
                                for label, value in rows)
        return Markup('<div class="o_requisition_block"><p><strong>%s</strong></p><ul>%s</ul></div>') % (
            _('Requisición de personal %s', self.name), items)

    def _prepare_new_job_vals(self):
        self.ensure_one()
        vals = {
            'name': self.new_job_name,
            'department_id': self.department_id.id,
            'company_id': self.company_id.id,
            'contract_type_id': self.contract_type_id.id,
            'arl_risk_id': self.arl_risk_id.id,
            'no_of_recruitment': 0,
            # El core propone al usuario actual (el aprobador): el puesto nuevo
            # lleva el reclutador por defecto de Ajustes
            'user_id': self.company_id.requisition_recruiter_id.id,
        }
        if 'is_published' in self.env['hr.job']._fields:
            vals['is_published'] = False
        return vals

    def _generate_vacancy(self):
        self.ensure_one()
        Job = self.env['hr.job'].sudo()
        if self.is_new_job:
            job = Job.create(self._prepare_new_job_vals())
        else:
            job = self.job_id.sudo()
        recruiter = job.user_id or self.company_id.requisition_recruiter_id
        if not recruiter:
            raise UserError(_('No se pudo generar la vacante: el puesto %s no tiene reclutador y no hay '
                              'reclutador por defecto en Ajustes de Empleados.', job.name))
        job_vals = {
            'no_of_recruitment': job.no_of_recruitment + self.vacancy_qty,
        }
        if not job.user_id:
            job_vals['user_id'] = recruiter.id
        if not job.active:
            job_vals['active'] = True
        job.write(job_vals)

        self.sudo().write({'state': 'recruiting', 'recruitment_job_id': job.id})
        # Los datos de la requisición quedan como nota interna del puesto; el
        # Resumen (description) es del cliente y no se toca
        requisition_link = self._get_html_link()
        job.message_post(
            body=Markup(_('Vacante abierta por la requisición %(link)s: %(qty)s persona(s).')) % {
                'link': requisition_link, 'qty': self.vacancy_qty} + self._get_job_description_block(),
            subtype_xmlid='mail.mt_note',
        )
        self.sudo().message_post(body=Markup(_('Vacante generada: %s')) % job._get_html_link())
        job.activity_schedule(
            act_type_xmlid='mail.mail_activity_data_todo',
            user_id=recruiter.id,
            summary=_('Revisar vacante generada'),
            note=_('Requisición %s: ajuste entrevistadores o publique la vacante.', self.name),
        )
        return job

    def _attach_report(self):
        """Adjunta el formato aprobado al chatter. Si el PDF no se puede
        generar (p. ej. wkhtmltopdf no disponible) no se bloquea la aprobación."""
        self.ensure_one()
        report = self.env.ref('hr_payroll_co_recruitment.action_report_personnel_requisition')
        try:
            content, report_format = self.env['ir.actions.report'].sudo()._render(report.report_name, self.ids)
        except UserError as error:
            _logger.warning('No se pudo adjuntar el PDF de la requisición %s: %s', self.name, error)
            return
        extension = 'pdf' if report_format == 'pdf' else report_format
        self.sudo().message_post(
            body=_('Formato %s aprobado.', self.form_code),
            attachments=[('%s.%s' % (self.name.replace('/', '-'), extension), content)],
        )

    # -------------------------------------------------------------------------
    # Reporte
    # -------------------------------------------------------------------------

    def _get_report_approvals(self):
        """Firmas del último envío: la línea del solicitante y las aprobaciones posteriores."""
        self.ensure_one()
        lines = self.sudo().approval_ids.sorted(lambda line: (line.date, line.id))
        submissions = lines.filtered(lambda line: line.decision == 'submitted')
        if not submissions:
            return lines.browse()
        last_submission = submissions[-1]
        return lines.filtered(
            lambda line: (line.date, line.id) >= (last_submission.date, last_submission.id)
            and line.decision in ('submitted', 'approved'))

    def _get_report_options(self):
        self.ensure_one()
        sudo_env = self.env(su=True)
        company_domain = [('company_id', 'in', [self.company_id.id, False])]
        return {
            'companies': sudo_env['res.company'].search([]),
            'hiring_types': HIRING_TYPES,
            'reasons': sudo_env['hr.personnel.requisition.reason'].search(company_domain) | self.reason_id.sudo(),
            'contract_types': sudo_env['hr.contract.type'].search(company_domain + [('term', '!=', False)]),
            'work_locations': sudo_env['hr.work.location'].search([('company_id', '=', self.company_id.id)]),
            'risks': sudo_env['hr.contract.risk'].search([]),
            'approvals': self._get_report_approvals(),
        }

    # -------------------------------------------------------------------------
    # Botones inteligentes
    # -------------------------------------------------------------------------

    def action_open_split_wizard(self):
        self.ensure_one()
        if self.state not in ('draft', 'distributed'):
            raise UserError(_('Solo se distribuyen requisiciones en Borrador.'))
        if self.parent_id:
            raise UserError(_('La requisición %s ya es hija de otra: no se puede volver a distribuir.', self.name))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Distribuir en requisiciones hijas'),
            'res_model': 'hr.requisition.split.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_requisition_id': self.id},
        }

    def _prepare_child_vals(self, qty):
        """Copia los datos de la requisición para una hija con qty personas."""
        self.ensure_one()
        vals = self.sudo().copy_data()[0]
        for field_name in SPLIT_EXCLUDED_FIELDS:
            vals.pop(field_name, None)
        vals.update({
            'parent_id': self.id,
            'vacancy_qty': qty,
            'origin': self.origin,
        })
        return vals

    def _split(self, quantities):
        """Crea una requisición hija por cada cantidad. La requisición queda como referencia."""
        self.ensure_one()
        if self.state not in ('draft', 'distributed') or self.parent_id:
            raise UserError(_('Solo se distribuyen requisiciones en Borrador que no sean hijas de otra.'))
        quantities = [qty for qty in quantities if qty]
        if not quantities or any(qty < 1 for qty in quantities):
            raise UserError(_('Cada requisición hija debe tener al menos una persona.'))
        available = self.vacancy_qty - self.child_vacancy_qty
        if sum(quantities) > available:
            raise UserError(_('Se intentan distribuir %(qty)s personas y quedan %(available)s por distribuir '
                              'de las %(total)s de la requisición.', qty=sum(quantities),
                              available=available, total=self.vacancy_qty))
        children = self.create([self._prepare_child_vals(qty) for qty in quantities])
        if self.state == 'draft':
            self.sudo().write({'state': 'distributed'})
        self.message_post(body=Markup(_('Se distribuyó en %(count)s requisiciones hijas: %(names)s')) % {
            'count': len(children),
            'names': Markup(', ').join(child._get_html_link() for child in children),
        })
        for child in children:
            child.message_post(body=Markup(_('Requisición hija de %s.')) % self._get_html_link())
        return children

    def action_view_children(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'hr_payroll_co_recruitment.action_hr_personnel_requisition')
        action.update({
            'name': _('Requisiciones hijas de %s', self.name),
            'domain': [('parent_id', '=', self.id)],
            'context': {'create': False},
        })
        return action

    def action_view_job(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.job',
            'res_id': self.recruitment_job_id.id,
            'view_mode': 'form',
        }

    def action_view_applicants(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('hr_recruitment.crm_case_categ0_act_job')
        action.update({
            'domain': [('requisition_id', '=', self.id)],
            'context': {'default_requisition_id': self.id,
                        'default_job_id': self.recruitment_job_id.id,
                        'active_test': False},
        })
        return action

    def action_view_employees(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Empleados contratados'),
            'res_model': 'hr.employee',
            'view_mode': 'list,form',
            'domain': [('requisition_id', '=', self.id)],
            'context': {'active_test': False},
        }

    def action_view_contracts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Contratos'),
            'res_model': 'hr.contract',
            'view_mode': 'list,form',
            'domain': [('requisition_id', '=', self.id)],
        }

    # -------------------------------------------------------------------------
    # Contrato
    # -------------------------------------------------------------------------

    def _get_hiring_wage(self):
        """Salario con el que se contrata: el aprobado por RH prevalece sobre el solicitado."""
        self.ensure_one()
        sudo_self = self.sudo()
        if sudo_self.company_id.requisition_arthome_fields and sudo_self.approved_wage:
            return sudo_self.approved_wage
        return sudo_self.wage

    def _get_contract_end_date(self, date_start):
        self.ensure_one()
        if not (date_start and self.service_duration and self.requires_duration):
            return False
        if self.service_duration_unit == 'days':
            return date_start + relativedelta(days=self.service_duration - 1)
        return date_start + relativedelta(months=self.service_duration, days=-1)

    def _prepare_contract_defaults(self, employee):
        """Valores por defecto del contrato de la localización (hr.contract)."""
        self.ensure_one()
        sudo_self = self.sudo()
        date_start = self.requested_start_date
        defaults = {
            'default_employee_id': employee.id,
            'default_company_id': self.company_id.id,
            'default_requisition_id': self.id,
            'default_job_id': (employee.job_id or self.recruitment_job_id or self.job_id).id,
            'default_contract_type_id': self.contract_type_id.id,
            'default_risk_id': self.arl_risk_id.id,
            'default_date_start': fields.Date.to_string(date_start) if date_start else False,
            'default_date_end': fields.Date.to_string(self._get_contract_end_date(date_start)) or False,
        }
        if self.city_id:
            defaults['default_work_city_id'] = self.city_id.id
            defaults['default_contract_city_id'] = self.city_id.id
        if self.work_address:
            defaults['default_workcenter'] = self.work_address
        if sudo_self.allowance:
            defaults['default_bonus'] = sudo_self.allowance
        analytic = self.analytic_account_id
        if analytic:
            defaults['default_cecos_analytic_id'] = analytic.id
            if self.company_id.analytic_distribution_contract:
                defaults['default_analytic_distribution'] = {str(analytic.id): 100.0}
            else:
                defaults['default_analytic_distribution_ids'] = [(0, 0, {
                    'analytic_account_id': analytic.id, 'rate': 100.0})]
        wage = sudo_self._get_hiring_wage()
        if wage:
            defaults['default_wage_history_ids'] = [(0, 0, {
                'wage': wage,
                'date': fields.Date.to_string(date_start or fields.Date.context_today(self)),
                'company_id': self.company_id.id,
            })]
        if self.is_apprenticeship and self.apprentice_stage:
            fiscal_type = self.env['hr.fiscal.type'].sudo().search(
                [('code', '=', APPRENTICE_FISCAL_TYPE_CODES[self.apprentice_stage])], limit=1)
            defaults['default_fiscal_type_id'] = fiscal_type.id
        return defaults
