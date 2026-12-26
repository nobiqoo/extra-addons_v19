# -*- coding: utf-8 -*-
from odoo import fields, models

Z_VERSIONS = [
    ('z2', "Z'' (empresas privadas, no solo manufactureras)"),
    ('z2_em', "Z'' mercados emergentes (Z'' + 3,25)"),
    ('z1', "Z' (manufactureras privadas)"),
    ('z0', "Z original (empresas que cotizan en bolsa)"),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Financial assumptions
    gf_discount_rate = fields.Float(string='Tasa de descuento de inversiones (%)', default=15.0,
                                    help='Tasa k con la que se descuentan los flujos al evaluar inversiones (VPN).')
    gf_equity_cost = fields.Float(string='Rentabilidad esperada por los socios (%)', default=18.0,
                                  help='Costo del patrimonio (Ke) usado en el WACC y el EVA.')
    gf_tax_rate = fields.Float(string='Tarifa de impuesto de renta (%)', default=35.0)
    gf_min_cash = fields.Monetary(string='Caja mínima', currency_field='currency_id',
                                  help='Saldo de caja por debajo del cual el flujo de caja y las inversiones generan alerta.')
    gf_ebitda_multiple = fields.Float(string='Múltiplo de EBITDA', default=6.0,
                                      help='Múltiplo para estimar el valor de la empresa: EBITDA 12 meses × múltiplo − deuda neta.')
    gf_credit_sales_pct = fields.Float(string='Ventas a crédito (%)', default=100.0,
                                       help='Parte de las ventas que se venden a crédito; se usa en los días de cartera.')
    gf_share_price = fields.Float(string='Precio por acción',
                                  help='Solo para empresas en bolsa: habilita el indicador PER.')
    gf_share_count = fields.Float(string='Número de acciones')
    gf_z_version = fields.Selection(Z_VERSIONS, string='Versión del Z-Score', default='z2', required=True)
    gf_excluded_journal_ids = fields.Many2many(
        'account.journal', 'gf_company_excluded_journal_rel', 'company_id', 'journal_id',
        string='Diarios excluidos',
        help='Diarios que no entran al análisis, por ejemplo el de cierre anual de resultados.')

    # Health score weights
    gf_weight_liquidity = fields.Float(string='Peso liquidez (%)', default=25.0)
    gf_weight_profitability = fields.Float(string='Peso rentabilidad (%)', default=25.0)
    gf_weight_debt = fields.Float(string='Peso endeudamiento (%)', default=20.0)
    gf_weight_management = fields.Float(string='Peso gestión (%)', default=15.0)
    gf_weight_risk = fields.Float(string='Peso riesgo Z-Score (%)', default=15.0)

    # Cash flow
    gf_payroll_cash_factor = fields.Float(
        string='Parte del gasto de personal que se paga en el mes (%)', default=70.0,
        help='El resto son prestaciones y aportes que se pagan en sus fechas (primas, cesantías).')
    gf_payroll_frequency = fields.Selection([('monthly', 'Mensual'), ('biweekly', 'Quincenal')],
                                            string='Pago de nómina', default='biweekly', required=True)
    gf_uncollectible_days = fields.Integer(
        string='Cartera dudosa (días de mora)', default=180,
        help='La cartera con más días de mora que estos no se proyecta como cobro.')

    # Inventory and TRM
    gf_budget_trm = fields.Float(string='TRM presupuestada')
    gf_landed_cost_pct = fields.Float(
        string='Costos en destino de importación (%)', default=12.0,
        help='Fletes, aranceles y nacionalización sobre el valor en dólares, para el costo de reposición.')
    gf_import_cost_share = fields.Float(
        string='Parte del costo de ventas en dólares (%)', default=0.0,
        help='Se usa en los escenarios de TRM para recalcular el costo.')
    gf_target_margin = fields.Float(string='Margen bruto objetivo (%)', default=35.0)
    gf_slow_moving_days = fields.Integer(string='Días sin movimiento para lento movimiento', default=120)
    gf_high_coverage_days = fields.Integer(string='Cobertura alta (días)', default=180)
    gf_review_days = fields.Integer(string='Período de revisión de compras (días)', default=30)
    gf_service_level_z = fields.Float(string='Factor de nivel de servicio (z)', default=1.65,
                                      help='1,65 equivale a un nivel de servicio del 95 %.')

    # Alerts
    gf_alert_user_ids = fields.Many2many(
        'res.users', 'gf_company_alert_user_rel', 'company_id', 'user_id',
        string='Destinatarios de alertas y resumen semanal')
    gf_alert_on_attention = fields.Boolean(string='Alertar también en zona de atención')
    gf_anomaly_pct = fields.Float(
        string='Desviación para alerta de anomalía (%)', default=30.0,
        help='Un rubro que se aparta de su promedio de 12 meses o del presupuesto más que este porcentaje genera alerta.')
    gf_weekly_summary = fields.Boolean(string='Enviar resumen semanal', default=True)

    # AI cost control
    gf_ai_limit_company = fields.Integer(string='Preguntas al mes por compañía', default=1000,
                                         help='0 = sin límite.')
    gf_ai_limit_user = fields.Integer(string='Preguntas al mes por usuario', default=200, help='0 = sin límite.')

    gf_cube_last_build = fields.Datetime(string='Última actualización del cubo', readonly=True)
