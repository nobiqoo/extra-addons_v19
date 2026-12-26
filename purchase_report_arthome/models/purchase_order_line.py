# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import formatLang


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    is_subcontracted = fields.Boolean(
        string='Is Subcontracted',
        compute='_compute_is_subcontracted',
        help='The product has a subcontracting bill of materials for the vendor of the order.',
    )
    width = fields.Float(string='Width', digits='Production Measure', help='Final width of the product, in meters.')
    height = fields.Float(string='Height', digits='Production Measure', help='Final height of the product, in meters.')
    final_measure = fields.Char(string='Final Measure', compute='_compute_final_measure', store=True)
    area = fields.Float(string='Area', digits='Product Unit', compute='_compute_area', store=True, help='Width x Height, in square meters.')

    @api.depends('product_id', 'display_type', 'order_id.partner_id', 'order_id.company_id')
    def _compute_is_subcontracted(self):
        """Marca las líneas cuyo producto tiene LdM de subcontratación para el proveedor de la orden."""
        bom_by_line = self._get_subcontract_bom_by_line()
        for line in self:
            line.is_subcontracted = bool(bom_by_line.get(line))

    @api.depends('width', 'height')
    def _compute_final_measure(self):
        """Arma la medida final con el formato Ancho x Alto."""
        for line in self:
            line.final_measure = line._get_final_measure()

    @api.depends('width', 'height')
    def _compute_area(self):
        """Calcula el área como Ancho por Alto."""
        for line in self:
            line.area = line.width * line.height

    def _get_final_measure(self):
        """Devuelve Ancho x Alto formateado en el idioma del entorno."""
        self.ensure_one()
        if not self.width and not self.height:
            return False
        digits = self.env['decimal.precision'].precision_get('Production Measure')
        return '%s x %s' % (
            formatLang(self.env, self.width, digits=digits),
            formatLang(self.env, self.height, digits=digits),
        )

    def _get_subcontract_bom_by_line(self):
        """Busca en bloque la LdM de subcontratación de cada línea según el proveedor y la compañía de su orden."""
        bom_by_line = {}
        product_lines = self.filtered(lambda line: line.product_id and not line.display_type and line.order_id.partner_id)
        groups = product_lines.grouped(lambda line: (line.order_id.partner_id, line.order_id.company_id))
        for (partner, company), lines in groups.items():
            # Mismo dominio que mrp.bom._bom_subcontract_find, pero con todos los productos en una sola búsqueda
            domain = self.env['mrp.bom']._bom_find_domain(lines.product_id, company_id=company.id, bom_type='subcontract')
            domain &= Domain('subcontractor_ids', 'parent_of', partner.ids)
            boms = self.env['mrp.bom'].sudo().search(domain, order='sequence, product_id, id')
            # Misma prioridad que mrp.bom._bom_find: primera LdM por variante o por plantilla según la secuencia
            bom_by_product = {}
            bom_by_template = {}
            for bom in boms:
                if bom.product_id:
                    if bom.product_id.product_tmpl_id not in bom_by_template and bom.product_id not in bom_by_product:
                        bom_by_product[bom.product_id] = bom
                elif bom.product_tmpl_id not in bom_by_template:
                    bom_by_template[bom.product_tmpl_id] = bom
            for line in lines:
                bom = bom_by_product.get(line.product_id) or bom_by_template.get(line.product_id.product_tmpl_id)
                if bom:
                    bom_by_line[line] = bom
        return bom_by_line
