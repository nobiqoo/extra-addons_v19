# -*- coding: utf-8 -*-

import secrets

from odoo import _, fields, models
from odoo.exceptions import UserError


def _nueva_llave():
    return secrets.token_urlsafe(32)


class HelpdeskApiConfig(models.Model):
    _name = 'helpdesk.api.config'
    _description = 'Configuración de API Key para Helpdesk API'

    name = fields.Char(string='Nombre', required=True)
    # La llave no se escribe en el código ni en los datos del módulo: se
    # genera aleatoria al crear el registro y se rota con el botón.
    api_key = fields.Char(string='API Key', required=True, copy=False,
                          default=lambda self: _nueva_llave())
    active = fields.Boolean(string='Activo', default=True)
    user_id = fields.Many2one(
        comodel_name='res.users', string='Usuario',
        help='Usuario con cuyos permisos se lee el chatter de los tickets y a cuyo nombre '
             'se publican los comentarios. Sin usuario, la llave solo lee el ticket y sus adjuntos.')
    # Mismo valor para el botón «Copiar» (widget CopyClipboardButton): copia
    # la llave al portapapeles sin mostrarla en pantalla.
    api_key_copia = fields.Char(related='api_key', string='Copiar llave')
    log_count = fields.Integer(string='Peticiones', compute='_compute_log_count')
    ultimo_envio = fields.Datetime(string='Último envío por correo', readonly=True, copy=False)
    ultimo_envio_a = fields.Char(string='Enviada a', readonly=True, copy=False)

    def _compute_log_count(self):
        datos = self.env['helpdesk.api.log']._read_group(
            [('config_id', 'in', self.ids)], ['config_id'], ['__count'])
        conteo = {config.id: n for config, n in datos}
        for rec in self:
            rec.log_count = conteo.get(rec.id, 0)

    def action_ver_peticiones(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'odone_helpdesk_api.helpdesk_api_log_action')
        action['domain'] = [('config_id', '=', self.id)]
        action['context'] = {}
        return action

    def _ventana_llave(self, titulo):
        """Ventana con la llave completa y el botón «Copiar»."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': titulo,
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('odone_helpdesk_api.helpdesk_api_config_view_form_llave').id, 'form')],
            'target': 'new',
        }

    def action_generar_llave(self):
        """Reemplaza la llave por una nueva aleatoria (la anterior deja de
        funcionar de inmediato) y la muestra para copiarla."""
        self.ensure_one()
        self.api_key = _nueva_llave()
        return self._ventana_llave('Nueva API key de «%s»' % self.name)

    def action_ver_llave(self):
        """Muestra la llave completa para copiarla o revisarla."""
        return self._ventana_llave('API key de «%s»' % self.name)

    def _empleado_destino(self):
        """Empleado del usuario de la llave con «Correo electrónico de
        trabajo» (campo de la ficha del empleado)."""
        self.ensure_one()
        if not self.user_id:
            raise UserError(_('Asigne un Usuario a la llave «%s» para saber a quién enviarla.') % self.name)
        empleado = self.env['hr.employee'].sudo().search([
            ('user_id', '=', self.user_id.id), ('work_email', '!=', False)], limit=1)
        if not empleado:
            raise UserError(_(
                'El usuario %s no tiene un empleado con «Correo electrónico de trabajo». '
                'Diligéncielo en Empleados y vuelva a intentarlo.') % self.user_id.name)
        return empleado

    def action_enviar_correo(self):
        """Envía la llave al correo de trabajo del empleado del usuario.
        El correo se borra del sistema al salir (auto_delete), así la llave
        no queda guardada en los mensajes de Odoo."""
        self.ensure_one()
        empleado = self._empleado_destino()
        plantilla = self.env.ref('odone_helpdesk_api.mail_template_api_key').sudo()
        plantilla.with_context(nombre_destino=empleado.name).send_mail(
            self.id, force_send=True,
            email_values={'email_to': empleado.work_email, 'recipient_ids': []})
        self.write({'ultimo_envio': fields.Datetime.now(), 'ultimo_envio_a': empleado.work_email})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Llave enviada'),
                'message': _('Se envió la llave «%s» a %s.') % (self.name, empleado.work_email),
                'type': 'success',
                'sticky': False,
            },
        }
