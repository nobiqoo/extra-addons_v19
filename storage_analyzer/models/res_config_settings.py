# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'
    
    # Se guarda en el parámetro storage_analyzer.storage_limit_mb (MB = GB * 1024)
    storage_limit_gb = fields.Float(
        string='Límite de Almacenamiento (GB)',
        help='Límite de almacenamiento contratado en GB. 0 = Sin límite.',
    )
    threshold_warning = fields.Float(
        string='Umbral de Advertencia (%)',
        config_parameter='storage_analyzer.threshold_warning',
        default=70.0,
        help='Porcentaje del límite para lanzar advertencias.',
    )
    threshold_critical = fields.Float(
        string='Umbral Crítico (%)',
        config_parameter='storage_analyzer.threshold_critical',
        default=85.0,
        help='Porcentaje del límite para lanzar alertas críticas.',
    )
    retention_days = fields.Integer(
        string='Días de detalle completo',
        config_parameter='storage_analyzer.retention_days',
        default=30,
        help='Días de detalle completo (tablas y adjuntos por modelo); luego se conserva un análisis por mes',
    )
    # Booleanos con default True: se guardan a mano como 'True'/'False', porque
    # config_parameter borra el parámetro al desmarcar y volvería a mostrarse activo.
    enable_auto_analysis = fields.Boolean(
        string='Análisis Automático Diario',
        default=True,
    )
    enable_alert_email = fields.Boolean(
        string='Enviar correo de alerta',
        default=True,
    )
    alert_email_recipient_ids = fields.Many2many(
        'res.partner',
        string='Destinatarios de alertas',
        help='Contactos que recibirán los correos de alerta de almacenamiento. '
             'Si no se selecciona ninguno, se notificará a los administradores.',
    )
    
    @api.constrains('threshold_warning', 'threshold_critical')
    def _check_thresholds(self):
        for settings in self:
            if settings.threshold_warning >= settings.threshold_critical:
                raise ValidationError(
                    'El umbral de advertencia debe ser menor que el umbral crítico.'
                )
    
    def action_run_storage_analysis(self):
        """Ejecuta un análisis manual desde configuración."""
        analysis = self.env['storage.analysis'].create({
            'analysis_date': fields.Datetime.now(),
        })
        analysis.run_analysis()
        
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'storage.analysis',
            'res_id': analysis.id,
            'view_mode': 'form',
            'target': 'current',
        }
    
    def get_values(self):
        res = super().get_values()
        params = self.env['ir.config_parameter'].sudo()
        recipients = params.get_param('storage_analyzer.alert_email_recipient_ids', '')
        if recipients:
            ids = [int(x) for x in recipients.split(',') if x.strip().isdigit()]
        else:
            ids = []
        res.update({
            'alert_email_recipient_ids': [(6, 0, ids)],
            'storage_limit_gb': float(params.get_param('storage_analyzer.storage_limit_mb', 0) or 0) / 1024.0,
            'enable_auto_analysis': params.get_param('storage_analyzer.enable_auto_analysis', 'True') == 'True',
            'enable_alert_email': params.get_param('storage_analyzer.enable_alert_email', 'True') == 'True',
        })
        return res

    def set_values(self):
        super().set_values()
        params = self.env['ir.config_parameter'].sudo()
        ids = self.alert_email_recipient_ids.ids
        params.set_param('storage_analyzer.alert_email_recipient_ids', ','.join(map(str, ids)) if ids else '')
        params.set_param(
            'storage_analyzer.storage_limit_mb',
            repr(self.storage_limit_gb * 1024.0) if self.storage_limit_gb else False)
        params.set_param('storage_analyzer.enable_auto_analysis', str(bool(self.enable_auto_analysis)))
        params.set_param('storage_analyzer.enable_alert_email', str(bool(self.enable_alert_email)))
