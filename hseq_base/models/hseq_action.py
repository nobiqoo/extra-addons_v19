from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

ACTIVE_STATES = ('open', 'in_progress')


class HseqAction(models.Model):
    """Acción genérica a la que llegan hallazgos de cualquier origen.

    Las auditorías, inspecciones, accidentes, la matriz legal, etc. crean
    acciones con `res_model` / `res_id` apuntando a su registro, de modo que
    todo el seguimiento vive en un solo tablero y un solo indicador de cierre.
    """
    _name = 'hseq.action'
    _description = 'Acción HSEQ'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'hseq.evidence.mixin']
    _order = 'date_deadline, id desc'
    _check_company_auto = True
    _rec_names_search = ['reference', 'name']

    reference = fields.Char(string='Consecutivo', readonly=True, copy=False, default='/', index=True)
    name = fields.Char(string='Acción', required=True, tracking=True)
    description = fields.Html(string='Descripción')
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, index=True,
        default=lambda self: self.env.company)
    work_center_id = fields.Many2one('hseq.work.center', string='Centro de trabajo', check_company=True, index=True)
    process_id = fields.Many2one('hseq.process', string='Proceso', check_company=True)
    action_type = fields.Selection([
        ('correction', 'Corrección inmediata'),
        ('corrective', 'Correctiva'),
        ('preventive', 'Preventiva'),
        ('improvement', 'De mejora'),
    ], string='Tipo', required=True, default='corrective', tracking=True)
    origin_type = fields.Selection([
        ('audit', 'Auditoría'),
        ('inspection', 'Inspección'),
        ('incident', 'Accidente o incidente'),
        ('complaint', 'Queja'),
        ('customer_claim', 'PQR de cliente'),
        ('management_review', 'Revisión por la dirección'),
        ('kpi', 'Indicador fuera de meta'),
        ('legal', 'Evaluación legal'),
        ('worker_report', 'Reporte de trabajador'),
        ('arl_visit', 'Visita de la ARL'),
        ('work_plan', 'Plan de trabajo'),
        ('other', 'Otro'),
    ], string='Origen', required=True, default='other')
    res_model = fields.Char(string='Modelo de origen', index=True, readonly=True)
    res_id = fields.Many2oneReference(string='ID de origen', model_field='res_model', index=True, readonly=True)
    origin_name = fields.Char(string='Registro de origen', compute='_compute_origin_name')

    responsible_id = fields.Many2one(
        'res.users', string='Responsable', required=True, tracking=True,
        default=lambda self: self.env.user, domain=[('share', '=', False)])
    verifier_id = fields.Many2one(
        'res.users', string='Verificador de eficacia', tracking=True, domain=[('share', '=', False)],
        help='Debe ser una persona distinta del responsable.')
    resources = fields.Text(string='Recursos')
    expected_evidence = fields.Text(string='Evidencia esperada')
    effectiveness_criteria = fields.Text(string='Criterio de eficacia')
    evidence_required = fields.Boolean(
        string='Exige evidencia', default=True,
        help='No se puede enviar a verificación sin al menos un adjunto.')

    date_original = fields.Date(
        string='Fecha límite original', required=True, tracking=True,
        help='Fecha comprometida al abrir la acción. No cambia con las reprogramaciones '
             'y es contra la que se mide el cumplimiento.')
    date_deadline = fields.Date(string='Fecha límite vigente', tracking=True, readonly=True, copy=False)
    date_done = fields.Date(string='Fecha de ejecución', readonly=True, copy=False)
    verification_date = fields.Date(string='Fecha de verificación', readonly=True, copy=False)
    effectiveness = fields.Selection([
        ('effective', 'Eficaz'),
        ('not_effective', 'No eficaz'),
    ], string='Resultado de eficacia', readonly=True, copy=False, tracking=True)
    verification_notes = fields.Text(string='Soporte de la verificación')
    closed_on_time = fields.Boolean(string='Cerrada a tiempo', readonly=True, copy=False,
                                    help='Ejecutada a más tardar en la fecha original.')
    reopen_count = fields.Integer(string='Reaperturas', readonly=True, copy=False)
    cancel_reason = fields.Text(string='Motivo de anulación', copy=False)

    state = fields.Selection([
        ('draft', 'Borrador'),
        ('open', 'Abierta'),
        ('in_progress', 'En ejecución'),
        ('to_verify', 'Por verificar'),
        ('closed', 'Cerrada'),
        ('cancelled', 'Anulada'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False, index=True)
    is_overdue = fields.Boolean(string='Vencida', compute='_compute_is_overdue', search='_search_is_overdue')
    reschedule_ids = fields.One2many('hseq.action.reschedule', 'action_id', string='Reprogramaciones')
    reschedule_count = fields.Integer(compute='_compute_reschedule_count', string='N.º de reprogramaciones')
    color = fields.Integer(compute='_compute_is_overdue')

    @api.constrains('responsible_id', 'verifier_id')
    def _check_verifier(self):
        for action in self:
            if action.verifier_id and action.verifier_id == action.responsible_id:
                raise ValidationError(_('El verificador de eficacia debe ser distinto del responsable.'))

    @api.depends('res_model', 'res_id')
    def _compute_origin_name(self):
        for action in self:
            name = False
            if action.res_model and action.res_id and action.res_model in self.env:
                origin = self.env[action.res_model].browse(action.res_id).exists()
                name = origin.sudo().display_name if origin else False
            action.origin_name = name

    @api.depends('date_deadline', 'state')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for action in self:
            action.is_overdue = bool(
                action.state in ACTIVE_STATES and action.date_deadline and action.date_deadline < today)
            action.color = 1 if action.is_overdue else 0

    def _search_is_overdue(self, operator, value):
        # Desde Odoo 19 el ORM entrega los booleanos como «in»; la negación la resuelve él
        if operator != 'in':
            return NotImplemented
        overdue = Domain([('state', 'in', ACTIVE_STATES),
                          ('date_deadline', '<', fields.Date.context_today(self))])
        domain = Domain.FALSE
        if True in value:
            domain |= overdue
        if False in value:
            domain |= ~overdue
        return domain

    @api.depends('reschedule_ids')
    def _compute_reschedule_count(self):
        for action in self:
            action.reschedule_count = len(action.reschedule_ids)

    @api.depends('reference', 'name')
    def _compute_display_name(self):
        for action in self:
            action.display_name = (
                f'{action.reference} {action.name}' if action.reference and action.reference != '/'
                else action.name)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', '/') == '/':
                company = self.env['res.company'].browse(vals.get('company_id')) or self.env.company
                vals['reference'] = company._hseq_next_sequence('hseq.action')
        return super().create(vals_list)

    def write(self, vals):
        if 'date_original' in vals and any(a.state not in ('draft',) for a in self):
            raise UserError(_('La fecha original no se cambia después de abrir la acción: '
                              'solicite una reprogramación.'))
        return super().write(vals)

    def _hseq_unlocked_fields(self):
        return super()._hseq_unlocked_fields() + ['cancel_reason']

    @api.ondelete(at_uninstall=False)
    def _unlink_except_not_draft(self):
        if any(action.state != 'draft' for action in self):
            raise UserError(_('Solo se pueden borrar acciones en borrador; las demás se anulan.'))

    # ------------------------------------------------------------------
    # Flujo
    # ------------------------------------------------------------------
    def _hseq_schedule(self, user, summary, deadline):
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        self.activity_schedule(
            activity_type_id=activity_type.id if activity_type else False,
            summary=summary, user_id=user.id, date_deadline=deadline)

    def action_open(self):
        to_open = self.filtered(lambda a: a.state == 'draft')
        self.env['hseq.rule']._hseq_check_blocks(to_open, 'hseq.action.open')
        for action in to_open:
            action.write({'state': 'open', 'date_deadline': action.date_original})
            action._hseq_schedule(action.responsible_id, _('Ejecutar acción %s', action.reference),
                                  action.date_original)

    def action_start(self):
        self.filtered(lambda a: a.state == 'open').write({'state': 'in_progress'})

    def action_submit(self):
        today = fields.Date.context_today(self)
        for action in self:
            if action.state not in ACTIVE_STATES:
                continue
            if action.evidence_required and not action.hseq_attachment_count:
                raise UserError(_('Adjunte la evidencia de ejecución antes de enviar la acción %s a verificación.',
                                  action.reference))
            if not action.verifier_id:
                raise UserError(_('Asigne un verificador de eficacia a la acción %s.', action.reference))
            self.env['hseq.rule']._hseq_check_blocks(action, 'hseq.action.submit')
            action.activity_feedback(['mail.mail_activity_data_todo'], user_id=action.responsible_id.id)
            action.write({'state': 'to_verify', 'date_done': today})
            action._hseq_schedule(action.verifier_id, _('Verificar eficacia de %s', action.reference), today)

    def _check_can_verify(self):
        for action in self:
            if action.state != 'to_verify':
                raise UserError(_('La acción %s no está pendiente de verificación.', action.reference))
            if self.env.user == action.responsible_id:
                raise UserError(_('La eficacia la verifica alguien distinto del responsable de la acción.'))
            if self.env.user != action.verifier_id and not self.env.user.has_group('hseq_base.group_hseq_manager'):
                raise UserError(_('Solo el verificador asignado o el líder HSEQ puede verificar la acción %s.',
                                  action.reference))

    def action_verify_effective(self):
        self._check_can_verify()
        self.env['hseq.rule']._hseq_check_blocks(self, 'hseq.action.close')
        today = fields.Date.context_today(self)
        for action in self:
            action.activity_feedback(['mail.mail_activity_data_todo'])
            action.write({
                'state': 'closed',
                'effectiveness': 'effective',
                'verification_date': today,
                'closed_on_time': bool(action.date_done and action.date_done <= action.date_original),
            })
        self._hseq_lock()

    def action_verify_not_effective(self):
        """No fue eficaz: vuelve a ejecución conservando el historial."""
        self._check_can_verify()
        for action in self:
            if not action.verification_notes:
                raise UserError(_('Explique en «Soporte de la verificación» por qué la acción no fue eficaz.'))
            action.activity_feedback(['mail.mail_activity_data_todo'])
            action.message_post(body=_('Verificación: no eficaz. %s', action.verification_notes))
            action.write({
                'state': 'in_progress',
                'effectiveness': 'not_effective',
                'verification_date': fields.Date.context_today(self),
                'date_done': False,
                'reopen_count': action.reopen_count + 1,
            })
            action._hseq_schedule(action.responsible_id, _('Replantear acción %s', action.reference),
                                  action.date_deadline)

    def action_cancel(self):
        for action in self:
            if action.state == 'cancelled':
                continue
            if not action.cancel_reason:
                raise UserError(_('Indique el motivo de anulación de la acción %s.', action.reference))
            if action.hseq_locked and not self.env.user.has_group('hseq_base.group_hseq_manager'):
                raise UserError(_('Solo el líder HSEQ puede anular una acción cerrada.'))
            action.activity_unlink(['mail.mail_activity_data_todo'])
            action.with_context(hseq_lock_bypass=True).write({'state': 'cancelled'})
            action.message_post(body=_('Acción anulada. Motivo: %s', action.cancel_reason))

    def action_draft(self):
        self.filtered(lambda a: a.state == 'cancelled' and not a.hseq_locked).write({'state': 'draft'})

    def action_view_origin(self):
        self.ensure_one()
        if not (self.res_model and self.res_id):
            return False
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
        }

    def action_request_reschedule(self):
        self.ensure_one()
        if self.state not in ACTIVE_STATES:
            raise UserError(_('Solo se reprograman acciones abiertas o en ejecución.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Solicitar reprogramación'),
            'res_model': 'hseq.action.reschedule',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_action_id': self.id},
        }


class HseqActionReschedule(models.Model):
    _name = 'hseq.action.reschedule'
    _description = 'Reprogramación de acción HSEQ'
    _order = 'create_date desc, id desc'

    action_id = fields.Many2one('hseq.action', string='Acción', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='action_id.company_id', store=True)
    date_from = fields.Date(string='Fecha vigente', required=True, readonly=True)
    date_to = fields.Date(string='Nueva fecha', required=True)
    reason = fields.Text(string='Motivo', required=True)
    requested_by_id = fields.Many2one(
        'res.users', string='Solicitada por', required=True, readonly=True,
        default=lambda self: self.env.user)
    approver_id = fields.Many2one('res.users', string='Aprobada / rechazada por', readonly=True)
    decision_date = fields.Datetime(string='Fecha de decisión', readonly=True)
    state = fields.Selection([
        ('pending', 'Pendiente'),
        ('approved', 'Aprobada'),
        ('rejected', 'Rechazada'),
    ], string='Estado', default='pending', required=True, readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if res.get('action_id') and 'date_from' in fields_list:
            res['date_from'] = self.env['hseq.action'].browse(res['action_id']).date_deadline
        return res

    @api.constrains('action_id', 'state')
    def _check_single_pending(self):
        for reschedule in self.filtered(lambda r: r.state == 'pending'):
            if self.search_count([('action_id', '=', reschedule.action_id.id),
                                  ('state', '=', 'pending'), ('id', '!=', reschedule.id)]):
                raise ValidationError(_('La acción ya tiene una reprogramación pendiente de aprobación.'))

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for reschedule in self:
            if reschedule.date_to == reschedule.date_from:
                raise ValidationError(_('La nueva fecha debe ser distinta de la vigente.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            action = self.env['hseq.action'].browse(vals.get('action_id'))
            if action.state not in ACTIVE_STATES:
                raise UserError(_('Solo se reprograman acciones abiertas o en ejecución.'))
            vals['date_from'] = action.date_deadline
        records = super().create(vals_list)
        for reschedule in records:
            reschedule.action_id.message_post(body=_(
                'Reprogramación solicitada: %(old)s → %(new)s. Motivo: %(reason)s',
                old=reschedule.date_from, new=reschedule.date_to, reason=reschedule.reason))
        return records

    def _check_approver(self):
        if not self.env.user.has_group('hseq_base.group_hseq_manager'):
            raise UserError(_('Solo el líder HSEQ aprueba o rechaza reprogramaciones.'))
        if any(r.state != 'pending' for r in self):
            raise UserError(_('La reprogramación ya fue decidida.'))

    def action_approve(self):
        self._check_approver()
        for reschedule in self:
            reschedule.write({'state': 'approved', 'approver_id': self.env.user.id,
                              'decision_date': fields.Datetime.now()})
            action = reschedule.action_id
            action.write({'date_deadline': reschedule.date_to})
            action.activity_ids.filtered(lambda a: a.user_id == action.responsible_id).write(
                {'date_deadline': reschedule.date_to})
            action.message_post(body=_('Reprogramación aprobada: nueva fecha límite %s.', reschedule.date_to))

    def action_reject(self):
        self._check_approver()
        for reschedule in self:
            reschedule.write({'state': 'rejected', 'approver_id': self.env.user.id,
                              'decision_date': fields.Datetime.now()})
            reschedule.action_id.message_post(body=_('Reprogramación rechazada; se mantiene la fecha %s.',
                                                     reschedule.date_from))
