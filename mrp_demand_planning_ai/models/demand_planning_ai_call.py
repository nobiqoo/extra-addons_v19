# -*- coding: utf-8 -*-
from odoo import api, fields, models


class DemandPlanningAiCall(models.Model):
    """One call to the agent: what it was for, who launched it and what it cost."""
    _name = 'demand.planning.ai.call'
    _description = 'Llamada al agente de planeación'
    _order = 'create_date desc, id desc'

    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True)
    user_id = fields.Many2one('res.users', 'Usuario', required=True, default=lambda self: self.env.user)
    purpose = fields.Selection([('peak', 'Investigar pico'), ('explain', 'Explicar pronóstico')], 'Para',
                               required=True)
    peak_id = fields.Many2one('demand.planning.peak', 'Pico', ondelete='set null', index='btree_not_null')
    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', ondelete='set null')
    llm_model = fields.Char('Modelo de IA')
    input_tokens = fields.Integer('Tokens de entrada')
    cached_tokens = fields.Integer('Tokens en caché')
    output_tokens = fields.Integer('Tokens de salida')
    outcome = fields.Selection([('ok', 'Correcto'), ('error', 'Error')], 'Resultado', default='ok')
    error = fields.Text('Error')

    @api.model
    def _run_agent(self, company, purpose, prompt, context_message, peak=None, item=None, html=False):
        """Call the agent of the company with the permissions of the current user and log the cost."""
        company._dp_ai_check_budget()
        collector = {}
        context = dict(self.env.context, ai_usage_collector=collector,
                       dp_ai_peak_id=peak.id if peak else False)
        agent = company._dp_ai_agent().with_company(company).with_context(context)
        vals = {'company_id': company.id, 'purpose': purpose, 'peak_id': peak.id if peak else False,
                'item_id': item.id if item else (peak.item_id.id if peak else False),
                'llm_model': agent.sudo().llm_model}
        try:
            responses = agent.get_direct_response(prompt, context_message=context_message, enable_html_response=html)
        except Exception as e:
            # Logged in its own transaction so the failure stays recorded after the rollback
            with self.env.registry.cursor() as cr:
                self.with_env(self.env(cr=cr)).sudo().create(dict(vals, **self._usage(collector), outcome='error',
                                                                  error=str(e)))
            raise
        self.sudo().create(dict(vals, **self._usage(collector)))
        return responses

    @api.model
    def _usage(self, collector):
        vals = {'input_tokens': collector.get('input_tokens', 0), 'cached_tokens': collector.get('cached_tokens', 0),
                'output_tokens': collector.get('output_tokens', 0)}
        if collector.get('model'):
            vals['llm_model'] = collector['model']
        return vals

    @api.model
    def _tokens_since(self, company, date):
        result = self._read_group([('company_id', '=', company.id), ('create_date', '>=', date)], [],
                                  ['input_tokens:sum', 'output_tokens:sum'])
        return int(sum(value or 0 for value in result[0]))
