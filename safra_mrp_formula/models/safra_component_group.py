# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from .comun import ErrorFormula, normalizar

# Colores coordinados del portal: un grupo «por color» debería tenerlos todos.
COLORES_COORDINADOS = ('Blanco', 'Ivory', 'Café', 'Gris', 'Negro')


class SafraComponentGroup(models.Model):
    """Grupo de insumo: para cada valor de un atributo (p. ej. el color coordinado),
    el producto que se lleva. Reemplaza las búsquedas por color del MAESTRO
    MATERIALES. Admite dos formas: líneas de equivalencia (producto existente por
    valor) o una plantilla con variantes nativas."""
    _name = 'safra.component.group'
    _description = 'Grupo de insumo Safra'
    _inherit = ['mail.thread']
    _order = 'name'

    _name_uniq = models.Constraint('UNIQUE(name)', 'Ya existe un grupo de insumo con ese nombre.')

    name = fields.Char(string='Grupo', required=True, tracking=True,
                       help='Nombre con el que lo llaman las fórmulas: grupo(\'Perfil cuadrado\', color).')
    attribute = fields.Char(string='Atributo', default='Color coordinado', tracking=True,
                            help='Qué valor elige el producto (solo informativo; sale en los mensajes de error).')
    active = fields.Boolean(default=True, tracking=True)
    description = fields.Text(string='Notas')
    line_ids = fields.One2many('safra.component.group.line', 'group_id', string='Productos por valor', copy=True,
                               help='Un producto por cada valor que puede llegar del portal (p. ej. un perfil por '
                                    'color coordinado). Si falta un valor, la orden de fabricación queda en revisión.')
    product_tmpl_id = fields.Many2one(
        'product.template', string='Plantilla con variantes', tracking=True,
        help='Opción A: si el valor no está en las líneas, se busca la variante de esta plantilla '
             'cuyo valor de atributo tiene ese nombre.')
    aviso = fields.Char(string='Aviso', compute='_compute_aviso',
                        help='Colores coordinados que todavía no tienen producto en el grupo.')

    @api.depends('attribute', 'line_ids.value', 'product_tmpl_id')
    def _compute_aviso(self):
        for grupo in self:
            faltan = grupo._colores_faltantes()
            grupo.aviso = (_('Faltan colores coordinados: %s') % ', '.join(faltan)) if faltan else False

    def _colores_faltantes(self):
        """Colores coordinados sin producto, solo en grupos cuyo atributo es un color."""
        self.ensure_one()
        if 'color' not in normalizar(self.attribute):
            return []
        valores = {normalizar(v) for v in self.line_ids.mapped('value')}
        if self.product_tmpl_id:
            valores |= {normalizar(v) for v in
                        self.product_tmpl_id.product_variant_ids.product_template_attribute_value_ids.mapped('name')}
        return [c for c in COLORES_COORDINADOS if normalizar(c) not in valores]

    @api.model
    def _buscar(self, nombre):
        clave = normalizar(nombre)
        grupos = self.sudo().search([])
        return grupos.filtered(lambda g: normalizar(g.name) == clave)[:1]

    @api.model
    def _producto_para(self, nombre, valor):
        """Producto del grupo para el valor elegido. Si no hay, ErrorFormula con el
        mensaje que ve ingeniería en la línea del pedido."""
        grupo = self._buscar(nombre)
        if not grupo:
            raise ErrorFormula(_('No existe el grupo de insumo «%s».') % nombre)
        clave = normalizar(valor)
        linea = grupo.line_ids.filtered(lambda l: normalizar(l.value) == clave)[:1]
        if linea and linea.product_id:
            return linea.product_id
        if grupo.product_tmpl_id:
            variante = grupo.product_tmpl_id.product_variant_ids.filtered(
                lambda p: any(normalizar(v) == clave for v in p.product_template_attribute_value_ids.mapped('name')))[:1]
            if variante:
                return variante
        raise ErrorFormula(_('%(grupo)s: no hay producto para %(atributo)s = %(valor)s') % {
            'grupo': grupo.name, 'atributo': grupo.attribute or _('el valor'), 'valor': valor})


class SafraComponentGroupLine(models.Model):
    _name = 'safra.component.group.line'
    _description = 'Producto de un grupo de insumo Safra'
    _order = 'group_id, sequence, id'

    group_id = fields.Many2one('safra.component.group', string='Grupo', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    value = fields.Char(string='Valor', required=True, help='Valor del atributo, p. ej. Gris.')
    product_id = fields.Many2one('product.product', string='Producto', required=True)
    default_code = fields.Char(related='product_id.default_code', string='Código')

    _value_uniq = models.Constraint('UNIQUE(group_id, value)', 'El valor ya está en el grupo.')
