# -*- coding: utf-8 -*-
"""Seguimiento y medición ambiental (ISO 14001:2015, 9.1.1): emisiones, vertimientos, ruido, calidad del aire."""
from odoo import api, fields, models, _


class EmsMonitoring(models.Model):
    _name = 'ems.monitoring'
    _description = 'Monitoreo ambiental'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Punto o fuente monitoreada', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    monitoring_type = fields.Selection([
        ('emissions', 'Emisiones atmosféricas (fuente fija)'), ('air', 'Calidad del aire'),
        ('discharge', 'Vertimientos'), ('noise', 'Ruido ambiental / emisión de ruido'),
        ('soil', 'Suelo'), ('groundwater', 'Agua subterránea'), ('other', 'Otro'),
    ], 'Tipo', required=True)
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    location_id = fields.Many2one('safety.location', 'Sede', check_company=True)
    aspect_id = fields.Many2one('ems.aspect', 'Aspecto ambiental', check_company=True)
    laboratory_id = fields.Many2one('res.partner', 'Laboratorio')
    accredited = fields.Boolean('Laboratorio acreditado por el IDEAM')
    equipment_id = fields.Many2one('qms.metrology.equipment', 'Equipo propio usado', check_company=True)
    regulation_id = fields.Many2one('safety.regulation', 'Norma de referencia', domain=[('category', '=', 'environment')])
    line_ids = fields.One2many('ems.monitoring.line', 'monitoring_id', 'Parámetros', copy=True)
    report = fields.Binary('Informe', attachment=True)
    report_name = fields.Char('Nombre del informe')
    next_date = fields.Date('Próximo monitoreo')
    compliant = fields.Boolean('Cumple', compute='_compute_compliant', store=True)
    noncompliant_count = fields.Integer('Parámetros fuera de límite', compute='_compute_compliant', store=True)
    action_ids = fields.One2many('safety.action', 'monitoring_id', 'Acciones')

    @api.depends('line_ids.compliant')
    def _compute_compliant(self):
        for rec in self:
            bad = rec.line_ids.filtered(lambda l: not l.compliant)
            rec.noncompliant_count = len(bad)
            rec.compliant = bool(rec.line_ids) and not bad

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.mapped('equipment_id').check_usable()
        return records

    def write(self, vals):
        res = super().write(vals)
        if vals.get('equipment_id'):
            self.mapped('equipment_id').check_usable()
        return res

    def action_create_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'safety.action', 'view_mode': 'form',
            'context': {'default_monitoring_id': self.id, 'default_management_system': 'environment',
                        'default_action_type': 'corrective', 'default_aspect_id': self.aspect_id.id,
                        'default_name': _('Monitoreo fuera de límite: %s', self.name)},
        }

    @api.model
    def _cron_next_monitoring(self):
        today = fields.Date.context_today(self)
        for rec in self.search([('next_date', '!=', False), ('next_date', '<=', today)]):
            summary = _('Programar monitoreo ambiental')
            user = rec.company_id.ems_manager_id or rec.create_uid
            if not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', summary=summary, date_deadline=rec.next_date,
                                      user_id=user.id)


class EmsMonitoringLine(models.Model):
    _name = 'ems.monitoring.line'
    _description = 'Parámetro monitoreado'
    _order = 'monitoring_id, id'

    monitoring_id = fields.Many2one('ems.monitoring', required=True, ondelete='cascade', index=True)
    parameter = fields.Char('Parámetro', required=True, help='Ej.: DBO5, SST, pH, MP10, dB(A).')
    value = fields.Float('Resultado', digits=(16, 4))
    limit_min = fields.Float('Límite mínimo', digits=(16, 4))
    limit_max = fields.Float('Límite máximo', digits=(16, 4))
    unit = fields.Char('Unidad')
    compliant = fields.Boolean('Cumple', compute='_compute_compliant', store=True)

    @api.depends('value', 'limit_min', 'limit_max')
    def _compute_compliant(self):
        for rec in self:
            ok = True
            if rec.limit_max and rec.value > rec.limit_max:
                ok = False
            if rec.limit_min and rec.value < rec.limit_min:
                ok = False
            rec.compliant = ok
