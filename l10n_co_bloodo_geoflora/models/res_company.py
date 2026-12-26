# -*- coding: utf-8 -*-
from odoo import models, fields


class ResCompany(models.Model):
    _inherit = 'res.company'

    rg_group_invoice_lines = fields.Boolean(
        string='Agrupar detalle por categoría y valor unitario',
        help='En la representación gráfica de la factura agrupa las líneas por '
             'categoría de producto y, dentro de cada una, por valor unitario. '
             'Solo cambia el PDF: el XML reportado a la DIAN no se modifica.')
    rg_group_by = fields.Selection(
        selection=[('category', 'Categoría'), ('attribute', 'Atributo')],
        string='Criterio de agrupación',
        default='category',
        help='Categoría: agrupa por la categoría del producto (nombre en factura). '
             'Atributo: agrupa por el valor del atributo indicado en la variante '
             'facturada; las líneas sin ese atributo se muestran de forma individual.')
    rg_group_attribute_id = fields.Many2one(
        'product.attribute',
        string='Atributo de agrupación',
        help='Atributo de producto por cuyo valor se agrupan las líneas (p. ej. GENERACION).')
    rg_fix_escaped_html = fields.Boolean(
        string='Corregir textos con HTML escapado',
        help='Si la resolución, las notas del diario o la información tributaria '
             'quedaron guardadas con las etiquetas HTML como texto (p. ej. '
             'se ve "<div>" en el PDF), la representación gráfica las interpreta para '
             'mostrar el texto con su formato original.')
    rg_hide_webflor_info = fields.Boolean(
        string='Ocultar Información WebFlor',
        help='Oculta en la representación gráfica la tabla de Información WebFlor. '
             'La tabla de logística se sigue mostrando.')
    ei_fiscal_respo_en = fields.Char(
        string='Responsabilidad fiscal (inglés)',
        help='Texto de responsabilidad fiscal del encabezado para clientes de '
             'habla inglesa. Si está vacío se usa el texto en español.')
    tributary_information_en = fields.Html(
        string='Información tributaria (inglés)',
        help='Información tributaria de la representación gráfica para clientes '
             'de habla inglesa. Si está vacía se usa el texto en español.')
