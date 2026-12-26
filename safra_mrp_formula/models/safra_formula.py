# -*- coding: utf-8 -*-
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .comun import error_sintaxis

ALCANCE = [
    ('global', 'Global'),
    ('reemplaza', 'Específica · reemplaza'),
    ('adiciona', 'Específica · adiciona'),
    ('excepcion', 'Global con excepción'),
]
TIPO_PRODUCTO = [
    ('fijo', 'Fijo'),
    ('grupo', 'Grupo por atributo'),
    ('portal', 'Elegido en el portal'),
    ('formula', 'Fórmula de producto'),
    ('validacion', 'Validación (sin componente)'),
]
REDONDEO = [
    ('ninguno', 'Ninguno'),
    ('arriba', 'Hacia arriba'),
    ('par', 'Par superior'),
    ('decimales', 'N decimales'),
]
# Expresiones de la fórmula: (campo, rótulo para los mensajes).
EXPRESIONES = [
    ('condition', 'Aplica si'),
    ('product_expr', 'Producto / fórmula de producto'),
    ('qty_expr', 'Fórmula de cantidad'),
    ('cut_qty_expr', 'Cantidad de cortes'),
    ('cut_width_expr', 'Ancho de corte'),
    ('cut_height_expr', 'Alto de corte'),
    ('print_width_expr', 'Ancho de estampado'),
    ('print_height_expr', 'Alto de estampado'),
]
# Cambiar cualquiera de estos campos sube la versión de la fórmula.
CAMPOS_VERSION = {
    'field_id', 'scope', 'system_ids', 'condition', 'product_type', 'product_id', 'product_expr', 'qty_expr',
    'validation_message',
    'uom_id', 'rounding', 'rounding_digits', 'cut_qty_expr', 'cut_width_expr', 'cut_height_expr',
    'print_width_expr', 'print_height_expr',
}


