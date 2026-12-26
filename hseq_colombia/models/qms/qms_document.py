# -*- coding: utf-8 -*-
"""Información documentada: listado maestro de documentos y registros (7.5)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .qms_common import MANAGEMENT_SYSTEMS

DOC_TYPES = [
    ('manual', 'Manual'), ('policy', 'Política'), ('procedure', 'Procedimiento'),
    ('instruction', 'Instructivo'), ('plan', 'Plan / programa'), ('characterization', 'Caracterización'),
    ('format', 'Formato'), ('record', 'Registro'), ('external', 'Documento externo'), ('other', 'Otro'),
]


class QmsDocument(models.Model):
    _name = 'qms.document'
    _description = 'Documento del sistema de gestión'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'code, version desc'
    _check_company_auto = True

    name = fields.Char('Título', required=True, tracking=True)
    code = fields.Char('Código', required=True, tracking=True)
    version = fields.Integer('Versión', required=True, default=1, tracking=True, copy=False)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=lambda self: self.env.context.get('default_management_system')
                                         or 'quality')
    document_type = fields.Selection(DOC_TYPES, 'Tipo', required=True, default='procedure', tracking=True)
    origin = fields.Selection([('internal', 'Interno'), ('external', 'Externo')], 'Origen', required=True,
                              default='internal')
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True, tracking=True, index=True)
    responsible_id = fields.Many2one('res.users', 'Responsable (elabora)', default=lambda self: self.env.user,
                                     tracking=True)
    reviewer_id = fields.Many2one('res.users', 'Revisa', tracking=True)
    approver_id = fields.Many2one('res.users', 'Aprueba', tracking=True)
    approved_by = fields.Many2one('res.users', 'Aprobado por', readonly=True, copy=False)
    approval_date = fields.Date('Fecha de aprobación', readonly=True, copy=False)
    effective_date = fields.Date('Vigente desde', readonly=True, copy=False)
    review_months = fields.Selection([('12', '12 meses'), ('24', '24 meses'), ('36', '36 meses')],
                                     'Ciclo de revisión', default='12', required=True)
    next_review_date = fields.Date('Próxima revisión', copy=False, tracking=True)
    state = fields.Selection([('draft', 'Borrador'), ('review', 'En revisión'), ('approved', 'Vigente'),
                              ('obsolete', 'Obsoleto')], 'Estado', default='draft', required=True, tracking=True,
                             copy=False, index=True)
    description = fields.Text('Objetivo / alcance')
    change_description = fields.Text('Descripción del cambio', copy=False,
                                     help='Qué cambió frente a la versión anterior (control de cambios).')
    attachment = fields.Binary('Archivo', attachment=True, copy=False)
    attachment_name = fields.Char('Nombre del archivo', copy=False)
    url = fields.Char('Enlace')
    knowledge_article_ref = fields.Reference(selection='_selection_knowledge', string='Artículo de Knowledge')
    previous_version_id = fields.Many2one('qms.document', 'Versión anterior', readonly=True, copy=False)
    revision_ids = fields.One2many('qms.document.revision', 'document_id', 'Control de cambios', readonly=True)
    distribution_department_ids = fields.Many2many('hr.department', string='Distribución (áreas)')
    # Registros (7.5.3.2)
    is_record = fields.Boolean('Es registro', compute='_compute_is_record', store=True, readonly=False)
    storage_location = fields.Char('Almacenamiento')
    protection = fields.Char('Protección / acceso')
    retention_period = fields.Char('Tiempo de retención')
    final_disposition = fields.Selection([('destroy', 'Destruir'), ('archive', 'Archivo central / histórico'),
                                          ('digitize', 'Digitalizar')], 'Disposición final')
    review_overdue = fields.Boolean('Revisión vencida', compute='_compute_review_overdue',
                                    search='_search_review_overdue')

    _code_version_uniq = models.Constraint('unique(code, version, company_id)', 'Ya existe esa versión del documento.')

    @api.model
    def _selection_knowledge(self):
        if 'knowledge.article' in self.env:
            return [('knowledge.article', _('Artículo de Knowledge'))]
        return []

    @api.depends('document_type')
    def _compute_is_record(self):
        for rec in self:
            rec.is_record = rec.document_type in ('format', 'record')

    @api.depends('code', 'name', 'version')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '[%s v%s] %s' % (rec.code, rec.version, rec.name) if rec.code else rec.name

    def _compute_review_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.review_overdue = bool(rec.state == 'approved' and rec.next_review_date
                                      and rec.next_review_date < today)

    def _search_review_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        domain = [('state', '=', 'approved'), ('next_review_date', '<', fields.Date.context_today(self))]
        return domain if (operator == '=') == value else ['!'] + ['&'] + domain

    def _has_content(self):
        self.ensure_one()
        return bool(self.attachment or self.url or self.knowledge_article_ref)

    def action_submit_review(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Solo se envían a revisión documentos en borrador.'))
            if not rec._has_content():
                raise UserError(_('Adjunte el archivo, el enlace o el artículo de Knowledge de %s.', rec.display_name))
            if not rec.approver_id:
                raise UserError(_('Indique quién aprueba %s.', rec.display_name))
            if rec.version > 1 and not rec.change_description:
                raise UserError(_('Describa qué cambió en la versión %s de %s.', rec.version, rec.code))
            if rec.reviewer_id:
                rec.activity_schedule('mail.mail_activity_data_todo', summary=_('Revisar documento'),
                                      user_id=rec.reviewer_id.id)
            if rec.approver_id and rec.approver_id != rec.reviewer_id:
                rec.activity_schedule('mail.mail_activity_data_todo', summary=_('Aprobar documento'),
                                      user_id=rec.approver_id.id)
        self.write({'state': 'review'})

    def action_approve(self):
        is_manager = (self.env.user.has_group('hseq_colombia.group_qms_manager')
                      or self.env.user.has_group('hseq_colombia.group_ems_manager'))
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.state != 'review':
                raise UserError(_('El documento %s debe estar en revisión para aprobarlo.', rec.display_name))
            if not is_manager and rec.approver_id != self.env.user:
                raise UserError(_('Solo %s o el responsable del sistema aprueban %s.',
                                  rec.approver_id.name or _('quien aprueba'), rec.display_name))
            older = self.search([('code', '=', rec.code), ('company_id', '=', rec.company_id.id),
                                 ('id', '!=', rec.id), ('state', '=', 'approved')])
            older.write({'state': 'obsolete'})
            rec.write({
                'state': 'approved', 'approved_by': self.env.user.id, 'approval_date': today,
                'effective_date': today,
                'next_review_date': today + relativedelta(months=int(rec.review_months)),
            })
            self.env['qms.document.revision'].create({
                'document_id': rec.id, 'version': rec.version, 'date': today,
                'description': rec.change_description or _('Creación del documento'),
                'approved_by': self.env.user.id,
            })
            rec.activity_unlink(['mail.mail_activity_data_todo'])
        return True

    def action_reject(self):
        self.filtered(lambda r: r.state == 'review').write({'state': 'draft'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_obsolete(self):
        if not (self.env.user.has_group('hseq_colombia.group_qms_manager')
                or self.env.user.has_group('hseq_colombia.group_ems_manager')):
            raise UserError(_('Solo el responsable del sistema declara obsoleto un documento.'))
        self.write({'state': 'obsolete'})

    def action_new_version(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_('Solo se crea una nueva versión a partir del documento vigente.'))
        new = self.copy({'version': self.version + 1, 'previous_version_id': self.id,
                         'attachment': self.attachment, 'attachment_name': self.attachment_name})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': new.id, 'view_mode': 'form'}

    def action_mark_reviewed(self):
        """Revisión periódica sin cambios: renueva la fecha de la próxima revisión."""
        today = fields.Date.context_today(self)
        for rec in self.filtered(lambda r: r.state == 'approved'):
            rec.next_review_date = today + relativedelta(months=int(rec.review_months))
            rec.message_post(body=_('Revisión periódica sin cambios.'))
            rec.activity_unlink(['mail.mail_activity_data_todo'])

    def action_download(self):
        self.ensure_one()
        if self.attachment:
            return {'type': 'ir.actions.act_url', 'target': 'new',
                    'url': '/hseq/qms/document/%s/download' % self.id}
        if self.url:
            return {'type': 'ir.actions.act_url', 'target': 'new', 'url': self.url}
        if self.knowledge_article_ref:
            return {'type': 'ir.actions.act_url', 'target': 'self',
                    'url': '/knowledge/article/%s' % self.knowledge_article_ref.id}
        raise UserError(_('El documento no tiene archivo ni enlace.'))

    @api.model
    def _cron_review_due(self):
        """Avisa al líder del proceso cuando un documento vigente cumple su ciclo de revisión."""
        limit = fields.Date.context_today(self) + relativedelta(days=15)
        for rec in self.search([('state', '=', 'approved'), ('next_review_date', '<=', limit)]):
            user = rec.process_id.leader_user_id or rec.responsible_id
            summary = _('Revisar documento %s', rec.code)
            if user and not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_review_date,
                                      summary=summary, user_id=user.id)


class QmsDocumentRevision(models.Model):
    _name = 'qms.document.revision'
    _description = 'Control de cambios del documento'
    _order = 'version desc, id desc'

    document_id = fields.Many2one('qms.document', 'Documento', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='document_id.company_id', store=True)
    version = fields.Integer('Versión', required=True)
    date = fields.Date('Fecha', required=True)
    description = fields.Text('Cambio')
    approved_by = fields.Many2one('res.users', 'Aprobó')
