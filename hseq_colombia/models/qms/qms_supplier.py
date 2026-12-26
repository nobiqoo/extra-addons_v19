# -*- coding: utf-8 -*-
"""Control de los procesos, productos y servicios suministrados externamente (8.4)."""
from datetime import datetime, time

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

SUPPLIER_STATUS = [('approved', 'Aprobado'), ('conditional', 'Condicionado'), ('rejected', 'No aprobado'),
                   ('pending', 'Sin evaluar')]


class QmsSupplierCriterion(models.Model):
    _name = 'qms.supplier.criterion'
    _description = 'Criterio de evaluación de proveedores'
    _order = 'sequence, id'

    name = fields.Char('Criterio', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    weight = fields.Float('Peso (%)', required=True, default=25.0)
    auto_source = fields.Selection([('delivery', 'Entregas a tiempo (recepciones)'),
                                    ('quality', 'Recepciones sin producto no conforme')],
                                   'Cálculo sugerido', help='Si se elige, Odoo propone el puntaje con los datos del '
                                                            'periodo; el evaluador puede ajustarlo.')
    guidance = fields.Text('Cómo calificar')
    active = fields.Boolean('Activo', default=True)


class QmsSupplierEvaluation(models.Model):
    _name = 'qms.supplier.evaluation'
    _description = 'Evaluación de proveedor'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', 'Proveedor', required=True, index=True, tracking=True)
    evaluation_type = fields.Selection([('selection', 'Selección (proveedor nuevo)'),
                                        ('reevaluation', 'Reevaluación periódica')], 'Tipo', required=True,
                                       default='reevaluation')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    date_from = fields.Date('Periodo desde', default=lambda self: fields.Date.context_today(self) - relativedelta(years=1))
    date_to = fields.Date('Periodo hasta', default=fields.Date.context_today)
    evaluator_id = fields.Many2one('res.users', 'Evaluador', default=lambda self: self.env.user)
    process_id = fields.Many2one('qms.process', 'Proceso responsable', check_company=True, index=True,
                                 default=lambda self: self._default_process(),
                                 help='Proceso que selecciona, evalúa y reevalúa a los proveedores (normalmente Compras).')
    line_ids = fields.One2many('qms.supplier.evaluation.line', 'evaluation_id', 'Criterios', copy=True)
    score = fields.Float('Puntaje', compute='_compute_score', store=True, aggregator='avg')
    status = fields.Selection(SUPPLIER_STATUS[:3], 'Resultado', compute='_compute_score', store=True)
    receipts_count = fields.Integer('Recepciones del periodo', readonly=True)
    on_time_count = fields.Integer('Recepciones a tiempo', readonly=True)
    pnc_count = fields.Integer('PNC en recepción', readonly=True)
    conditions = fields.Text('Condiciones o compromisos del proveedor')
    notes = fields.Text('Observaciones')
    action_id = fields.Many2one('safety.action', 'Plan de mejora', readonly=True, copy=False)
    state = fields.Selection([('draft', 'Borrador'), ('done', 'Aprobada'), ('cancelled', 'Anulada')], 'Estado',
                             default='draft', required=True, tracking=True, copy=False)

    @api.model
    def _default_process(self):
        last = self.search([('process_id', '!=', False), ('company_id', '=', self.env.company.id)], limit=1)
        return last.process_id

    @api.depends('line_ids.score', 'line_ids.weight', 'company_id')
    def _compute_score(self):
        for rec in self:
            total_weight = sum(rec.line_ids.mapped('weight'))
            rec.score = (sum(l.score * l.weight for l in rec.line_ids) / total_weight) if total_weight else 0.0
            company = rec.company_id or self.env.company
            if rec.score >= company.qms_supplier_approved_score:
                rec.status = 'approved'
            elif rec.score >= company.qms_supplier_conditional_score:
                rec.status = 'conditional'
            else:
                rec.status = 'rejected'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('qms.supplier.evaluation') or '/'
        records = super().create(vals_list)
        criteria = self.env['qms.supplier.criterion'].search([])
        for rec in records.filtered(lambda r: not r.line_ids):
            rec.line_ids = [(0, 0, {'criterion_id': c.id, 'weight': c.weight, 'sequence': c.sequence})
                            for c in criteria]
        return records

    def action_compute_suggested(self):
        Picking = self.env['stock.picking'].sudo()
        PNC = self.env['qms.non.conforming'].sudo()
        for rec in self:
            start = datetime.combine(rec.date_from or rec.date - relativedelta(years=1), time.min)
            end = datetime.combine(rec.date_to or rec.date, time.max)
            receipts = Picking.search([
                ('partner_id', 'child_of', rec.partner_id.commercial_partner_id.id),
                ('picking_type_code', '=', 'incoming'), ('state', '=', 'done'),
                ('company_id', '=', rec.company_id.id), ('date_done', '>=', start), ('date_done', '<=', end)])
            on_time = receipts.filtered(
                lambda p: p.date_done.date() <= (p.date_deadline or p.scheduled_date).date())
            pnc = PNC.search_count([
                ('partner_id', 'child_of', rec.partner_id.commercial_partner_id.id),
                ('detection_stage', '=', 'reception'), ('state', '!=', 'cancelled'),
                ('company_id', '=', rec.company_id.id),
                ('date', '>=', start.date()), ('date', '<=', end.date())])
            rec.write({'receipts_count': len(receipts), 'on_time_count': len(on_time), 'pnc_count': pnc})
            for line in rec.line_ids:
                if line.criterion_id.auto_source == 'delivery' and receipts:
                    line.score = len(on_time) / len(receipts) * 100
                elif line.criterion_id.auto_source == 'quality' and receipts:
                    line.score = max(0.0, 100 - pnc / len(receipts) * 100)
        return True

    def action_done(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('La evaluación %s no tiene criterios.', rec.name))
            months = rec.company_id.qms_supplier_reeval_months or 12
            rec.partner_id.commercial_partner_id.sudo().write({
                'qms_is_supplier_evaluated': True,
                'qms_supplier_status': rec.status,
                'qms_supplier_score': rec.score,
                'qms_last_evaluation_date': rec.date,
                'qms_next_evaluation_date': rec.date + relativedelta(months=months),
            })
            if rec.status != 'approved' and not rec.action_id:
                rec.action_id = self.env['safety.action'].create({
                    'name': _('Plan de mejora del proveedor %s', rec.partner_id.display_name),
                    'action_type': 'improvement', 'management_system': 'quality',
                    'assigned_to': rec.evaluator_id.id, 'supplier_evaluation_id': rec.id,
                    'process_id': rec.process_id.id,
                    'company_id': rec.company_id.id,
                    'description': rec.conditions or rec.notes,
                })
        self.write({'state': 'done'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft'})

    @api.model
    def _cron_reevaluation(self):
        """Actividad para Compras y Calidad cuando se cumple el ciclo de reevaluación."""
        today = fields.Date.context_today(self)
        partners = self.env['res.partner'].search([('qms_critical_supplier', '=', True),
                                                   ('qms_next_evaluation_date', '!=', False),
                                                   ('qms_next_evaluation_date', '<=', today)])
        for partner in partners:
            summary = _('Reevaluar proveedor')
            if partner.activity_ids.filtered(lambda a: a.summary == summary):
                continue
            company = partner.company_id or self.env.company
            user = company.qms_manager_id or partner.user_id or self.env.ref('base.user_admin', False)
            if user:
                partner.activity_schedule('mail.mail_activity_data_todo', summary=summary,
                                          date_deadline=today, user_id=user.id)


class QmsSupplierEvaluationLine(models.Model):
    _name = 'qms.supplier.evaluation.line'
    _description = 'Criterio evaluado'
    _order = 'sequence, id'

    evaluation_id = fields.Many2one('qms.supplier.evaluation', 'Evaluación', required=True, ondelete='cascade',
                                    index=True)
    sequence = fields.Integer('Secuencia', default=10)
    criterion_id = fields.Many2one('qms.supplier.criterion', 'Criterio', required=True)
    weight = fields.Float('Peso (%)', required=True)
    score = fields.Float('Puntaje (0–100)')
    evidence = fields.Char('Evidencia / observación')

    @api.constrains('score')
    def _check_score(self):
        for rec in self:
            if not 0 <= rec.score <= 100:
                raise UserError(_('El puntaje de "%s" debe estar entre 0 y 100.', rec.criterion_id.name))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    qms_critical_supplier = fields.Boolean('Proveedor crítico (ISO 9001)',
                                           help='Sus productos o servicios afectan la conformidad de lo que se '
                                                'entrega al cliente: se evalúa y reevalúa.')
    qms_is_supplier_evaluated = fields.Boolean('Evaluado', readonly=True)
    qms_supplier_status = fields.Selection(SUPPLIER_STATUS, 'Estado de aprobación', default='pending',
                                           tracking=True)
    qms_supplier_score = fields.Float('Último puntaje', readonly=True)
    qms_last_evaluation_date = fields.Date('Última evaluación', readonly=True)
    qms_next_evaluation_date = fields.Date('Próxima reevaluación')
    qms_supplier_evaluation_ids = fields.One2many('qms.supplier.evaluation', 'partner_id', 'Evaluaciones')
    qms_complaint_ids = fields.One2many('qms.customer.complaint', 'partner_id', 'PQRS')
    qms_complaint_count = fields.Integer('N.º de PQRS', compute='_compute_qms_counts')
    qms_evaluation_count = fields.Integer('N.º de evaluaciones', compute='_compute_qms_counts')

    def _compute_qms_counts(self):
        for rec in self:
            rec.qms_complaint_count = len(rec.qms_complaint_ids)
            rec.qms_evaluation_count = len(rec.qms_supplier_evaluation_ids)

    def action_open_qms_complaints(self):
        self.ensure_one()
        return {'name': _('PQRS'), 'type': 'ir.actions.act_window', 'res_model': 'qms.customer.complaint',
                'view_mode': 'list,form', 'domain': [('partner_id', 'child_of', self.commercial_partner_id.id)],
                'context': {'default_partner_id': self.id}}

    def action_open_qms_evaluations(self):
        self.ensure_one()
        return {'name': _('Evaluaciones de proveedor'), 'type': 'ir.actions.act_window',
                'res_model': 'qms.supplier.evaluation', 'view_mode': 'list,form',
                'domain': [('partner_id', '=', self.id)], 'context': {'default_partner_id': self.id}}


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    qms_supplier_status = fields.Selection(related='partner_id.commercial_partner_id.qms_supplier_status',
                                           string='Estado del proveedor (ISO 9001)')
    qms_supplier_warning = fields.Char('Advertencia de calidad', compute='_compute_qms_supplier_warning')

    @api.depends('partner_id')
    def _compute_qms_supplier_warning(self):
        for order in self:
            partner = order.partner_id.commercial_partner_id
            warning = False
            if partner.qms_critical_supplier:
                if partner.qms_supplier_status == 'rejected':
                    warning = _('Proveedor crítico NO APROBADO (puntaje %.1f). Compras a este proveedor requieren '
                                'autorización de Calidad.', partner.qms_supplier_score)
                elif partner.qms_supplier_status == 'conditional':
                    warning = _('Proveedor crítico CONDICIONADO (puntaje %.1f): revise sus compromisos de mejora.',
                                partner.qms_supplier_score)
                elif partner.qms_supplier_status == 'pending':
                    warning = _('Proveedor crítico sin evaluación de selección.')
                elif partner.qms_next_evaluation_date and partner.qms_next_evaluation_date < fields.Date.context_today(order):
                    warning = _('La reevaluación del proveedor está vencida desde el %s.',
                                partner.qms_next_evaluation_date)
            order.qms_supplier_warning = warning

    def button_confirm(self):
        for order in self:
            partner = order.partner_id.commercial_partner_id
            if (order.company_id.qms_block_rejected_suppliers and partner.qms_critical_supplier
                    and partner.qms_supplier_status in ('rejected', 'pending')
                    and not self.env.user.has_group('hseq_colombia.group_qms_manager')):
                raise UserError(_('%s es un proveedor crítico no aprobado. Solo el responsable de calidad puede '
                                  'confirmar la compra.', partner.name))
        return super().button_confirm()
