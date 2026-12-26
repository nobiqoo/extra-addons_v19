# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .comun import normalizar

VERDADERO = {'si', 'sí', 'true', '1', 'x', 'verdadero', 'yes'}


def leer_atributos(texto):
    """«coordinado=blanco; perfil=I100001852» (o una por línea) → dict."""
    res = {}
    for parte in re.split(r'[;\n]+', texto or ''):
        if '=' not in parte:
            continue
        clave, valor = parte.split('=', 1)
        clave = clave.strip()
        if clave:
            res[clave] = valor.strip().strip('\'"')
    return res


class SafraFormulaCase(models.Model):
    """Caso de prueba de un sistema: medidas y opciones de una persiana, con el
    resultado esperado del Excel. El simulador lo corre y marca las diferencias."""
    _name = 'safra.formula.case'
    _description = 'Caso de prueba de fórmulas Safra'
    _order = 'system_id, sequence, id'

    system_id = fields.Many2one('safra.system', string='Sistema', required=True, ondelete='cascade', index=True)
    name = fields.Char(string='Caso', required=True)
    sequence = fields.Integer(default=10)
    ancho = fields.Float(string='Ancho (m)', digits=(12, 3), required=True)
    alto = fields.Float(string='Alto (m)', digits=(12, 3), required=True)
    cantidad = fields.Integer(string='Cantidad', default=1)
    tela_id = fields.Many2one('safra.fabric.color', string='Tela', help='Referencia y color de tela elegidos.')
    tela2_id = fields.Many2one('safra.fabric.color', string='Tela 2', help='Segunda tela (2 en 1).')
    attributes = fields.Text(
        string='Opciones del portal',
        help='Una por línea o separadas por «;», con el código del campo del cotizador: '
             'coordinado=gris; perfil=I100001896; has_motor=No; motor=…')
    line_ids = fields.One2many('safra.formula.case.line', 'case_id', string='Resultado esperado', copy=True,
                               help='Productos que debe dar el caso, con su cantidad por persiana y sus cortes. '
                                    '«Probar fórmulas» marca lo que sobra, lo que falta y lo que da distinto.')

    _name_uniq = models.Constraint('UNIQUE(system_id, name)', 'El sistema ya tiene un caso con ese nombre.')

    @api.constrains('attributes')
    def _check_attributes(self):
        for caso in self:
            for clave in leer_atributos(caso.attributes):
                if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', clave):
                    raise ValidationError(_('«%s» no es un código de campo válido en las opciones del caso.') % clave)

    def _linea_virtual(self):
        """Persiana del cotizador en memoria (sin guardar) con los datos del caso, para
        calcular las variables igual que con un pedido real."""
        self.ensure_one()
        return self._persiana_en_memoria({
            'system_id': self.system_id, 'ancho': self.ancho, 'alto': self.alto, 'cantidad': self.cantidad or 1,
            'tela_id': self.tela_id, 'tela2_id': self.tela2_id, 'attributes': self.attributes,
        })

    @api.model
    def _persiana_en_memoria(self, datos):
        Line = self.env['safra.quote.line']
        tela, tela2 = datos.get('tela_id'), datos.get('tela2_id')
        vals = {
            'system_id': datos['system_id'].id,
            'width': datos.get('ancho') or 0.0,
            'height': datos.get('alto') or 0.0,
            'quantity': datos.get('cantidad') or 1,
            'fabric_id': tela.fabric_id.id if tela else False,
            'color_id': tela.id if tela else False,
            'fabric_id_2': tela2.fabric_id.id if tela2 else False,
            'color_id_2': tela2.id if tela2 else False,
        }
        atributos = {}
        for clave, valor in leer_atributos(datos.get('attributes')).items():
            campo = Line._fields.get(clave)
            if campo and campo.store and campo.type in ('boolean', 'float', 'integer', 'char', 'selection') \
                    and clave not in vals:
                if campo.type == 'boolean':
                    vals[clave] = normalizar(valor) in VERDADERO
                elif campo.type in ('float', 'integer'):
                    try:
                        numero = float(str(valor).replace(',', '.') or 0)
                    except ValueError:
                        numero = 0.0
                    vals[clave] = int(numero) if campo.type == 'integer' else numero
                else:
                    vals[clave] = valor
            atributos[clave] = valor
        vals['attribute_values'] = atributos
        # Hallazgos R-034 y R-041: como al guardar en el portal, entre las líneas de Referencias con la misma
        # etiqueta queda la que cumple «Se activa con» (la felpa del perfil, la cenefa forrada).
        return Line.new(Line._resolver_referencias(vals))


class SafraFormulaCaseLine(models.Model):
    _name = 'safra.formula.case.line'
    _description = 'Resultado esperado de un caso de prueba Safra'
    _order = 'case_id, sequence, id'

    case_id = fields.Many2one('safra.formula.case', string='Caso', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one('product.product', string='Producto esperado', required=True)
    qty = fields.Float(string='Cantidad esperada', digits=(12, 4),
                       help='Por persiana, en la unidad del producto. Vacía o 0: no se compara la cantidad.')
    cut_width = fields.Float(string='Ancho de corte esperado', digits=(12, 3), help='Metros. Vacío o 0: no se compara.')
    cut_height = fields.Float(string='Alto de corte esperado', digits=(12, 3), help='Metros. Vacío o 0: no se compara.')
