# -*- coding: utf-8 -*-
from odoo import fields, models

from .hr_pila_ai import PROVIDERS


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pila_ai_provider = fields.Selection(PROVIDERS, 'Proveedor de IA', config_parameter='hr_pila_review.ai_provider',
                                        default='claude')
    pila_ai_model = fields.Char('Modelo', config_parameter='hr_pila_review.ai_model',
                                help='Vacío = modelo por defecto del proveedor.')
    pila_ai_api_key = fields.Char('Clave de API', config_parameter='hr_pila_review.ai_api_key',
                                  groups='base.group_system',
                                  help='La empresa contrata directamente con el proveedor de IA y paga su consumo.')
    pila_ai_anonymize = fields.Boolean('Anonimizar empleados', config_parameter='hr_pila_review.ai_anonymize', default=True,
                                       help='Envía a la IA un identificador interno en lugar del nombre (Ley 1581 de 2012).')
    pila_ai_batch_size = fields.Integer('Contratos por lote', config_parameter='hr_pila_review.ai_batch_size', default=15)
    pila_ai_timeout = fields.Integer('Tiempo máximo de respuesta (s)', config_parameter='hr_pila_review.ai_timeout', default=300)
    pila_ai_max_tokens = fields.Integer('Máximo de tokens de respuesta', config_parameter='hr_pila_review.ai_max_tokens', default=16000)
    pila_review_tolerance_ibc = fields.Float('Tolerancia IBC ($)', config_parameter='hr_pila_review.tolerance_ibc', default=1000)
    pila_review_tolerance_cot = fields.Float('Tolerancia cotizaciones/descuentos ($)', config_parameter='hr_pila_review.tolerance_cot', default=1000)
    pila_review_variation_threshold = fields.Float('Umbral de variación del IBC (%)',
                                                   config_parameter='hr_pila_review.variation_threshold', default=10)
    pila_lesson_auto_approve = fields.Boolean(
        'Aprobar automáticamente lo que decide el jefe de nómina',
        config_parameter='hr_pila_review.lesson_auto_approve', default=True,
        help='Los descartes y correcciones del jefe de nómina quedan como aprendizaje aprobado; '
             'los del empleado de nómina quedan por aprobar.')
    pila_learn_manual_adjustments = fields.Boolean(
        'Aprender de los ajustes manuales a la planilla',
        config_parameter='hr_pila_review.learn_manual_adjustments', default=True,
        help='Cada cambio manual a una línea calculada (IBC, días, tarifas, indicadores) queda como aprendizaje por aprobar.')
    pila_review_block_on_errors = fields.Boolean('Bloquear archivo y causación con errores abiertos',
                                                 config_parameter='hr_pila_review.block_on_errors')
