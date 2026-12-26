# -*- coding: utf-8 -*-
"""Mapa y caracterización de procesos (ISO 9001:2015, 4.4)."""
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .qms_common import PROCESS_TYPES


class QmsProcess(models.Model):
    _name = 'qms.process'
    _description = 'Proceso'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'process_type_sequence, sequence, code, id'
    _parent_name = 'parent_id'
    _parent_store = True
    _check_company_auto = True

    name = fields.Char('Proceso', required=True, tracking=True)
    code = fields.Char('Código', tracking=True)
    sequence = fields.Integer('Secuencia', default=10)
    active = fields.Boolean('Activo', default=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    process_type = fields.Selection(PROCESS_TYPES, 'Tipo de proceso', required=True, default='missional',
                                    tracking=True)
    process_type_sequence = fields.Integer(compute='_compute_type_sequence', store=True)
    parent_id = fields.Many2one('qms.process', 'Macroproceso', index=True, ondelete='restrict', check_company=True)
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('qms.process', 'parent_id', 'Subprocesos')
    leader_id = fields.Many2one('hr.employee', 'Líder del proceso', tracking=True, check_company=True)
    leader_user_id = fields.Many2one('res.users', 'Usuario del líder', compute='_compute_leader_user', store=True,
                                     readonly=False)
    objective = fields.Text('Objetivo')
    scope = fields.Text('Alcance')
    supplier_info = fields.Text('Proveedores (de quién recibe)')
    input_info = fields.Text('Entradas')
    activity_plan = fields.Html('Actividades (PHVA)')
    output_info = fields.Text('Salidas')
    customer_info = fields.Text('Clientes (a quién entrega)')
    resource_info = fields.Text('Recursos (personas, infraestructura, ambiente)')
    control_info = fields.Text('Controles y seguimiento')
    legal_requirements = fields.Text('Requisitos aplicables (norma, cliente, legales)')
    stakeholder_ids = fields.Many2many('qms.stakeholder', string='Partes interesadas')

    document_ids = fields.One2many('qms.document', 'process_id', 'Documentos aplicables')
    risk_ids = fields.One2many('risk.assessment', 'process_id', 'Riesgos y oportunidades')
    kpi_ids = fields.One2many('hse.objective', 'process_id', 'Indicadores (KPI)')
    action_ids = fields.One2many('safety.action', 'process_id', 'Acciones')
    nonconforming_ids = fields.One2many('qms.non.conforming', 'process_id', 'Producto no conforme')
    complaint_ids = fields.One2many('qms.customer.complaint', 'process_id', 'PQRS')
    supplier_evaluation_ids = fields.One2many('qms.supplier.evaluation', 'process_id', 'Evaluaciones de proveedores')
    supplier_evaluation_count = fields.Integer(compute='_compute_counts', string='N.º de evaluaciones de proveedores')

    document_count = fields.Integer(compute='_compute_counts', string='Documentos')
    risk_count = fields.Integer(compute='_compute_counts', string='Riesgos')
    opportunity_count = fields.Integer(compute='_compute_counts', string='Oportunidades')
    kpi_count = fields.Integer(compute='_compute_counts', string='Indicadores')
    kpi_achieved_rate = fields.Float(compute='_compute_counts', string='% de indicadores en meta')
    open_action_count = fields.Integer(compute='_compute_counts', string='Acciones abiertas')
    pnc_count = fields.Integer(compute='_compute_counts', string='PNC')
    complaint_count = fields.Integer(compute='_compute_counts', string='N.º de PQRS')
    color = fields.Integer('Color')

    _code_company_uniq = models.Constraint('unique(code, company_id)', 'El código del proceso ya existe.')

    @api.depends('process_type')
    def _compute_type_sequence(self):
        order = {k: i for i, (k, _label) in enumerate(PROCESS_TYPES)}
        for rec in self:
            rec.process_type_sequence = order.get(rec.process_type, 9)

    @api.depends('leader_id.user_id')
    def _compute_leader_user(self):
        for rec in self:
            rec.leader_user_id = rec.leader_id.user_id

    def _compute_counts(self):
        for rec in self:
            risks = rec.risk_ids
            rec.document_count = len(rec.document_ids.filtered(lambda d: d.state != 'obsolete'))
            rec.risk_count = len(risks.filtered(lambda r: r.record_type == 'risk'))
            rec.opportunity_count = len(risks.filtered(lambda r: r.record_type == 'opportunity'))
            rec.kpi_count = len(rec.kpi_ids)
            rec.kpi_achieved_rate = (len(rec.kpi_ids.filtered('achieved')) / len(rec.kpi_ids) * 100
                                     if rec.kpi_ids else 0.0)
            rec.open_action_count = len(rec.action_ids.filtered(lambda a: a.state in ('draft', 'in_progress')))
            rec.pnc_count = len(rec.nonconforming_ids)
            rec.complaint_count = len(rec.complaint_ids)
            rec.supplier_evaluation_count = len(rec.supplier_evaluation_ids)

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s %s' % (rec.code, rec.name) if rec.code else rec.name

    @api.constrains('parent_id')
    def _check_parent(self):
        if self._has_cycle():
            raise ValidationError(_('Un proceso no puede ser su propio macroproceso.'))

    def _open_related(self, model, field, name, extra_domain=None, ctx=None):
        self.ensure_one()
        return {
            'name': name, 'type': 'ir.actions.act_window', 'res_model': model, 'view_mode': 'list,form',
            'domain': [(field, '=', self.id)] + (extra_domain or []),
            'context': dict({'default_%s' % field: self.id}, **(ctx or {})),
        }

    def action_open_documents(self):
        return self._open_related('qms.document', 'process_id', _('Documentos'))

    def action_open_risks(self):
        action = self._open_related('risk.assessment', 'process_id', _('Riesgos y oportunidades'),
                                    ctx={'default_management_system': 'quality'})
        action['view_mode'] = 'list,form'
        action['views'] = [(self.env.ref('hseq_colombia.view_qms_risk_list').id, 'list'),
                           (self.env.ref('hseq_colombia.view_qms_risk_form').id, 'form')]
        return action

    def action_open_kpis(self):
        return self._open_related('hse.objective', 'process_id', _('Indicadores'),
                                  ctx={'default_management_system': 'quality'})

    def action_open_actions(self):
        return self._open_related('safety.action', 'process_id', _('Acciones'),
                                  ctx={'default_management_system': 'quality'})

    def action_open_pnc(self):
        return self._open_related('qms.non.conforming', 'process_id', _('Producto no conforme'))

    def action_open_supplier_evaluations(self):
        return self._open_related('qms.supplier.evaluation', 'process_id', _('Evaluaciones de proveedores'))

    def action_open_complaints(self):
        return self._open_related('qms.customer.complaint', 'process_id', _('PQRS'))
