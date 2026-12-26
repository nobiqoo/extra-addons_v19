# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    provision_tolerance_amount = fields.Float(string='Tolerancia de provisiones ($)', default=1000.0)
    provision_tolerance_pct = fields.Float(string='Tolerancia de provisiones (%)', default=1.0)
    provision_batch_size = fields.Integer(string='Lote de la revisión de provisiones', default=200)
    provision_indemnity_mode = fields.Selection([
        ('none', 'No se revisa'),
        ('inform', 'Solo informativa (se revela, no se provisiona)'),
    ], string='Indemnización en la revisión', default='inform', required=True)
    provision_ai_agent_id = fields.Many2one('ai.agent', string='Agente IA de provisiones')
    provision_ai_fallback_agent_ids = fields.Many2many(
        'ai.agent', 'res_company_provision_ai_fallback_rel', 'company_id', 'agent_id',
        string='Agentes de respaldo', help='Se intentan en orden si el agente principal falla.')
    provision_ai_monthly_budget = fields.Float(
        string='Presupuesto mensual IA (USD)', help='Cero: sin límite. Al superarlo se bloquean las consultas.')
    provision_ai_pseudonymize = fields.Boolean(
        string='Seudónimos en la IA', default=True,
        help='Reemplaza nombres y documentos de los empleados por un código antes de enviarlos (Ley 1581 de 2012).')
    provision_ai_max_lessons = fields.Integer(string='Máximo de lecciones por consulta', default=10)