class SafraFormula(models.Model):
    """Fórmula de un campo general: qué producto se lleva y cuánto se consume, con
    qué cortes, para todos los sistemas o para algunos."""
    _name = 'safra.formula'
    _description = 'Fórmula de LdM Safra'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'safra.ayuda.formulas.mixin']
    _order = 'field_sequence, field_id, sequence, code, date_from, id'

    code = fields.Char(string='Código', required=True, index=True, tracking=True,
                       help='Identificador único (p. ej. F-TUBO-01): la carga masiva lo usa para actualizar sin duplicar.')
    name = fields.Char(string='Nombre', required=True, tracking=True)
    field_id = fields.Many2one('safra.formula.field', string='Campo general', required=True, index=True,
                               tracking=True, ondelete='restrict',
                               help='Grupo de la lista de materiales al que pertenece (Tela, Tubo, Perfil…). La '
                                    'fórmula solo se usa en los sistemas que llevan este campo.')
    field_sequence = fields.Integer(related='field_id.sequence', store=True, string='Secuencia del campo', aggregator=None)
    scope = fields.Selection(ALCANCE, string='Alcance', required=True, default='global', tracking=True,
                             help='Global: todos los sistemas que usan el campo. Específica · reemplaza: para sus '
                                  'sistemas se ignoran las globales del campo. Específica · adiciona: sus sistemas la '
                                  'llevan además de las globales. Global con excepción: global salvo en sus sistemas.')
    system_ids = fields.Many2many('safra.system', 'safra_formula_system_rel', 'formula_id', 'system_id',
                                  string='Sistemas', tracking=True,
                                  help='Con alcance Específica: los sistemas en los que reemplaza o se suma. Con '
                                       'Global con excepción: los sistemas en los que no aplica. Vacío con Global.')
    sequence = fields.Integer(string='Secuencia', default=10, tracking=True,
                              help='Orden de evaluación dentro del campo.')
    condition = fields.Char(string='Aplica si', tracking=True,
                            help="Condición con lo elegido en el portal: si da falso, la fórmula no entra en la "
                                 "orden. Vacía: siempre. Ej.: not motorizado and tubo in ('R8', 'R16'), o con la "
                                 "etiqueta elegida en un campo: eti('coverlight_felpa', 'Si').")
    product_type = fields.Selection(
        TIPO_PRODUCTO, string='Tipo de producto', required=True, default='fijo', tracking=True,
        help='Cómo se elige el producto del componente. Fijo: siempre el mismo producto. Grupo por atributo: el '
             "del grupo para lo elegido, p. ej. grupo('Perfil cuadrado', color). Elegido en el portal: el producto "
             "del campo del cotizador, p. ej. portal('tela'). Fórmula de producto: una expresión que combine los "
             'anteriores. Validación (sin componente): no agrega producto; si «Aplica si» se cumple, la persiana '
             'queda en revisión con el mensaje.')
    validation_message = fields.Char(
        string='Mensaje de la validación', tracking=True,
        help='Validación: si «Aplica si» se cumple, la persiana queda en revisión con este mensaje y no se agrega '
             'ningún componente. Ej.: Aplica si «not perfil», mensaje «La persiana no tiene perfil elegido».')
    product_id = fields.Many2one('product.product', string='Producto', tracking=True,
                                 help='El producto, cuando el tipo es Fijo.')
    product_expr = fields.Char(
        string='Fórmula de producto', tracking=True,
        help="Grupo: grupo('Perfil cuadrado', color). Portal: portal('tela'). Fórmula: cualquier expresión que "
             "devuelva el producto o su código, p. ej. producto('I100002294') if motorizado else grupo('Tubo', tubo).")
    product_rep_id = fields.Many2one(
        'product.product', string='Producto representativo (LdM)',
        help='Producto que se pone en la línea de la LdM estándar (Odoo exige uno). El real se resuelve en la '
             'orden de fabricación. Vacío: el producto fijo o el que da el primer caso de prueba del sistema en que la fórmula aplica.')
    qty_expr = fields.Char(string='Fórmula de cantidad', default='1', tracking=True,
                           help='Consumo por unidad fabricada, en la unidad de la fórmula.')
    uom_id = fields.Many2one('uom.uom', string='Unidad', tracking=True,
                             help='Unidad del consumo. Vacía: la del producto. Si es otra, se convierte.')
    rounding = fields.Selection(
        REDONDEO, string='Redondeo', required=True, default='ninguno', tracking=True,
        help='Cómo se redondea la cantidad por persiana. Hacia arriba: al entero siguiente (2,1 → 3). Par superior: '
             'al entero par siguiente (3 → 4; 14,3 → 16). N decimales: a los decimales de la casilla Decimales.')
    rounding_digits = fields.Integer(string='Decimales', default=3, tracking=True, aggregator=None,
                                     help='Decimales de la cantidad cuando el Redondeo es «N decimales».')
    cut_qty_expr = fields.Char(string='Cantidad de cortes', tracking=True,
                               help='Cuántos cortes de esta pieza lleva la persiana (expresión). Vacío: 0, no va a '
                                    'corte.')
    cut_width_expr = fields.Char(string='Ancho de corte', tracking=True,
                                 help='Ancho de cada corte en metros (expresión), p. ej. ancho - desc_tela. Sale en '
                                      'la orden de fabricación, en la orden de corte y en KISS (U_Ancho).')
    cut_height_expr = fields.Char(string='Alto de corte', tracking=True,
                                  help='Alto o largo de cada corte en metros (expresión), p. ej. alto + alto_adic. '
                                       'Sale en la orden de corte y en KISS (U_Alto).')
    print_width_expr = fields.Char(string='Ancho de estampado', tracking=True,
                                   help='Para telas estampadas: ancho del área impresa en metros (expresión).')
    print_height_expr = fields.Char(string='Alto de estampado', tracking=True,
                                    help='Para telas estampadas: alto del área impresa en metros (expresión).')
    plant_note = fields.Char(string='Nota de planta', tracking=True, help='Texto para la orden de corte.')
    location_id = fields.Many2one(
        'stock.location', string='Ubicación de origen', tracking=True, domain=[('usage', '=', 'internal')],
        help='Solo para un insumo que sale de una bodega distinta a la de su campo general (p. ej. un ítem que '
             'se entrega desde EMPAQUE). Vacía: la del campo general o la del sistema. No cambia la versión.')
    date_from = fields.Date(string='Vigente desde', tracking=True,
                            help='Primer día en que la fórmula se usa. Las órdenes de fabricación usan la versión '
                                 'vigente el día en que se calculan. Vacío: desde siempre. «Nueva versión» la llena '
                                 'con la fecha de hoy.')
    date_to = fields.Date(string='Vigente hasta', tracking=True,
                          help='Último día en que la fórmula se usa. Vacío: sin fin. «Nueva versión» cierra la '
                               'versión anterior el día antes de la nueva.')
    version = fields.Integer(string='Versión', default=1, readonly=True, tracking=True, copy=False, aggregator=None,
                             help='Sube sola cada vez que cambia el cálculo. Las órdenes de fabricación guardan la '
                                  'versión con la que se calcularon y no cambian después.')
    source = fields.Char(string='Ficha de origen', tracking=True, help='Hoja y celdas del Excel de fichas técnicas.')
    active = fields.Boolean(default=True, tracking=True, help='Desmarque para dejar de usarla sin borrarla.')
    test_state = fields.Selection([('ok', 'Sin errores'), ('error', 'Con error'), ('sin_prueba', 'Sin caso de prueba')],
                                  string='Prueba', readonly=True, copy=False, default='sin_prueba',
                                  help='Resultado de evaluar la fórmula con el primer caso de prueba de cada sistema '
                                       'que la usa. Se actualiza al guardar un cambio del cálculo o con «Probar con '
                                       'los casos». Solo revisa que la fórmula calcule; la comparación con lo '
                                       'esperado se hace en «Probar fórmulas».')
    test_message = fields.Text(string='Resultado de la prueba', readonly=True, copy=False)
    bom_line_ids = fields.One2many('mrp.bom.line', 'safra_formula_id', string='Líneas de LdM',
                                   help='Líneas de las LdM estándar que se generaron con esta fórmula.')
    ayuda_formulas_ldm = fields.Html(string='Cómo escribir las fórmulas de LdM', compute='_compute_ayuda_formulas_ldm',
                                     sanitize=False)
    # Vista previa: la fórmula probada con un caso mientras se escribe (no sube la versión).
    preview_system_ids = fields.Many2many('safra.system', string='Sistemas que la usan',
                                          compute='_compute_preview_system_ids')
    preview_case_id = fields.Many2one(
        'safra.formula.case', string='Probar con el caso', copy=False,
        domain="[('system_id', 'in', preview_system_ids)]",
        help='Caso de prueba con el que se calcula la vista previa mientras escribe. Vacío: el primer caso de los '
             'sistemas que usan la fórmula. No cambia la fórmula ni su versión.')
    preview_html = fields.Html(string='Vista previa', compute='_compute_preview_html', sanitize=False)
    solicitud_ia = fields.Text(string='Lo último que se pidió a la IA', copy=False,
                               help='Lo escrito en «Escribir con IA», para la próxima vez.')

    def _compute_ayuda_formulas_ldm(self):
        html = self.env['safra.formula.engine']._ayuda_html()
        for rec in self:
            rec.ayuda_formulas_ldm = html

    @api.depends('field_id', 'field_id.system_ids', 'scope', 'system_ids')
    def _compute_preview_system_ids(self):
        for rec in self:
            rec.preview_system_ids = rec._sistemas_que_la_usan() if rec.field_id else False

    @api.depends('preview_case_id', 'field_id', 'scope', 'system_ids', 'condition', 'product_type', 'product_id',
                 'product_expr', 'validation_message', 'qty_expr', 'uom_id', 'rounding', 'rounding_digits',
                 'cut_qty_expr', 'cut_width_expr', 'cut_height_expr', 'print_width_expr', 'print_height_expr')
    def _compute_preview_html(self):
        Ayudante = self.env['safra.formula.ayudante']
        for rec in self:
            caso = rec.preview_case_id._origin
            if not caso or caso.system_id not in rec._sistemas_que_la_usan():
                caso = Ayudante._caso_por_defecto(rec)
            try:
                rec.preview_html = Ayudante._html_prueba(rec, caso)
            except Exception as e:  # noqa: BLE001 — la vista previa nunca debe impedir editar
                rec.preview_html = Markup('<p class="text-danger small mb-0">%s</p>') % (
                    _('No se pudo calcular la vista previa: %s') % e)

    def action_armar_con_listas(self):
        self.ensure_one()
        asistente = self.env['safra.formula.armar'].create({'formula_id': self.id})
        asistente._cargar_desde_formula()
        return asistente._abrir()

    def action_escribir_con_ia(self):
        self.ensure_one()
        asistente = self.env['safra.formula.prompt'].create({
            'formula_id': self.id, 'solicitud': self.solicitud_ia or False,
            'case_id': (self.preview_case_id or self.env['safra.formula.ayudante']._caso_por_defecto(self)).id})
        return {
            'type': 'ir.actions.act_window', 'res_model': 'safra.formula.prompt', 'res_id': asistente.id,
            'view_mode': 'form', 'target': 'new', 'name': _('Escribir con IA · %s') % self.code,
        }

    @api.depends('code', 'name', 'version')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s v%s · %s' % (rec.code or '', rec.version or 1, rec.name or '')

    # ------------------------------------------------------------------ validaciones
    @api.constrains(*[c for c, _r in EXPRESIONES])
    def _check_sintaxis(self):
        for rec in self:
            for campo, rotulo in EXPRESIONES:
                error = error_sintaxis(rec[campo])
                if error:
                    raise ValidationError(_('%(code)s · %(campo)s no se puede leer:\n%(error)s') % {
                        'code': rec.code, 'campo': rotulo, 'error': error})

    @api.constrains('product_type', 'product_id', 'product_expr', 'validation_message', 'condition')
    def _check_producto(self):
        for rec in self:
            if rec.product_type == 'validacion':
                if not (rec.condition or '').strip() or not (rec.validation_message or '').strip():
                    raise ValidationError(_('La validación %s necesita «Aplica si» y el mensaje.') % rec.code)
                continue

    @api.constrains('scope', 'system_ids')
    def _check_alcance(self):
        for rec in self:
            if rec.scope != 'global' and not rec.system_ids:
                raise ValidationError(_('La fórmula %s tiene alcance «%s»: indique los sistemas.') % (
                    rec.code, dict(ALCANCE)[rec.scope]))

    @api.constrains('code', 'date_from', 'date_to', 'active')
    def _check_vigencia(self):
        for rec in self.filtered('active'):
            if rec.date_from and rec.date_to and rec.date_to < rec.date_from:
                raise ValidationError(_('%s: «Vigente hasta» es anterior a «Vigente desde».') % rec.code)
            otras = self.search([('code', '=', rec.code), ('id', '!=', rec.id), ('active', '=', True)])
            for otra in otras:
                if rec._se_cruza(otra):
                    raise ValidationError(_('La fórmula %(code)s ya tiene otra versión vigente en esas fechas '
                                            '(v%(v)s). Cierre su vigencia o use «Nueva versión».') % {
                        'code': rec.code, 'v': otra.version})

    def _se_cruza(self, otra):
        inicio = self.date_from or fields.Date.to_date('1900-01-01')
        fin = self.date_to or fields.Date.to_date('2999-12-31')
        inicio2 = otra.date_from or fields.Date.to_date('1900-01-01')
        fin2 = otra.date_to or fields.Date.to_date('2999-12-31')
        return inicio <= fin2 and inicio2 <= fin

    def _vigente(self, fecha):
        self.ensure_one()
        return (not self.date_from or self.date_from <= fecha) and (not self.date_to or self.date_to >= fecha)

    @api.model
    def _vigente_por_codigo(self, code, fecha):
        """La versión vigente de una fórmula en la fecha (para la OF)."""
        return self.sudo().search([('code', '=', code), ('active', '=', True)]).filtered(
            lambda f: f._vigente(fecha))[:1]

    # ------------------------------------------------------------------ CRUD
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code'):
                vals['code'] = vals['code'].strip().upper()
        records = super().create(vals_list)
        if not self.env.context.get('safra_sin_prueba'):
            records._probar_con_ejemplos()
        return records

    def write(self, vals):
        if vals.get('code'):
            vals['code'] = vals['code'].strip().upper()
        if CAMPOS_VERSION & set(vals) and not self.env.context.get('safra_sin_version'):
            for rec in self:
                super(SafraFormula, rec).write(dict(vals, version=(rec.version or 1) + 1))
            res = True
        else:
            res = super().write(vals)
        if CAMPOS_VERSION & set(vals) and not self.env.context.get('safra_sin_prueba'):
            self._probar_con_ejemplos()
        return res

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if not (default or {}).get('code'):
            for rec, vals in zip(self, vals_list):
                vals['code'] = _('%s-COPIA') % rec.code
        return vals_list

    # ------------------------------------------------------------------ prueba al guardar
    def _sistemas_que_la_usan(self):
        """Sistemas en los que la fórmula entra (por alcance y por la matriz Sistemas × Campos)."""
        self.ensure_one()
        # _origin: en el formulario sin guardar los registros vienen «en edición» y no se
        # comparan bien con los guardados.
        usan = self.field_id.system_ids._origin
        if self.scope in ('reemplaza', 'adiciona'):
            return usan & self.system_ids._origin
        if self.scope == 'excepcion':
            return usan - self.system_ids._origin
        return usan

    def _probar_con_ejemplos(self):
        """Prueba la fórmula con el primer caso de prueba de cada sistema que la usa y
        marca la que tenga error (sin crear pedido ni orden)."""
        Engine = self.env['safra.formula.engine']
        for rec in self:
            casos = rec._sistemas_que_la_usan().formula_case_ids
            sistemas_con_caso = casos.mapped('system_id')
            # Se puede guardar sin producto (para armarla con las ayudas), pero queda con error.
            falta = rec._falta_producto()
            if falta:
                vals = {'test_state': 'error', 'test_message': falta}
            elif not sistemas_con_caso:
                vals = {'test_state': 'sin_prueba', 'test_message': False}
            else:
                errores = []
                for sistema in sistemas_con_caso:
                    caso = casos.filtered(lambda c: c.system_id == sistema)[:1]
                    res = Engine._calcular(caso._linea_virtual(), sistema, formulas=rec, detalle=True)
                    errores += ['%s (%s): %s' % (sistema.name, caso.name, e) for e in res['errores']]
                vals = {'test_state': 'error' if errores else 'ok', 'test_message': '\n'.join(errores) or False}
            super(SafraFormula, rec.with_context(tracking_disable=True)).write(vals)

    def _falta_producto(self):
        self.ensure_one()
        if self.product_type == 'fijo' and not self.product_id:
            return _('Falta elegir el producto (tipo Fijo).')
        if self.product_type not in ('fijo', 'validacion') and not (self.product_expr or '').strip():
            return _('Falta la fórmula de producto (grupo, portal o expresión).')
        return False

    def action_probar(self):
        self._probar_con_ejemplos()
        return True

    def action_nueva_version(self):
        """Crea la versión siguiente con vigencia desde hoy y cierra la vigencia de esta
        en ayer. Las órdenes ya creadas conservan lo que calcularon."""
        self.ensure_one()
        hoy = fields.Date.context_today(self)
        if self.date_from and self.date_from >= hoy:
            raise UserError(_('Esta versión todavía no empieza: modifíquela directamente.'))
        self.with_context(safra_sin_version=True, safra_sin_prueba=True).date_to = hoy - timedelta(days=1)
        nueva = self.copy({'code': self.code, 'date_from': hoy, 'date_to': False})
        nueva.with_context(safra_sin_version=True, safra_sin_prueba=True).version = (self.version or 1) + 1
        nueva._probar_con_ejemplos()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'safra.formula', 'res_id': nueva.id,
            'view_mode': 'form', 'target': 'current',
        }
