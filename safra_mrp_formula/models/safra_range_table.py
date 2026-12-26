# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from .comun import ErrorFormula, normalizar


class SafraRangeTable(models.Model):
    """Tabla por rangos de alto y ancho (poleas, tablones, soportes de romana…)
    para la función tabla('nombre', alto=…, ancho=…) de las fórmulas."""
    _name = 'safra.range.table'
    _description = 'Tabla por rangos Safra'
    _inherit = ['mail.thread']
    _order = 'name'

    _name_uniq = models.Constraint('UNIQUE(name)', 'Ya existe una tabla con ese nombre.')

    name = fields.Char(string='Tabla', required=True, tracking=True,
                       help="Nombre con el que la llaman las fórmulas: tabla('Cadena por alto', alto=alto) devuelve "
                            'el Valor del rango que contiene la medida.')
    description = fields.Text(string='Notas')
    active = fields.Boolean(default=True, tracking=True)
    line_ids = fields.One2many('safra.range.table.line', 'table_id', string='Rangos', copy=True,
                               help='Se usa el primer rango, en orden, que contiene las medidas pedidas.')

    @api.model
    def _valor(self, nombre, alto=None, ancho=None):
        clave = normalizar(nombre)
        tabla = self.sudo().search([]).filtered(lambda t: normalizar(t.name) == clave)[:1]
        if not tabla:
            raise ErrorFormula(_('No existe la tabla «%s».') % nombre)
        for linea in tabla.line_ids:
            if linea._contiene(alto, ancho):
                return linea.value
        medidas = ', '.join(t for t in (
            _('alto = %s') % alto if alto is not None else '',
            _('ancho = %s') % ancho if ancho is not None else '') if t)
        raise ErrorFormula(_('La tabla «%(tabla)s» no tiene un rango para %(medidas)s.') % {
            'tabla': tabla.name, 'medidas': medidas or _('estas medidas')})


class SafraRangeTableLine(models.Model):
    _name = 'safra.range.table.line'
    _description = 'Rango de una tabla Safra'
    _order = 'table_id, sequence, alto_desde, ancho_desde, id'

    table_id = fields.Many2one('safra.range.table', string='Tabla', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    alto_desde = fields.Float(string='Alto desde', digits=(12, 3), help='Metros, incluido. Vacío o 0: desde 0.')
    alto_hasta = fields.Float(string='Alto hasta', digits=(12, 3), help='Vacío o 0: sin tope.')
    ancho_desde = fields.Float(string='Ancho desde', digits=(12, 3), help='Metros, incluido. Vacío o 0: desde 0.')
    ancho_hasta = fields.Float(string='Ancho hasta', digits=(12, 3), help='Vacío o 0: sin tope.')
    value = fields.Float(string='Valor', digits=(12, 4), required=True,
                         help='Número que devuelve la tabla para este rango.')

    def _contiene(self, alto, ancho):
        self.ensure_one()

        def dentro(valor, desde, hasta):
            if valor is None:
                return True
            return (not desde or valor >= desde - 1e-9) and (not hasta or valor <= hasta + 1e-9)

        return dentro(alto, self.alto_desde, self.alto_hasta) and dentro(ancho, self.ancho_desde, self.ancho_hasta)
