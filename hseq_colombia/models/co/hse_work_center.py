# -*- coding: utf-8 -*-
from odoo import api, fields, models

RISK_CLASS = [('1', 'I'), ('2', 'II'), ('3', 'III'), ('4', 'IV'), ('5', 'V')]


class HseWorkCenter(models.Model):
    _name = 'hse.work.center'
    _description = 'Centro de trabajo'
    _order = 'company_id, name'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True)
    code = fields.Char('Código ante la ARL')
    active = fields.Boolean(default=True, string='Activo')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', 'Dirección')
    risk_class = fields.Selection(RISK_CLASS, 'Clase de riesgo', required=True, default='1')
    economic_activity_code = fields.Char('Actividad económica (Decreto 768 de 2022)')
    arl_id = fields.Many2one('res.partner', 'ARL', domain=[('hse_is_arl', '=', True)])
    employee_ids = fields.One2many('hr.employee', 'hse_work_center_id', 'Trabajadores')
    employee_count = fields.Integer('N.º de trabajadores', compute='_compute_employee_count')

    @api.depends('employee_ids')
    def _compute_employee_count(self):
        for rec in self:
            rec.employee_count = len(rec.employee_ids)

    @api.depends('name', 'risk_class')
    def _compute_display_name(self):
        labels = dict(RISK_CLASS)
        for rec in self:
            rec.display_name = '%s (riesgo %s)' % (rec.name, labels.get(rec.risk_class, '')) if rec.name else ''


class SafetyLocation(models.Model):
    _inherit = 'safety.location'

    hse_work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True,
                                         help='Si se deja vacío, se toma el de la ubicación superior.')

    def _hse_effective_work_center(self):
        self.ensure_one()
        location = self
        while location:
            if location.hse_work_center_id:
                return location.hse_work_center_id
            location = location.parent_id
        return self.env['hse.work.center']
