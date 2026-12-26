# -*- coding: utf-8 -*-
"""PQRS y satisfacción del cliente (8.2.1, 9.1.2)."""
from datetime import datetime, time, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

import pytz

from ..co.utils import add_business_days, company_tz, to_local_date

COMPLAINT_TYPES = [
    ('petition', 'Petición'), ('complaint', 'Queja'), ('claim', 'Reclamo'),
    ('suggestion', 'Sugerencia'), ('compliment', 'Felicitación'),
]


class QmsCustomerComplaint(models.Model):
    _name = 'qms.customer.complaint'
    _description = 'PQRS del cliente'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'received_date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Radicado', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    complaint_type = fields.Selection(COMPLAINT_TYPES, 'Tipo', required=True, default='complaint', tracking=True)
    channel = fields.Selection([('email', 'Correo'), ('phone', 'Teléfono'), ('web', 'Página web'),
                                ('presential', 'Presencial'), ('sales', 'Asesor comercial'),
                                ('survey', 'Encuesta'), ('other', 'Otro')], 'Canal', default='email')
    partner_id = fields.Many2one('res.partner', 'Cliente', required=True, tracking=True, index=True)
    contact_email = fields.Char('Correo de respuesta')
    sale_order_id = fields.Many2one('sale.order', 'Pedido', check_company=True,
                                    domain="[('partner_id', 'child_of', partner_id)]")
    invoice_id = fields.Many2one('account.move', 'Factura', check_company=True,
                                 domain="[('move_type', '=', 'out_invoice'), ('partner_id', 'child_of', partner_id)]")
    product_id = fields.Many2one('product.product', 'Producto / servicio', check_company=True)
    lot_id = fields.Many2one('stock.lot', 'Lote / serie', check_company=True)
    process_id = fields.Many2one('qms.process', 'Proceso responsable', check_company=True, index=True)
    subject = fields.Char('Asunto', required=True)
    description = fields.Html('Descripción')
    received_date = fields.Datetime('Recibido', required=True, default=fields.Datetime.now, tracking=True)
    sla_days = fields.Integer('Plazo (días hábiles)', compute='_compute_sla_days', store=True, readonly=False)
    sla_deadline = fields.Datetime('Vence', compute='_compute_deadline', store=True, readonly=False, tracking=True)
    sla_breached = fields.Boolean('Fuera de término', compute='_compute_breached', search='_search_breached')
    responsible_id = fields.Many2one('res.users', 'Responsable', tracking=True)
    justified = fields.Selection([('yes', 'Procedente'), ('no', 'No procedente')], 'Procedencia', tracking=True)
    cause_method = fields.Selection([('five_whys', '5 porqués'), ('ishikawa', 'Espina de pescado (6M)'),
                                     ('other', 'Otro')], 'Método de análisis')
    cause_analysis = fields.Html('Análisis de causa')
    response = fields.Html('Respuesta al cliente')
    response_date = fields.Datetime('Fecha de respuesta', readonly=True, copy=False, tracking=True)
    customer_satisfied = fields.Selection([('yes', 'Satisfecho'), ('partial', 'Parcialmente'),
                                           ('no', 'No satisfecho')], 'Satisfacción con la respuesta')
    nonconforming_ids = fields.One2many('qms.non.conforming', 'complaint_id', 'Producto no conforme')
    action_id = fields.Many2one('safety.action', 'Acción correctiva', readonly=True, copy=False)
    action_state = fields.Selection(related='action_id.state', string='Estado de la acción')
    response_days = fields.Float('Días de respuesta', compute='_compute_response_days', store=True,
                                 aggregator='avg')
    state = fields.Selection([('new', 'Radicada'), ('in_progress', 'En trámite'), ('answered', 'Respondida'),
                              ('closed', 'Cerrada'), ('cancelled', 'Anulada')], 'Estado', default='new',
                             required=True, tracking=True, copy=False)

    @api.depends('complaint_type', 'company_id')
    def _compute_sla_days(self):
        for rec in self:
            company = rec.company_id or self.env.company
            if rec.complaint_type == 'compliment':
                rec.sla_days = 0
            elif rec.complaint_type == 'suggestion':
                rec.sla_days = company.qms_suggestion_days or 30
            else:
                rec.sla_days = company.qms_complaint_days or 15

    @api.depends('received_date', 'sla_days')
    def _compute_deadline(self):
        for rec in self:
            if not rec.received_date or not rec.sla_days:
                rec.sla_deadline = False
                continue
            company = rec.company_id or self.env.company
            start = to_local_date(company, rec.received_date)
            day = add_business_days(self.env, company, start, rec.sla_days)
            local = company_tz(company).localize(datetime.combine(day, time(23, 59)))
            rec.sla_deadline = local.astimezone(pytz.utc).replace(tzinfo=None)

    def _compute_breached(self):
        now = fields.Datetime.now()
        for rec in self:
            end = rec.response_date or now
            rec.sla_breached = bool(rec.sla_deadline and end > rec.sla_deadline and rec.state != 'cancelled')

    def _search_breached(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        domain = [('state', 'in', ('new', 'in_progress')), ('sla_deadline', '<', fields.Datetime.now())]
        return domain if (operator == '=') == value else ['!', '&'] + domain

    @api.depends('received_date', 'response_date')
    def _compute_response_days(self):
        for rec in self:
            if rec.received_date and rec.response_date:
                rec.response_days = (rec.response_date - rec.received_date).total_seconds() / 86400
            else:
                rec.response_days = 0.0

    @api.onchange('partner_id')
    def _onchange_partner(self):
        self.contact_email = self.partner_id.email

    @api.onchange('sale_order_id')
    def _onchange_sale(self):
        if self.sale_order_id and not self.partner_id:
            self.partner_id = self.sale_order_id.partner_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('qms.customer.complaint') or '/'
        records = super().create(vals_list)
        for rec in records.filtered('responsible_id'):
            rec.activity_schedule('mail.mail_activity_data_todo', summary=_('Responder PQRS'),
                                  date_deadline=rec.sla_deadline and rec.sla_deadline.date(),
                                  user_id=rec.responsible_id.id)
        return records

    def action_start(self):
        self.filtered(lambda r: r.state == 'new').write({'state': 'in_progress'})

    def action_answer(self):
        for rec in self:
            if not rec.response or rec.response in ('<p><br></p>', '<p></p>'):
                raise UserError(_('Escriba la respuesta al cliente en %s.', rec.name))
            if rec.complaint_type in ('complaint', 'claim') and not rec.justified:
                raise UserError(_('Indique si %s es procedente.', rec.name))
        self.write({'state': 'answered', 'response_date': fields.Datetime.now()})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_create_action(self):
        Action = self.env['safety.action']
        for rec in self.filtered(lambda r: not r.action_id):
            rec.action_id = Action.create({
                'name': _('PQRS %(ref)s: %(subject)s', ref=rec.name, subject=rec.subject),
                'action_type': 'improvement' if rec.complaint_type == 'suggestion' else 'corrective',
                'management_system': 'quality',
                'priority': '2',
                'assigned_to': rec.responsible_id.id,
                'process_id': rec.process_id.id,
                'complaint_id': rec.id,
                'company_id': rec.company_id.id,
                'description': rec.cause_analysis or rec.description,
            })
        if len(self) == 1:
            return {'type': 'ir.actions.act_window', 'res_model': 'safety.action', 'res_id': self.action_id.id,
                    'view_mode': 'form'}
        return True

    def action_create_pnc(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'qms.non.conforming', 'view_mode': 'form',
            'context': {'default_complaint_id': self.id, 'default_detection_stage': 'customer',
                        'default_partner_id': self.partner_id.id, 'default_product_id': self.product_id.id,
                        'default_lot_id': self.lot_id.id, 'default_sale_order_id': self.sale_order_id.id,
                        'default_process_id': self.process_id.id, 'default_description': self.description},
        }

    def action_close(self):
        for rec in self:
            if rec.state != 'answered':
                raise UserError(_('Responda %s antes de cerrarla.', rec.name))
            if rec.complaint_type == 'claim' and rec.justified == 'yes' and not rec.action_id:
                raise UserError(_('El reclamo procedente %s requiere una acción correctiva (10.2).', rec.name))
        self.write({'state': 'closed'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    @api.model
    def _cron_sla_warning(self):
        """Alerta al responsable cuando faltan 48 horas o menos para el vencimiento."""
        now = fields.Datetime.now()
        for rec in self.search([('state', 'in', ('new', 'in_progress')), ('sla_deadline', '!=', False),
                                ('sla_deadline', '<=', now + timedelta(hours=48))]):
            summary = _('PQRS por vencer') if rec.sla_deadline > now else _('PQRS vencida')
            if rec.activity_ids.filtered(lambda a: a.summary == summary):
                continue
            rec.activity_schedule('mail.mail_activity_data_warning', summary=summary,
                                  date_deadline=fields.Date.context_today(rec),
                                  user_id=(rec.responsible_id or rec.company_id.qms_manager_id or rec.create_uid).id)


class QmsSatisfactionMeasurement(models.Model):
    _name = 'qms.satisfaction.measurement'
    _description = 'Medición de satisfacción del cliente'
    _order = 'date_to desc, id desc'
    _check_company_auto = True

    name = fields.Char('Periodo', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    survey_id = fields.Many2one('survey.survey', 'Encuesta', required=True,
                                default=lambda self: self.env.company.qms_satisfaction_survey_id)
    date_from = fields.Date('Desde', required=True)
    date_to = fields.Date('Hasta', required=True)
    response_count = fields.Integer('Respuestas', readonly=True)
    average_score = fields.Float('Satisfacción promedio (%)', readonly=True, aggregator='avg')
    target = fields.Float('Meta (%)', default=85.0)
    complaint_count = fields.Integer('Quejas y reclamos del periodo', readonly=True)
    achieved = fields.Boolean('Meta cumplida', compute='_compute_achieved', store=True)
    analysis = fields.Text('Análisis de resultados')

    @api.depends('average_score', 'target', 'response_count')
    def _compute_achieved(self):
        for rec in self:
            rec.achieved = bool(rec.response_count) and rec.average_score >= rec.target

    def action_compute(self):
        Input = self.env['survey.user_input'].sudo()
        Complaint = self.env['qms.customer.complaint']
        for rec in self:
            inputs = Input.search([('survey_id', '=', rec.survey_id.id), ('state', '=', 'done'),
                                   ('create_date', '>=', datetime.combine(rec.date_from, time.min)),
                                   ('create_date', '<=', datetime.combine(rec.date_to, time.max))])
            rec.response_count = len(inputs)
            rec.average_score = (sum(inputs.mapped('scoring_percentage')) / len(inputs)) if inputs else 0.0
            rec.complaint_count = Complaint.search_count([
                ('company_id', '=', rec.company_id.id), ('complaint_type', 'in', ('complaint', 'claim')),
                ('received_date', '>=', datetime.combine(rec.date_from, time.min)),
                ('received_date', '<=', datetime.combine(rec.date_to, time.max))])
        return True
