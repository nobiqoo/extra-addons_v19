from odoo import fields, models


class HrJob(models.Model):
    _inherit = 'hr.job'

    hseq_risk_class_id = fields.Many2one('hseq.risk.class', string='Clase de riesgo ARL')
    hseq_prohibited_for_minors = fields.Boolean(
        string='Prohibido para adolescentes',
        help='El cargo incluye actividades de la lista de trabajos prohibidos para '
             'adolescentes (Res. 1796 de 2018).')
