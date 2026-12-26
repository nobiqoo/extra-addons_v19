# -*- coding: utf-8 -*-
"""Ayuda de las fórmulas: la tabla de variables (views/safra_ayuda_formulas.xml)
es una sola para Validaciones y Precios; aquí se arma para cada pantalla."""
from odoo import api, fields, models


class SafraAyudaFormulasMixin(models.AbstractModel):
    _name = 'safra.ayuda.formulas.mixin'
    _description = 'Ayuda de las fórmulas de precio'

    ayuda_formulas_precio = fields.Html(
        string='Cómo escribir las fórmulas', compute='_compute_ayuda_formulas_precio', sanitize=False)

    def _compute_ayuda_formulas_precio(self):
        html = self.env['ir.qweb']._render('website_quotes_safra.ayuda_formulas_precio',
                                           {'valores': self._valores_campos()})
        for rec in self:
            rec.ayuda_formulas_precio = html

    @api.model
    def _valores_campos(self):
        """23-nov: todos los campos del cotizador que usan los sistemas, con
        su código y lo que valen en una fórmula, para que Safra sepa qué
        escribir. Los de lista, con el código de cada opción: los del
        catálogo del campo y, en los sistemas con opciones propias, las
        suyas (agrupando los sistemas que tienen las mismas)."""
        import re
        SysField = self.env['safra.system.field'].sudo()
        por_campo = {}
        for sf in SysField.search([('field_id.active', '=', True), ('system_id.active', '=', True)]):
            por_campo.setdefault(sf.field_id, SysField)
            por_campo[sf.field_id] |= sf
        tipos = dict(self.env['safra.field']._fields['field_type'].selection)
        res = []
        for field in sorted(por_campo, key=lambda f: f.code or ''):
            if not re.match(r'^[a-z_][a-z0-9_]*$', field.code or ''):
                continue
            sistemas = por_campo[field].sorted(lambda r: r.system_id.name or '')
            dato = {'code': field.code, 'name': field.name, 'tipo': tipos.get(field.field_type, ''),
                    'filas': [], 'valor': ''}
            if field.field_type == 'selection':
                grupos, sin_propias = {}, []
                for sf in sistemas:
                    opciones = tuple((o.value, o.name) for o in sf.option_ids.sorted('sequence'))
                    if opciones:
                        grupos.setdefault(opciones, []).append(sf.system_id.name)
                    else:
                        sin_propias.append(sf.system_id.name)
                catalogo = tuple((o.value, o.name) for o in field.option_ids.sorted('sequence'))
                if catalogo and sin_propias:
                    dato['filas'].append((', '.join(sin_propias), catalogo))
                dato['filas'] += [(', '.join(s), opciones) for opciones, s in grupos.items()]
                if not dato['filas']:
                    continue
            else:
                dato['sistemas'] = ', '.join(sistemas.mapped('system_id.name'))
                dato['valor'] = self._valor_campo_ayuda(field)
            res.append(dato)
        return res

    @api.model
    def _valor_campo_ayuda(self, field):
        """Qué vale en una fórmula un campo que no es de lista."""
        tipo = field.field_type
        if tipo == 'boolean':
            return ('True si está marcada; False si no. En «Solo con los valores» / «Y con los valores»: '
                    '1 = marcada, not-selected = sin marcar')
        if tipo in ('integer', 'float'):
            return 'El número digitado (0 si está vacío)'
        if tipo == 'char':
            return 'El texto digitado, entre comillas'
        if tipo == 'ref_categoria':
            categoria = field.ref_category_id.name
            return ('El código del artículo de la línea elegida%s, por ejemplo \'I100001852\'; vacío si no se '
                    'eligió' % (' en Referencias / Telas (%s)' % categoria if categoria else ''))
        if tipo == 'fabric':
            return 'La referencia elegida: en las fórmulas use tela, tela_2 … tela_5'
        if tipo == 'color':
            return 'El color elegido: en las fórmulas use color, color_2 … color_5'
        if tipo == 'design':
            return 'El código del diseño elegido (Configuración › Diseños de Impresión)'
        return 'El valor que guarda el portal'


class SafraAyudaFormulas(models.TransientModel):
    """Ventana «Cómo escribir las fórmulas» de Variables por sistema y del
    Catálogo de variables."""
    _name = 'safra.ayuda.formulas'
    _inherit = ['safra.ayuda.formulas.mixin']
    _description = 'Cómo escribir las fórmulas de precio'


class SafraSystemAyuda(models.Model):
    _name = 'safra.system'
    _inherit = ['safra.system', 'safra.ayuda.formulas.mixin']


