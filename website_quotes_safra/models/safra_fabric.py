# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from .fields_vacio import FloatVacio, IntegerVacio
from .safra_field import DISPLAY_MODES

_logger = logging.getLogger(__name__)


class SafraFabric(models.Model):
    _name = 'safra.fabric'
    # Al importar precios o descuentos desde Excel, la columna puede traer el
    # nombre o el código.
    _rec_names_search = ['name', 'code']
    _description = 'Tela / Referencia Safra'
    _order = 'name'

    _code_uniq = models.Constraint(
        'UNIQUE(code)',
        'El código de referencia debe ser único.',
    )

    code = fields.Char(string='Código', required=True, index=True)
    name = fields.Char(string='Nombre', required=True)
    # Punto 18 (OBS REU TELAS): la categoría de la referencia es una lista
    # configurable (Tela, Sesgo, …) — base del tipo de campo «referencia
    # (categoría)» del portal. El Char anterior queda como respaldo oculto.
    category = fields.Char(string='Categoría (texto anterior)')
    category_id = fields.Many2one(
        'safra.product.option', string='Categoría', ondelete='set null',
        domain=[('type', '=', 'ref_categoria')],
        help='Categoría del catálogo de referencias (Tela, Sesgo, …). '
             'Opciones configurables en Configuración → Opciones de Producto.')
    es_control = fields.Boolean(related='category_id.es_control')
    es_riel = fields.Boolean(related='category_id.es_riel')
    es_motor = fields.Boolean(related='category_id.es_motor')
    # Reunión 13-oct (filas 50-52): la presentación de las opciones se
    # configura en la referencia (antes solo en el Catálogo de campos).
    display_mode = fields.Selection(
        DISPLAY_MODES, string='Presentación de opciones',
        help='Cómo se ven en el portal las opciones de esta referencia en los '
             'campos «Referencia (categoría)». Vacío: la del campo.')
    field_ids = fields.One2many(
        'safra.field', compute='_compute_field_ids', string='Campos que la usan')
    # Reunión 15-oct (fila 50): un perfil (o cualquier insumo del portal)
    # puede servir solo para ciertas telas. Vacío: aplica a todas.
    tela_ids = fields.Many2many(
        'safra.fabric', 'safra_fabric_tela_rel', 'fabric_id', 'tela_id',
        string='Solo con estas telas',
        domain=lambda self: self._domain_telas(),
        help='Las opciones de esta referencia solo se ofrecen cuando la tela '
             'de la persiana es una de estas. Vacío: con cualquier tela.')
    es_tela = fields.Boolean(compute='_compute_es_tela')

    @api.model
    def _domain_telas(self):
        # Sin categoría también es tela (como en el resto del módulo).
        tela = self.env.ref('website_quotes_safra.popt_refcat_tela', raise_if_not_found=False)
        return ['|', ('category_id', '=', tela.id), ('category_id', '=', False)] if tela else []

    @api.depends('category_id')
    def _compute_es_tela(self):
        tela = self.env.ref('website_quotes_safra.popt_refcat_tela', raise_if_not_found=False)
        for rec in self:
            rec.es_tela = not rec.category_id or rec.category_id == tela

    @api.depends('category_id')
    def _compute_field_ids(self):
        Field = self.env['safra.field'].sudo()
        for rec in self:
            rec.field_ids = Field.search([('field_type', '=', 'ref_categoria'),
                                          ('ref_category_id', '=', rec.category_id.id)]) \
                if rec.category_id else Field

    @api.model
    def _dominio_telas(self):
        """Ajustes Sprint 1.6 (26-oct, fila 125): las referencias que son
        telas (categoría Tela o sin categoría)."""
        tela = self.env.ref('website_quotes_safra.popt_refcat_tela', raise_if_not_found=False)
        if not tela:
            return []
        return ['|', ('category_id', '=', False), ('category_id', '=', tela.id)]

    # Parámetros físicos para las fórmulas de alto/peso máximo (hoja 3 del
    # Excel de la matriz y hoja DENSIDAD): U_Peso y U_Densidad del maestro.
    peso_gm2 = FloatVacio(string='Peso tela (g/m²)', digits=(8, 2))
    grosor_mm = FloatVacio(string='Grosor / densidad (mm)', digits=(6, 3))
    # Sprint 1.6 (fila 167, obs. 3): el Espacio útil también se parametriza
    # en la referencia (eje central a techo en enrollables, espacio entre
    # rodachinas en Onda Moderna).
    # Tubo: el Espacio útil llega como espacio_util a las fórmulas de
    # Ajustes › Tubo: alto y peso máximo (factor del alto máximo por espacio).
    espacio_util = FloatVacio(
        string='Espacio útil',
        help='En enrollables: variable espacio_util de las fórmulas de Ajustes › '
             'Tubo: alto y peso máximo (un factor; en la mayoría de las telas, 1). '
             'En Onda Moderna: espacio entre rodachinas (rodachinas = ancho / '
             'espacio + 1).')
    active = fields.Boolean(default=True)
    color_ids = fields.One2many('safra.fabric.color', 'fabric_id', string='Colores')
    # 24-nov (hallazgo R-028): con «Ver archivadas» el formulario muestra
    # también las líneas quitadas del portal (en gris, sin «Activo»), para su
    # trazabilidad; las repetidas y las de productos eliminados no. 25-nov:
    # por defecto solo las activas (Safra, 12-nov). La casilla no se guarda.
    ver_archivadas = fields.Boolean(
        string='Ver archivadas', compute='_compute_ver_archivadas', inverse='_inverse_ver_archivadas',
        help='Muestra también las líneas archivadas (en gris), con el motivo en «Archivada por». '
             'No cambia el portal, que solo ofrece las activas.')
    linea_todas_ids = fields.One2many(
        'safra.fabric.color', 'fabric_id', string='Atributos / Variables',
        context={'active_test': False},
        domain=['|', ('archivado_por', '=', False),
                ('archivado_por', 'not in', ('repetida', 'producto_eliminado'))])

    def _compute_ver_archivadas(self):
        self.ver_archivadas = False

    def _inverse_ver_archivadas(self):
        """Solo cambia lo que muestra el formulario; no hay nada que guardar."""

    def write(self, vals):
        res = super().write(vals)
        # 9-nov: archivar la referencia archiva sus líneas (y el producto de
        # cada una si no queda activo en otra referencia); desarchivarla
        # reactiva las que se archivaron por eso.
        if 'active' in vals and not self.env.context.get('safra_sync_activo'):
            Color = self.env['safra.fabric.color'].sudo().with_context(
                active_test=False, safra_sync_activo=True)
            if vals['active']:
                lineas = Color.search([('fabric_id', 'in', self.ids), ('archivado_por', '=', 'referencia')])
                lineas.write({'active': True, 'archivado_por': False})
            else:
                lineas = Color.search([('fabric_id', 'in', self.ids), ('active', '=', True)])
                lineas.write({'active': False, 'archivado_por': 'referencia'})
            lineas._sincronizar_producto_activo(bool(vals['active']))
        return res
    # Sistemas (productos) que admiten esta tela. El portal filtra la Referencia
    # por el sistema elegido; replicamos esa relación.
    system_ids = fields.Many2many(
        'safra.system', 'safra_fabric_system_rel', 'fabric_id', 'system_id',
        string='Sistemas',
    )

    # Punto 3 (OBS REU TELAS): disponibilidad por stock mínimo, configurado
    # en la REFERENCIA. Si el stock disponible de sus artículos está por
    # debajo del mínimo, la tela no se ofrece en el portal.
    cant_min_stock = FloatVacio(
        string='Cantidad mínima stock (m)', digits=(12, 2),
        help='Metros lineales mínimos de reserva. Con el mínimo configurado '
             '(> 0), la referencia solo aparece en el portal si el stock '
             'disponible de sus artículos lo supera. Vacío o en 0 no se valida.')
    warehouse_ids = fields.Many2many(
        'stock.warehouse', 'safra_fabric_warehouse_rel', 'fabric_id', 'warehouse_id',
        string='Bodegas para disponibilidad',
        help='Bodegas donde se consulta el stock para la disponibilidad del '
             'portal. Vacío = todas las bodegas.')
    stock_disponible = fields.Float(
        string='Stock disponible (m)', compute='_compute_stock_disponible',
        digits=(12, 2))

    def _fabric_products(self):
        # Las cantidades se validan con los productos asociados en Colores.
        self.ensure_one()
        return self.color_ids.mapped('product_tmpl_id')

    def _compute_stock_disponible(self):
        for rec in self:
            rec.stock_disponible = rec._stock_disponible()

    def _stock_disponible(self):
        """Stock disponible: suma del qty disponible de los artículos
        vinculados (productos de los colores y de la propia referencia),
        restringido a las bodegas configuradas si las hay."""
        self.ensure_one()
        products = self._fabric_products()
        if self.warehouse_ids:
            products = products.with_context(warehouse_id=self.warehouse_ids.ids)
        return sum(products.mapped('qty_available'))

    def action_view_stock(self):
        """Smart button: existencias de los artículos de la referencia en las
        bodegas configuradas."""
        self.ensure_one()
        domain = [
            ('product_id.product_tmpl_id', 'in', self._fabric_products().ids),
            ('location_id.usage', '=', 'internal'),
        ]
        if self.warehouse_ids:
            domain.append(('location_id.warehouse_id', 'in', self.warehouse_ids.ids))
        return {
            'type': 'ir.actions.act_window',
            'name': 'Existencias — %s' % self.name,
            'res_model': 'stock.quant',
            'view_mode': 'list',
            'domain': domain,
            'context': {'search_default_internal_loc': 1},
        }

    def _banderas_portal(self):
        """Marcas de la tela que muestran u ocultan campos del formulario
        («Requiere flag de tela» del Catálogo de campos). Barrido de la
        matriz (fila 124): las usa también el resumen del pedido."""
        self.ensure_one()
        return {
            'printable': self.is_printable,
            'doublefaced': self.is_doublefaced,
            # 'si_cliente' muestra la opción Atravesar Tela al cliente;
            # el tipo completo queda para la cascada de disponibilidad.
            'pierceable': self.pierceable_type == 'si_cliente',
            'sesgable': self.is_sesgable,
            # OBS 11-sep: Blackout Texturizado — habilita el catálogo de
            # diseños de textura.
            'texturable': self.is_texturable,
            # Sprint 1.5 (fila 109): telas que permiten bolsillo.
            'bolsillo': self.permite_bolsillo,
        }

    def _is_available_for_portal(self):
        """La referencia se ofrece mientras tenga al menos UN color con stock
        suficiente; el desplegable de colores muestra solo los que cumplen."""
        self.ensure_one()
        if not self.cant_min_stock:
            return True
        return any(c._is_available_for_portal() for c in self.color_ids)

    # Flags de parametrización que habilitan campos condicionales en el portal
    is_printable = fields.Boolean(
        string='Estampable',
        help='Si la tela admite estampación, habilita la sección Diseño de Impresión.',
    )
    # Punto 8 (OBS REU TELAS): renombrado de «Doblefaz» a «Tela al revés»;
    # vive únicamente en la referencia (se retiró U_Tela Al Reves del
    # maestro de productos).
    is_doublefaced = fields.Boolean(
        string='Tela al revés',
        help='Si la tela es doblefaz, habilita la opción ¿Tela al revés? '
             'en el portal.',
    )
    # Punto 7 (OBS REU TELAS): atravesable es un desplegable de 3 opciones.
    # 'si' = la fábrica puede atravesarla (la cascada de disponibilidad la
    # usa); 'si_cliente' = además el cliente puede pedirla atravesada (se
    # muestra la opción Atravesar Tela en el portal).
    pierceable_type = fields.Selection([
        ('no', 'No'),
        ('si', 'Sí'),
        ('si_cliente', 'Sí (cliente)'),
    ], string='Atravesable', required=True, default='no')

    # Punto 6 (OBS REU TELAS): U_Añadido vive en la referencia. Tercer paso
    # de la cascada de disponibilidad de tela (ancho → atravesable → añadido;
    # el añadido requiere que la tela sea atravesable).
    # Sprint 1.6 (fila 142, reunión 17-sep): independiente de Atravesable,
    # con el máximo de añadidos de la referencia.
    is_anadido = fields.Boolean(
        string='Añadido (U_Añadido)',
        help='Si la tela permite añadirle un pedazo cuando el ancho o el alto '
             'no alcanzan.',
    )
    max_anadidos = IntegerVacio(
        string='Máximo de añadidos',
        help='Cantidad máxima de añadidos que admite una persiana con esta tela.')
    # Revisión 17-sep: telas con franjas (Sheer Elegance y similares). La
    # distancia entre franjas varía por proveedor, así que un pedido
    # ALINEADO con esta marca exige la misma altura en todas las líneas
    # (misma referencia, color y altura) — validación obligatoria.
    # Pendientes 24-sep (10.3): «Tela con franjas» y «Familia Sheer» son lo
    # mismo — el check se retiró de la vista y la regla de altura del
    # alineado ahora mira is_sheer. El campo queda por compatibilidad (las
    # marcas que había ya se pasaron a Familia Sheer).
    has_franjas = fields.Boolean(
        string='Tela con franjas (obsoleto: usar Familia Sheer)',
        help='Obsoleto — fusionado con Familia Sheer.')

    # Revisión 17-sep: familias de tela para las reglas de los 2 en 1 y los
    # filtros de referencia (evitan listados/selecciones incorrectas).
    is_blackout = fields.Boolean(
        string='Familia Blackout',
        help='La referencia pertenece a la familia Blackout.')
    is_sheer = fields.Boolean(
        string='Familia Sheer',
        help='La referencia pertenece a la familia Sheer; los sistemas '
             '2 en 1 exigen una tela de esta familia.')
    # OBS REU GENERALES 11-sep: Blackout Texturizado. Safra (21-dic): se
    # maneja como Estampable: la referencia se marca y los colores que no se
    # texturizan se marcan «No texturizable» en sus líneas.
    is_texturable = fields.Boolean(
        string='Texturizable',
        help='La referencia se puede texturizar: el portal muestra el catálogo de diseños de '
             'textura para que el cliente escoja el que se imprime, salvo con los colores '
             'marcados «No texturizable».',
    )
    # Punto 14 (OBS REU TELAS): Sesgable vive en la referencia y hace match
    # con el campo «Sesgo» del portal: solo se muestra si la tela lo permite.
    is_sesgable = fields.Boolean(
        string='Sesgable',
        help='Si la tela permite sesgo, habilita el campo Sesgo en el '
             'portal; afecta cálculos de precios.',
    )
    # Revisión sprint 1 (f94): la cenefa en tela con corte «Entera» solo
    # está permitida en algunas telas.
    permite_cenefa_entera = fields.Boolean(
        string='Permite corte cenefa entera',
        help='Si la tela permite cortar la cenefa entera; si no, el corte '
             '«Cenefa Entera» se bloquea en el portal.',
    )
    # Sprint 1.5 (fila 109, U_Bolsillo): el Tamaño del bolsillo solo se
    # ofrece en las telas que lo permiten.
    permite_bolsillo = fields.Boolean(
        string='Permite bolsillo',
        help='Si la tela permite bolsillo (U_Bolsillo); si no, el portal no '
             'muestra el Tamaño del bolsillo y el pedido lo rechaza (E20035).',
    )

    @api.model
    def _seed_permite_bolsillo(self, _ids=None):
        """Sprint 1.5: una sola vez, marca «Permite bolsillo» en las telas
        que tienen algún artículo con U_Bolsillo en el maestro. Después la
        marca se administra en la referencia."""
        Param = self.env['ir.config_parameter'].sudo()
        marca = 'website_quotes_safra.seed_permite_bolsillo'
        if Param.get_param(marca):
            return
        for fabric in self.sudo().with_context(active_test=False).search([]):
            if any(c.product_tmpl_id.safra_u_bolsillo for c in fabric.color_ids):
                fabric.permite_bolsillo = True
        Param.set_param(marca, '1')


