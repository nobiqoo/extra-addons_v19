# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..tools import forecast_engine

PERIOD_DAYS = {'day': 1.0, 'week': 7.0, 'month': 30.4}
SEASON_LENGTH = {'day': 7, 'week': 52, 'month': 12}


class DemandPlanningProfile(models.Model):
    _name = 'demand.planning.profile'
    _description = 'Perfil de planeación de la demanda'
    _inherit = ['mail.thread']
    _parent_store = True
    _order = 'sequence, complete_name'
    _rec_name = 'complete_name'

    # Parameters a child profile inherits from its parent until it overrides them
    PARAM_FIELDS = [
        'period', 'horizon', 'history_periods', 'history_source', 'date_base', 'subtract_returns',
        'estimate_lost_sales', 'method', 'error_metric', 'validation_periods', 'interval_level',
        'outlier_method', 'outlier_threshold', 'outlier_treatment', 'level_shift_periods',
        'order_peak_factor', 'service_level', 'safety_stock_method', 'safety_stock_fixed',
        'safety_stock_days', 'lead_time_source', 'lead_time_percentile', 'lead_time_alert_percent',
        'lot_policy', 'lot_qty', 'lot_min', 'lot_periods', 'order_cost', 'holding_cost_percent',
        'planning_mode', 'auto_replenish', 'frozen_periods', 'orderpoint_basis', 'orderpoint_change_percent',
        'orderpoint_update_mode',
    ]

    name = fields.Char('Nombre', required=True, translate=True, tracking=True)
    complete_name = fields.Char('Nombre completo', compute='_compute_complete_name', store=True, recursive=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', default=lambda self: self.env.company,
                                 help='Vacío: el perfil sirve a todas las compañías.')
    parent_id = fields.Many2one(
        'demand.planning.profile', 'Perfil padre', index=True, ondelete='restrict', tracking=True,
        help='El perfil toma todos los parámetros del padre, salvo los que cambie en este perfil. '
             'Un cambio en el padre se propaga a los hijos en los parámetros que no hayan sobrescrito.')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('demand.planning.profile', 'parent_id', 'Perfiles hijos')
    overridden_fields = fields.Json(
        'Parámetros propios', copy=False, default=list,
        help='Parámetros que este perfil cambió frente a su padre.')
    overridden_display = fields.Char('Parámetros sobrescritos', compute='_compute_overridden_display')
    description = fields.Html('Cuándo usarlo', translate=True)

    # ── Periodo y horizonte ─────────────────────────────────────────────────
    period = fields.Selection(
        [('day', 'Día'), ('week', 'Semana'), ('month', 'Mes')], 'Periodo', required=True, default='month',
        tracking=True,
        help='Unidad de tiempo en la que se mide la historia y se pronostica. Conviene que coincida con '
             'el periodo del Plan Maestro de Producción (Ajustes de Fabricación).')
    horizon = fields.Integer(
        'Horizonte de pronóstico', default=12, required=True, tracking=True,
        help='Cuántos periodos hacia adelante se pronostican. Debe cubrir al menos el lead time acumulado '
             'más el pico de temporada.')
    history_periods = fields.Integer(
        'Ventana de historia', default=36, required=True,
        help='Cuántos periodos hacia atrás se leen. Para detectar estacionalidad hacen falta al menos '
             'dos temporadas completas (24 meses).')
    frozen_periods = fields.Integer(
        'Periodos congelados', default=1,
        help='Periodos más cercanos que la publicación no modifica en el MPS si ya tienen órdenes lanzadas.')

    # ── Historia ────────────────────────────────────────────────────────────
    history_source = fields.Selection(
        [('sale', 'Pedidos de venta confirmados'),
         ('invoice', 'Facturas de cliente'),
         ('delivery', 'Entregas a clientes')], 'Fuente de la historia', required=True, default='sale',
        tracking=True,
        help='Pedidos: mide la demanda tal como la pidió el cliente (recomendado). Facturas: lo vendido '
             'contablemente. Entregas: lo despachado, que ya trae los quiebres de stock.')
    date_base = fields.Selection(
        [('order', 'Fecha del pedido'), ('requested', 'Fecha solicitada por el cliente')], 'Fecha base',
        required=True, default='order',
        help='Solo para la fuente Pedidos. La fecha solicitada usa la fecha de compromiso del pedido '
             'cuando existe.')
    subtract_returns = fields.Boolean(
        'Restar devoluciones', default=True,
        help='Resta las devoluciones de clientes (entradas desde clientes o notas crédito) del periodo.')
    estimate_lost_sales = fields.Boolean(
        'Estimar venta perdida por quiebres', default=True,
        help='En los días con stock en cero suma la demanda que se habría vendido, con el promedio diario '
             'de los días con disponibilidad, para no pronosticar sobre una demanda artificialmente baja.')
    outlier_method = fields.Selection(
        [('none', 'No detectar'), ('std', 'Desviación estándar'), ('iqr', 'Rango intercuartil')],
        'Detección de atípicos', required=True, default='iqr',
        help='Desviación estándar: marca lo que supera la media + k desviaciones. Rango intercuartil: '
             'marca lo que supera el tercer cuartil + k rangos; es más robusto con pocos datos.')
    outlier_threshold = fields.Float(
        'Sensibilidad (k)', default=1.5,
        help='Cuanto más alto, menos periodos se marcan. Usual: 3 con desviación estándar, 1,5 con '
             'rango intercuartil.')
    outlier_treatment = fields.Selection(
        [('exclude', 'Excluir (reemplazar por el promedio)'),
         ('cap', 'Recortar al límite'),
         ('median', 'Reemplazar por la mediana'),
         ('keep', 'Conservar')], 'Tratamiento de atípicos', required=True, default='cap',
        help='Qué valor usa el pronóstico para un periodo atípico mientras el planificador no decida otra cosa.')
    level_shift_periods = fields.Integer(
        'Periodos para cambio de nivel', default=3,
        help='Si los últimos N periodos superan el límite, la demanda cambió de nivel: no se tratan como atípicos.')
    order_peak_factor = fields.Float(
        'Factor de pedido no recurrente', default=4.0,
        help='Al confirmar un pedido, una línea que supere este número de veces la demanda promedio por '
             'periodo del producto se marca como candidata a demanda no recurrente para que el planificador '
             'la revise.')

    # ── Pronóstico ──────────────────────────────────────────────────────────
    method = fields.Selection(
        lambda self: [('auto', 'Automático (mejor método)')] + forecast_engine.method_selection(),
        'Método de pronóstico', required=True, default='auto', tracking=True,
        help='Automático: el sistema prueba los métodos que aplican al patrón de demanda del producto sobre '
             'los últimos periodos y escoge el de menor error.')
    error_metric = fields.Selection(
        [('wape', 'WAPE (error ponderado)'), ('mape', 'MAPE'), ('mae', 'MAE (error absoluto)'),
         ('bias', 'Sesgo')], 'Criterio de error', required=True, default='wape',
        help='Medida con la que se elige el mejor método. WAPE es la más estable con periodos en cero.')
    validation_periods = fields.Integer(
        'Periodos de validación', default=6,
        help='Últimos periodos que se esconden a cada método para medir su error.')
    interval_level = fields.Float(
        'Confianza del rango (%)', default=80.0,
        help='Probabilidad de que la demanda real quede entre el pronóstico bajo y el alto.')

    # ── Stock de seguridad ──────────────────────────────────────────────────
    service_level = fields.Float(
        'Nivel de servicio (%)', default=95.0, tracking=True,
        help='Probabilidad de no quedarse sin stock durante el lead time. Subirlo de 95 a 99 aumenta el '
             'stock de seguridad cerca de 40 %.')
    safety_stock_method = fields.Selection(
        [('service', 'Por nivel de servicio'), ('days', 'Días de cobertura'), ('fixed', 'Cantidad fija')],
        'Stock de seguridad', required=True, default='service', tracking=True,
        help='Por nivel de servicio: SS = Z · √(LT · σd² + d² · σLT²), usa la variabilidad de la demanda '
             'base y del lead time real.')
    safety_stock_fixed = fields.Float('Cantidad fija de seguridad')
    safety_stock_days = fields.Float('Días de cobertura de seguridad', default=15.0)

    # ── Lead time ───────────────────────────────────────────────────────────
    lead_time_source = fields.Selection(
        [('theoretical', 'Teórico (tarifa de proveedor / lista de materiales)'),
         ('real_mean', 'Real promedio'),
         ('real_percentile', 'Real en percentil')], 'Lead time a usar', required=True, default='real_percentile',
        tracking=True,
        help='El real se mide desde la confirmación de la orden de compra hasta la recepción, y desde el '
             'inicio hasta el fin de las órdenes de fabricación. Si no hay mediciones se usa el teórico.')
    lead_time_percentile = fields.Float(
        'Percentil', default=80.0,
        help='P80: el lead time que se cumple en 8 de cada 10 entregas.')
    lead_time_alert_percent = fields.Float(
        'Alerta de desviación (%)', default=30.0,
        help='Se alerta cuando el lead time real se aleja más de este porcentaje del teórico.')

    # ── Lote y reabastecimiento ─────────────────────────────────────────────
    lot_policy = fields.Selection(
        [('lot_for_lot', 'Lote a lote'), ('fixed', 'Lote fijo'), ('periods', 'Cobertura de N periodos'),
         ('eoq', 'Lote económico (EOQ)')], 'Política de lote', required=True, default='lot_for_lot',
        help='Lote a lote: pide exactamente lo que falta. Fijo: siempre la misma cantidad. Cobertura: lo '
             'que se vende en N periodos. EOQ: equilibra costo de pedir y costo de mantener.')
    lot_qty = fields.Float('Cantidad del lote fijo')
    lot_min = fields.Float('Cantidad mínima a reabastecer')
    lot_periods = fields.Integer('Periodos de cobertura', default=1)
    order_cost = fields.Float('Costo de emitir un pedido', help='Para el EOQ, en moneda de la compañía.')
    holding_cost_percent = fields.Float(
        'Costo anual de mantener (%)', default=20.0,
        help='Para el EOQ: porcentaje del costo del producto que cuesta mantenerlo un año en inventario.')
    planning_mode = fields.Selection(
        [('mps', 'Plan Maestro de Producción (MPS)'), ('orderpoint', 'Reglas de reabastecimiento mín/máx'),
         ('none', 'Solo pronosticar')], 'Planear con', required=True, default='mps', tracking=True,
        help='Cada producto se planea por MPS o por reglas mín/máx, nunca por ambos: Odoo advierte que '
             'combinarlos genera órdenes innecesarias.')
    auto_replenish = fields.Boolean(
        'Reabastecer automáticamente',
        help='MPS: deja el producto en disparo automático, y el cron del MPS lanza las órdenes según el '
             'lead time. Mín/máx: deja la regla en disparo automático.')

    orderpoint_basis = fields.Selection(
        [('forecast', 'Pronóstico de los próximos periodos (dinámico)'), ('average', 'Demanda promedio (fijo)')],
        'Base del mín/máx', required=True, default='forecast', tracking=True,
        help='Dinámico: el mínimo cubre la demanda pronosticada durante el lead time que empieza hoy, así que sube '
             'antes de la temporada alta y baja después; se recalcula cada día con el último plan publicado. '
             'Fijo: el mínimo se calcula con la demanda promedio por periodo.')
    orderpoint_change_percent = fields.Float(
        'Cambio mínimo para actualizar (%)', default=5.0,
        help='El recálculo diario solo cambia la regla si el mínimo o el máximo varían más de este porcentaje, '
             'para no mover compras por variaciones irrelevantes.')

    orderpoint_update_mode = fields.Selection(
        [('auto', 'Aplicar automáticamente y avisar'), ('suggest', 'Solo sugerir: el planificador aprueba')],
        'Actualización del mín/máx', required=True, default='auto', tracking=True,
        help='Aplicar: el recálculo diario cambia la regla y avisa al planificador con el antes y el después. '
             'Sugerir: deja la sugerencia de cambio para que el planificador la apruebe o la rechace. Una regla '
             'modificada a mano siempre recibe sugerencias, nunca cambios automáticos.')

    item_count = fields.Integer(compute='_compute_item_count')

    _check_percentages = models.Constraint(
        'CHECK(service_level > 0 AND service_level < 100 AND interval_level > 0 AND interval_level < 100)',
        'El nivel de servicio y la confianza del rango deben estar entre 0 y 100.',
    )

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for profile in self:
            if profile.parent_id:
                profile.complete_name = '%s / %s' % (profile.parent_id.complete_name, profile.name)
            else:
                profile.complete_name = profile.name

    @api.depends('overridden_fields', 'parent_id')
    def _compute_overridden_display(self):
        for profile in self:
            if not profile.parent_id:
                profile.overridden_display = False
                continue
            names = [profile._fields[f].get_description(self.env)['string']
                     for f in profile.overridden_fields or [] if f in profile._fields]
            profile.overridden_display = ', '.join(names) or _('Ninguno: todo se hereda del padre')

    def _compute_item_count(self):
        counts = dict(self.env['demand.planning.item']._read_group(
            [('profile_id', 'in', self.ids)], ['profile_id'], ['__count']))
        for profile in self:
            profile.item_count = counts.get(profile, 0)

    @api.constrains('parent_id')
    def _check_parent_id(self):
        if self._has_cycle():
            raise ValidationError(_('Un perfil no puede ser su propio padre.'))

    @api.constrains('horizon', 'history_periods', 'validation_periods', 'lot_periods')
    def _check_periods(self):
        for profile in self:
            if profile.horizon < 1 or profile.history_periods < 3:
                raise ValidationError(_('El horizonte debe ser de al menos 1 periodo y la historia de al menos 3.'))
            if profile.validation_periods >= profile.history_periods:
                raise ValidationError(_('Los periodos de validación deben ser menos que la ventana de historia.'))

    # ── Herencia ────────────────────────────────────────────────────────────

    def _parent_values(self, parent):
        return {name: parent._fields[name].convert_to_write(parent[name], parent) for name in self.PARAM_FIELDS}

    @api.onchange('parent_id')
    def _onchange_parent_id(self):
        if self.parent_id:
            overridden = set(self.overridden_fields or [])
            for name, value in self._parent_values(self.parent_id).items():
                if name not in overridden:
                    self[name] = value

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('parent_id') and 'overridden_fields' not in vals:
                parent = self.browse(vals['parent_id'])
                inherited = self._parent_values(parent)
                vals['overridden_fields'] = sorted(
                    name for name in self.PARAM_FIELDS if name in vals and vals[name] != inherited[name])
                for name, value in inherited.items():
                    vals.setdefault(name, value)
        return super().create(vals_list)

    def write(self, vals):
        params = {name: value for name, value in vals.items() if name in self.PARAM_FIELDS}
        if params and not self.env.context.get('demand_planning_propagate'):
            for profile in self.filtered('parent_id'):
                inherited = self._parent_values(profile.parent_id)
                overridden = set(profile.overridden_fields or [])
                for name, value in params.items():
                    if value != inherited[name]:
                        overridden.add(name)
                    else:
                        overridden.discard(name)
                profile.overridden_fields = sorted(overridden)
        result = super().write(vals)
        if 'parent_id' in vals:
            for profile in self.filtered('parent_id'):
                profile.action_reset_from_parent(keep_overrides=True)
        if params:
            self._propagate_to_children(params)
        return result

    def _propagate_to_children(self, params):
        for child in self.child_ids:
            overridden = set(child.overridden_fields or [])
            child_vals = {name: value for name, value in params.items() if name not in overridden}
            if child_vals:
                child.with_context(demand_planning_propagate=True).write(child_vals)

    def action_reset_from_parent(self, keep_overrides=False):
        for profile in self.filtered('parent_id'):
            overridden = set(profile.overridden_fields or []) if keep_overrides else set()
            vals = {name: value for name, value in self._parent_values(profile.parent_id).items()
                    if name not in overridden}
            profile.with_context(demand_planning_propagate=True).write(dict(vals, overridden_fields=sorted(overridden)))
        return True

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        return [dict(vals, name=_('%s (copia)', profile.name)) for profile, vals in zip(self, vals_list)]

    # ── Valores derivados ───────────────────────────────────────────────────

    @property
    def period_days(self):
        return PERIOD_DAYS[self.period]

    @property
    def season_length(self):
        return SEASON_LENGTH[self.period]

    def action_view_items(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mrp_demand_planning.action_demand_planning_item')
        action['domain'] = [('profile_id', '=', self.id)]
        return action
