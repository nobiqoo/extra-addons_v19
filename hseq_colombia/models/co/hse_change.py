# -*- coding: utf-8 -*-
"""Gestión del cambio (Decreto 1072 de 2015, art. 2.2.4.6.26; Res. 0312 de 2019, estándar 2.11.1).

Antes de introducir un cambio interno (procesos, máquinas, sustancias,
instalaciones, organización) o externo (legislación, evolución del
conocimiento) se evalúa su impacto en SST. El cambio no puede marcarse
como implementado mientras no estén hechas las tareas obligatorias de la
etapa «antes de implementar» (actualizar la matriz GTC 45, el profesiograma,
capacitar, comunicar…).
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

CATEGORIES = [
    ('process', 'Proceso o método de trabajo'),
    ('equipment', 'Máquinas, equipos o herramientas'),
    ('chemical', 'Sustancias químicas'),
    ('facility', 'Instalaciones o infraestructura'),
    ('organization', 'Estructura, cargos o personal'),
    ('legal', 'Legislación o requisitos legales (cambio externo)'),
    ('technology', 'Tecnología o conocimiento en SST (cambio externo)'),
    ('other', 'Otro'),
]
STAGES = [('before', 'Antes de implementar'), ('after', 'Después de implementar')]


class HseChangeChecklistTemplate(models.Model):
    _name = 'hse.change.checklist.template'
    _description = 'Tarea tipo de gestión del cambio'
    _order = 'stage, sequence, id'

    name = fields.Char('Tarea', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    stage = fields.Selection(STAGES, 'Etapa', required=True, default='before')
    category = fields.Selection(CATEGORIES + [('all', 'Todos los cambios')], 'Aplica a', required=True,
                                default='all')
    required = fields.Boolean('Obligatoria', default=True)
    active = fields.Boolean('Activo', default=True)


class HseChangeRequest(models.Model):
    _name = 'hse.change.request'
    _description = 'Gestión del cambio en SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'planned_date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    title = fields.Char('Cambio', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    origin = fields.Selection([('internal', 'Interno'), ('external', 'Externo')], 'Origen', required=True,
                              default='internal')
    category = fields.Selection(CATEGORIES, 'Tipo de cambio', required=True, tracking=True)
    temporary = fields.Boolean('Cambio temporal')
    description = fields.Html('Descripción del cambio')
    justification = fields.Text('Justificación')
    requested_by = fields.Many2one('res.users', 'Solicitado por', default=lambda self: self.env.user)
    responsible_id = fields.Many2one('res.users', 'Responsable', tracking=True)
    planned_date = fields.Date('Fecha prevista de implementación', required=True, tracking=True)
    implemented_date = fields.Date('Implementado el', readonly=True, copy=False)
    work_center_ids = fields.Many2many('hse.work.center', string='Centros de trabajo afectados',
                                       check_company=True)
    department_ids = fields.Many2many('hr.department', string='Áreas afectadas')
    job_ids = fields.Many2many('hr.job', string='Cargos afectados')
    affected_workers = fields.Integer('Trabajadores afectados')
    # Evaluación del impacto
    hazards_identified = fields.Html('Peligros y riesgos que introduce o modifica el cambio')
    impact_level = fields.Selection([('low', 'Bajo'), ('medium', 'Medio'), ('high', 'Alto')], 'Impacto en SST',
                                    tracking=True)
    controls = fields.Html('Controles definidos')
    hazard_matrix_id = fields.Many2one('hse.hazard.matrix', 'Matriz GTC 45 actualizada', check_company=True)
    job_profile_ids = fields.Many2many('hse.job.profile', string='Profesiogramas actualizados')
    training_ids = fields.Many2many('safety.training', string='Capacitaciones del cambio')
    regulation_ids = fields.Many2many('safety.regulation', string='Requisitos legales relacionados')
    chemical_ids = fields.Many2many('hse.chemical.product', string='Sustancias químicas relacionadas')
    copasst_informed = fields.Boolean('COPASST o vigía informado')
    checklist_ids = fields.One2many('hse.change.checklist', 'change_id', 'Tareas', copy=False)
    action_ids = fields.One2many('safety.action', 'hse_change_id', 'Acciones')
    approver_id = fields.Many2one('res.users', 'Aprobado por', readonly=True, copy=False, tracking=True)
    approval_date = fields.Date('Aprobado el', readonly=True, copy=False)
    verification_notes = fields.Text('Verificación posterior')
    pending_before = fields.Integer('Pendientes antes de implementar', compute='_compute_pending')
    pending_after = fields.Integer('Pendientes después de implementar', compute='_compute_pending')
    state = fields.Selection([
        ('draft', 'Solicitado'), ('assessment', 'En evaluación'), ('approved', 'Aprobado'),
        ('implemented', 'Implementado'), ('closed', 'Verificado y cerrado'), ('rejected', 'Rechazado'),
    ], default='draft', required=True, tracking=True, string='Estado', copy=False)

    @api.depends('checklist_ids.done', 'checklist_ids.required', 'checklist_ids.stage')
    def _compute_pending(self):
        for rec in self:
            pending = rec.checklist_ids.filtered(lambda c: c.required and not c.done)
            rec.pending_before = len(pending.filtered(lambda c: c.stage == 'before'))
            rec.pending_after = len(pending.filtered(lambda c: c.stage == 'after'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.change.request') or '/'
        records = super().create(vals_list)
        records._load_checklist()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'category' in vals:
            self.filtered(lambda r: r.state in ('draft', 'assessment'))._load_checklist()
        return res

    def _load_checklist(self):
        Template = self.env['hse.change.checklist.template']
        for rec in self:
            existing = rec.checklist_ids.mapped('template_id')
            templates = Template.search([('category', 'in', [rec.category, 'all'])]) - existing
            rec.checklist_ids = [(0, 0, {'template_id': t.id, 'name': t.name, 'stage': t.stage,
                                         'required': t.required, 'sequence': t.sequence}) for t in templates]

    def action_assess(self):
        self.write({'state': 'assessment'})

    def action_approve(self):
        if not self.env.user.has_group('hseq_colombia.group_safety_manager'):
            raise UserError(_('Solo el responsable de SST aprueba cambios.'))
        for rec in self:
            missing = []
            if not rec.hazards_identified or rec.hazards_identified in ('<p><br></p>', '<p></p>'):
                missing.append(_('los peligros y riesgos del cambio'))
            if not rec.impact_level:
                missing.append(_('el nivel de impacto'))
            if not rec.controls or rec.controls in ('<p><br></p>', '<p></p>'):
                missing.append(_('los controles'))
            if missing:
                raise UserError(_('Para aprobar %s registre %s.', rec.name, ', '.join(missing)))
        self.write({'state': 'approved', 'approver_id': self.env.user.id,
                    'approval_date': fields.Date.context_today(self)})

    def action_implement(self):
        for rec in self:
            if rec.state != 'approved':
                raise UserError(_('El cambio %s no está aprobado.', rec.name))
            if rec.pending_before:
                names = rec.checklist_ids.filtered(lambda c: c.stage == 'before' and c.required and not c.done)
                raise UserError(_('No se puede implementar %s; falta:\n- %s', rec.name,
                                  '\n- '.join(names.mapped('name'))))
            if rec.impact_level in ('medium', 'high') and not rec.hazard_matrix_id:
                raise UserError(_('Vincule la matriz de peligros actualizada antes de implementar %s.', rec.name))
        self.write({'state': 'implemented', 'implemented_date': fields.Date.context_today(self)})

    def action_close(self):
        for rec in self:
            if rec.pending_after:
                raise UserError(_('Hay %s tareas posteriores pendientes en %s.', rec.pending_after, rec.name))
            if not rec.verification_notes:
                raise UserError(_('Registre la verificación posterior del cambio %s.', rec.name))
        self.write({'state': 'closed'})

    def action_reject(self):
        self.write({'state': 'rejected'})

    def action_reset(self):
        self.write({'state': 'draft', 'approver_id': False, 'approval_date': False})

    def action_new_matrix_version(self):
        """Crea una nueva versión de la matriz vigente del centro de trabajo y la vincula al cambio."""
        self.ensure_one()
        Matrix = self.env['hse.hazard.matrix']
        domain = [('company_id', '=', self.company_id.id), ('state', '=', 'approved')]
        if self.work_center_ids:
            domain.append(('work_center_id', 'in', self.work_center_ids.ids))
        current = Matrix.search(domain, order='date desc, id desc', limit=1)
        if not current:
            raise UserError(_('No hay una matriz aprobada para actualizar. Cree una matriz nueva.'))
        action = current.action_new_version()
        self.hazard_matrix_id = action['res_id']
        return action


class HseChangeChecklist(models.Model):
    _name = 'hse.change.checklist'
    _description = 'Tarea de gestión del cambio'
    _order = 'stage, sequence, id'

    change_id = fields.Many2one('hse.change.request', required=True, ondelete='cascade', string='Cambio')
    template_id = fields.Many2one('hse.change.checklist.template', 'Tarea tipo')
    name = fields.Char('Tarea', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    stage = fields.Selection(STAGES, 'Etapa', required=True, default='before')
    required = fields.Boolean('Obligatoria', default=True)
    done = fields.Boolean('Hecha')
    done_by = fields.Many2one('res.users', 'Hecha por', readonly=True)
    done_date = fields.Date('Fecha', readonly=True)
    evidence = fields.Char('Evidencia')

    def write(self, vals):
        if 'done' in vals:
            vals.update(done_by=self.env.user.id if vals['done'] else False,
                        done_date=fields.Date.context_today(self) if vals['done'] else False)
        return super().write(vals)
