# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    dp_ai_enabled = fields.Boolean('Agente de planeación activo')
    dp_ai_auto_investigate = fields.Boolean(
        'Investigar picos automáticamente', default=True,
        help='El cron investiga los picos nuevos de los periodos recientes y los pedidos no recurrentes.')
    dp_ai_agent_id = fields.Many2one(
        'ai.agent', 'Agente de planeación',
        default=lambda self: self.env.ref('mrp_demand_planning_ai.ai_agent_demand_planning', raise_if_not_found=False))
    dp_ai_user_id = fields.Many2one(
        'res.users', 'Usuario del agente automático', domain=[('share', '=', False)],
        help='El cron ejecuta el agente con los permisos de este usuario, que debe ser planificador.')
    dp_ai_monthly_token_cap = fields.Integer(
        'Tope mensual de tokens', default=3000000,
        help='Al alcanzarlo, el agente no se ejecuta hasta el mes siguiente. Cero: sin tope.')
    dp_ai_escalation_days = fields.Integer(
        'Escalar alertas sin atender (días)', default=3,
        help='Si un pico investigado sigue sin decisión, se avisa a los administradores de planeación.')
    dp_ai_batch_size = fields.Integer('Picos por ejecución del cron', default=20)
    dp_ai_tokens_this_month = fields.Integer('Tokens usados este mes', compute='_compute_dp_ai_usage')
    dp_ai_acceptance_rate = fields.Float(
        'Aceptación de propuestas (%)', compute='_compute_dp_ai_usage',
        help='Picos decididos en los que el planificador escogió el tratamiento que propuso el agente.')

    def _compute_dp_ai_usage(self):
        Call = self.env['demand.planning.ai.call'].sudo()
        Peak = self.env['demand.planning.peak'].sudo()
        month_start = fields.Date.context_today(self).replace(day=1)
        for company in self:
            company.dp_ai_tokens_this_month = Call._tokens_since(company, month_start)
            decided = Peak.search([('company_id', '=', company.id), ('ai_state', '=', 'done'),
                                   ('state', '!=', 'pending')])
            agreed = decided.filtered('ai_agreed')
            company.dp_ai_acceptance_rate = len(agreed) / len(decided) * 100 if decided else 0.0

    def _dp_ai_set_default_agent(self):
        """At install: the agent did not exist yet when the column got its default."""
        agent = self.env.ref('mrp_demand_planning_ai.ai_agent_demand_planning', raise_if_not_found=False)
        if agent:
            self.sudo().search([('dp_ai_agent_id', '=', False)]).dp_ai_agent_id = agent

    def _dp_ai_agent(self):
        # Companies that existed before the install got no default: the agent was not loaded yet
        return self.dp_ai_agent_id or self.env.ref('mrp_demand_planning_ai.ai_agent_demand_planning',
                                                   raise_if_not_found=False)

    def _dp_ai_check_budget(self):
        """Raise if the agent is off or the monthly cap is reached."""
        from odoo.exceptions import UserError  # noqa: PLC0415
        self.ensure_one()
        if not self.dp_ai_enabled:
            raise UserError(self.env._('El agente de planeación está apagado para %s (Ajustes de Fabricación).', self.name))
        if not self._dp_ai_agent():
            raise UserError(self.env._('Configure el agente de planeación en los Ajustes de Fabricación.'))
        if self.dp_ai_monthly_token_cap and self.dp_ai_tokens_this_month >= self.dp_ai_monthly_token_cap:
            raise UserError(self.env._('El agente alcanzó el tope mensual de %s tokens.', self.dp_ai_monthly_token_cap))
