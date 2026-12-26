# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models


class HelpdeskApiLog(models.Model):
    """Traza de cada petición hecha a la API de helpdesk: con qué llave, a
    qué ruta, sobre qué ticket y con qué resultado."""
    _name = 'helpdesk.api.log'
    _description = 'Registro de peticiones a la API de helpdesk'
    _order = 'fecha desc, id desc'
    _rec_name = 'ruta'

    fecha = fields.Datetime(string='Fecha', default=fields.Datetime.now, required=True, index=True)
    config_id = fields.Many2one('helpdesk.api.config', string='API Key', ondelete='set null', index=True)
    user_id = fields.Many2one('res.users', string='Usuario', ondelete='set null')
    llave_valida = fields.Boolean(string='Llave válida')
    llave_sufijo = fields.Char(
        string='Llave desconocida',
        help='Últimos 4 caracteres de una llave que no existe (la llave completa no se guarda).')
    metodo = fields.Char(string='Método')
    ruta = fields.Char(string='Ruta')
    ticket_ref = fields.Integer(string='ID ticket', aggregator=False)
    ticket_id = fields.Many2one('helpdesk.ticket', string='Ticket', ondelete='set null')
    codigo = fields.Integer(string='Código HTTP', index=True, aggregator=False)
    resultado = fields.Selection([
        ('ok', 'Correcta'),
        ('rechazada', 'Rechazada'),
        ('error', 'Error'),
    ], string='Resultado', index=True)
    detalle = fields.Char(string='Detalle')
    ip = fields.Char(string='IP')
    agente = fields.Char(string='Agente')
    duracion_ms = fields.Integer(string='Duración (ms)', aggregator='avg')

    @api.model
    def _limpiar_registros(self):
        """Borra los registros más viejos que los días configurados en el
        parámetro odone_helpdesk_api.dias_registro (180 por defecto)."""
        dias = int(self.env['ir.config_parameter'].sudo().get_param(
            'odone_helpdesk_api.dias_registro', 180) or 180)
        limite = fields.Datetime.now() - timedelta(days=dias)
        self.sudo().search([('fecha', '<', limite)]).unlink()
