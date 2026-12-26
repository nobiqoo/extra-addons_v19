# -*- coding: utf-8 -*-
import json

from odoo import api, fields, models


class GfAiLog(models.Model):
    _name = 'gf.ai.log'
    _description = 'Auditoría del agente Agente Financiero'
    _order = 'id desc'

    kind = fields.Selection([('turn', 'Pregunta'), ('tool', 'Herramienta')], string='Tipo', required=True, index=True)
    user_id = fields.Many2one('res.users', string='Usuario', index=True, ondelete='set null')
    company_id = fields.Many2one('res.company', string='Compañía', index=True)
    conversation = fields.Char(string='Conversación', index=True)
    turn = fields.Char(string='Turno', index=True)
    tool = fields.Char(string='Herramienta', index=True)
    request = fields.Text(string='Pregunta')
    params = fields.Text(string='Parámetros')
    result = fields.Text(string='Resultado / respuesta')
    error = fields.Text(string='Error')
    duration_ms = fields.Integer(string='Duración (ms)')
    provider = fields.Char(string='Proveedor')
    llm_model = fields.Char(string='Modelo IA')
    input_tokens = fields.Integer(string='Tokens de entrada')
    output_tokens = fields.Integer(string='Tokens de salida')
    validation = fields.Selection([('ok', 'Cifras verificadas'), ('warning', 'Cifras sin verificar'), ('na', 'Sin cifras')],
                                  string='Validación de cifras')
    unverified = fields.Text(string='Cifras sin verificar')

    @api.model
    def _log_tool(self, tool, params, result, error=None, duration_ms=0):
        ctx = self.env.context
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        return self.sudo().create({
            'kind': 'tool', 'user_id': self.env.uid, 'company_id': self.env.company.id,
            'conversation': ctx.get('gf_conversation') or False, 'turn': ctx.get('gf_turn') or False,
            'tool': tool, 'params': json.dumps(params, ensure_ascii=False, default=str),
            'result': (text or '')[:20000], 'error': error or False, 'duration_ms': duration_ms,
        })

    @api.model
    def _month_count(self, company, user=None):
        start = fields.Datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        domain = [('kind', '=', 'turn'), ('company_id', '=', company.id), ('create_date', '>=', start)]
        if user:
            domain.append(('user_id', '=', user.id))
        return self.sudo().search_count(domain)
