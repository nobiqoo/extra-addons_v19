# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

ABC = [('A', 'A'), ('B', 'B'), ('C', 'C')]
XYZ = [('X', 'X'), ('Y', 'Y'), ('Z', 'Z')]

# The most specific level wins
LEVELS = [
    ('product_warehouse', 'Producto por almacén', 50),
    ('product', 'Producto', 40),
    ('segment', 'Segmento ABC/XYZ', 30),
    ('category', 'Categoría', 20),
    ('company', 'Compañía', 10),
]
LEVEL_PRIORITY = {code: priority for code, __, priority in LEVELS}


class DemandPlanningAssignment(models.Model):
    _name = 'demand.planning.assignment'
    _description = 'Asignación de perfil de planeación'
    _order = 'priority desc, sequence, id'

    sequence = fields.Integer(default=10, help='Desempata dos asignaciones del mismo nivel.')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    profile_id = fields.Many2one('demand.planning.profile', 'Perfil', required=True, ondelete='cascade',
                                 domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    level = fields.Selection([(code, label) for code, label, __ in LEVELS], 'Nivel',
                             compute='_compute_level', store=True)
    priority = fields.Integer(compute='_compute_level', store=True)
    categ_id = fields.Many2one('product.category', 'Categoría',
                               help='Aplica a la categoría y a sus subcategorías; gana la más cercana al producto.')
    abc_class = fields.Selection(ABC, 'Clase ABC')
    xyz_class = fields.Selection(XYZ, 'Clase XYZ')
    product_id = fields.Many2one('product.product', 'Producto', domain=[('is_storable', '=', True)])
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén',
                                   domain="[('company_id', '=', company_id)]")

    @api.depends('categ_id', 'abc_class', 'xyz_class', 'product_id', 'warehouse_id')
    def _compute_level(self):
        for assignment in self:
            if assignment.product_id and assignment.warehouse_id:
                level = 'product_warehouse'
            elif assignment.product_id:
                level = 'product'
            elif assignment.abc_class or assignment.xyz_class:
                level = 'segment'
            elif assignment.categ_id:
                level = 'category'
            else:
                level = 'company'
            assignment.level = level
            assignment.priority = LEVEL_PRIORITY[level]

    @api.constrains('categ_id', 'abc_class', 'xyz_class', 'product_id', 'warehouse_id')
    def _check_single_level(self):
        for assignment in self:
            used = [bool(assignment.categ_id), bool(assignment.abc_class or assignment.xyz_class),
                    bool(assignment.product_id)]
            if sum(used) > 1:
                raise ValidationError(_(
                    'Una asignación es de un solo nivel: categoría, segmento o producto. Cree una asignación '
                    'por cada nivel.'))
            if assignment.warehouse_id and not assignment.product_id:
                raise ValidationError(_('El almacén solo se indica en una asignación de producto por almacén.'))

    @api.depends('level', 'profile_id')
    def _compute_display_name(self):
        for assignment in self:
            target = (assignment.product_id.display_name if assignment.product_id
                      else assignment.categ_id.display_name if assignment.categ_id
                      else '%s%s' % (assignment.abc_class or '*', assignment.xyz_class or '*')
                      if assignment.level == 'segment' else assignment.company_id.name)
            if assignment.warehouse_id:
                target = '%s @ %s' % (target, assignment.warehouse_id.code)
            assignment.display_name = '%s → %s' % (target, assignment.profile_id.complete_name)

    @api.model
    def _resolve(self, products, warehouses, company):
        """Effective profile of every product × warehouse.

        :return: {(product_id, warehouse_id): (assignment or empty recordset)}
        """
        assignments = self.search([('company_id', '=', company.id), ('profile_id.active', '=', True)])
        by_level = {code: assignments.filtered(lambda a, c=code: a.level == c) for code, __, __ in LEVELS}
        result = {}
        for product in products:
            categ_chain = [int(c) for c in reversed((product.categ_id.parent_path or '').strip('/').split('/')) if c]
            for warehouse in warehouses:
                result[(product.id, warehouse.id)] = self._match(by_level, product, warehouse, categ_chain)
        return result

    def _match(self, by_level, product, warehouse, categ_chain):
        for assignment in by_level['product_warehouse']:
            if assignment.product_id == product and assignment.warehouse_id == warehouse:
                return assignment
        for assignment in by_level['product']:
            if assignment.product_id == product:
                return assignment
        # Segment: both classes match first, then the ones with a single class
        segment = sorted(
            (a for a in by_level['segment']
             if (not a.abc_class or a.abc_class == product.dp_abc_class)
             and (not a.xyz_class or a.xyz_class == product.dp_xyz_class)),
            key=lambda a: (-(bool(a.abc_class) + bool(a.xyz_class)), a.sequence))
        if segment:
            return segment[0]
        for categ_id in categ_chain:
            for assignment in by_level['category']:
                if assignment.categ_id.id == categ_id:
                    return assignment
        return by_level['company'][:1]
