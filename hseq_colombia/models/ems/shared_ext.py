# -*- coding: utf-8 -*-
"""Extensiones del motor transversal HSEQ para el Sistema de Gestión Ambiental."""
from odoo import api, fields, models, _


class SafetyAction(models.Model):
    _inherit = 'safety.action'

    aspect_id = fields.Many2one('ems.aspect', 'Aspecto ambiental', ondelete='set null', index=True)
    monitoring_id = fields.Many2one('ems.monitoring', 'Monitoreo ambiental', ondelete='set null', index=True)

    def _origin_fields(self):
        return super()._origin_fields() + ['aspect_id', 'monitoring_id']

    @api.model
    def _system_from_origin(self, vals):
        if vals.get('aspect_id') or vals.get('monitoring_id'):
            return 'environment'
        return super()._system_from_origin(vals)


class RiskAssessment(models.Model):
    _inherit = 'risk.assessment'

    aspect_id = fields.Many2one('ems.aspect', 'Aspecto ambiental', ondelete='set null', index=True)


class HsePolicy(models.Model):
    _inherit = 'hse.policy'

    policy_type = fields.Selection(selection_add=[('environment', 'Política ambiental')],
                                   ondelete={'environment': 'set default'})

    @api.depends('policy_type')
    def _compute_system(self):
        super()._compute_system()
        for rec in self.filtered(lambda r: r.policy_type == 'environment'):
            rec.management_system = 'environment'


class SafetyCompliance(models.Model):
    _inherit = 'safety.compliance'

    regulation_category = fields.Selection(related='regulation_id.category', store=True, string='Categoría')


class SafetyDashboardChart(models.Model):
    _inherit = 'safety.dashboard.chart'

    @api.model
    def _allowed_models(self):
        return super()._allowed_models() + [
            ('ems.aspect', _('Aspectos ambientales')),
            ('ems.waste.record', _('Residuos')),
            ('ems.consumption', _('Consumo de recursos')),
            ('ems.monitoring', _('Monitoreos ambientales')),
        ]


class HseManagementReview(models.Model):
    _inherit = 'hse.management.review'

    ems_significant_aspects = fields.Integer('Aspectos ambientales significativos', compute='_compute_ems_inputs')
    ems_compliance_rate = fields.Float('% de obligaciones ambientales cumplidas', compute='_compute_ems_inputs')
    ems_monitoring_noncompliant = fields.Integer('Monitoreos fuera de límite del año', compute='_compute_ems_inputs')
    ems_respel_kg = fields.Float('RESPEL generados en el año (kg)', compute='_compute_ems_inputs')
    ems_open_action_count = fields.Integer('Acciones ambientales abiertas', compute='_compute_ems_inputs')
    ems_objective_rate = fields.Float('% de objetivos ambientales en meta', compute='_compute_ems_inputs')

    def _compute_ems_inputs(self):
        for rec in self:
            company = [('company_id', '=', rec.company_id.id)]
            year_from, year_to = '%s-01-01' % rec.year, '%s-12-31' % rec.year
            rec.ems_significant_aspects = self.env['ems.aspect'].sudo().search_count(company + [('significant', '=', True)])
            evaluations = self.env['safety.compliance'].sudo().search(company + [
                ('regulation_category', '=', 'environment'), ('date', '>=', year_from), ('date', '<=', year_to),
                ('compliance_status', '!=', 'not_applicable')])
            rec.ems_compliance_rate = (len(evaluations.filtered(lambda e: e.compliance_status == 'compliant'))
                                       / len(evaluations) * 100 if evaluations else 0.0)
            rec.ems_monitoring_noncompliant = self.env['ems.monitoring'].sudo().search_count(company + [
                ('date', '>=', year_from), ('date', '<=', year_to), ('noncompliant_count', '>', 0)])
            data = self.env['ems.waste.record'].sudo()._read_group(company + [
                ('hazardous', '=', True), ('date', '>=', year_from), ('date', '<=', year_to)], [], ['quantity_kg:sum'])
            rec.ems_respel_kg = data[0][0] or 0.0
            rec.ems_open_action_count = self.env['safety.action'].sudo().search_count(company + [
                ('management_system', 'in', ('environment', 'integrated')), ('state', 'in', ('draft', 'in_progress'))])
            objectives = self.env['hse.objective'].sudo().search(company + [
                ('year', '=', rec.year), ('management_system', 'in', ('environment', 'integrated'))])
            rec.ems_objective_rate = (len(objectives.filtered('achieved')) / len(objectives) * 100
                                      if objectives else 0.0)
