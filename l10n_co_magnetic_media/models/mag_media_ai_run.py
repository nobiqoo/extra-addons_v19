# -*- coding: utf-8 -*-
from odoo import fields, models


class MagMediaAiRun(models.Model):
    _name = 'mag.media.ai.run'
    _description = 'Llamada al asistente de medios magnéticos'
    _order = 'create_date desc, id desc'

    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    kind = fields.Selection([
        ('norm', 'Lectura de la norma'),
        ('accounts', 'Relación de cuentas'),
        ('watch', 'Vigilancia de la norma'),
    ], string='Tipo', required=True)
    reference = fields.Char('Referencia')
    llm_model = fields.Char('Modelo')
    state = fields.Selection([('running', 'En curso'), ('done', 'Terminada'), ('error', 'Error')],
                             string='Estado', default='running', required=True)
    prompt = fields.Text('Solicitud')
    response = fields.Text('Respuesta')
    error = fields.Text('Error')
    duration = fields.Float('Duración (s)', digits=(16, 1))
    input_tokens = fields.Integer('Tokens de entrada')
    output_tokens = fields.Integer('Tokens de salida')
    cached_tokens = fields.Integer('Tokens en caché')
    result_count = fields.Integer('Resultados', help='Especificaciones o propuestas creadas.')
    discarded_count = fields.Integer('Descartados', help='Elementos de la respuesta que no pasaron la validación.')
    note = fields.Text('Detalle')
