# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SafetyAction(models.Model):
    """Acción correctiva, preventiva o de mejora del sistema de gestión (SST, calidad o ambiental)."""
    _name = 'safety.action'
    _description = 'Acción de SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'state_sequence, due_date, id desc'
    _check_company_auto = True

    name = fields.Char('Acción', required=True, tracking=True)
    reference = fields.Char('Referencia', readonly=True, copy=False, default='/')
    description = fields.Html('Descripción')
    company_id = fields.Many2one(
        'res.company', 'Compañía', required=True, index=True,
        default=lambda self: self.env.company)
    action_type = fields.Selection([
        ('corrective', 'Correctiva'),
        ('preventive', 'Preventiva'),
        ('improvement', 'De mejora'),
    ], string='Tipo', required=True, default='corrective', tracking=True)
    priority = fields.Selection([
        ('0', 'Baja'), ('1', 'Media'), ('2', 'Alta'), ('3', 'Crítica'),
    ], string='Prioridad', default='1', tracking=True)
    state = fields.Selection([
        ('draft', 'Abierta'),
        ('in_progress', 'En ejecución'),
        ('done', 'Ejecutada'),
        ('verified', 'Eficacia verificada'),
        ('cancelled', 'Cancelada'),
    ], string='Estado', default='draft', required=True, tracking=True)
    state_sequence = fields.Integer(compute='_compute_state_sequence', store=True, string='Orden del estado')

    assigned_to = fields.Many2one('res.users', 'Responsable', tracking=True)
    department_id = fields.Many2one('hr.department', 'Departamento', check_company=True)
    due_date = fields.Date('Fecha límite', tracking=True)
    completion_date = fields.Date('Fecha de ejecución', readonly=True, copy=False)
    is_overdue = fields.Boolean('Vencida', compute='_compute_is_overdue', search='_search_is_overdue')

    # Origen (solo uno suele estar diligenciado)
    incident_id = fields.Many2one('safety.incident', 'Incidente', ondelete='cascade', index=True, check_company=True)
    inspection_id = fields.Many2one('safety.inspection', 'Inspección', ondelete='cascade', index=True, check_company=True)
    compliance_id = fields.Many2one('safety.compliance', 'Evaluación de cumplimiento', ondelete='cascade', index=True, check_company=True)
    risk_assessment_id = fields.Many2one('risk.assessment', 'Evaluación de riesgo', ondelete='cascade', index=True, check_company=True)
    origin = fields.Char('Origen', compute='_compute_origin')

    effectiveness = fields.Selection([
        ('effective', 'Eficaz'),
        ('not_effective', 'No eficaz'),
    ], string='Eficacia', tracking=True, copy=False)
    verification_notes = fields.Text('Verificación de eficacia', copy=False)
    verified_by = fields.Many2one('res.users', 'Verificada por', readonly=True, copy=False)
    notes = fields.Text('Notas')

    @api.depends('state')
    def _compute_state_sequence(self):
        order = {'draft': 1, 'in_progress': 2, 'done': 3, 'verified': 4, 'cancelled': 5}
        for rec in self:
            rec.state_sequence = order.get(rec.state, 9)

    @api.depends('due_date', 'state')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_overdue = bool(
                rec.due_date and rec.due_date < today and rec.state in ('draft', 'in_progress'))

    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        today = fields.Date.context_today(self)
        domain = [('due_date', '<', today), ('state', 'in', ('draft', 'in_progress'))]
        positive = (operator == '=') == value
        if positive:
            return domain
        return ['|', '|', ('due_date', '=', False), ('due_date', '>=', today),
                ('state', 'not in', ('draft', 'in_progress'))]

    def _origin_fields(self):
        """Campos Many2one que indican el origen. Los módulos que heredan
        pueden extender esta lista."""
        return ['incident_id', 'inspection_id', 'compliance_id', 'risk_assessment_id']

    def _compute_origin(self):
        for rec in self:
            origin = False
            for fname in rec._origin_fields():
                record = rec[fname]
                if record:
                    origin = '%s: %s' % (rec._fields[fname].string, record.display_name)
                    break
            rec.origin = origin

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', '/') == '/':
                vals['reference'] = self.env['ir.sequence'].next_by_code('safety.action') or '/'
        records = super().create(vals_list)
        records._schedule_responsible_activity()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'assigned_to' in vals or 'due_date' in vals:
            self._schedule_responsible_activity()
        return res

    def _schedule_responsible_activity(self):
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not activity_type:
            return
        for rec in self.filtered(lambda r: r.assigned_to and r.state in ('draft', 'in_progress')):
            rec.activity_unlink(['mail.mail_activity_data_todo'])
            rec.activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=rec.due_date or fields.Date.context_today(rec),
                summary=_('Ejecutar acción de SST'),
                user_id=rec.assigned_to.id,
            )

    def action_start(self):
        self.filtered(lambda r: r.state == 'draft').write({'state': 'in_progress'})

    def action_done(self):
        for rec in self:
            if rec.state not in ('draft', 'in_progress'):
                raise UserError(_('Solo se pueden ejecutar acciones abiertas o en ejecución.'))
        self.write({'state': 'done', 'completion_date': fields.Date.context_today(self)})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_verify(self):
        for rec in self:
            if rec.state != 'done':
                raise UserError(_('La eficacia solo se verifica sobre acciones ejecutadas.'))
            if not rec.effectiveness:
                raise UserError(_('Indique si la acción "%s" fue eficaz antes de verificarla.', rec.name))
        self.write({'state': 'verified', 'verified_by': self.env.user.id})

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_reset_draft(self):
        self.write({'state': 'draft', 'completion_date': False, 'effectiveness': False,
                    'verified_by': False})
        self._schedule_responsible_activity()

    @api.model
    def _cron_notify_overdue(self):
        """Avisa el primer día de vencimiento y luego cada 7 días."""
        today = fields.Date.context_today(self)
        overdue = self.search([('is_overdue', '=', True)])
        for rec in overdue.filtered(lambda r: (today - r.due_date).days % 7 == 1):
            rec.message_post(
                body=_('Esta acción está vencida desde el %s.', rec.due_date),
                partner_ids=rec.assigned_to.partner_id.ids,
                subtype_xmlid='mail.mt_note',
            )
