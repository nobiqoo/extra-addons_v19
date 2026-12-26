# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import api, fields, models


class TaskApiLog(models.Model):
    """Traza de cada petición hecha a la API de tareas: con qué llave, a
    qué ruta, sobre qué tarea y con qué resultado."""
    _name = 'task.api.log'
    _description = 'Registro de peticiones a la API de tareas'
    _order = 'fecha desc, id desc'
    _rec_name = 'ruta'

    fecha = fields.Datetime(string='Fecha', default=fields.Datetime.now, required=True, index=True)
    config_id = fields.Many2one('task.api.config', string='API Key', ondelete='set null', index=True)
    user_id = fields.Many2one('res.users', string='Usuario', ondelete='set null')
    llave_valida = fields.Boolean(string='Llave válida')
    llave_sufijo = fields.Char(
        string='Llave desconocida',
        help='Últimos 4 caracteres de una llave que no existe (la llave completa no se guarda).')
    metodo = fields.Char(string='Método')
    ruta = fields.Char(string='Ruta')
    task_ref = fields.Integer(string='ID tarea', aggregator=False)
    task_id = fields.Many2one('project.task', string='Tarea', ondelete='set null')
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
        parámetro odone_task_api.dias_registro (180 por defecto)."""
        dias = int(self.env['ir.config_parameter'].sudo().get_param(
            'odone_task_api.dias_registro', 180) or 180)
        limite = fields.Datetime.now() - timedelta(days=dias)
        self.sudo().search([('fecha', '<', limite)]).unlink()
