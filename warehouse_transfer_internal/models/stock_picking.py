# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import logging

from markupsafe import Markup

from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    is_internal_transfer = fields.Boolean(
        string='Es Transferencia Interna',
        default=False,
        copy=False,
        help='Marca que este picking fue creado desde el módulo de transferencias internas.',
    )

    linked_receipt_id = fields.Many2one(
        comodel_name='stock.picking',
        string='Recibo Generado',
        readonly=True,
        copy=False,
        help='Recibo creado automáticamente en el almacén destino al validar esta entrega.',
    )

    warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Almacén Origen',
        copy=False,
        domain="[('id', 'in', allowed_warehouse_user_ids)]",
    )

    allowed_warehouse_user_ids = fields.Many2many(
        'stock.warehouse',
        compute='_compute_allowed_warehouses',
    )

    allowed_warehouse_count = fields.Integer(
        compute='_compute_allowed_warehouses',
    )

    @api.depends('is_internal_transfer')
    def _compute_allowed_warehouses(self):
        warehouse_ids = self.env.user.allowed_warehouse_ids
        for record in self:
            record.allowed_warehouse_user_ids = warehouse_ids
            record.allowed_warehouse_count = len(warehouse_ids)

    @api.model
    def _get_internal_transit_location(self, company=None):
        company = company or self.env.company
        transit = self.env['stock.location'].search([
            ('usage', '=', 'transit'),
            ('active', '=', True),
            ('company_id', '=', company.id),
            ('complete_name', 'ilike', 'Traslado entre almacenes'),
        ], limit=1)
        if not transit:
            transit = company.internal_transit_location_id
        return transit

    @api.depends('picking_type_id', 'partner_id')
    def _compute_location_id(self):
        # Las transferencias internas conservan las ubicaciones fijadas por el módulo
        if self.env.context.get('default_is_internal_transfer'):
            return
        return super(StockPicking, self.filtered(lambda p: not p.is_internal_transfer))._compute_location_id()

    @api.onchange('warehouse_id')
    def _onchange_warehouse_id(self):
        if self.is_internal_transfer and self.warehouse_id:
            self.picking_type_id = self.warehouse_id.out_type_id.id
            self.location_id = self.warehouse_id.lot_stock_id.id

            transit = self._get_internal_transit_location(self.warehouse_id.company_id)
            self.location_dest_id = transit.id if transit else self.warehouse_id.lot_stock_id.id

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)

        if not self.env.context.get('default_is_internal_transfer'):
            return res

        allowed_warehouses = self.env.user.allowed_warehouse_ids

        if 'is_internal_transfer' in fields_list:
            res['is_internal_transfer'] = True

        # Con un solo almacén asignado se toma directamente; con varios, el usuario elige el Almacén Origen
        if len(allowed_warehouses) == 1:
            wh = allowed_warehouses

            if 'warehouse_id' in fields_list:
                res['warehouse_id'] = wh.id
            if 'picking_type_id' in fields_list:
                res['picking_type_id'] = wh.out_type_id.id
            if 'location_id' in fields_list:
                res['location_id'] = wh.lot_stock_id.id

        company = allowed_warehouses.company_id if len(allowed_warehouses) == 1 else None
        transit = self._get_internal_transit_location(company)

        if 'location_dest_id' in fields_list:
            if transit:
                res['location_dest_id'] = transit.id
            elif len(allowed_warehouses) == 1:
                res['location_dest_id'] = allowed_warehouses.lot_stock_id.id

        return res

    @api.model_create_multi
    def create(self, vals_list):
        allowed_warehouses = self.env.user.allowed_warehouse_ids
        for vals in vals_list:
            if not vals.get('is_internal_transfer'):
                continue
            if vals.get('warehouse_id'):
                wh = self.env['stock.warehouse'].browse(vals['warehouse_id'])
            elif len(allowed_warehouses) == 1:
                wh = allowed_warehouses
            else:
                continue
            vals.setdefault('picking_type_id', wh.out_type_id.id)
            vals.setdefault('location_id', wh.lot_stock_id.id)
        return super().create(vals_list)

    def _fix_internal_transfer_destination(self):
        """Fuerza location_dest_id (cabecera y moves aún no hechos) hacia la
        ubicación de tránsito justo antes de validar una transferencia interna.

        _onchange_warehouse_id ya intenta fijar el tránsito al elegir el
        Almacén Origen, pero ese cambio dispara en cadena el recompute nativo
        de location_id/location_dest_id (depende de picking_type_id), que en
        ciertos casos termina ganando la carrera y deja location_dest_id en
        el destino por defecto del tipo de operación (Clientes). Si eso pasa,
        Odoo trata la salida como una entrega real y genera el asiento
        contable de valoración correspondiente. Se escribe con .write() para
        que el inverse de location_dest_id corrija también las move lines
        ya reservadas, no solo el move.
        """
        for picking in self:
            transit = picking._get_internal_transit_location(picking.company_id)
            if not transit:
                continue

            open_moves = picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
            wrong_moves = open_moves.filtered(lambda m: m.location_dest_id != transit)
            if wrong_moves:
                _logger.warning(
                    'Transferencia interna %s: %s movimiento(s) apuntaban a "%s" en vez '
                    'del tránsito "%s"; se corrige antes de validar para evitar un '
                    'asiento contable indebido.',
                    picking.name, len(wrong_moves),
                    wrong_moves[0].location_dest_id.display_name, transit.display_name,
                )
                wrong_moves.write({'location_dest_id': transit.id, 'location_final_id': transit.id})

            if picking.location_dest_id != transit:
                picking.location_dest_id = transit.id

    def button_validate(self):
        internal_deliveries = self.filtered(
            lambda p: p.is_internal_transfer
            and p.picking_type_code == 'outgoing'
            and p.state not in ('done', 'cancel')
        )
        internal_deliveries._fix_internal_transfer_destination()

        result = super().button_validate()

        for picking in internal_deliveries:
            if picking.state == 'done':
                picking._create_internal_receipt()

        return result

    def _create_internal_receipt(self):
        self.ensure_one()

        dest_warehouse = self.env['stock.warehouse'].search([
            ('partner_id', '=', self.partner_id.id),
        ], limit=1)
        if not dest_warehouse:
            dest_warehouse = self.env['stock.warehouse'].search([
                ('name', 'ilike', self.partner_id.name),
            ], limit=1)

        # Almacén origen: el elegido en la transferencia o el de su tipo de operación
        wh = self.warehouse_id or self.picking_type_id.warehouse_id

        if not wh or not dest_warehouse:
            msg = _(
                'No se encontró el almacén %s de la transferencia. '
                'El recibo NO fue creado automáticamente.'
            ) % (_('Origen') if not wh else _('Destino'))
            self.message_post(body=msg)
            _logger.warning('Transferencia interna %s: %s', self.name, msg)
            return

        picking_type_in = dest_warehouse.in_type_id

        location_dest = (
            dest_warehouse.wh_input_stock_loc_id
            if dest_warehouse.wh_input_stock_loc_id
            and dest_warehouse.wh_input_stock_loc_id.active
            else dest_warehouse.lot_stock_id
        )

        done_moves = self.move_ids.filtered(
            lambda m: m.state == 'done' and m.quantity > 0
        )
        if not done_moves:
            _logger.warning('Picking %s: no hay moves done para crear recibo.', self.name)
            return

        receipt_partner_in = wh.partner_id
        supplier_location = self.env.ref('stock.stock_location_suppliers')
        transit = self._get_internal_transit_location(dest_warehouse.company_id)

        receipt_vals = {
            'picking_type_id': picking_type_in.id,
            'location_id': supplier_location.id,
            'location_dest_id': location_dest.id,
            'partner_id': receipt_partner_in.id,
            'origin': self.name,
            'is_internal_transfer': True,
            'move_ids': [],
        }

        for move in done_moves:
            receipt_vals['move_ids'].append((0, 0, {
                'product_id': move.product_id.id,
                'product_uom_qty': move.quantity,
                'product_uom': move.product_uom.id,
                'location_id': transit.id,
                'location_dest_id': location_dest.id,
                'location_final_id': location_dest.id,
                'picking_type_id': picking_type_in.id,
            }))

        receipt = self.env['stock.picking'].sudo().create(receipt_vals)
        receipt.sudo().action_confirm()
        receipt.sudo().action_assign()

        self.linked_receipt_id = receipt

        msg_entrega = Markup(_(
            '<b>Recibo automático generado:</b> <a href="/odoo/inventory/%s">%s</a><br/>'
            'Almacén destino: %s<br/>'
            'Productos: %s'
        )) % (
            receipt.id,
            receipt.name,
            dest_warehouse.name,
            ', '.join(done_moves.mapped('product_id.display_name')),
        )
        self.message_post(body=msg_entrega)

        msg_recibo = Markup(_(
            '<b>Recibo creado automáticamente</b> a partir de la entrega <b>%s</b>.<br/>'
            'Valide este recibo cuando los productos lleguen al almacén.'
        )) % self.name
        receipt.message_post(body=msg_recibo)

        _logger.info(
            'Recibo %s creado automáticamente para entrega %s → almacén %s',
            receipt.name, self.name, dest_warehouse.name,
        )

    def write(self, vals):
        result = super().write(vals)
        for picking in self:
            if picking.is_internal_transfer and picking.picking_type_code == 'outgoing':
                transit = self._get_internal_transit_location(picking.company_id)
                if transit:
                    picking.move_ids.filtered(
                        lambda m: m.state not in ('done', 'cancel')
                    ).write({'location_final_id': transit.id})
        return result

    @api.model
    def action_open_internal_transfers(self):
        domain = [
            ('is_internal_transfer', '=', True),
            ('picking_type_code', '=', 'outgoing'),
        ]
        return {
            'type': 'ir.actions.act_window',
            'name': 'Transferencias Internas',
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': domain,
            'context': {
                'default_is_internal_transfer': True,
                'company_partner_id': self.env.company.partner_id.id,
            },
            'views': [
                (self.env.ref('warehouse_transfer_internal.view_internal_transfer_list').id, 'list'),
                (self.env.ref('warehouse_transfer_internal.view_internal_transfer_form').id, 'form'),
            ],
        }

    def action_cancel(self):
        group_xml_id = 'warehouse_transfer_internal.group_can_cancel_internal_receipt'
        for picking in self:
            if picking.picking_type_code == 'incoming' and picking.is_internal_transfer:
                if not self.env.user.has_group(group_xml_id):
                    raise UserError(_("No tienes permisos suficientes para cancelar este recibo de transferencia interna. Contacta a un administrador."))

        return super(StockPicking, self).action_cancel()
