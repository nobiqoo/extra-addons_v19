# -*- coding: utf-8 -*-
"""Preparación y respuesta ante emergencias ambientales (ISO 14001:2015, 8.2)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class EmsEmergencyScenario(models.Model):
    _name = 'ems.emergency.scenario'
    _description = 'Escenario de emergencia ambiental'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Escenario', required=True, help='Ej.: derrame de combustible, fuga de sustancia química, '
                                                         'incendio con emisiones, rotura de tanque.')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    location_id = fields.Many2one('safety.location', 'Sede / área', check_company=True)
    aspect_ids = fields.Many2many('ems.aspect', string='Aspectos en condición de emergencia',
                                  domain=[('condition', '=', 'emergency')])
    potential_impacts = fields.Text('Impactos ambientales potenciales')
    response_plan = fields.Html('Plan de respuesta (contención, mitigación, comunicación)')
    resources = fields.Text('Recursos y equipos (kit antiderrames, barreras, etc.)')
    responsible_id = fields.Many2one('res.users', 'Responsable')
    external_contacts = fields.Text('Contactos externos (autoridad ambiental, bomberos, gestor)')
    drill_ids = fields.Many2many('emergency.dispatch', string='Simulacros o emergencias reales')
    last_test_date = fields.Date('Última prueba del plan', tracking=True)
    test_frequency_months = fields.Integer('Probar cada (meses)', default=12)
    next_test_date = fields.Date('Próxima prueba', compute='_compute_next_test', store=True)
    lessons_learned = fields.Text('Lecciones aprendidas y cambios al plan')

    @api.depends('last_test_date', 'test_frequency_months')
    def _compute_next_test(self):
        for rec in self:
            rec.next_test_date = rec.last_test_date and rec.last_test_date + relativedelta(
                months=rec.test_frequency_months or 12)

    def action_register_test(self):
        for rec in self:
            if not rec.lessons_learned:
                raise UserError(_('Registre las lecciones aprendidas de la prueba de "%s".', rec.name))
        self.write({'last_test_date': fields.Date.context_today(self)})

    @api.model
    def _cron_test_reminder(self):
        limit = fields.Date.context_today(self) + relativedelta(days=30)
        for rec in self.search(['|', ('next_test_date', '=', False), ('next_test_date', '<=', limit)]):
            summary = _('Probar plan de emergencia ambiental')
            user = rec.responsible_id or rec.company_id.ems_manager_id
            if user and not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', summary=summary,
                                      date_deadline=rec.next_test_date or fields.Date.context_today(rec),
                                      user_id=user.id)
