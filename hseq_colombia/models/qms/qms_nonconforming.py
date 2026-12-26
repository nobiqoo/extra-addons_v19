# -*- coding: utf-8 -*-
"""Liberación de productos y servicios (8.6) y control de salidas no conformes (8.7)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

STAGES = [
    ('reception', 'Recepción (proveedor)'),
    ('process', 'En proceso'),
    ('finished', 'Producto terminado'),
    ('service', 'Prestación del servicio'),
    ('customer', 'Detectado por el cliente'),
]
DISPOSITIONS = [
    ('rework', 'Reproceso / corrección'),
    ('concession', 'Concesión (aceptación del cliente)'),
    ('reclassification', 'Reclasificación'),
    ('reject', 'Rechazo / desecho'),
    ('return', 'Devolución al proveedor'),
    ('suspend', 'Suspensión del servicio'),
]


def _selection_extra_documents(env):
    models_available = [('mrp.production', 'Orden de fabricación'), ('project.task', 'Tarea de proyecto'),
                        ('helpdesk.ticket', 'Ticket de soporte'), ('repair.order', 'Orden de reparación')]
    return [(m, label) for m, label in models_available if m in env]


class QmsNonConforming(models.Model):
    _name = 'qms.non.conforming'
    _description = 'Producto o servicio no conforme'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date = fields.Date('Fecha de detección', required=True, default=fields.Date.context_today, tracking=True)
    detected_by = fields.Many2one('res.users', 'Detectado por', default=lambda self: self.env.user)
    detection_stage = fields.Selection(STAGES, 'Dónde se detectó', required=True, default='process', tracking=True)
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True, index=True)
    severity = fields.Selection([('minor', 'Menor'), ('major', 'Mayor'), ('critical', 'Crítica')], 'Severidad',
                                required=True, default='minor', tracking=True)
    product_id = fields.Many2one('product.product', 'Producto / servicio', check_company=True, index=True)
    lot_id = fields.Many2one('stock.lot', 'Lote / serie', check_company=True,
                             domain="[('product_id', '=?', product_id)]")
    quantity = fields.Float('Cantidad afectada', digits='Product Unit')
    uom_id = fields.Many2one('uom.uom', 'Unidad', related='product_id.uom_id')
    picking_id = fields.Many2one('stock.picking', 'Transferencia', check_company=True)
    purchase_id = fields.Many2one('purchase.order', 'Orden de compra', check_company=True)
    sale_order_id = fields.Many2one('sale.order', 'Pedido de venta', check_company=True)
    partner_id = fields.Many2one('res.partner', 'Proveedor o cliente')
    other_document_ref = fields.Reference(selection=lambda self: _selection_extra_documents(self.env),
                                          string='Orden de fabricación u otro documento')
    release_id = fields.Many2one('qms.product.release', 'Liberación que lo detectó', readonly=True)
    complaint_id = fields.Many2one('qms.customer.complaint', 'Reclamo del cliente', check_company=True)
    description = fields.Html('Descripción de la no conformidad', required=True)
    requirement = fields.Char('Requisito incumplido')
    containment = fields.Text('Acción inmediata / contención')
    responsible_id = fields.Many2one('res.users', 'Responsable', tracking=True)
    disposition = fields.Selection(DISPOSITIONS, 'Disposición', tracking=True)
    disposition_notes = fields.Text('Detalle de la disposición')
    concession_partner_id = fields.Many2one('res.partner', 'Autoriza la concesión (cliente)')
    concession_date = fields.Date('Fecha de la autorización')
    concession_evidence = fields.Binary('Evidencia de la autorización', attachment=True)
    concession_evidence_name = fields.Char('Nombre de la evidencia')
    authority_id = fields.Many2one('res.users', 'Decide la disposición', tracking=True,
                                   help='Autoridad que decide qué hacer con la salida no conforme (8.7.2 d).')
    reverified = fields.Boolean('Conformidad verificada tras la corrección',
                                help='Al corregirse, la salida se vuelve a verificar contra los requisitos (8.7.1).')
    reverification_notes = fields.Text('Resultado de la nueva verificación')
    cost = fields.Monetary('Costo de la no calidad', currency_field='currency_id')
    currency_id = fields.Many2one(related='company_id.currency_id')
    recurrent = fields.Boolean('Recurrente', compute='_compute_recurrent', store=True)
    action_id = fields.Many2one('safety.action', 'Acción correctiva', readonly=True, copy=False)
    action_state = fields.Selection(related='action_id.state', string='Estado de la acción')
    state = fields.Selection([
        ('draft', 'Registrado'), ('evaluation', 'En evaluación'), ('disposition', 'Disposición en curso'),
        ('closed', 'Cerrado'), ('cancelled', 'Anulado'),
    ], 'Estado', default='draft', required=True, tracking=True, copy=False)

    @api.depends('product_id', 'date', 'company_id')
    def _compute_recurrent(self):
        for rec in self:
            if not rec.product_id or not rec.date:
                rec.recurrent = False
                continue
            company = rec.company_id or self.env.company
            days = company.qms_pnc_recurrence_days or 90
            limit = company.qms_pnc_recurrence_count or 3
            count = self.search_count([
                ('product_id', '=', rec.product_id.id), ('company_id', '=', company.id),
                ('state', '!=', 'cancelled'),
                ('date', '>=', rec.date - relativedelta(days=days)), ('date', '<=', rec.date)])
            rec.recurrent = count + (0 if rec.id else 1) >= limit

    @api.onchange('picking_id')
    def _onchange_picking(self):
        if self.picking_id:
            self.partner_id = self.picking_id.partner_id
            self.purchase_id = self.picking_id.purchase_id
            self.sale_order_id = self.picking_id.sale_id
            if self.picking_id.picking_type_code == 'incoming':
                self.detection_stage = 'reception'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('qms.non.conforming') or '/'
        records = super().create(vals_list)
        for rec in records.filtered('responsible_id'):
            rec.activity_schedule('mail.mail_activity_data_todo', summary=_('Tratar producto no conforme'),
                                  user_id=rec.responsible_id.id)
        return records

    def action_evaluate(self):
        self.filtered(lambda r: r.state == 'draft').write({'state': 'evaluation'})

    def action_set_disposition(self):
        for rec in self:
            if not rec.disposition:
                raise UserError(_('Elija la disposición de %s.', rec.name))
            if rec.disposition == 'concession' and not (rec.concession_partner_id and rec.concession_date):
                raise UserError(_('La concesión requiere quién la autoriza por parte del cliente y la fecha (8.7.1).'))
        self.write({'state': 'disposition', 'authority_id': self.env.user.id})

    def _needs_action(self):
        self.ensure_one()
        return self.severity == 'critical' or self.recurrent or self.detection_stage == 'customer'

    def action_create_action(self):
        Action = self.env['safety.action']
        for rec in self.filtered(lambda r: not r.action_id):
            rec.action_id = Action.create({
                'name': _('PNC %(ref)s: %(product)s', ref=rec.name,
                          product=rec.product_id.display_name or rec.requirement or ''),
                'action_type': 'corrective',
                'management_system': 'quality',
                'priority': '3' if rec.severity == 'critical' else '2',
                'assigned_to': rec.responsible_id.id,
                'process_id': rec.process_id.id,
                'pnc_id': rec.id,
                'company_id': rec.company_id.id,
                'description': rec.description,
            })
        if len(self) == 1:
            return {'type': 'ir.actions.act_window', 'res_model': 'safety.action', 'res_id': self.action_id.id,
                    'view_mode': 'form'}
        return True

    def action_close(self):
        for rec in self:
            missing = []
            if rec.state != 'disposition':
                raise UserError(_('Defina la disposición de %s antes de cerrarlo.', rec.name))
            if rec.disposition == 'rework' and not rec.reverified:
                missing.append(_('verificar la conformidad después del reproceso'))
            if rec._needs_action() and not rec.action_id:
                missing.append(_('una acción correctiva (es crítico, recurrente o lo detectó el cliente)'))
            if missing:
                raise UserError(_('Para cerrar %s falta: %s.', rec.name, ', '.join(missing)))
        self.write({'state': 'closed'})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft'})


class QmsProductRelease(models.Model):
    _name = 'qms.product.release'
    _description = 'Liberación de producto o servicio'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date = fields.Datetime('Fecha', required=True, default=fields.Datetime.now)
    stage = fields.Selection(STAGES[:4], 'Etapa', required=True, default='finished')
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True)
    picking_id = fields.Many2one('stock.picking', 'Transferencia', check_company=True)
    product_id = fields.Many2one('product.product', 'Producto / servicio', required=True, check_company=True)
    lot_id = fields.Many2one('stock.lot', 'Lote / serie', check_company=True,
                             domain="[('product_id', '=', product_id)]")
    quantity = fields.Float('Cantidad verificada', digits='Product Unit')
    equipment_ids = fields.Many2many('qms.metrology.equipment', string='Equipos de medición usados',
                                     check_company=True)
    criteria = fields.Text('Criterios de aceptación')
    results = fields.Text('Resultados')
    result = fields.Selection([('conform', 'Conforme: se libera'), ('nonconform', 'No conforme')], 'Resultado')
    released_by = fields.Many2one('res.users', 'Libera', readonly=True)
    nonconforming_id = fields.Many2one('qms.non.conforming', 'Producto no conforme', readonly=True)
    state = fields.Selection([('draft', 'Pendiente'), ('done', 'Verificado')], 'Estado', default='draft',
                             required=True, tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('qms.product.release') or '/'
        records = super().create(vals_list)
        # release_ids del equipo es un cómputo sin dependencias: se invalida al cambiar los equipos
        self.env['qms.metrology.equipment'].invalidate_model(['release_ids'])
        records.equipment_ids.check_usable()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'equipment_ids' in vals:
            self.env['qms.metrology.equipment'].invalidate_model(['release_ids'])
            self.equipment_ids.check_usable()
        return res

    def action_done(self):
        for rec in self:
            if not rec.result:
                raise UserError(_('Indique si %s es conforme.', rec.name))
            rec.equipment_ids.check_usable()
            vals = {'state': 'done', 'released_by': self.env.user.id}
            if rec.result == 'nonconform' and not rec.nonconforming_id:
                vals['nonconforming_id'] = self.env['qms.non.conforming'].create({
                    'company_id': rec.company_id.id, 'detection_stage': rec.stage, 'process_id': rec.process_id.id,
                    'product_id': rec.product_id.id, 'lot_id': rec.lot_id.id, 'quantity': rec.quantity,
                    'picking_id': rec.picking_id.id, 'partner_id': rec.picking_id.partner_id.id,
                    'purchase_id': rec.picking_id.purchase_id.id, 'release_id': rec.id,
                    'description': _('<p>No conforme en la liberación %(ref)s.</p><p>%(res)s</p>',
                                     ref=rec.name, res=rec.results or ''),
                    'requirement': rec.criteria,
                }).id
            rec.write(vals)
        return True
