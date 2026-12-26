# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

WORK_TYPES = [
    ('hot_work', 'Trabajo en caliente'),
    ('confined_space', 'Espacio confinado'),
    ('height_work', 'Trabajo en alturas'),
    ('electrical', 'Trabajo eléctrico / energías peligrosas'),
    ('excavation', 'Excavación'),
    ('chemical', 'Manejo de sustancias químicas'),
    ('lifting', 'Izaje de cargas'),
    ('other', 'Otro'),
]


class PermitToWork(models.Model):
    _name = 'permit.to.work'
    _description = 'Permiso de trabajo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc, id desc'
    _check_company_auto = True

    name = fields.Char('Número', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    work_type = fields.Selection(WORK_TYPES, 'Tipo de trabajo', required=True, tracking=True)
    date_start = fields.Datetime('Inicio', required=True, tracking=True)
    date_end = fields.Datetime('Fin', required=True, tracking=True)
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True)
    exact_location = fields.Char('Sitio exacto del trabajo', required=True)
    department_id = fields.Many2one('hr.department', 'Departamento', check_company=True)
    requestor_id = fields.Many2one('res.users', 'Solicitado por', required=True,
                                   default=lambda self: self.env.user)
    approver_id = fields.Many2one('res.users', 'Aprobado por', readonly=True, copy=False, tracking=True)
    approved_on = fields.Datetime('Aprobado el', readonly=True, copy=False)
    worker_ids = fields.Many2many('hr.employee', 'permit_to_work_worker_rel', 'permit_id',
                                  'employee_id', 'Trabajadores autorizados', required=True)
    contractor_id = fields.Many2one('res.partner', 'Contratista')
    description = fields.Text('Descripción del trabajo', required=True)
    safety_measures = fields.Text('Medidas de seguridad')
    equipment_ids = fields.One2many('permit.equipment', 'permit_id', 'Equipos requeridos', copy=True)
    checklist_ids = fields.One2many('permit.checklist', 'permit_id', 'Lista de chequeo', copy=False)
    risk_assessment_id = fields.Many2one('risk.assessment', 'Evaluación de riesgo', check_company=True)
    closing_notes = fields.Text('Observaciones de cierre')
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('pending', 'Pendiente de aprobación'),
        ('approved', 'Aprobado'),
        ('in_progress', 'En ejecución'),
        ('closed', 'Cerrado'),
        ('rejected', 'Rechazado'),
        ('expired', 'Vencido'),
        ('cancelled', 'Cancelado'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_start >= rec.date_end:
                raise ValidationError(_('La fecha de fin debe ser posterior a la de inicio.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('permit.to.work') or '/'
        records = super().create(vals_list)
        records._load_checklist()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'work_type' in vals:
            self.filtered(lambda r: r.state == 'draft')._load_checklist(replace=True)
        return res

    def _load_checklist(self, replace=False):
        Template = self.env['permit.checklist.template']
        for rec in self:
            if rec.checklist_ids and not replace:
                continue
            templates = Template.search([('work_type', 'in', [rec.work_type, 'all'])])
            commands = [(5, 0, 0)] if replace else []
            commands += [(0, 0, {
                'sequence': t.sequence,
                'name': t.name,
                'description': t.description,
                'required': t.required,
            }) for t in templates]
            if commands:
                rec.checklist_ids = commands

    def _check_before_approval(self):
        """Validaciones previas a la aprobación. Las localizaciones las extienden."""
        for rec in self:
            missing = rec.checklist_ids.filtered(lambda c: c.required and not c.checked)
            if missing:
                raise UserError(_('Faltan ítems obligatorios de la lista de chequeo en %s:\n- %s',
                                  rec.name, '\n- '.join(missing.mapped('name'))))
            if not rec._has_executors():
                raise UserError(_('Registre los trabajadores autorizados en %s.', rec.name))

    def _has_executors(self):
        """Hay quién ejecute el trabajo. Las localizaciones agregan otros ejecutores (contratistas)."""
        self.ensure_one()
        return bool(self.worker_ids)

    def action_submit(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Solo se envían a aprobación permisos en borrador.'))
        self.write({'state': 'pending'})

    def action_approve(self):
        if not self.env.user.has_group('hseq_colombia.group_safety_manager'):
            raise UserError(_('Solo el responsable de SST puede aprobar permisos de trabajo.'))
        for rec in self:
            if rec.state != 'pending':
                raise UserError(_('El permiso %s no está pendiente de aprobación.', rec.name))
        self._check_before_approval()
        self.write({'state': 'approved', 'approver_id': self.env.user.id,
                    'approved_on': fields.Datetime.now()})

    def action_reject(self):
        self.write({'state': 'rejected', 'approver_id': self.env.user.id})

    def action_start(self):
        for rec in self:
            if rec.state != 'approved':
                raise UserError(_('El permiso %s no está aprobado.', rec.name))
            if fields.Datetime.now() > rec.date_end:
                raise UserError(_('El permiso %s ya venció.', rec.name))
        self.write({'state': 'in_progress'})

    def action_close(self):
        self.filtered(lambda r: r.state in ('approved', 'in_progress')).write({'state': 'closed'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft', 'approver_id': False, 'approved_on': False})

    @api.model
    def _cron_expire_permits(self):
        self.search([('state', 'in', ('approved', 'in_progress', 'pending')),
                     ('date_end', '<', fields.Datetime.now())]).write({'state': 'expired'})


class PermitEquipment(models.Model):
    _name = 'permit.equipment'
    _description = 'Equipo requerido en permiso'

    permit_id = fields.Many2one('permit.to.work', required=True, ondelete='cascade', index=True, string='Permiso')
    name = fields.Char('Equipo', required=True)
    quantity = fields.Integer('Cantidad', default=1)
    status = fields.Selection([
        ('pending', 'Por verificar'), ('ok', 'Verificado'), ('not_available', 'No disponible'),
    ], string='Estado', default='pending')
    notes = fields.Char('Notas')


class PermitChecklist(models.Model):
    _name = 'permit.checklist'
    _description = 'Ítem de lista de chequeo del permiso'
    _order = 'sequence, id'

    permit_id = fields.Many2one('permit.to.work', required=True, ondelete='cascade', index=True, string='Permiso')
    sequence = fields.Integer(default=10, string='Secuencia')
    name = fields.Char('Ítem', required=True)
    description = fields.Text('Descripción')
    required = fields.Boolean('Obligatorio', default=True)
    checked = fields.Boolean('Verificado')
    checked_by = fields.Many2one('res.users', 'Verificado por', readonly=True)
    checked_date = fields.Datetime('Fecha de verificación', readonly=True)
    notes = fields.Char('Notas')

    def write(self, vals):
        if 'checked' in vals:
            if vals['checked']:
                vals.update(checked_by=self.env.user.id, checked_date=fields.Datetime.now())
            else:
                vals.update(checked_by=False, checked_date=False)
        return super().write(vals)


class PermitChecklistTemplate(models.Model):
    _name = 'permit.checklist.template'
    _description = 'Plantilla de lista de chequeo de permisos'
    _order = 'work_type, sequence, id'

    name = fields.Char('Ítem', required=True)
    description = fields.Text('Descripción')
    work_type = fields.Selection(WORK_TYPES + [('all', 'Todos los tipos')], 'Tipo de trabajo',
                                 required=True)
    sequence = fields.Integer(default=10, string='Secuencia')
    required = fields.Boolean('Obligatorio', default=True)
    active = fields.Boolean(default=True, string='Activo')
