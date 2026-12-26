# -*- coding: utf-8 -*-
"""Motor transversal HSEQ: los modelos de SST que comparte el SGC.

Acciones, auditorías, revisión por la dirección, riesgos, gestión del cambio,
políticas y objetivos llevan el selector ``management_system`` (SST, Calidad,
Ambiental o Integrado). Las reglas propias del Decreto 1072 solo se exigen a
los registros de SST o integrados; los de calidad siguen ISO 9001:2015.
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .qms_common import MANAGEMENT_SYSTEMS, QUALITY_SYSTEMS, SST_SYSTEMS, html_is_empty


def _default_system(model):
    return model.env.context.get('default_management_system') or 'sst'


# ------------------------------------------------------------------ acciones
class SafetyAction(models.Model):
    _inherit = 'safety.action'
    _description = 'Acción correctiva, preventiva o de mejora'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system, tracking=True)
    process_id = fields.Many2one('qms.process', 'Proceso', index=True, ondelete='set null')
    pnc_id = fields.Many2one('qms.non.conforming', 'Producto no conforme', ondelete='set null', index=True)
    complaint_id = fields.Many2one('qms.customer.complaint', 'PQRS', ondelete='set null', index=True)
    context_analysis_id = fields.Many2one('qms.context.analysis', 'Análisis de contexto', ondelete='set null')
    iso_assessment_id = fields.Many2one('qms.iso9001.assessment', 'Autoevaluación ISO 9001', ondelete='cascade',
                                        index=True)
    supplier_evaluation_id = fields.Many2one('qms.supplier.evaluation', 'Evaluación de proveedor',
                                             ondelete='set null')
    metrology_equipment_id = fields.Many2one('qms.metrology.equipment', 'Equipo de medición', ondelete='set null')
    root_cause = fields.Html('Análisis de causa raíz (10.2.1)')
    update_risks = fields.Boolean('Requiere actualizar riesgos u oportunidades (10.2.1 e)')
    update_qms = fields.Boolean('Requiere cambios en el SGC (10.2.1 f)')

    def _origin_fields(self):
        return super()._origin_fields() + ['pnc_id', 'complaint_id', 'context_analysis_id', 'iso_assessment_id',
                                          'supplier_evaluation_id', 'metrology_equipment_id']

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('management_system'):
                origin_system = self._system_from_origin(vals)
                if origin_system:
                    vals['management_system'] = origin_system
        return super().create(vals_list)

    @api.model
    def _system_from_origin(self, vals):
        for fname, model in (('hse_audit_id', 'hse.audit'), ('hse_review_id', 'hse.management.review'),
                             ('risk_assessment_id', 'risk.assessment'), ('hse_change_id', 'hse.change.request')):
            if vals.get(fname):
                return self.env[model].browse(vals[fname]).management_system
        if any(vals.get(f) for f in ('pnc_id', 'complaint_id', 'context_analysis_id', 'iso_assessment_id',
                                     'supplier_evaluation_id', 'metrology_equipment_id', 'process_id')):
            return 'quality'
        return False

    def action_verify(self):
        for rec in self.filtered(lambda a: a.management_system != 'sst' and a.action_type == 'corrective'):
            if html_is_empty(rec.root_cause):
                raise UserError(_('Registre el análisis de causa raíz de "%s" antes de verificar su eficacia '
                                  '(ISO 9001 / ISO 14001, 10.2).', rec.name))
        return super().action_verify()

    def _schedule_responsible_activity(self):
        res = super()._schedule_responsible_activity()
        for rec in self.filtered(lambda r: r.management_system in ('quality', 'environment') and r.assigned_to
                                 and r.state in ('draft', 'in_progress')):
            sst_summary = _('Ejecutar acción de SST')
            for activity in rec.activity_ids.filtered(lambda a: a.summary == sst_summary):
                activity.summary = (_('Ejecutar acción ambiental') if rec.management_system == 'environment'
                                    else _('Ejecutar acción de calidad'))
        return res


# ---------------------------------------------------------------- auditorías
class HseAuditCriterion(models.Model):
    _inherit = 'hse.audit.criterion'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS[:3], 'Sistema de gestión', required=True,
                                         default='sst', index=True)
    clause_id = fields.Many2one('qms.iso9001.clause', 'Numeral ISO 9001')


class HseAudit(models.Model):
    _inherit = 'hse.audit'
    _description = 'Auditoría interna'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system, tracking=True)
    process_ids = fields.Many2many('qms.process', string='Procesos auditados')
    process_leaders = fields.Char('Líderes de los procesos auditados', compute='_compute_process_leaders')
    audit_team_ids = fields.Many2many('res.users', 'hse_audit_team_user_rel', 'audit_id', 'user_id',
                                      'Equipo auditor')

    @api.depends('process_ids.leader_id')
    def _compute_process_leaders(self):
        for rec in self:
            rec.process_leaders = ', '.join(rec.process_ids.leader_id.sudo().mapped('name'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('management_system') == 'environment' and 'scope' not in vals:
                vals['scope'] = _('Requisitos de ISO 14001:2015 (capítulos 4 a 10), obligaciones de cumplimiento '
                                  'ambientales y controles operacionales de los procesos auditados.')
            if vals.get('management_system') == 'quality' and 'scope' not in vals:
                vals['scope'] = _('Requisitos de ISO 9001:2015 (capítulos 4 a 10), requisitos del cliente, legales '
                                  'y documentación propia del SGC en los procesos auditados.')
        return super().create(vals_list)

    def _load_criteria(self):
        Criterion = self.env['hse.audit.criterion']
        for rec in self.filtered(lambda r: not r.line_ids):
            systems = {'sst': ['sst'], 'quality': ['quality'], 'environment': ['environment'],
                       'integrated': ['sst', 'quality', 'environment']}[rec.management_system or 'sst']
            criteria = Criterion.search([('management_system', 'in', systems)])
            rec.line_ids = [(0, 0, {'criterion_id': c.id, 'sequence': c.sequence}) for c in criteria]

    def _check_independence(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        res = super(HseAudit, sst)._check_independence() if sst else None
        for rec in self - sst:
            if rec.audit_type == 'internal':
                if not rec.auditor_employee_id:
                    raise UserError(_('Indique el auditor líder de %s.', rec.name))
                names = []
                if rec.auditor_employee_id in rec.process_ids.leader_id:
                    names.append(rec.auditor_employee_id.name)
                names += (rec.audit_team_ids & rec.process_ids.leader_user_id).mapped('name')
                if names:
                    raise UserError(_('%s lidera un proceso auditado: nadie audita su propio trabajo '
                                      '(ISO 9001, 9.2.2 c).', ', '.join(names)))
            elif not rec.auditor_partner_id:
                raise UserError(_('Indique el auditor externo de %s.', rec.name))
        return res

    def action_start(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        if sst:
            super(HseAudit, sst).action_start()
        others = self - sst
        for rec in others:
            if rec.state != 'planned':
                raise UserError(_('Solo se inician auditorías planificadas.'))
            if not rec.process_ids:
                raise UserError(_('Indique los procesos que cubre %s.', rec.name))
            if not rec.auditor_competence:
                raise UserError(_('Documente la competencia del auditor en %s (9.2.2 c).', rec.name))
        if others:
            others._check_independence()
            others.write({'state': 'in_progress', 'date_start': fields.Date.context_today(self)})
        return True

    def action_generate_actions(self):
        res = super().action_generate_actions()
        for rec in self.filtered(lambda r: len(r.process_ids) == 1):
            rec.action_ids.filtered(lambda a: not a.process_id).write({'process_id': rec.process_ids.id})
        return res


class HseAuditFinding(models.Model):
    _inherit = 'hse.audit.finding'

    process_id = fields.Many2one('qms.process', 'Proceso')
    clause_id = fields.Many2one('qms.iso9001.clause', 'Numeral ISO 9001')


# ---------------------------------------------------- revisión por la dirección
class HseReviewTopic(models.Model):
    _inherit = 'hse.review.topic'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS[:3], 'Sistema de gestión', required=True,
                                         default='sst', index=True)
    topic_kind = fields.Selection([('input', 'Entrada'), ('output', 'Salida')], 'Tipo', default='input',
                                  required=True)


class HseManagementReviewLine(models.Model):
    _inherit = 'hse.management.review.line'

    topic_kind = fields.Selection(related='topic_id.topic_kind', store=True)
    management_system = fields.Selection(related='topic_id.management_system', store=True)


class HseManagementReview(models.Model):
    _inherit = 'hse.management.review'
    _description = 'Revisión por la dirección'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system, tracking=True)
    participant_user_ids = fields.Many2many('res.users', 'hse_review_participant_user_rel', 'review_id', 'user_id',
                                            'Participantes (usuarios)')
    qms_open_action_count = fields.Integer('Acciones de calidad abiertas', compute='_compute_qms_inputs')
    qms_complaint_count = fields.Integer('Quejas y reclamos del año', compute='_compute_qms_inputs')
    qms_pnc_count = fields.Integer('Producto no conforme del año', compute='_compute_qms_inputs')
    qms_satisfaction = fields.Float('Satisfacción del cliente (%)', compute='_compute_qms_inputs')
    qms_objective_rate = fields.Float('% de objetivos de calidad en meta', compute='_compute_qms_inputs')
    qms_supplier_rate = fields.Float('% de proveedores críticos aprobados', compute='_compute_qms_inputs')
    qms_audit_nc_count = fields.Integer('No conformidades de auditorías de calidad', compute='_compute_qms_inputs')
    qms_assessment_id = fields.Many2one('qms.iso9001.assessment', 'Autoevaluación ISO 9001', check_company=True)
    qms_assessment_score = fields.Float(related='qms_assessment_id.score', string='Cumplimiento ISO 9001 (%)')
    qms_context_id = fields.Many2one('qms.context.analysis', 'Análisis de contexto vigente', check_company=True)
    input_line_ids = fields.One2many('hse.management.review.line', 'review_id', 'Entradas',
                                     domain=[('topic_kind', '=', 'input')])
    output_line_ids = fields.One2many('hse.management.review.line', 'review_id', 'Salidas',
                                      domain=[('topic_kind', '=', 'output')])

    @api.depends('management_system', 'year')
    def _compute_name(self):
        super()._compute_name()
        for rec in self.filtered(lambda r: r.management_system == 'quality'):
            rec.name = _('Revisión por la dirección del SGC %s', rec.year)
        for rec in self.filtered(lambda r: r.management_system == 'environment'):
            rec.name = _('Revisión por la dirección del SGA %s', rec.year)
        for rec in self.filtered(lambda r: r.management_system == 'integrated'):
            rec.name = _('Revisión por la dirección HSEQ %s', rec.year)

    def _compute_inputs(self):
        super()._compute_inputs()
        Action = self.env['safety.action']
        for rec in self:
            systems = list(SST_SYSTEMS) if rec.management_system in SST_SYSTEMS else [rec.management_system]
            rec.open_action_count = Action.search_count([('company_id', '=', rec.company_id.id),
                                                         ('management_system', 'in', systems),
                                                         ('state', 'in', ('draft', 'in_progress'))])

    def _compute_qms_inputs(self):
        # Indicadores agregados por compañía: se calculan como superusuario para que la revisión se pueda
        # abrir con cualquier perfil del sistema (calidad, ambiental o SST).
        Action = self.env['safety.action'].sudo()
        Complaint = self.env['qms.customer.complaint'].sudo()
        PNC = self.env['qms.non.conforming'].sudo()
        Objective = self.env['hse.objective'].sudo()
        Partner = self.env['res.partner'].sudo()
        Satisfaction = self.env['qms.satisfaction.measurement'].sudo()
        for rec in self:
            year_from, year_to = '%s-01-01' % rec.year, '%s-12-31' % rec.year
            company = [('company_id', '=', rec.company_id.id)]
            rec.qms_open_action_count = Action.search_count(company + [
                ('management_system', 'in', QUALITY_SYSTEMS), ('state', 'in', ('draft', 'in_progress'))])
            rec.qms_complaint_count = Complaint.search_count(company + [
                ('complaint_type', 'in', ('complaint', 'claim')),
                ('received_date', '>=', year_from), ('received_date', '<=', year_to + ' 23:59:59')])
            rec.qms_pnc_count = PNC.search_count(company + [('date', '>=', year_from), ('date', '<=', year_to),
                                                            ('state', '!=', 'cancelled')])
            measures = Satisfaction.search(company + [('date_to', '>=', year_from), ('date_to', '<=', year_to),
                                                      ('response_count', '>', 0)])
            rec.qms_satisfaction = (sum(measures.mapped('average_score')) / len(measures)) if measures else 0.0
            objectives = Objective.search(company + [('year', '=', rec.year),
                                                     ('management_system', 'in', QUALITY_SYSTEMS)])
            rec.qms_objective_rate = (len(objectives.filtered('achieved')) / len(objectives) * 100
                                      if objectives else 0.0)
            critical = Partner.search([('qms_critical_supplier', '=', True),
                                       ('company_id', 'in', [False, rec.company_id.id])])
            rec.qms_supplier_rate = (len(critical.filtered(lambda p: p.qms_supplier_status == 'approved'))
                                     / len(critical) * 100 if critical else 0.0)
            audits = rec.audit_ids.filtered(lambda a: a.management_system in QUALITY_SYSTEMS)
            rec.qms_audit_nc_count = sum(audits.mapped('nc_count'))

    @api.model_create_multi
    def create(self, vals_list):
        Topic = self.env['hse.review.topic']
        for vals in vals_list:
            system = vals.get('management_system') or _default_system(self)
            if system != 'sst' and 'line_ids' not in vals:
                systems = [system] if system in ('quality', 'environment') else ['sst', 'quality', 'environment']
                topics = Topic.search([('management_system', 'in', systems)])
                vals['line_ids'] = [(0, 0, {'topic_id': t.id, 'sequence': t.sequence}) for t in topics]
        records = super().create(vals_list)
        # La creación base carga todos los temas: las revisiones de SST se quedan solo con los de SST.
        records.filtered(lambda r: r.management_system == 'sst').line_ids.filtered(
            lambda l: l.topic_id.management_system != 'sst').unlink()
        for rec in records.filtered(lambda r: r.management_system != 'sst'):
            company = [('company_id', '=', rec.company_id.id)]
            standard = 'iso14001' if rec.management_system == 'environment' else 'iso9001'
            if not rec.qms_assessment_id:
                rec.qms_assessment_id = self.env['qms.iso9001.assessment'].search(
                    company + [('standard', '=', standard)], limit=1)
            if not rec.qms_context_id:
                rec.qms_context_id = self.env['qms.context.analysis'].search(
                    company + [('state', '=', 'approved'),
                               ('management_system', 'in', [rec.management_system, 'integrated'])], limit=1)
            if not rec.audit_ids:
                systems = ([rec.management_system, 'integrated'] if rec.management_system != 'integrated'
                           else [s for s, _l in MANAGEMENT_SYSTEMS])
                rec.audit_ids = self.env['hse.audit'].search(company + [
                    ('year', '=', rec.year), ('management_system', 'in', list(systems))])
        return records

    def action_done(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        if sst:
            super(HseManagementReview, sst).action_done()
        for rec in self - sst:
            missing = []
            if html_is_empty(rec.conclusions):
                missing.append(_('conclusiones y decisiones'))
            inputs = rec.line_ids.filtered(lambda l: l.topic_kind == 'input')
            outputs = rec.line_ids.filtered(lambda l: l.topic_kind == 'output')
            if inputs.filtered(lambda l: not l.conclusion):
                missing.append(_('el análisis de todas las entradas del numeral 9.3.2'))
            if outputs.filtered(lambda l: not l.conclusion):
                missing.append(_('las decisiones de las tres salidas del numeral 9.3.3'))
            if missing:
                raise UserError(_('Para cerrar la revisión falta: %s.', ', '.join(missing)))
        (self - sst).write({'state': 'done'})
        return True


# ------------------------------------------------------------------- riesgos
class RiskAssessment(models.Model):
    _inherit = 'risk.assessment'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system, tracking=True)
    record_type = fields.Selection([('risk', 'Riesgo'), ('opportunity', 'Oportunidad')], 'Tipo', required=True,
                                   default='risk', tracking=True)
    process_id = fields.Many2one('qms.process', 'Proceso', index=True, ondelete='set null')
    context_analysis_id = fields.Many2one('qms.context.analysis', 'Análisis de contexto', ondelete='set null')
    treatment = fields.Selection([('mitigate', 'Mitigar / reducir'), ('avoid', 'Evitar'), ('transfer', 'Compartir'),
                                  ('accept', 'Asumir'), ('exploit', 'Aprovechar')], 'Tratamiento')
    treatment_plan = fields.Html('Plan de mitigación o de aprovechamiento')
    plan_owner_id = fields.Many2one('res.users', 'Responsable del plan')
    plan_due_date = fields.Date('Fecha del plan')
    effectiveness_review = fields.Text('Evaluación de la eficacia de las acciones (6.1.2 b)')

    def action_submit_review(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        if sst:
            super(RiskAssessment, sst).action_submit_review()
        others = self - sst
        for rec in others:
            if html_is_empty(rec.description) and not rec.title:
                raise UserError(_('Describa el riesgo u oportunidad antes de enviarlo a revisión.'))
            if not rec.treatment:
                raise UserError(_('Elija el tratamiento de "%s".', rec.title))
        others.write({'state': 'in_review'})
        return True

    def action_approve(self):
        res = super().action_approve()
        self._qms_generate_plan_actions()
        return res

    def _qms_generate_plan_actions(self):
        """Riesgos altos o extremos y toda oportunidad generan su acción del plan."""
        Action = self.env['safety.action']
        for rec in self.filtered(lambda r: r.management_system != 'sst' and not r.action_ids):
            if rec.record_type == 'risk' and (rec.risk_level not in ('high', 'extreme') or rec.treatment == 'accept'):
                continue
            Action.create({
                'name': (_('Plan de aprovechamiento: %s', rec.title) if rec.record_type == 'opportunity'
                         else _('Plan de mitigación: %s', rec.title)),
                'action_type': 'improvement' if rec.record_type == 'opportunity' else 'preventive',
                'management_system': rec.management_system,
                'priority': '3' if rec.risk_level == 'extreme' else '2',
                'assigned_to': (rec.plan_owner_id or rec.assessor_id).id,
                'due_date': rec.plan_due_date,
                'process_id': rec.process_id.id,
                'risk_assessment_id': rec.id,
                'company_id': rec.company_id.id,
                'description': rec.treatment_plan,
            })


# --------------------------------------------------------- gestión del cambio
class HseChangeChecklistTemplate(models.Model):
    _inherit = 'hse.change.checklist.template'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS[:3], 'Sistema de gestión', required=True,
                                         default='sst', index=True)


class HseChangeRequest(models.Model):
    _inherit = 'hse.change.request'
    _description = 'Gestión del cambio'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system, tracking=True)
    affected_process_ids = fields.Many2many('qms.process', string='Procesos afectados')
    affected_document_ids = fields.Many2many('qms.document', string='Documentos impactados')
    qms_purpose = fields.Text('Propósito y consecuencias potenciales del cambio (6.3 a)')
    qms_integrity = fields.Text('Cómo se mantiene la integridad del SGC (6.3 b)')
    qms_resources = fields.Text('Recursos necesarios (6.3 c)')
    qms_responsibilities = fields.Text('Asignación o reasignación de responsabilidades (6.3 d)')

    def _load_checklist(self):
        Template = self.env['hse.change.checklist.template']
        for rec in self:
            systems = {'sst': ['sst'], 'quality': ['quality'], 'environment': ['environment'],
                       'integrated': ['sst', 'quality', 'environment']}[rec.management_system or 'sst']
            existing = rec.checklist_ids.mapped('template_id')
            templates = Template.search([('category', 'in', [rec.category, 'all']),
                                         ('management_system', 'in', systems)]) - existing
            rec.checklist_ids = [(0, 0, {'template_id': t.id, 'name': t.name, 'stage': t.stage,
                                         'required': t.required, 'sequence': t.sequence}) for t in templates]

    def write(self, vals):
        res = super().write(vals)
        if 'management_system' in vals:
            self.filtered(lambda r: r.state in ('draft', 'assessment'))._load_checklist()
        return res

    def action_approve(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        if sst:
            super(HseChangeRequest, sst).action_approve()
        others = self - sst
        if not others:
            return True
        for rec in others:
            group = 'group_ems_manager' if rec.management_system == 'environment' else 'group_qms_manager'
            if not self.env.user.has_group('hseq_colombia.%s' % group):
                raise UserError(_('Solo el responsable del sistema (calidad o ambiental) aprueba el cambio %s.',
                                  rec.name))
        for rec in others:
            missing = []
            if not rec.qms_purpose:
                missing.append(_('el propósito y las consecuencias'))
            if not rec.affected_process_ids:
                missing.append(_('los procesos afectados'))
            if not rec.impact_level:
                missing.append(_('el nivel de impacto'))
            if missing:
                raise UserError(_('Para aprobar %s registre %s.', rec.name, ', '.join(missing)))
        others.write({'state': 'approved', 'approver_id': self.env.user.id,
                      'approval_date': fields.Date.context_today(self)})
        return True

    def action_implement(self):
        sst = self.filtered(lambda r: r.management_system in SST_SYSTEMS)
        if sst:
            super(HseChangeRequest, sst).action_implement()
        others = self - sst
        for rec in others:
            if rec.state != 'approved':
                raise UserError(_('El cambio %s no está aprobado.', rec.name))
            if rec.pending_before:
                names = rec.checklist_ids.filtered(lambda c: c.stage == 'before' and c.required and not c.done)
                raise UserError(_('No se puede implementar %s; falta:\n- %s', rec.name,
                                  '\n- '.join(names.mapped('name'))))
            drafts = rec.affected_document_ids.filtered(lambda d: d.state in ('draft', 'review'))
            if drafts:
                raise UserError(_('Apruebe primero los documentos impactados: %s.',
                                  ', '.join(drafts.mapped('display_name'))))
        others.write({'state': 'implemented', 'implemented_date': fields.Date.context_today(self)})
        return True


# ------------------------------------------------------- política y objetivos
class HsePolicy(models.Model):
    _inherit = 'hse.policy'
    _description = 'Política del sistema de gestión'

    policy_type = fields.Selection(selection_add=[('quality', 'Política de calidad'),
                                                  ('integrated', 'Política integrada HSEQ')],
                                   ondelete={'quality': 'set default', 'integrated': 'set default'})
    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', compute='_compute_system',
                                         store=True, readonly=False, index=True)

    @api.depends('policy_type')
    def _compute_system(self):
        for rec in self:
            if rec.policy_type == 'quality':
                rec.management_system = 'quality'
            elif rec.policy_type == 'integrated':
                rec.management_system = 'integrated'
            elif not rec.management_system:
                rec.management_system = 'sst'


class HseObjective(models.Model):
    _inherit = 'hse.objective'
    _description = 'Objetivo del sistema de gestión'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=_default_system)
    process_id = fields.Many2one('qms.process', 'Proceso', index=True, ondelete='set null')
    resources = fields.Text('Recursos (6.2.2 b)')
    action_plan = fields.Text('Qué se va a hacer (6.2.2 a)')
    date_deadline = fields.Date('Cuándo se finaliza (6.2.2 d)')


# -------------------------------------------------------------- tableros
class SafetyDashboardBoard(models.Model):
    _inherit = 'safety.dashboard.board'

    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', default='sst')

    @api.model
    def get_boards(self):
        """Solo los tableros cuyos datos puede leer el usuario; el contexto filtra por sistema."""
        system = self.env.context.get('hseq_management_system')
        boards = self.search([('management_system', '=', system)] if system else [])
        visible = []
        for board in boards:
            models_used = set(board.chart_ids.mapped('model_name'))
            if all(self.env[m].has_access('read') for m in models_used if m in self.env):
                visible.append({'id': board.id, 'name': board.name, 'description': board.description or ''})
        return visible


class SafetyDashboardChart(models.Model):
    _inherit = 'safety.dashboard.chart'

    @api.model
    def _allowed_models(self):
        return super()._allowed_models() + [
            ('qms.non.conforming', _('Producto no conforme')),
            ('qms.customer.complaint', _('PQRS')),
            ('qms.supplier.evaluation', _('Evaluaciones de proveedores')),
            ('qms.document', _('Documentos del SGC')),
            ('qms.metrology.equipment', _('Equipos de medición')),
            ('qms.satisfaction.measurement', _('Satisfacción del cliente')),
            ('qms.iso9001.assessment', _('Autoevaluaciones ISO 9001')),
            ('hse.audit', _('Auditorías')),
            ('hse.objective', _('Objetivos')),
        ]
