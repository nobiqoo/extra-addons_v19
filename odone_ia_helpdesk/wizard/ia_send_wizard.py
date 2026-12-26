# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..models.res_partner import ODOO_VERSIONS


class OdoneIaSendWizard(models.TransientModel):
    _name = 'odone.ia.send.wizard'
    _description = 'Enviar ticket a diagnóstico IA'

    ticket_id = fields.Many2one(
        'helpdesk.ticket', string='Ticket', required=True, readonly=True)
    odoo_version = fields.Selection(
        ODOO_VERSIONS, string='Versión Odoo del cliente', required=True,
        help='Determina el repositorio y la rama base contra los que la IA '
             'analiza y corrige el código. Verifíquela antes de enviar.')
    ssh_connection = fields.Char(
        string='SSH conexión (solo lectura)',
        help='Conexión SSH a la base del cliente para validar el caso con '
             'consultas SELECT. Si se deja vacía, el diagnóstico se hace solo '
             'con el ticket y el código.')
    save_on_partner = fields.Boolean(
        string='Guardar en la ficha del cliente',
        help='Actualiza la versión y la conexión SSH en el cliente del ticket '
             'para no volver a diligenciarlas.')

    def action_confirm(self):
        self.ensure_one()
        ticket = self.ticket_id
        if self.save_on_partner and ticket.partner_id:
            values = {'ia_odoo_version': self.odoo_version}
            if self.ssh_connection:
                values['ssh_connection'] = self.ssh_connection
            ticket.partner_id.write(values)
        if not self.odoo_version:
            raise UserError(_('Debe indicar la versión de Odoo del cliente.'))
        return ticket._ia_send(self.odoo_version, self.ssh_connection or '')
