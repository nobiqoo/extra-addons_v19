# -*- coding: utf-8 -*-

from odoo import models, fields, api
from odoo.tools.sql import column_exists, create_column

HOUR_TYPE_SELECTION = [
    ('billable', 'Facturable'),
    ('support', 'Soporte'),
    ('presales', 'Preventa'),
    ('internal', 'Interno'),
    ('training', 'Capacitación'),
]


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    hour_type = fields.Selection(
        selection=HOUR_TYPE_SELECTION,
        string='Tipo de hora',
        compute='_compute_hour_type',
        store=True,
        readonly=False,
        help='Por defecto: Soporte si la hora es de un ticket; el tipo del proyecto si está configurado; '
             'Facturable si el proyecto tiene cliente; si no, Interno.',
    )

    def _auto_init(self):
        # Clasifica las horas existentes con SQL para no recalcularlas una a una al instalar
        if not column_exists(self.env.cr, 'account_analytic_line', 'hour_type'):
            create_column(self.env.cr, 'account_analytic_line', 'hour_type', 'varchar')
            ticket = "WHEN l.helpdesk_ticket_id IS NOT NULL THEN 'support'" if column_exists(
                self.env.cr, 'account_analytic_line', 'helpdesk_ticket_id') else ''
            self.env.cr.execute("""
                UPDATE account_analytic_line l
                   SET hour_type = CASE %s
                                        WHEN p.partner_id IS NOT NULL THEN 'billable'
                                        ELSE 'internal'
                                   END
                  FROM project_project p
                 WHERE l.project_id = p.id
            """ % ticket)
        return super()._auto_init()

    @api.depends('project_id', 'helpdesk_ticket_id')
    def _compute_hour_type(self):
        for line in self:
            if not line.project_id:
                line.hour_type = False
            elif line.helpdesk_ticket_id:
                line.hour_type = 'support'
            elif line.project_id.default_hour_type:
                line.hour_type = line.project_id.default_hour_type
            else:
                line.hour_type = 'billable' if line.project_id.partner_id else 'internal'
