# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    qms_manager_id = fields.Many2one('res.users', 'Responsable del SGC (ISO 9001)')
    qms_scope = fields.Text('Alcance del SGC (4.3)',
                            help='Productos y servicios cubiertos, sedes y requisitos de la norma que no aplican '
                                 'con su justificación.')
    qms_supplier_approved_score = fields.Float('Puntaje mínimo para proveedor aprobado', default=80.0)
    qms_supplier_conditional_score = fields.Float('Puntaje mínimo para proveedor condicionado', default=60.0)
    qms_supplier_reeval_months = fields.Integer('Reevaluar proveedores cada (meses)', default=12)
    qms_block_rejected_suppliers = fields.Boolean(
        'Bloquear compras a proveedores no aprobados',
        help='Si está activo, no se confirman órdenes de compra a proveedores críticos con estado "No aprobado". '
             'Si no, solo se muestra la advertencia.')
    qms_require_sale_review = fields.Boolean(
        'Exigir revisión de requisitos antes de confirmar ventas (8.2.3)')
    qms_complaint_days = fields.Integer('Plazo de respuesta de peticiones, quejas y reclamos (días hábiles)',
                                        default=15)
    qms_suggestion_days = fields.Integer('Plazo de respuesta de sugerencias (días hábiles)', default=30)
    qms_satisfaction_survey_id = fields.Many2one('survey.survey', 'Encuesta de satisfacción del cliente')
    qms_pnc_recurrence_days = fields.Integer('Ventana para producto no conforme recurrente (días)', default=90)
    qms_pnc_recurrence_count = fields.Integer('N.º de PNC del mismo producto que lo hacen recurrente', default=3)
    qms_calibration_notice_days = fields.Integer('Avisar calibraciones con (días) de anticipación', default=30)