class SafraFabricColor(models.Model):
    _name = 'safra.fabric.color'
    _description = 'Color de Tela Safra'
    # 24-nov (hallazgos R-032/R-033): el orden de las líneas en el portal se
    # define arrastrándolas en Atributos / Variables; a igual orden, por nombre.
    _order = 'sequence, name'

    sequence = fields.Integer(string='Orden', default=10,
                              help='Orden en que el portal ofrece las líneas (se arrastran en la lista). '
                                   'A igual orden, por nombre.')

    def _de_las_telas(self, telas):
        """Los colores, cada uno en una de `telas`: al importar una lista desde
        Excel el color llega por su nombre, que se repite en muchas telas
        («Blanco»), y Odoo toma el primero que encuentra. Si no es de las
        telas de la fila, se cambia por el del mismo nombre en ellas."""
        res = self.browse()
        for color in self:
            if telas and color.fabric_id not in telas:
                propio = self.with_context(active_test=False).search(
                    [('fabric_id', 'in', telas.ids), ('name', '=', color.name)])
                if len(propio) > 1:
                    propio = propio.filtered('active')
                color = propio if len(propio) == 1 else color
            res |= color
        return res

    @api.model
    def name_search(self, name='', domain=None, operator='ilike', limit=100):
        res = super().name_search(name, domain, operator, limit)
        if not (name and operator == '=' and self.env.context.get('import_file')):
            return res
        # Al importar una lista exportada, sus filas pueden tener colores
        # archivados (un color que salió del portal sigue con su precio).
        if not res:
            res = super(SafraFabricColor, self.with_context(active_test=False)).name_search(
                name, domain, operator, limit)
        # El mismo nombre en varias telas no es ambiguo: el precio o el
        # descuento lo cambia por el de su tela (_de_las_telas). Sin esto la
        # pantalla de importar lo muestra como error.
        return res[:1]

    fabric_id = fields.Many2one('safra.fabric', string='Referencia', required=True, ondelete='cascade', index=True)
    # Con producto vinculado, el producto ES el color: nombre y código se
    # toman de él (Código cotizador / referencia interna). Sin producto
    # (catálogo precargado del portal) siguen siendo editables.
    # OJO: name y code usan computes SEPARADOS a propósito: el cliente web
    # envía name (dirty por onchange) pero no code (celda readonly); si
    # compartieran método, Odoo marcaría el grupo completo como asignado y el
    # código quedaría vacío al guardar.
    code = fields.Char(
        string='Código', compute='_compute_code_from_product',
        inverse='_inverse_keep', store=True, readonly=False,
        help='Con producto vinculado se toma del Código cotizador (o la '
             'referencia interna) del producto.')
    name = fields.Char(
        string='Color', compute='_compute_name_from_product',
        inverse='_inverse_keep', store=True, readonly=False,
        help='Con producto vinculado, el nombre del color es el del producto.')
    # U_color del artículo vinculado (catálogo de colores), solo lectura.
    u_color_id = fields.Many2one(
        'safra.color', string='U_color',
        related='product_tmpl_id.safra_u_color', readonly=True)
    # Safra (15-dic): en una referencia Estampable, los colores que no se
    # estampan (p. ej. los negros).
    no_estampable = fields.Boolean(
        string='No estampable',
        help='Este color no se estampa aunque la referencia sea Estampable: con él, el portal '
             'oculta «Diseño de impresión» y la validación V_ESTAMPADO_COLOR lo bloquea.')
    # Safra (21-dic): igual en una referencia Texturizable, los colores que
    # no se texturizan.
    no_texturizable = fields.Boolean(
        string='No texturizable',
        help='Este color no se texturiza aunque la referencia sea Texturizable: con él, el '
             'portal oculta «Diseño de Textura» y la validación V_TEXTURA_COLOR lo bloquea.')
    # Punto 17 (validado con el funcional): cómo se ve el color en el
    # portal — Etiqueta si está llena; si no, el U_color; si no, el nombre
    # del producto.
    etiqueta = fields.Char(
        string='Etiqueta',
        help='Nombre con el que este color se muestra en el portal. Vacío: '
             'se usa el U_color del producto y, en su defecto, el nombre '
             'del producto.')
    # 19-nov: cuando varias líneas comparten artículo (p. ej. Cover Light de
    # 1, 2 o 3 laterales), en los rieles y en los controles, el portal guarda
    # la línea («ref-<id>») y no el código del artículo.
    codigo_linea = fields.Char(
        string='ID de la línea', compute='_compute_codigo_linea',
        help='Con este código guarda el portal la línea cuando el código del '
             'artículo no basta para distinguirla: líneas con el mismo '
             'artículo, rieles y controles. En Precios › Variables por sistema '
             'es el «Código de la opción» de esas líneas.')
    active = fields.Boolean(default=True)
    # 9-nov: archivar es bidireccional entre el producto (Inventario) y su
    # línea en Referencias. Se guarda quién la archivó para reactivar al
    # desarchivar solo las que se archivaron por eso.
    archivado_por = fields.Selection(
        [('producto', 'Producto archivado'), ('referencia', 'Referencia archivada'),
         ('producto_eliminado', 'Producto eliminado'), ('repetida', 'Línea repetida'),
         ('atributo', 'Desmarcado como atributo'), ('u_referencia', 'Quitada del U_Referencia')],
        string='Archivada por', readonly=True, copy=False,
        help='Se archivó sola porque se archivó el producto en Inventario o la referencia '
             '(al desarchivarlos, la línea vuelve a estar activa), porque se eliminó el '
             'producto en Inventario, porque repetía, sin producto, otra línea de la '
             'referencia con el mismo código, porque al producto se le quitó «¿Es un '
             'atributo del cotizador?», o porque se quitó la '
             'referencia del U_Referencia del producto (vuelve a estar activa al ponerla '
             'otra vez). Vacío: se desmarcó Activo en la línea.')
    # Revisión 17-sep (apunte): los sistemas permitidos también se pueden
    # acotar POR ATRIBUTO — si el color tiene sistemas, solo se ofrece en
    # ellos; vacío hereda los de la referencia.
    system_ids = fields.Many2many(
        'safra.system', 'safra_fabric_color_system_rel', 'color_id', 'system_id',
        string='Sistemas (solo estos)',
        help='Si se llena, este color/atributo solo se ofrece en estos '
             'sistemas; vacío = aplica en todos los de la referencia.')

    # Reunión 13-oct (filas 56-57): en referencias de controles, para qué
    # motores sirve la línea (vacío = todos) y cuántos canales tiene. Un
    # mismo control del maestro puede ir en dos líneas (monocanal y
    # multicanal) con etiquetas distintas.
    motor_ids = fields.Many2many(
        'product.template', 'safra_fabric_color_motor_rel', 'color_id', 'motor_id',
        string='Motores (solo estos)', domain=[('safra_is_color', '=', True)],
        help='Motores con los que se ofrece este control; vacío = todos.')
    # Hallazgo R-077 (Safra): el descuento del motor sin control solo va con
    # las opciones de control marcadas (p. ej. «No Requiero Control», que se
    # ofrece solo con unos motores).
    con_descuento_sin_control = fields.Boolean(
        string='Descuento motor sin control',
        help='Controles: al elegir esta opción, el motor lleva el descuento «Motor sin control» (el de '
             'su opción en Precios › Variables por sistema o el de Ajustes). Las demás opciones, '
             'incluida «Sin control (canal de otra persiana)», no lo llevan.')
    canales = IntegerVacio(
        string='Canales',
        help='Canales del control en esta línea: 1 = monocanal (el portal no '
             'pide canal). Vacío: el U_Cantidad de canales del producto.')
    # Sprint 1.5 (fila 99): en referencias de rieles, Canales son las vías
    # del riel y Velcrado marca el riel de 6 con velcro.
    velcrado = fields.Boolean(
        string='Velcrado',
        help='Solo en referencias de rieles: la línea es el Riel Velcrado.')
    # Reunión 28-oct (fila 50): «el perfil sirve para todas las telas, pero
    # hay ciertas en las que no» (p. ej. un perfil redondo donde las telas
    # gruesas se atascan). Se marcan, por línea, las telas no compatibles.
    tela_excluida_ids = fields.Many2many(
        'safra.fabric', 'safra_fabric_color_tela_excluida_rel', 'color_id', 'tela_id',
        string='Telas no compatibles',
        domain=lambda self: self.env['safra.fabric']._domain_telas(),
        help='Con estas telas la línea no se ofrece en el portal y, si ya estaba '
             'elegida, no deja finalizar el pedido. Vacío: sirve con todas. Las líneas '
             'con el mismo nombre en el portal (p. ej. un perfil en varios colores) '
             'comparten la restricción: basta marcarla en una.')

    # Hallazgo R-034 (felpa del Cover Light): como las opciones del Catálogo de
    # campos, la línea se ofrece solo con lo elegido en otros campos (uno o
    # varios; se cumplen todos). Dos líneas con la misma etiqueta (p. ej. «Si»
    # con la felpa 5x5 y con la 5x7) se muestran como una sola opción y la que
    # se guarda es la que cumple sus condiciones (p. ej. según el Perfil).
    condicion_ids = fields.One2many(
        'safra.fabric.color.condicion', 'color_id', string='Se activa con',
        help='La línea solo se ofrece en el portal cuando lo elegido en cada uno de estos '
             'campos es uno de sus valores (se cumplen todos). Vacío: con cualquier valor.')
    condiciones_resumen = fields.Char(
        string='Se activa con', compute='_compute_condiciones_resumen',
        help='Condiciones de la línea: campo y valores que la activan (se cumplen todas). '
             'Se editan con el botón del embudo.')

    @api.depends('condicion_ids.field_id', 'condicion_ids.valores')
    def _compute_condiciones_resumen(self):
        for rec in self:
            rec.condiciones_resumen = ' · '.join(
                '%s: %s' % (c.field_id.name or '', c.valores or 'cualquier valor')
                for c in rec.condicion_ids) or False

    def _condiciones(self):
        """[(campo, valores)] de las condiciones «Se activa con» de la línea
        (hallazgo R-034); vacío si se ofrece con cualquier valor."""
        self.ensure_one()
        return [(c.field_id, c.valores) for c in self.condicion_ids if c.field_id]

    def action_condiciones(self):
        """Ventana para editar las condiciones «Se activa con» de la línea."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Se activa con · %s' % self._nombre_completo(con_etiqueta=True),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('website_quotes_safra.view_safra_fabric_color_condiciones_form').id, 'form')],
            'target': 'new',
        }

    def _telas_excluidas(self):
        """Telas con las que no sirve la opción del portal: las líneas de la
        referencia con el mismo nombre se muestran como una sola opción. 24-nov
        (hallazgo R-036): son las telas que NINGUNA de esas líneas acepta (p. ej.
        «Perfil Sheer Elegance Deluxe»: unas líneas no sirven con Sheer Screen y
        otras sí, y la opción debe ofrecerse). Antes bastaba una."""
        self.ensure_one()
        nombre = (self._portal_label() or '').strip().lower()
        hermanas = self.fabric_id.color_ids.filtered(
            lambda c: (c._portal_label() or '').strip().lower() == nombre)
        excluidas = self.tela_excluida_ids
        for linea in hermanas - self:
            excluidas &= linea.tela_excluida_ids
        return excluidas

    def _sirve_con_telas(self, telas):
        """La línea se puede usar con las telas de la persiana: ninguna es de
        sus no compatibles y, si la referencia restringe sus telas (reunión
        15-oct), alguna es de esas. Sin telas no hay restricción."""
        self.ensure_one()
        if not telas:
            return True
        if self._telas_excluidas() & telas:
            return False
        solo = self.fabric_id.tela_ids
        return not solo or bool(solo & telas)

    # Sprint 1.2 (pendiente 13-oct, comentario del 15-oct): en referencias de
    # motores, lo que antes estaba en el maestro del motor.
    requiere_rf = fields.Boolean(
        string='Requiere módulo RF',
        help='El motor necesita módulo/receptor RF: el portal pregunta el '
             'Módulo de Control RF.')
    rf_item_id = fields.Many2one(
        'product.template', string='Ítem módulo RF',
        help='Artículo del maestro del módulo/receptor RF de este motor.')
    requiere_cargador = fields.Boolean(
        string='Requiere cargador',
        help='Motor de batería: el portal pregunta ¿Requiere cargador?')
    cargador_item_id = fields.Many2one(
        'product.template', string='Ítem cargador',
        help='Artículo del maestro que se agrega como cargador cuando el '
             'cliente lo solicita.')
    # El control que el portal elige solo al escoger
    # este motor (el cliente lo puede cambiar).
    control_defecto_id = fields.Many2one(
        'safra.fabric.color', string='Control por defecto', ondelete='set null',
        domain="[('fabric_id.category_id.es_control', '=', True)]",
        help='Motores: el control que el portal deja elegido al escoger este motor, si sirve con él '
             '(columna Motores del control) y en el sistema. El cliente lo puede cambiar.')

    @api.model
    def _marcar_descuento_sin_control(self):
        """Hallazgo R-077, una sola vez por base: la opción «No Requiero
        Control» de las referencias de controles queda marcada con el
        descuento del motor sin control."""
        lineas = self.sudo().with_context(active_test=False).search(
            [('fabric_id.category_id.es_control', '=', True)])
        lineas.filtered(lambda l: 'no requier' in ' '.join(
            (l.etiqueta or '', l.name or '')).lower()).con_descuento_sin_control = True

    @api.model
    def _lineas_control(self, motor_product, system=None):
        """Líneas de la referencia de controles que sirven para el motor
        (columna Motores vacía = todos) y el sistema. None si todavía no hay
        referencias de controles (el control queda con sus opciones y las
        del kit motorizado)."""
        Fabric = self.env['safra.fabric'].sudo()
        fabrics = Fabric.search([('category_id.es_control', '=', True)])
        if not fabrics:
            return None
        if system:
            fabrics = fabrics.filtered(lambda f: not f.system_ids or system in f.system_ids)
        lineas = fabrics.mapped('color_ids').filtered(
            lambda l: l.active
            and (not l.system_ids or (system and system in l.system_ids))
            and (not l.motor_ids or (motor_product and motor_product in l.motor_ids)))
        return lineas.sorted(lambda l: (bool(l.product_tmpl_id), l.fabric_id.name or '', l.id))

    @api.model
    def _motores_desde_maestro(self, _ids=None):
        """Sprint 1.2 (pendiente 13-oct, comentario del 15-oct): una sola vez
        marca la categoría «Motor» como de motores y copia a cada línea de
        motor lo que tenía su producto en el maestro (módulo RF y cargador,
        con sus ítems). Después se administra en Referencias."""
        Param = self.env['ir.config_parameter'].sudo()
        marca = 'website_quotes_safra.motores_desde_maestro'
        if Param.get_param(marca):
            return True
        Option = self.env['safra.product.option'].sudo().with_context(active_test=False)
        if not Option.search_count([('type', '=', 'ref_categoria'), ('es_motor', '=', True)]):
            cat = self.env.ref('website_quotes_safra.popt_refcat_motor', raise_if_not_found=False) \
                or Option.search([('type', '=', 'ref_categoria'), ('name', '=ilike', 'motor')], limit=1)
            if cat:
                cat.es_motor = True
        lineas = self.sudo().with_context(active_test=False).search([
            ('fabric_id.category_id.es_motor', '=', True), ('product_tmpl_id', '!=', False)])
        for line in lineas:
            p = line.product_tmpl_id
            line.write({
                'requiere_rf': p.safra_u_requiere_interruptor_rf,
                'rf_item_id': p.safra_u_interruptor_item_id.id,
                'requiere_cargador': p.safra_u_requiere_cargador,
                'cargador_item_id': p.safra_u_cargador_item_id.id,
            })
        Param.set_param(marca, '1')
        return True

    def _compute_codigo_linea(self):
        for line in self:
            line.codigo_linea = 'ref-%d' % line.id if isinstance(line.id, int) else False

    def _valor_control(self):
        """Valor de la opción en el portal: '0' para «Sin control» (línea
        sin producto) y 'ref-<id>' para cada línea — un mismo control del
        maestro puede estar dos veces (monocanal / multicanal)."""
        self.ensure_one()
        return 'ref-%d' % self.id if self.product_tmpl_id else '0'

    @api.model
    def _linea_desde_valor(self, value):
        """Línea de referencia a partir del valor guardado en el portal
        ('ref-<id>' o el código de la línea)."""
        value = str(value or '')
        if value.startswith('ref-') and value[4:].isdigit():
            return self.sudo().with_context(active_test=False).browse(int(value[4:])).exists()
        if not value or value in ('0', 'sin'):
            return self.browse()
        return self._lineas_desde_valor(value)[:1]

    def _lineas_desde_valor(self, value, field=None, system=None):
        """Todas las líneas que pueden ser el valor guardado, las disponibles
        primero. Varias líneas pueden compartir producto y código y
        diferenciarse por la etiqueta (configuración de Safra; dependencias
        «eti:»), y el código puede estar también en líneas de otras
        referencias o inactivas. Con `field` y `system` se toman las que el
        portal ofrece en ese campo: las de su categoría de Referencias y las
        que aplican al sistema (sin sistemas = todos)."""
        value = str(value or '')
        Color = self.sudo().with_context(active_test=False)
        if value.startswith('ref-') and value[4:].isdigit():
            return Color.browse(int(value[4:])).exists()
        if not value or value in ('0', 'sin'):
            return Color.browse()
        lineas = Color.search([('code', '=', value)])
        if field and field.ref_category_id:
            del_campo = lineas.filtered(lambda l: l.fabric_id.category_id == field.ref_category_id)
            lineas = del_campo or lineas
        if system:
            del_sistema = lineas.filtered(
                lambda l: (not l.system_ids or system in l.system_ids)
                and (not l.fabric_id.system_ids or system in l.fabric_id.system_ids))
            lineas = del_sistema or lineas
        return lineas.sorted(lambda l: not l._disponible_por_activo())

    def _disponible_por_activo(self):
        """La línea, su referencia y su producto tienen la casilla Activo."""
        self.ensure_one()
        producto = self.product_tmpl_id.with_context(active_test=False)
        return bool(self.active and self.fabric_id.active and (not producto or producto.active))

    def _canales_portal(self):
        """Canales efectivos de la línea (la línea manda; el maestro es
        informativo y queda de respaldo)."""
        self.ensure_one()
        return self.canales or self.product_tmpl_id.safra_u_cantidad_canales or 0

    def _nombre_completo(self, con_etiqueta=False):
        """Nombre para el back office, donde «Blanco» se repite en muchas
        referencias: la referencia y el nombre de la línea (p. ej. «Perfil ·
        De Lujo Blanco»). `con_etiqueta` agrega la etiqueta del portal, para
        las líneas que comparten producto y nombre y solo la etiqueta las
        distingue (p. ej. Cover Light de 1, 2 o 3 laterales)."""
        self.ensure_one()
        referencia = (self.fabric_id.name or '').strip()
        linea = (self.name or self._portal_label() or '').strip()
        etiqueta = (self.etiqueta or '').strip() if con_etiqueta else ''
        if etiqueta and etiqueta.lower() not in linea.lower():
            linea = '%s (%s)' % (linea, etiqueta) if linea else etiqueta
        if referencia and not linea.lower().startswith(referencia.lower()):
            return '%s · %s' % (referencia, linea) if linea else referencia
        return linea or referencia

    def _portal_label(self):
        """Nombre a mostrar en el portal: Etiqueta → U_color → producto."""
        self.ensure_one()
        return (self.etiqueta
                or self.u_color_id.name
                or self.product_tmpl_id.name
                or self.name or self.code or '')

    def _hermanas_de_color(self, system=None):
        """Hallazgo R-024 (regla de Safra del 02-dic): los colores de la
        referencia que el portal muestra como uno solo: mismo nombre en el portal
        (Etiqueta → U_color → producto) y, si se da el sistema, que sirvan en él.
        Suelen ser la misma tela en rollos de distinto ancho (Gris 2,50 y Gris
        2,60 NFPA701)."""
        self.ensure_one()
        nombre = (self._portal_label() or '').strip().lower()
        sid = system.id if hasattr(system, 'id') else system
        return self.fabric_id.color_ids.filtered(
            lambda c: c.active and (c._portal_label() or '').strip().lower() == nombre
            and (not sid or not c.system_ids or sid in c.system_ids.ids))

    def _stock_disponible(self):
        """Stock del artículo del color, en las bodegas de la referencia."""
        self.ensure_one()
        product = self.product_tmpl_id
        if not product:
            return 0.0
        if self.fabric_id.warehouse_ids:
            product = product.with_context(warehouse_id=self.fabric_id.warehouse_ids.ids)
        return product.qty_available

    def _is_available_for_portal(self):
        """Disponibilidad POR COLOR: con mínimo configurado en la referencia,
        el color solo se ofrece si su artículo tiene stock suficiente."""
        self.ensure_one()
        if not self.fabric_id.cant_min_stock:
            return True
        return self._stock_disponible() >= self.fabric_id.cant_min_stock

    def _rollos_disponibles(self):
        """Pendiente 12.3 (Safra confirmó el 5-oct que los rollos son los
        LOTES): {lote: metros libres} del artículo del color, en las bodegas
        de la referencia (todas si no tiene). None si el artículo no se
        controla por lotes: entonces solo aplica la disponibilidad total."""
        self.ensure_one()
        tmpl = self.product_tmpl_id
        if not tmpl or tmpl.tracking == 'none':
            return None
        domain = [('product_id.product_tmpl_id', '=', tmpl.id),
                  ('location_id.usage', '=', 'internal'),
                  ('lot_id', '!=', False)]
        if self.fabric_id.warehouse_ids:
            domain.append(('location_id', 'child_of',
                           self.fabric_id.warehouse_ids.mapped('view_location_id').ids))
        rollos = {}
        for quant in self.env['stock.quant'].sudo().search(domain):
            libre = quant.quantity - quant.reserved_quantity
            if libre > 0:
                rollos[quant.lot_id] = rollos.get(quant.lot_id, 0.0) + libre
        return rollos

    def _en_cotizaciones(self):
        """Líneas de la referencia que alguna cotización usa."""
        Line = self.env['safra.quote.line'].sudo().with_context(active_test=False)
        return self.filtered(lambda c: Line.search_count(['|', '|', ('color_id', '=', c.id),
                                                          ('color_id_2', '=', c.id),
                                                          ('color_id_3', '=', c.id)]))

    @api.model
    def _quitar_por_producto_eliminado(self, productos):
        """13-nov (Safra): al eliminar el producto en Inventario su línea deja
        de salir en la referencia: se borra, o se archiva si una cotización la
        usa (la cotización conserva su color)."""
        lineas = self.sudo().with_context(active_test=False, safra_sync_activo=True,
                                          safra_desmarcando=True).search(
            [('product_tmpl_id', 'in', productos.ids)])
        usadas = lineas._en_cotizaciones()
        usadas.write({'active': False, 'archivado_por': 'producto_eliminado'})
        (lineas - usadas).unlink()

    def _quitar_por_no_atributo(self, productos):
        """24-nov (hallazgo R-030): al desmarcar «¿Es un atributo del
        cotizador?» el producto sale de Referencias. 25-nov: sus líneas se
        archivan («Desmarcado como atributo»), no se borran: conservan su
        configuración, se ven con «Ver archivadas» (R-028) y vuelven al marcar
        otra vez el atributo (R-029)."""
        self.sudo().with_context(active_test=False, safra_sync_activo=True, safra_desmarcando=True).search([
            ('product_tmpl_id', 'in', productos.ids),
            '|', ('archivado_por', '=', False),
            ('archivado_por', 'not in', ('repetida', 'producto_eliminado')),
        ]).write({'active': False, 'archivado_por': 'atributo'})

    def _reactivar_por_referencia(self, product, fabrics):
        """24-nov (hallazgo R-029): al volver a asociar el producto a una
        referencia (U_Referencia o «¿Es un atributo del cotizador?»), su línea
        archivada en esa referencia vuelve a estar activa (antes quedaba
        archivada y no aparecía). Las repetidas no se tocan."""
        if not fabrics:
            return
        Color = self.sudo().with_context(active_test=False, safra_sync_activo=True)
        if not product.active:
            # Producto archivado: la línea vuelve con él al desarchivarlo.
            Color.search([('product_tmpl_id', '=', product.id), ('fabric_id', 'in', fabrics.ids),
                          ('archivado_por', '=', 'u_referencia')]).write({'archivado_por': 'producto'})
            return
        Color.search([
            ('product_tmpl_id', '=', product.id), ('fabric_id', 'in', fabrics.ids),
            ('active', '=', False), ('archivado_por', '!=', 'repetida'),
        ]).write({'active': True, 'archivado_por': False})

    def _quitar_por_u_referencia(self, product, fabrics):
        """25-nov (hallazgos R-029/R-030): el U_Referencia del producto y su
        línea en la referencia son la misma asociación. Borrar la línea ya
        quitaba la referencia del U_Referencia (R-031); quitar la referencia
        del U_Referencia saca la línea de esa referencia: se archiva («Quitada
        del U_Referencia»), no se borra, para que conserve su configuración
        (etiqueta, imagen, orden), se vea con «Ver archivadas» (R-028) y vuelva
        a estar activa al poner otra vez la referencia (R-029)."""
        if not fabrics:
            return
        self.sudo().with_context(active_test=False, safra_sync_activo=True).search([
            ('product_tmpl_id', '=', product.id), ('fabric_id', 'in', fabrics.ids),
            '|', ('archivado_por', '=', False),
            ('archivado_por', 'not in', ('repetida', 'producto_eliminado', 'atributo')),
        ]).write({'active': False, 'archivado_por': 'u_referencia'})

    @api.model
    def _ajuste_productos_eliminados(self, _ids=None):
        """13-nov (Safra), una sola vez por base: las líneas de productos que
        ya se eliminaron en Inventario quedaron sin producto y seguían saliendo.
        Se reconocen porque conservan el código del producto y ya no hay
        ningún producto (ni archivado) con ese código; las líneas sin producto
        a propósito («Sin control», «No», tamaños de abrazadera) no tienen
        código (y las «Sin …»/«No» nunca se tocan). Se archivan (no se borran): dejan de salir y, si alguna fuera
        legítima, se reactiva."""
        Product = self.env['product.template'].sudo().with_context(active_test=False)
        sin_producto = self.sudo().with_context(active_test=False, safra_sync_activo=True).search(
            [('product_tmpl_id', '=', False), ('active', '=', True), ('code', '!=', False)])
        def opcion_sin(c):
            texto = ' '.join((c.etiqueta or c.name or '').lower().split())
            return texto.startswith('sin ') or texto in ('sin', 'no', 'ninguno', 'ninguna')
        huerfanas = sin_producto.filtered(lambda c: c.code.strip() and not opcion_sin(c) and not Product.search_count([
            '|', '|', ('safra_code', '=', c.code.strip()), ('default_code', '=', c.code.strip()),
            ('safra_item_code', '=', c.code.strip())]))
        huerfanas.write({'active': False, 'archivado_por': 'producto_eliminado'})
        _logger.info('Líneas de productos eliminados archivadas: %s',
                     ', '.join('%s · %s' % (c.fabric_id.name, c.code) for c in huerfanas) or 'ninguna')

    @api.model
    def _ajuste_lineas_sin_producto(self, _ids=None):
        """13-nov (Safra), una sola vez por base: líneas sin producto cuyo
        código es el de un producto que sí existe (quedaron así al eliminar y
        volver a crear el producto con el mismo código, o al crearlas solo con
        el código).
        - Si en la referencia ya hay una línea enlazada a ese producto, la sin
          producto es repetida: se archiva («Línea repetida»).
        - Si no, se enlaza al producto (solo si el código es de un único
          producto); con el producto archivado, la línea queda archivada."""
        Product = self.env['product.template'].sudo().with_context(active_test=False)
        Color = self.sudo().with_context(active_test=False, safra_sync_activo=True)
        sin_producto = Color.search([('product_tmpl_id', '=', False), ('active', '=', True),
                                     ('code', '!=', False)])
        repetidas, enlazadas = Color.browse(), Color.browse()
        for linea in sin_producto:
            codigo = (linea.code or '').strip()
            if not codigo:
                continue
            productos = Product.search(['|', '|', ('safra_code', '=', codigo), ('default_code', '=', codigo),
                                        ('safra_item_code', '=', codigo)])
            if not productos:
                continue
            if Color.search_count([('fabric_id', '=', linea.fabric_id.id), ('active', '=', True),
                                   ('product_tmpl_id', 'in', productos.ids)]):
                repetidas |= linea
            elif len(productos) == 1:
                vals = {'product_tmpl_id': productos.id}
                if not productos.active:
                    vals.update(active=False, archivado_por='producto')
                linea.write(vals)
                enlazadas |= linea
        repetidas.write({'active': False, 'archivado_por': 'repetida'})
        _logger.info('Líneas sin producto: %d repetidas archivadas, %d enlazadas a su producto (%s)',
                     len(repetidas), len(enlazadas),
                     ', '.join('%s · %s' % (c.fabric_id.name, c.code) for c in enlazadas) or 'ninguna')

    def unlink(self):
        """Sprint1-rev (17-sep): borrar un color usado por cotizaciones
        revienta con un error de base de datos ilegible — mejor explicar y
        ofrecer el archivado."""
        Line = self.env['safra.quote.line'].sudo().with_context(active_test=False)
        for color in self:
            used = Line.search_count(['|', '|', ('color_id', '=', color.id),
                                      ('color_id_2', '=', color.id),
                                      ('color_id_3', '=', color.id)])
            if used:
                raise UserError(
                    'El color «%s» no se puede eliminar porque %d cotización(es) '
                    'lo usan. Desmarca su casilla «Activo» para archivarlo: deja '
                    'de ofrecerse en el portal sin perder el histórico.'
                    % (color.display_name, used))
        pares = [(c.product_tmpl_id, c.fabric_id) for c in self if c.product_tmpl_id]
        res = super().unlink()
        self._quitar_u_referencia(pares)
        # 24-nov (hallazgo R-031): el producto que ya no queda en ninguna
        # referencia deja de ser atributo del cotizador.
        if not self.env.context.get('safra_desmarcando'):
            Color = self.sudo().with_context(active_test=False)
            sueltos = self.env['product.template'].sudo().browse(
                list({p.id for p, _f in pares})).exists().filtered(
                lambda p: p.safra_is_color and not Color.search_count([('product_tmpl_id', '=', p.id)]))
            sueltos.with_context(safra_desmarcando=True).write({'safra_is_color': False})
        return res

    # 27-oct: el depends había quedado pegado a unlink (22-sep) y el nombre
    # de las líneas nuevas con producto quedaba vacío.
    @api.depends('product_tmpl_id', 'product_tmpl_id.name', 'fabric_id.name')
    def _compute_name_from_product(self):
        for rec in self:
            if rec.product_tmpl_id:
                # El artículo del maestro se llama "Referencia + Color" (como
                # en SAP); el desplegable del portal muestra solo el color.
                pname = rec.product_tmpl_id.name or ''
                fname = rec.fabric_id.name or ''
                if fname and pname.lower().startswith(fname.lower() + ' '):
                    rec.name = pname[len(fname) + 1:] or pname
                else:
                    rec.name = pname
            else:
                # Conserva el valor manual; sin nombre, usa el código (el
                # nombre está oculto en la vista: el producto es el color).
                rec.name = rec.name or rec.code

    @api.depends('product_tmpl_id', 'product_tmpl_id.safra_code',
                 'product_tmpl_id.default_code')
    def _compute_code_from_product(self):
        for rec in self:
            product = rec.product_tmpl_id
            if product:
                rec.code = product._safra_quoter_code() or rec.code
            else:
                rec.code = rec.code

    def _inverse_keep(self):
        # La escritura manual solo aplica a colores sin producto vinculado.
        pass

    @api.model_create_multi
    def create(self, vals_list):
        # El cliente web envía code/name en falso junto al producto (la celda
        # es readonly dinámico); si llegan vacíos con producto, se descartan
        # para que el cálculo desde el producto SÍ corra.
        for vals in vals_list:
            if vals.get('product_tmpl_id'):
                for key in ('code', 'name'):
                    if key in vals and not vals[key]:
                        vals.pop(key)
        records = super().create(vals_list)
        # Respaldo: el nombre está oculto en la vista (el producto es el
        # color); un color creado solo con código toma el código como nombre.
        relleno = self.env['product.template']._SAFRA_CODE_RELLENO
        for rec in records:
            if not rec.name and rec.code and rec.code not in relleno:
                rec.name = rec.code
        records._agregar_u_referencia()
        return records

    def write(self, vals):
        # 9-nov: archivar o activar la línea a mano borra la marca de quién
        # la archivó y lleva el cambio al producto.
        sincroniza = 'active' in vals and not self.env.context.get('safra_sync_activo')
        if sincroniza:
            vals = dict(vals, archivado_por=False)
        # Misma protección al editar: con producto vinculado, un code/name
        # vacío enviado por el cliente no pisa el valor calculado.
        has_product = vals.get('product_tmpl_id') or (self and all(r.product_tmpl_id for r in self))
        if has_product:
            for key in ('code', 'name'):
                if key in vals and not vals[key]:
                    vals.pop(key)
        cambia = 'product_tmpl_id' in vals or 'fabric_id' in vals
        antes = [(c.product_tmpl_id, c.fabric_id) for c in self if c.product_tmpl_id] if cambia else []
        res = super().write(vals)
        if sincroniza:
            self._sincronizar_producto_activo(bool(vals['active']))
        if cambia:
            # Primero se quita: al escribir el U_Referencia el producto
            # recrea las líneas que le falten, y la referencia anterior
            # todavía estaría en su lista.
            self._quitar_u_referencia(antes)
            self._agregar_u_referencia()
        return res

    @api.model
    def _ajuste_activo_productos(self, _ids=None):
        """9-nov, una sola vez por base: las líneas activas cuyo producto ya
        estaba archivado en Inventario se archivan (marcadas «Producto
        archivado», para que vuelvan si el producto se desarchiva)."""
        Param = self.env['ir.config_parameter'].sudo()
        marca = 'website_quotes_safra.ajuste_activo_productos'
        if Param.get_param(marca):
            return
        Param.set_param(marca, '1')
        lineas = self.sudo().with_context(active_test=False, safra_sync_activo=True).search([
            ('active', '=', True), ('product_tmpl_id', '!=', False), ('product_tmpl_id.active', '=', False)])
        lineas.write({'active': False, 'archivado_por': 'producto'})

    def _sincronizar_producto_activo(self, activo):
        """Al activar la línea, su producto se activa. 24-nov (hallazgos
        R-027/R-028): archivar la línea solo la quita del portal; el producto
        no se archiva y la línea sigue en la referencia (trazabilidad). Antes
        (9-nov) se archivaba el producto si no quedaba en otra referencia."""
        if not activo:
            return
        productos = self.mapped('product_tmpl_id').sudo().with_context(
            active_test=False, safra_sync_activo=True)
        productos.filtered(lambda p: not p.active).write({'active': True})

    # Reunión 09-oct (fila 19): sincronía en el otro sentido. Hasta ahora
    # el U_Referencia del producto creaba la línea en Referencias; ahora
    # agregar (o cambiar) una línea con producto en Referencias lo agrega
    # al U_Referencia del producto, y quitarla lo saca si el producto ya no
    # queda en ninguna línea de esa referencia (activa o archivada).
    def _agregar_u_referencia(self):
        for color in self.filtered('product_tmpl_id'):
            product = color.product_tmpl_id.sudo()
            if color.fabric_id not in product.safra_u_referencia_ids:
                # Viene de la línea: no es «volver a asociar» (no reactiva nada).
                product.with_context(safra_desde_linea=True).write(
                    {'safra_u_referencia_ids': [(4, color.fabric_id.id)]})

    def _quitar_u_referencia(self, pares):
        Color = self.sudo().with_context(active_test=False)
        for product, fabric in set(pares):
            if not product.exists() or not fabric.exists():
                continue
            if fabric not in product.safra_u_referencia_ids:
                continue
            if not Color.search_count([('fabric_id', '=', fabric.id),
                                       ('product_tmpl_id', '=', product.id)]):
                product.sudo().with_context(safra_desde_linea=True).write({'safra_u_referencia_ids': [(3, fabric.id)]})
    # Imagen del producto (tela + color), mostrada en la ficha técnica del portal.
    image = fields.Image(string='Imagen producto', max_width=512, max_height=512)

    # En SAP cada tela+color es un artículo: relación al producto puntual.
    product_tmpl_id = fields.Many2one(
        'product.template', string='Producto (color)', ondelete='set null',
        domain=[('safra_is_color', '=', True)],
        help='Artículo del maestro (marcado "Es color del cotizador") para '
             'esta combinación de referencia y color.')


class SafraFabricColorCondicion(models.Model):
    """Hallazgo R-034: una condición de la línea de Referencias — el campo y
    los valores con los que se ofrece. La línea puede tener varias (2, 3…
    campos) y se cumplen todas."""
    _name = 'safra.fabric.color.condicion'
    _description = 'Condición de una línea de Referencias'
    _order = 'sequence, id'

    color_id = fields.Many2one('safra.fabric.color', string='Línea', required=True,
                               ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    field_id = fields.Many2one('safra.field', string='Campo', required=True, ondelete='cascade')
    valores = fields.Char(
        string='Valores',
        help="Códigos (columna Valor) del campo que activan la línea, separados por coma; "
             "'!' adelante para «ninguno de estos». Casilla: 1 = marcada, not-selected = sin "
             "marcar. not-selected = campo vacío (sin elegir). En un campo de Referencias: "
             "eti:Etiqueta (la etiqueta de la opción elegida) o ref:CÓDIGO (su referencia), "
             "p. ej. eti:Perfil Estandar o !eti:Perfil Estandar. Vacío = con cualquier valor "
             "elegido. Más en la pestaña «Ayuda de las fórmulas».")
