# -*- coding: utf-8 -*-
import statistics

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from ..tools import forecast_engine


class DemandPlanningLeadtime(models.Model):
    """Real lead time measured from the receptions and the manufacturing orders."""
    _name = 'demand.planning.leadtime'
    _description = 'Lead time real'
    _order = 'alert desc, product_id, kind, partner_id'

    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True)
    kind = fields.Selection([('purchase', 'Compra'), ('manufacture', 'Fabricación')], 'Tipo', required=True)
    product_id = fields.Many2one('product.product', 'Producto', required=True, index=True, ondelete='cascade')
    categ_id = fields.Many2one(related='product_id.categ_id', store=True, string='Categoría')
    partner_id = fields.Many2one('res.partner', 'Proveedor', index=True, ondelete='cascade')
    count = fields.Integer('Mediciones')
    mean_days = fields.Float('Promedio (días)', digits=(16, 1))
    std_days = fields.Float('Desviación (días)', digits=(16, 1))
    min_days = fields.Float('Mínimo (días)', digits=(16, 1))
    max_days = fields.Float('Máximo (días)', digits=(16, 1))
    p80_days = fields.Float('Percentil 80 (días)', digits=(16, 1))
    p90_days = fields.Float('Percentil 90 (días)', digits=(16, 1))
    theoretical_days = fields.Float('Teórico (días)', digits=(16, 1),
                                    help='Plazo de la tarifa del proveedor o de la lista de materiales.')
    deviation_percent = fields.Float('Desviación frente al teórico (%)', digits=(16, 1))
    alert = fields.Boolean('Alerta', index=True,
                           help='El real se aleja del teórico más del porcentaje configurado en el perfil.')
    last_date = fields.Date('Última medición')
    samples = fields.Json('Mediciones (días)')

    _uniq = models.Constraint('UNIQUE(company_id, kind, product_id, partner_id)', 'Lead time duplicado.')

    @api.model
    def _measure_company(self, company, months=24, alert_percent=30.0):
        """Recompute the lead times of the company from the last months of operations."""
        date_from = fields.Datetime.now() - relativedelta(months=months)
        # Purchase: confirmation of the order until the first done reception of the line
        self.env.cr.execute("""
            SELECT pol.product_id, po.partner_id,
                   EXTRACT(EPOCH FROM (MIN(sm.date) - po.date_approve)) / 86400.0 AS days,
                   MIN(sm.date)::date
              FROM purchase_order_line pol
              JOIN purchase_order po ON po.id = pol.order_id
              JOIN stock_move sm ON sm.purchase_line_id = pol.id AND sm.state = 'done'
              JOIN stock_location dest ON dest.id = sm.location_dest_id
             WHERE po.company_id = %s AND po.date_approve >= %s AND dest.usage IN ('internal', 'transit')
             GROUP BY pol.id, pol.product_id, po.partner_id, po.date_approve
        """, [company.id, date_from])
        samples = {}
        for product_id, partner_id, days, date in self.env.cr.fetchall():
            entry = samples.setdefault(('purchase', product_id, partner_id), {'days': [], 'last': date})
            entry['days'].append(max(days or 0.0, 0.0))
            entry['last'] = max(entry['last'], date)
        # Manufacturing: start until end of the done orders
        self.env.cr.execute("""
            SELECT product_id, EXTRACT(EPOCH FROM (date_finished - date_start)) / 86400.0, date_finished::date
              FROM mrp_production
             WHERE company_id = %s AND state = 'done' AND date_finished >= %s AND date_start IS NOT NULL
        """, [company.id, date_from])
        for product_id, days, date in self.env.cr.fetchall():
            entry = samples.setdefault(('manufacture', product_id, None), {'days': [], 'last': date})
            entry['days'].append(max(days or 0.0, 0.0))
            entry['last'] = max(entry['last'], date)

        existing = {(lt.kind, lt.product_id.id, lt.partner_id.id or None): lt
                    for lt in self.search([('company_id', '=', company.id)])}
        products = self.env['product.product'].browse({key[1] for key in samples})
        vals_list = []
        for key, entry in samples.items():
            kind, product_id, partner_id = key
            product = products.browse(product_id).with_company(company)
            days = entry['days']
            theoretical = self._theoretical_days(product, kind, partner_id)
            mean = statistics.mean(days)
            deviation = (mean - theoretical) / theoretical * 100 if theoretical else 0.0
            vals = {
                'count': len(days),
                'mean_days': mean,
                'std_days': statistics.pstdev(days) if len(days) > 1 else 0.0,
                'min_days': min(days),
                'max_days': max(days),
                'p80_days': forecast_engine.percentile(days, 80),
                'p90_days': forecast_engine.percentile(days, 90),
                'theoretical_days': theoretical,
                'deviation_percent': deviation,
                'alert': bool(theoretical) and abs(deviation) > alert_percent,
                'last_date': entry['last'],
                'samples': [round(d, 2) for d in days[-50:]],
            }
            if key in existing:
                existing.pop(key).write(vals)
            else:
                vals_list.append(dict(vals, company_id=company.id, kind=kind, product_id=product_id,
                                      partner_id=partner_id))
        self.create(vals_list)
        return True

    @api.model
    def _theoretical_days(self, product, kind, partner_id=None):
        if kind == 'manufacture':
            bom = self.env['mrp.bom']._bom_find(product, company_id=product.env.company.id).get(product)
            return float((bom.produce_delay or 0) + (bom.days_to_prepare_mo or 0)) if bom else 0.0
        sellers = product.seller_ids.filtered(
            lambda s: (not partner_id or s.partner_id.id == partner_id)
            and (not s.product_id or s.product_id == product))
        if not sellers:
            return 0.0
        return float(min(sellers.mapped('delay')) + product.env.company.days_to_purchase)
