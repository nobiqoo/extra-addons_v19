# -*- coding: utf-8 -*-
"""Complementos de ISO 9001 que no traía la especificación base:

* 7.4 Comunicación: matriz de comunicaciones internas y externas.
* 8.2.3 Revisión de los requisitos del cliente antes de comprometerse (pedido de venta).
* 8.3 Diseño y desarrollo de productos y servicios.
* 8.5.3 Propiedad de los clientes o proveedores externos.
* 8.6 / 8.7 Acceso a liberaciones y producto no conforme desde las transferencias de inventario.
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .qms_common import MANAGEMENT_SYSTEMS, html_is_empty


class QmsCommunication(models.Model):
    _name = 'qms.communication'
    _description = 'Matriz de comunicaciones (ISO 9001 y 14001, 7.4)'
    _order = 'sequence, id'
    _check_company_auto = True

    sequence = fields.Integer('Secuencia', default=10)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    management_system = fields.Selection(MANAGEMENT_SYSTEMS, 'Sistema de gestión', required=True, index=True,
                                         default=lambda self: self.env.context.get('default_management_system')
                                         or 'quality')
    name = fields.Char('Qué se comunica', required=True)
    direction = fields.Selection([('internal', 'Interna'), ('external', 'Externa')], 'Tipo', required=True,
                                 default='internal')
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True)
    sender_id = fields.Many2one('res.users', 'Quién comunica')
    audience = fields.Char('A quién', required=True)
    stakeholder_id = fields.Many2one('qms.stakeholder', 'Parte interesada', check_company=True)
    when = fields.Char('Cuándo', required=True)
    channel = fields.Char('Cómo (medio)', required=True)
    record = fields.Char('Registro / evidencia')


class QmsCustomerProperty(models.Model):
    _name = 'qms.customer.property'
    _description = 'Propiedad del cliente o del proveedor externo (8.5.3)'
    _inherit = ['mail.thread']
    _order = 'received_date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Bien o información', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    owner_type = fields.Selection([('customer', 'Cliente'), ('supplier', 'Proveedor externo')], 'Pertenece a',
                                  required=True, default='customer')
    partner_id = fields.Many2one('res.partner', 'Propietario', required=True)
    property_type = fields.Selection([('material', 'Materiales o componentes'), ('tool', 'Herramientas o equipos'),
                                      ('premises', 'Instalaciones'), ('ip', 'Propiedad intelectual'),
                                      ('data', 'Datos personales o información'), ('other', 'Otro')], 'Tipo',
                                     default='material', required=True)
    sale_order_id = fields.Many2one('sale.order', 'Pedido relacionado', check_company=True)
    received_date = fields.Date('Recibido', default=fields.Date.context_today)
    condition_received = fields.Text('Estado al recibirlo')
    storage = fields.Char('Dónde se custodia')
    responsible_id = fields.Many2one('res.users', 'Custodio')
    state = fields.Selection([('custody', 'En custodia'), ('returned', 'Devuelto / usado'),
                              ('incident', 'Perdido, dañado o inadecuado')], 'Estado', default='custody',
                             required=True, tracking=True)
    incident_description = fields.Text('Qué pasó')
    owner_informed_date = fields.Date('Se informó al propietario el')

    def action_return(self):
        self.write({'state': 'returned'})

    def action_report_incident(self):
        for rec in self:
            if not rec.incident_description:
                raise UserError(_('Describa qué pasó con %s.', rec.name))
        self.write({'state': 'incident'})
        for rec in self:
            rec.message_post(body=_('Informe al propietario (%s) y conserve el registro de lo ocurrido (8.5.3).',
                                    rec.partner_id.name))


DESIGN_STAGES = [('planning', 'Planificación'), ('inputs', 'Entradas'), ('controls', 'Revisión y verificación'),
                 ('validation', 'Validación'), ('outputs', 'Salidas'), ('done', 'Liberado'),
                 ('cancelled', 'Cancelado')]


class QmsDesignProject(models.Model):
    _name = 'qms.design.project'
    _description = 'Proyecto de diseño y desarrollo (8.3)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('Producto o servicio a diseñar', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    responsible_id = fields.Many2one('res.users', 'Responsable', default=lambda self: self.env.user, tracking=True)
    team_ids = fields.Many2many('res.users', string='Equipo')
    partner_id = fields.Many2one('res.partner', 'Cliente (si aplica)')
    product_id = fields.Many2one('product.product', 'Producto resultante', check_company=True)
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True)
    date_start = fields.Date('Inicio', default=fields.Date.context_today)
    date_deadline = fields.Date('Fecha objetivo')
    planning = fields.Html('Planificación (8.3.2): etapas, responsables, recursos, interfaces, participación '
                           'del cliente')
    inputs = fields.Html('Entradas (8.3.3): requisitos funcionales y de desempeño, legales, normas, '
                         'diseños previos, consecuencias de fallar')
    review_notes = fields.Html('Revisiones y verificaciones (8.3.4)')
    validation_notes = fields.Html('Validación (8.3.4): el producto cumple el uso previsto')
    outputs = fields.Html('Salidas (8.3.5): planos, especificaciones, criterios de aceptación, '
                          'características esenciales')
    change_ids = fields.One2many('qms.design.change', 'project_id', 'Cambios del diseño (8.3.6)')
    document_ids = fields.Many2many('qms.document', string='Documentos generados')
    stage = fields.Selection(DESIGN_STAGES, 'Etapa', default='planning', required=True, tracking=True,
                             group_expand=True)
    _STAGE_FIELDS = {'planning': 'planning', 'inputs': 'inputs', 'controls': 'review_notes',
                     'validation': 'validation_notes', 'outputs': 'outputs'}

    def action_next_stage(self):
        order = [s for s, _l in DESIGN_STAGES[:6]]
        for rec in self:
            if rec.stage not in rec._STAGE_FIELDS:
                continue
            fname = rec._STAGE_FIELDS[rec.stage]
            if html_is_empty(rec[fname]):
                raise UserError(_('Registre la información de la etapa "%s" antes de avanzar.',
                                  dict(DESIGN_STAGES)[rec.stage]))
            rec.stage = order[order.index(rec.stage) + 1]

    def action_cancel(self):
        self.write({'stage': 'cancelled'})


class QmsDesignChange(models.Model):
    _name = 'qms.design.change'
    _description = 'Cambio del diseño'
    _order = 'date desc, id desc'

    project_id = fields.Many2one('qms.design.project', required=True, ondelete='cascade', index=True)
    date = fields.Date('Fecha', default=fields.Date.context_today, required=True)
    name = fields.Char('Cambio', required=True)
    reason = fields.Text('Motivo')
    review_result = fields.Text('Revisión y efectos del cambio')
    authorized_by = fields.Many2one('res.users', 'Autorizado por')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    qms_requirements_reviewed = fields.Boolean('Requisitos revisados (8.2.3)', copy=False, tracking=True)
    qms_review_user_id = fields.Many2one('res.users', 'Revisó', readonly=True, copy=False)
    qms_review_date = fields.Date('Fecha de revisión', readonly=True, copy=False)
    qms_review_notes = fields.Text('Requisitos no explícitos, legales y diferencias resueltas', copy=False)
    qms_complaint_count = fields.Integer('PQRS', compute='_compute_qms_complaint_count')

    def _compute_qms_complaint_count(self):
        data = dict(self.env['qms.customer.complaint']._read_group(
            [('sale_order_id', 'in', self.ids)], ['sale_order_id'], ['__count']))
        for order in self:
            order.qms_complaint_count = data.get(order, 0)

    def action_qms_review_requirements(self):
        self.write({'qms_requirements_reviewed': True, 'qms_review_user_id': self.env.user.id,
                    'qms_review_date': fields.Date.context_today(self)})

    def action_open_qms_complaints(self):
        self.ensure_one()
        return {'name': _('PQRS'), 'type': 'ir.actions.act_window', 'res_model': 'qms.customer.complaint',
                'view_mode': 'list,form', 'domain': [('sale_order_id', '=', self.id)],
                'context': {'default_sale_order_id': self.id, 'default_partner_id': self.partner_id.id}}

    def action_confirm(self):
        for order in self:
            if order.company_id.qms_require_sale_review and not order.qms_requirements_reviewed:
                raise UserError(_('Revise los requisitos del cliente del pedido %s antes de confirmarlo (ISO 9001, '
                                  '8.2.3).', order.name))
        return super().action_confirm()


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    qms_pnc_count = fields.Integer('PNC', compute='_compute_qms_counts')
    qms_release_count = fields.Integer('Liberaciones', compute='_compute_qms_counts')

    def _compute_qms_counts(self):
        pnc = dict(self.env['qms.non.conforming']._read_group(
            [('picking_id', 'in', self.ids)], ['picking_id'], ['__count']))
        rel = dict(self.env['qms.product.release']._read_group(
            [('picking_id', 'in', self.ids)], ['picking_id'], ['__count']))
        for picking in self:
            picking.qms_pnc_count = pnc.get(picking, 0)
            picking.qms_release_count = rel.get(picking, 0)

    def action_qms_new_pnc(self):
        self.ensure_one()
        return {
            'name': _('Producto no conforme'), 'type': 'ir.actions.act_window', 'res_model': 'qms.non.conforming',
            'view_mode': 'form', 'target': 'current',
            'context': {'default_picking_id': self.id, 'default_partner_id': self.partner_id.id,
                        'default_purchase_id': self.purchase_id.id, 'default_sale_order_id': self.sale_id.id,
                        'default_product_id': self.move_ids[:1].product_id.id,
                        'default_detection_stage': 'reception' if self.picking_type_code == 'incoming'
                        else 'finished'},
        }

    def action_qms_open_pnc(self):
        self.ensure_one()
        return {'name': _('Producto no conforme'), 'type': 'ir.actions.act_window',
                'res_model': 'qms.non.conforming', 'view_mode': 'list,form',
                'domain': [('picking_id', '=', self.id)], 'context': {'default_picking_id': self.id}}

    def action_qms_open_releases(self):
        self.ensure_one()
        return {'name': _('Liberaciones'), 'type': 'ir.actions.act_window', 'res_model': 'qms.product.release',
                'view_mode': 'list,form', 'domain': [('picking_id', '=', self.id)],
                'context': {'default_picking_id': self.id,
                            'default_product_id': self.move_ids[:1].product_id.id}}