class SafraPrecioVariableLineaAyuda(models.Model):
    """Formulario de Variables por sistema: la ayuda de las fórmulas y la
    cantidad de la variable, que se usa si la opción no tiene la suya."""
    _name = 'safra.precio.variable.linea'
    _inherit = ['safra.precio.variable.linea', 'safra.ayuda.formulas.mixin']

    formula_cantidad_variable = fields.Text(
        related='variable_id.formula_cantidad', string='Cantidad de la variable',
        help='Fórmula de la variable en el Catálogo de variables. Se usa cuando esta opción no '
             'tiene su propia Cantidad.')

    @api.depends('system_id.name', 'variable_id.name', 'opcion')
    def _compute_display_name(self):
        """«ENROLLABLE · Recargo por tubo · Manual» en el formulario y las búsquedas."""
        for rec in self:
            rec.display_name = ' · '.join(p for p in (
                rec.system_id.name or 'Todos los sistemas', rec.variable_id.name, rec.opcion) if p)


class SafraPrecioVariableAyuda(models.Model):
    """Formulario del Catálogo de variables: la misma ayuda de las fórmulas."""
    _name = 'safra.precio.variable'
    _inherit = ['safra.precio.variable', 'safra.ayuda.formulas.mixin']


class SafraValidationRuleAyuda(models.Model):
    _inherit = 'safra.validation.rule'

    ayuda_variables = fields.Html(
        string='Variables que puede usar', compute='_compute_ayuda_variables', sanitize=False)
    ayuda_simbolos_formula = fields.Html(
        string='Símbolos de las fórmulas', compute='_compute_ayuda_variables', sanitize=False)

    def _compute_ayuda_variables(self):
        qweb = self.env['ir.qweb']
        html = qweb._render('website_quotes_safra.ayuda_variables_formula', {
            'precio': False, 'valores': self.env['safra.ayuda.formulas.mixin']._valores_campos()})
        simbolos = qweb._render('website_quotes_safra.ayuda_simbolos_formula', {})
        for rec in self:
            rec.ayuda_variables = html
            rec.ayuda_simbolos_formula = simbolos


class SafraAyudaCamposMixin(models.AbstractModel):
    """23-nov: la tabla «Campos del cotizador: código y valores» en las demás
    pantallas de fórmulas (Ajustes, Máximo de lamas, Combinaciones)."""
    _name = 'safra.ayuda.campos.mixin'
    _description = 'Ayuda: campos del cotizador en las fórmulas'

    ayuda_campos_formula = fields.Html(
        string='Campos del cotizador', compute='_compute_ayuda_campos_formula', sanitize=False)
    # 11-dic: los símbolos que lee Odoo, antes de la tabla de campos.
    ayuda_simbolos_formula = fields.Html(
        string='Símbolos de las fórmulas', compute='_compute_ayuda_campos_formula', sanitize=False)

    def _compute_ayuda_campos_formula(self):
        qweb = self.env['ir.qweb']
        simbolos = qweb._render('website_quotes_safra.ayuda_simbolos_formula', {})
        html = simbolos + qweb._render('website_quotes_safra.ayuda_valores_campos', {
            'valores': self.env['safra.ayuda.formulas.mixin']._valores_campos()})
        for rec in self:
            rec.ayuda_simbolos_formula = simbolos
            rec.ayuda_campos_formula = html


class ResConfigSettingsAyudaCampos(models.TransientModel):
    _name = 'res.config.settings'
    _inherit = ['res.config.settings', 'safra.ayuda.campos.mixin']


class SafraLamasRuleAyudaCampos(models.Model):
    _name = 'safra.lamas.rule'
    _inherit = ['safra.lamas.rule', 'safra.ayuda.campos.mixin']


class SafraPanelComboAyudaCampos(models.Model):
    _name = 'safra.panel.combo.rule'
    _inherit = ['safra.panel.combo.rule', 'safra.ayuda.campos.mixin']


class SafraDespachoAyudaMixin(models.AbstractModel):
    """Safra (17-dic): ayuda de las condiciones de Ajustes de política y
    Empaque sugerido: las variables del despacho y las de Validaciones."""
    _name = 'safra.despacho.ayuda.mixin'
    _description = 'Ayuda: condiciones del despacho'

    ayuda_variables = fields.Html(
        string='Variables que puede usar', compute='_compute_ayuda_despacho', sanitize=False)
    ayuda_simbolos_formula = fields.Html(
        string='Símbolos de las fórmulas', compute='_compute_ayuda_despacho', sanitize=False)

    def _compute_ayuda_despacho(self):
        qweb = self.env['ir.qweb']
        html = qweb._render('website_quotes_safra.ayuda_variables_despacho', {}) + qweb._render(
            'website_quotes_safra.ayuda_variables_formula', {
                'precio': False, 'valores': self.env['safra.ayuda.formulas.mixin']._valores_campos()})
        simbolos = qweb._render('website_quotes_safra.ayuda_simbolos_formula', {})
        for rec in self:
            rec.ayuda_variables = html
            rec.ayuda_simbolos_formula = simbolos


class SafraDespachoPoliticaAyuda(models.Model):
    _name = 'safra.despacho.politica'
    _inherit = ['safra.despacho.politica', 'safra.despacho.ayuda.mixin']


class SafraDespachoEmpaqueAyuda(models.Model):
    _name = 'safra.despacho.empaque'
    _inherit = ['safra.despacho.empaque', 'safra.despacho.ayuda.mixin']
