import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    webflor_product_code = fields.Char(
        string='Id Producto WebFlor',
        help='Identificador del producto en el catálogo de WebFlor. '
             'Relaciona el producto de WebFlor con su homólogo en Odoo, '
             'facilitando la integración y sincronización de información.',
    )
    webflor_referente = fields.Char(
        string='Referente',
        help='Clasificación o agrupación de la línea según la categoría del '
             'producto, utilizada para análisis, reportería e integración.',
    )

    # --- Distribución analítica cargada desde la plantilla WebFlor ---
    # La plantilla envía la columna "Distribución analítica" con el CÓDIGO de
    # la cuenta ({"1004": 100.0}); Odoo espera el ID interno. Durante una
    # importación se traducen los códigos a IDs.

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('import_file'):
            Order = self.env['sale.order']
            for vals in vals_list:
                if vals.get('analytic_distribution'):
                    order = Order.browse(vals.get('order_id'))
                    company = (
                        self.env['res.company'].browse(vals['company_id']) if vals.get('company_id')
                        else order.company_id or self.env.company
                    )
                    vals['analytic_distribution'] = self.env['account.analytic.account'] \
                        ._webflor_map_distribution_codes(vals['analytic_distribution'], company)
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('import_file') and vals.get('analytic_distribution'):
            Analytic = self.env['account.analytic.account']
            companies = self.company_id or self.env.company
            if len(companies) > 1:
                for company in companies:
                    lines = self.filtered(lambda l: l.company_id == company)
                    lines.write(dict(vals, analytic_distribution=Analytic._webflor_map_distribution_codes(
                        vals['analytic_distribution'], company)))
                return True
            vals = dict(vals, analytic_distribution=Analytic._webflor_map_distribution_codes(
                vals['analytic_distribution'], companies))
        return super().write(vals)

    @api.model
    def _webflor_fix_analytic_codes(self):
        """Corrige pedidos ya cargados desde WebFlor cuya distribución analítica
        quedó con códigos de cuenta en vez de IDs. Solo toca claves que no son un
        ID de cuenta existente pero sí el código de una cuenta única de la
        compañía. Aplica lo mismo a las líneas de factura generadas desde esas
        líneas de venta. Es idempotente: se ejecuta en cada actualización del módulo.
        """
        Analytic = self.env['account.analytic.account']
        self.env.cr.execute(
            "SELECT id FROM sale_order_line WHERE analytic_distribution IS NOT NULL"
        )
        lines = self.sudo().browse([r[0] for r in self.env.cr.fetchall()])
        fixed_sol = fixed_aml = 0
        for line in lines:
            old = line.analytic_distribution
            new = Analytic._webflor_map_distribution_codes(old, line.company_id, only_missing_ids=True)
            if new == old:
                continue
            line.with_context(skip_analytic_sync=True).write({'analytic_distribution': new})
            fixed_sol += 1
            for aml in line.invoice_lines.filtered(lambda l: l.analytic_distribution == old):
                try:
                    with self.env.cr.savepoint():
                        aml.write({'analytic_distribution': new})
                    fixed_aml += 1
                except Exception as e:  # noqa: BLE001 - p. ej. fecha de bloqueo
                    _logger.warning(
                        "WebFlor: no se pudo corregir la analítica de la línea de factura %s (%s): %s",
                        aml.id, aml.move_id.display_name, e,
                    )
        if fixed_sol:
            _logger.info(
                "WebFlor: distribución analítica corregida en %s líneas de venta y %s líneas de factura.",
                fixed_sol, fixed_aml,
            )
        return True
