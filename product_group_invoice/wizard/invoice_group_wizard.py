# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountMoveGroupWizard(models.TransientModel):
    _name = 'account.move.group.wizard'
    _description = 'Asistente de agrupación de factura (PDF)'

    move_id = fields.Many2one(
        comodel_name='account.move',
        required=True,
    )
    mass_group = fields.Boolean(
        string='Agrupar masivo',
    )
    readonly_mode = fields.Boolean(
        string='Solo lectura',
        default=False,
    )
    mass_product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto masivo',
    )
    line_ids = fields.One2many(
        comodel_name='account.move.group.wizard.line',
        inverse_name='wizard_id',
        string='Líneas',
    )
    label_ids = fields.One2many(
        comodel_name='account.move.group.wizard.label',
        inverse_name='wizard_id',
        string='Etiquetas por producto',
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        move = self.env['account.move'].browse(self.env.context.get('default_move_id'))
        res['move_id'] = move.id
        res['readonly_mode'] = move.state != 'draft'

        existing_map = {m.line_id.id: m.replace_product_id.id for m in move.group_map_ids}
        res['line_ids'] = [
            (0, 0, {
                'original_line_id': line.id,
                'original_product_id': line.product_id.id,
                'replace_product_id': existing_map.get(line.id) or False,
            })
            for line in move.invoice_line_ids.filtered(
                lambda x: x.display_type == 'product' and x.product_id
            )
        ]

        product_ids = {pid for pid in existing_map.values() if pid}
        persist = {r.product_id.id: (r.name, r.quantity) for r in move.group_name_ids}
        default_qty = move.quantity_invoice_group or 1.0
        labels = []
        for product in self.env['product.product'].browse(list(product_ids)):
            default_name = (
                product.get_product_multiline_description_sale() or product.display_name
            )
            saved_name, saved_qty = persist.get(product.id, (None, None))
            labels.append((0, 0, {
                'product_id': product.id,
                'default_name': default_name,
                'name': saved_name or default_name,
                'quantity': saved_qty if saved_qty is not None else default_qty,
            }))
        res['label_ids'] = labels
        return res

    @api.onchange('line_ids', 'line_ids.replace_product_id')
    def _onchange_sync_labels(self):
        if self.readonly_mode:
            return

        used_ids = {l.replace_product_id.id for l in self.line_ids if l.replace_product_id}
        current_by_prod = {r.product_id.id: r for r in self.label_ids if r.product_id}
        persist_by_prod = {
            r.product_id.id: (r.name, r.quantity) for r in self.move_id.group_name_ids
        }
        default_qty = self.move_id.quantity_invoice_group or 1.0

        cmds = []
        for prod_id, rec in list(current_by_prod.items()):
            if prod_id not in used_ids:
                cmds.append((2, rec.id))

        missing = used_ids - set(current_by_prod.keys())
        for product in self.env['product.product'].browse(list(missing)):
            default_name = (
                product.get_product_multiline_description_sale() or product.display_name
            )
            saved = persist_by_prod.get(product.id)
            cmds.append((0, 0, {
                'product_id': product.id,
                'default_name': default_name,
                'name': saved[0] if saved else default_name,
                'quantity': saved[1] if saved else default_qty,
            }))

        for prod_id in used_ids & set(current_by_prod.keys()):
            rec = current_by_prod[prod_id]
            default_name = (
                rec.product_id.get_product_multiline_description_sale()
                or rec.product_id.display_name
            )
            cmds.append((1, rec.id, {'default_name': default_name}))

        if cmds:
            self.label_ids = cmds

    @api.onchange('mass_group', 'mass_product_id')
    def _onchange_mass_group(self):
        if self.readonly_mode:
            return
        if self.mass_group and self.mass_product_id:
            for line in self.line_ids:
                line.replace_product_id = self.mass_product_id.id
        self._onchange_sync_labels()

    def action_confirm(self):
        self.ensure_one()
        if not any(wl.replace_product_id for wl in self.line_ids):
            raise UserError(_(
                'Asigne un "Producto agrupado" a por lo menos una línea antes de confirmar. '
                'También puede usar "Agrupar masivo" para asignar el mismo producto a todas.'
            ))

        MoveMap = self.env['account.move.group.map']
        MoveMap.search([('move_id', '=', self.move_id.id)]).unlink()
        for wl in self.line_ids:
            if wl.replace_product_id:
                MoveMap.create({
                    'move_id': self.move_id.id,
                    'line_id': wl.original_line_id.id,
                    'replace_product_id': wl.replace_product_id.id,
                })

        if not self.move_id.group_invoice:
            self.move_id.group_invoice = True

        used_product_ids = {
            wl.replace_product_id.id for wl in self.line_ids if wl.replace_product_id
        }
        MoveName = self.env['account.move.group.name']
        existing = MoveName.search([('move_id', '=', self.move_id.id)])
        existing_by_prod = {r.product_id.id: r for r in existing}

        for label in self.label_ids:
            if not label.product_id or label.product_id.id not in used_product_ids:
                continue
            vals = {
                'name': label.name or label.default_name or label.product_id.display_name,
                'quantity': label.quantity or 1.0,
            }
            if label.product_id.id in existing_by_prod:
                existing_by_prod[label.product_id.id].write(vals)
            else:
                MoveName.create(dict(
                    vals, move_id=self.move_id.id, product_id=label.product_id.id,
                ))

        existing.filtered(lambda r: r.product_id.id not in used_product_ids).unlink()
        return {'type': 'ir.actions.act_window_close'}


class AccountMoveGroupWizardLine(models.TransientModel):
    _name = 'account.move.group.wizard.line'
    _description = 'Línea asistente agrupación de factura (PDF)'

    wizard_id = fields.Many2one(
        comodel_name='account.move.group.wizard',
        required=True,
        ondelete='cascade',
    )
    original_line_id = fields.Many2one(
        comodel_name='account.move.line',
        string='Línea original',
        required=True,
    )
    original_product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto original',
        required=True,
    )
    replace_product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto agrupado',
    )
    final_name = fields.Text(
        string='Etiqueta resultante',
        compute='_compute_final_name',
    )

    @api.depends(
        'replace_product_id',
        'wizard_id.label_ids.product_id',
        'wizard_id.label_ids.name',
    )
    def _compute_final_name(self):
        for rec in self:
            name = ''
            if rec.replace_product_id:
                label = rec.wizard_id.label_ids.filtered(
                    lambda l: l.product_id.id == rec.replace_product_id.id
                )[:1]
                name = (
                    label.name
                    if (label and label.name)
                    else rec.replace_product_id.get_product_multiline_description_sale()
                    or rec.replace_product_id.display_name
                )
            rec.final_name = name


class AccountMoveGroupWizardLabel(models.TransientModel):
    _name = 'account.move.group.wizard.label'
    _description = 'Etiqueta editable por producto (wizard)'

    wizard_id = fields.Many2one(
        comodel_name='account.move.group.wizard',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto agrupado',
        required=True,
    )
    default_name = fields.Text(
        string='Descripción por defecto',
        readonly=True,
    )
    name = fields.Text(
        string='Etiqueta a usar (PDF)',
    )
    quantity = fields.Float(
        string='Cantidad agrupada',
        default=1.0,
    )

    @api.onchange('product_id')
    def _onchange_product(self):
        for rec in self:
            if rec.product_id:
                default = (
                    rec.product_id.get_product_multiline_description_sale()
                    or rec.product_id.display_name
                )
                rec.default_name = default
                if not rec.name:
                    rec.name = default
