# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrRequisitionSplitWizard(models.TransientModel):
    _name = 'hr.requisition.split.wizard'
    _description = 'Distribución de requisición en requisiciones hijas'

    requisition_id = fields.Many2one('hr.personnel.requisition', string='Requisición', required=True)
    vacancy_qty = fields.Integer(related='requisition_id.vacancy_qty', string='Personas solicitadas')
    distributed_qty = fields.Integer(related='requisition_id.child_vacancy_qty', string='Ya distribuidas')
    available_qty = fields.Integer(string='Por distribuir', compute='_compute_available_qty')
    mode = fields.Selection(
        [('one_by_one', 'Una requisición por persona'), ('groups', 'Por grupos')],
        string='Modalidad', required=True, default='one_by_one')
    group_count = fields.Integer(
        string='Número de grupos', default=1,
        help='Llena las líneas con grupos del mismo tamaño; después puede ajustar cada cantidad.')
    line_ids = fields.One2many('hr.requisition.split.wizard.line', 'wizard_id', string='Grupos')
    total_qty = fields.Integer(string='Total a distribuir', compute='_compute_total_qty')

    @api.depends('vacancy_qty', 'distributed_qty')
    def _compute_available_qty(self):
        for wizard in self:
            wizard.available_qty = wizard.vacancy_qty - wizard.distributed_qty

    @api.depends('mode', 'available_qty', 'line_ids.qty')
    def _compute_total_qty(self):
        for wizard in self:
            if wizard.mode == 'one_by_one':
                wizard.total_qty = wizard.available_qty
            else:
                wizard.total_qty = sum(wizard.line_ids.mapped('qty'))

    @api.onchange('mode', 'group_count')
    def _onchange_group_count(self):
        if self.mode != 'groups' or self.group_count < 1 or self.available_qty < 1:
            return
        count = min(self.group_count, self.available_qty)
        size, remainder = divmod(self.available_qty, count)
        self.line_ids = [(5, 0, 0)] + [
            (0, 0, {'qty': size + (1 if index < remainder else 0)}) for index in range(count)]

    def _get_quantities(self):
        self.ensure_one()
        if self.mode == 'one_by_one':
            return [1] * self.available_qty
        return self.line_ids.mapped('qty')

    def action_confirm(self):
        self.ensure_one()
        quantities = self._get_quantities()
        if not quantities:
            raise UserError(_('No hay personas por distribuir.'))
        children = self.requisition_id._split(quantities)
        return self.requisition_id.action_view_children() if children else {'type': 'ir.actions.act_window_close'}


class HrRequisitionSplitWizardLine(models.TransientModel):
    _name = 'hr.requisition.split.wizard.line'
    _description = 'Grupo de la distribución de requisición'

    wizard_id = fields.Many2one('hr.requisition.split.wizard', required=True, ondelete='cascade')
    qty = fields.Integer(string='Personas', required=True, default=1)
