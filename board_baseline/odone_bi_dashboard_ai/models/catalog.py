"""Business labels and reusable BI metadata; never sends business rows to a provider."""
import math
import re

from odoo import api, fields, models, release, _
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain

from odoo.addons.odone_bi_dashboard.models.bi_data_source import (
    DISCOVERABLE_TYPES, NUMERIC_TYPES, X2MANY_TYPES, is_filterable_collection,
)

from .assistant import normalized


PROFILES = {
    'sales': ('Ventas confirmadas', 'sale.order', 'date_order', [('state', '=', 'sale')],
              [('date_order', 'Fecha de confirmación'), ('create_date', 'Fecha de creación del pedido'),
               ('partner_id', 'Cliente'), ('user_id', 'Asesor'), ('team_id', 'Equipo'), ('amount_untaxed', 'Venta sin impuestos'), ('amount_total', 'Venta con impuestos'), ('state', 'Estado'), ('currency_rate', 'Tasa del pedido'),
               ('order_line', 'Líneas del pedido de venta'), ('tag_ids', 'Etiquetas del pedido de venta')], 'ventas pedidos asesores comercial confirmación creación cotización'),
    'invoices': ('Facturas de clientes', 'account.move', 'invoice_date', [('state', '=', 'posted'), ('move_type', 'in', ['out_invoice', 'out_refund'])],
                 [('name', 'Factura'), ('invoice_date', 'Fecha de factura'), ('invoice_date_due', 'Vencimiento'), ('partner_id', 'Cliente'), ('invoice_user_id', 'Asesor'), ('amount_total_signed', 'Facturación con impuestos · Moneda de la compañía'), ('amount_untaxed_signed', 'Facturación sin impuestos · Moneda de la compañía'), ('amount_residual_signed', 'Saldo pendiente actual'), ('payment_state', 'Estado de pago'), ('move_type', 'Tipo de documento'), ('state', 'Estado contable'),
                  ('invoice_line_ids', 'Líneas de factura')], 'facturas facturación cartera pagos vencimientos cobros'),
    'accounting': ('Apuntes contables registrados', 'account.move.line', 'date', [('parent_state', '=', 'posted')],
                   [('date', 'Fecha contable'), ('account_id', 'Cuenta contable'), ('partner_id', 'Tercero'), ('move_id', 'Documento'), ('journal_id', 'Diario'), ('debit', 'Débito'), ('credit', 'Crédito'), ('balance', 'Saldo contable'), ('date_maturity', 'Vencimiento')], 'contabilidad financiero ingresos gastos costos resultados cartera rotación'),
    'purchases': ('Compras confirmadas', 'purchase.order', 'date_order', [('state', 'in', ['purchase', 'done'])],
                  [('name', 'Pedido de compra'), ('date_order', 'Fecha de compra'), ('partner_id', 'Proveedor'), ('user_id', 'Comprador'), ('amount_untaxed', 'Compra sin impuestos'), ('amount_total', 'Compra con impuestos'), ('state', 'Estado'),
                   ('order_line', 'Líneas del pedido de compra')], 'compras proveedores abastecimiento'),
    'customers': ('Clientes', 'res.partner', False, [('customer_rank', '>', 0)],
                  [('name', 'Cliente'), ('email', 'Correo'), ('user_id', 'Asesor'), ('city', 'Ciudad'), ('state_id', 'Departamento'), ('country_id', 'País'), ('customer_rank', 'Actividad comercial'),
                   ('category_id', 'Etiquetas del contacto')], 'clientes contactos terceros ciudades'),
    'opportunities': ('Oportunidades comerciales', 'crm.lead', 'create_date', [('type', '=', 'opportunity')],
                      [('name', 'Oportunidad'), ('partner_id', 'Cliente'), ('create_date', 'Fecha de creación'),
                       ('user_id', 'Asesor'), ('stage_id', 'Etapa'), ('expected_revenue', 'Ingreso esperado'),
                       ('probability', 'Probabilidad'), ('date_deadline', 'Cierre previsto')], 'crm oportunidades embudo ventas'),
    'employee_departures': (
        'Bajas de empleados', 'hr.employee', 'departure_date',
        [('active', 'in', [True, False]), ('departure_date', '!=', False)],
        [('name', 'Empleado'), ('active', 'Activo'), ('departure_date', 'Fecha de salida'),
         ('department_id', 'Departamento'), ('departure_reason_id', 'Motivo de salida'),
         ('company_id', 'Compañía')],
        'recursos humanos gestion humana personal empleados bajas salidas motivos rotacion desvinculacion',
    ),
    'deliveries': ('Entregas realizadas', 'stock.picking', 'date_done', [('state', '=', 'done'), ('picking_type_code', '=', 'outgoing')],
                   [('name', 'Entrega'), ('partner_id', 'Cliente'), ('date_done', 'Fecha de entrega'), ('scheduled_date', 'Fecha programada'), ('location_id', 'Origen'), ('location_dest_id', 'Destino')], 'inventario entregas despachos logística'),
    'sales_lines': (
        'Líneas de ventas confirmadas', 'sale.order.line', False,
        [('order_id.state', '=', 'sale'), ('display_type', '=', False)],
        [('order_id', 'Pedido'), ('order_id.date_order', 'Fecha de confirmación del pedido'),
         ('order_id.create_date', 'Fecha de creación del pedido'),
         ('order_partner_id', 'Cliente'), ('order_id.user_id', 'Asesor'),
         ('product_id', 'Producto'), ('product_id.categ_id', 'Categoría de producto'),
         ('product_uom_qty', 'Cantidad pedida'), ('product_uom_id', 'Unidad del pedido'),
         ('currency_id', 'Moneda del pedido'), ('price_subtotal', 'Subtotal en moneda del pedido'),
         ('order_id.currency_rate', 'Tasa del pedido')],
        'ventas vendidas pedidos producto productos categoria detalle lineas cantidades unidades comerciales confirmación creación',
    ),
    'invoice_lines': (
        'Líneas de facturas de clientes', 'account.move.line', 'invoice_date',
        [('parent_state', '=', 'posted'), ('move_id.move_type', 'in', ['out_invoice', 'out_refund']),
         ('display_type', '=', 'product')],
        [('move_id', 'Factura o nota de crédito'), ('invoice_date', 'Fecha de factura'),
         ('partner_id', 'Cliente'), ('move_id.invoice_user_id', 'Asesor'),
         ('move_id.move_type', 'Tipo de documento'), ('product_id', 'Producto'),
         ('product_id.categ_id', 'Categoría de producto'), ('quantity', 'Cantidad de la línea'),
         ('product_uom_id', 'Unidad de la línea'), ('balance', 'Saldo contable')],
        'facturas facturacion facturado devoluciones productos categoria detalle lineas cantidades unidades',
    ),
    'purchase_lines': (
        'Líneas de compras confirmadas', 'purchase.order.line', False,
        [('order_id.state', 'in', ['purchase', 'done']), ('display_type', '=', False)],
        [('order_id', 'Pedido de compra'), ('order_id.date_order', 'Fecha de compra'),
         ('partner_id', 'Proveedor'), ('order_id.user_id', 'Comprador'),
         ('product_id', 'Producto'), ('product_id.categ_id', 'Categoría de producto'),
         ('product_qty', 'Cantidad pedida'), ('product_uom_id', 'Unidad del pedido'),
         ('currency_id', 'Moneda del pedido'), ('price_subtotal', 'Subtotal en moneda del pedido'),
         ('order_id.currency_rate', 'Tasa del pedido')],
        'compras proveedores abastecimiento producto productos categoria detalle lineas cantidades unidades',
    ),
}
LINE_PROFILE_DETAILS = {
    'sales_lines': ('sale.order', 'order_line', 'order_id.date_order',
                    'Una línea de un pedido confirmado, no de una factura.'),
    'invoice_lines': ('account.move', 'invoice_line_ids', 'invoice_date',
                      'Una línea facturada. Incluye notas de crédito con signo en la venta neta.'),
    'purchase_lines': ('purchase.order', 'order_line', 'order_id.date_order',
                       'Una línea de un pedido de compra confirmado, no de una factura de proveedor.'),
}
MODEL_GRAINS = {
    'sale.order': 'Un pedido o cotización.',
    'sale.order.line': 'Una línea comercial de un pedido.',
    'sale.report': 'Una fila de análisis comercial de pedidos; no es una línea de factura.',
    'purchase.order': 'Un pedido de compra o solicitud de cotización.',
    'purchase.order.line': 'Una línea de compra de un pedido.',
    'purchase.report': 'Una fila de análisis de pedidos de compra.',
    'account.move': 'Un documento contable. Revise el tipo de documento y el estado.',
    'account.move.line': 'Un apunte contable. Según la fuente, puede ser de producto, impuesto o contrapartida.',
    'res.partner': 'Un contacto o empresa.',
    'crm.lead': 'Una iniciativa u oportunidad.',
    'stock.picking': 'Una transferencia de inventario.',
    'hr.employee': 'Un empleado. Las bajas registradas pueden estar archivadas.',
    'hr.version': 'Una versión de condiciones del empleado. Un empleado puede tener varias versiones.',
    'hr.contract': 'Un contrato del empleado.',
}
MODEL_BUSINESS_NAMES = {
    'hr.employee': ('Empleados', 'recursos humanos gestion humana persona personal plantilla headcount bajas rotacion'),
    'hr.version': ('Versiones y contratos de empleados', 'contrato contratos versiones vigencia personal headcount rotacion'),
    'hr.contract': ('Contratos de empleados', 'contratacion contrato contratos vigencia personal headcount rotacion'),
    'hr.departure.reason': ('Motivos de salida', 'bajas salidas motivo renuncia voluntaria involuntaria'),
}
HR_FIELD_LABELS = {
    'date_version': 'Vigencia de la versión',
    'date_start': 'Inicio de vigencia',
    'date_end': 'Fin de vigencia',
    'contract_date_start': 'Inicio del contrato',
    'contract_date_end': 'Fin del contrato',
    'date_departure': 'Fecha de salida',
    'departure_date': 'Fecha de salida',
    'departure_reason_id': 'Motivo de salida',
    'employee_id': 'Empleado',
    'department_id': 'Departamento',
    'contract_type_id': 'Tipo de contrato',
    'voluntary': 'Salida voluntaria',
    'is_voluntary': 'Salida voluntaria',
}
RESTRICTED_MODEL_PREFIXES = (
    'ir.', 'base.', 'mail.', 'bus.', 'web.', 'auth.', 'auth_', 'ai.', 'bi.',
    'payment.', 'iap.', 'sms.', 'fetchmail.', 'certificate.', 'res.config',
    'res.users.', 'res.groups.', 'hr.payroll.', 'hr.payslip.', 'hr.salary.',
)
RESTRICTED_MODELS = {
    'res.users', 'res.groups', 'res.partner.bank', 'hr.payroll', 'hr.payslip',
    'hr.salary.rule', 'documents.document', 'mailing.mailing',
}
RESTRICTED_MODEL_TERMS = {
    'attachment', 'api', 'apikey', 'authorization', 'config', 'configuration',
    'credential', 'credentials', 'password', 'secret', 'settings', 'token',
}
RESTRICTED_FIELD = re.compile(
    r'(?:^|_)(?:api_?keys?|passw(?:or)?d|passwords?|secrets?|tokens?|credentials?|'
    r'private|privad[oa]|ssn(?:id)?|identification|identificacion|passport|pasaporte|'
    r'iban|wage|salary|salario|sueldo|bank|bancari[oa]|contrasena|secreto|credenciales|'
    r'account_?number|birthday|biometric|otp|totp|signin|signature)(?:_|$)',
    re.I,
)
TECHNICAL_GENERIC_FIELDS = {
    'id', 'display_name', 'write_date', 'write_uid', 'create_uid', 'has_message',
}
GENERIC_CONDITION_OPERATORS = {'=', '!=', '>', '>=', '<', '<=', 'ilike', 'in'}
RANGE_OPERATORS = {'>', '>=', '<', '<='}
SALE_ORDER_DATE_PREFIX = {'sale.order': '', 'sale.order.line': 'order_id.'}
SALE_ORDER_DATE_FIELDS = {
    'date_order': {
        'label': 'Fecha del pedido',
        'meaning': 'confirmation_when_confirmed',
        'aliases': ('Fecha de confirmación', 'Fecha de confirmación del pedido',
                    'Fecha de venta', 'Fecha de venta confirmada', 'Fecha del pedido confirmado',
                    'Confirmation date', 'confirmation_date'),
        'description': (
            'Odoo registra la confirmación aquí al pasar una cotización a Pedido de venta. En borrador '
            'o enviada, contiene la fecha de la cotización. Para analizar confirmaciones restringe a pedidos '
            'confirmados. No es una bitácora de confirmaciones anteriores.'
        ),
    },
    'create_date': {
        'label': 'Fecha de creación del pedido',
        'meaning': 'creation',
        'aliases': ('Fecha de creación', 'Fecha de creación del pedido', 'Fecha de ingreso del pedido',
                    'Fecha de registro del pedido', 'Creation date'),
        'description': 'Fecha de creación en Odoo. La confirmación estándar no cambia esta fecha.',
    },
}
CONFIRMATION_HOURS = 'bi_confirmation_hours'
CONFIRMATION_HOURS_FORMULA = (
    'AVERAGE(IF(AND([state] = "sale", [date_order] >= [create_date]), '
    'DATEDIFF([create_date], [date_order], HOUR), BLANK()))'
)
ORDER_COMPANY_TOTALS = {
    'bi_amount_untaxed_company': ('amount_untaxed', 'Sin impuestos', 'untaxed'),
    'bi_amount_total_company': ('amount_total', 'Con impuestos', 'tax_included'),
}
INVOICE_COMPANY_TOTALS = {
    'amount_untaxed_signed': 'untaxed',
    'amount_total_signed': 'tax_included',
}
SALES_INVOICE_BASES = {
    'sale.order': ('confirmed_orders', 'sales', 'date_order', [('state', '=', 'sale')]),
    'account.move': ('posted_customer_invoices_net', 'invoices', 'invoice_date',
                     [('state', '=', 'posted'), ('move_type', 'in', ['out_invoice', 'out_refund'])]),
}
PROFILE_INDICATORS = {
    'invoices': {
        'bi_gross_invoiced_company': (
            'Facturación bruta sin impuestos',
            'CALCULATE(SUM([amount_untaxed_signed]), [state]="posted", [move_type]="out_invoice")',
            'float', {'amount_untaxed_signed', 'state', 'move_type'},
            'Importe facturado a clientes antes de aplicar notas de crédito. Moneda de la compañía.',
        ),
        'bi_net_invoiced_company': (
            'Facturación neta sin impuestos',
            'CALCULATE(SUM([amount_untaxed_signed]), [state]="posted", '
            'OR([move_type]="out_invoice", [move_type]="out_refund"))',
            'float', {'amount_untaxed_signed', 'state', 'move_type'},
            'Facturas publicadas menos notas de crédito, con el signo registrado por Odoo. Moneda de la compañía.',
        ),
        'bi_credit_notes_company': (
            'Importe de notas de crédito sin impuestos',
            '-CALCULATE(SUM([amount_untaxed_signed]), [state]="posted", [move_type]="out_refund")',
            'float', {'amount_untaxed_signed', 'state', 'move_type'},
            'Importe de las notas de crédito publicadas con el signo invertido para mostrar su magnitud habitual.',
        ),
        'bi_invoice_count': (
            'Cantidad de facturas publicadas',
            'CALCULATE(COUNTROWS(), [state]="posted", [move_type]="out_invoice")',
            'integer', {'state', 'move_type'},
            'Cantidad de facturas de clientes en el período.',
        ),
        'bi_credit_note_count': (
            'Cantidad de notas de crédito publicadas',
            'CALCULATE(COUNTROWS(), [state]="posted", [move_type]="out_refund")',
            'integer', {'state', 'move_type'},
            'Cantidad de notas de crédito de clientes en el período.',
        ),
    },
    'sales': {
        'bi_confirmed_order_count': (
            'Cantidad de pedidos confirmados',
            'CALCULATE(COUNTROWS(), [state]="sale")',
            'integer', {'state'},
            'Cuenta pedidos confirmados en su fuente de cabecera.',
        ),
        'bi_average_order_untaxed_company': (
            'Ticket promedio de pedidos sin impuestos',
            'CALCULATE(AVERAGE([bi_amount_untaxed_company]), [state]="sale", [currency_rate]>0)',
            'float', {'bi_amount_untaxed_company', 'state', 'currency_rate'},
            'Promedia importes de pedidos confirmados con tasa válida, en moneda de la compañía. '
            'Queda vacío si no hay pedidos elegibles.',
        ),
    },
}
DATE_TYPES = {'date', 'datetime'}
CRM_QUERY = re.compile(r'\b(crm|oportunidad(?:es)?|embudo comercial)\b')
CRM_DATE_ALIASES = {
    'create_date': ('Fecha de creación', 'Fecha de creación de la oportunidad', 'Fecha de registro en CRM'),
    'date_deadline': ('Fecha de cierre previsto', 'Fecha esperada de cierre'),
    'date_closed': ('Fecha de cierre real', 'Fecha de cierre de la oportunidad'),
}
CATALOG_STOP_WORDS = {'con', 'crear', 'del', 'las', 'los', 'para', 'por', 'que', 'quiero', 'tablero', 'una', 'ver'}
BUSINESS_RELATION_LABELS = {
    ('sale.order', 'order_line'): 'Líneas del pedido de venta',
    ('sale.order', 'tag_ids'): 'Etiquetas del pedido de venta',
    ('purchase.order', 'order_line'): 'Líneas del pedido de compra',
    ('account.move', 'invoice_line_ids'): 'Líneas de factura',
    ('account.move', 'line_ids'): 'Apuntes contables',
    ('res.partner', 'category_id'): 'Etiquetas del contacto',
    ('res.partner', 'child_ids'): 'Contactos y direcciones de la empresa',
}
STYLES = {
    'executive': {'label': 'Ejecutivo', 'palette': ['#173b63', '#148573', '#e69535', '#64748b'], 'background': '#f4f6fa', 'kpi_height': 140, 'chart_height': 320, 'table_height': 480},
    'financial': {'label': 'Financiero', 'palette': ['#26384b', '#678598', '#a64b45', '#879285'], 'background': '#f5f5f5', 'kpi_height': 140, 'chart_height': 340, 'table_height': 560},
    'compact': {'label': 'Compacto', 'palette': ['#225aa0', '#188877', '#805f9b', '#b17329'], 'background': '#f7f9fc', 'kpi_height': 120, 'chart_height': 280, 'table_height': 360},
    'original': {'label': 'Conservar estilo', 'palette': [], 'background': '', 'kpi_height': 140, 'chart_height': 300},
}
REUSABLE_TYPES = {'kpi', 'bar', 'horizontal_bar', 'line', 'area', 'pie', 'doughnut', 'radar', 'polar_area',
                  'table', 'filter', 'world_map', 'financial_statement', 'measure_matrix'}


def _catalog_words(query):
    words = re.findall(r'\w+', normalized(str(query)[:160]))
    return {word for word in words if len(word) > 2 and word not in CATALOG_STOP_WORDS}


def _catalog_matches(words, value):
    value = normalized(value)
    return sum(word in value for word in words)


class BiAssistantCatalog(models.Model):
    _inherit = 'bi.ai.session'

    builder_options = fields.Json(string='Preferencias del informe', default=dict, readonly=True)

    def _business_profiles(self):
        result = []
        for key, (label, model, date_field, domain, columns, keywords) in PROFILES.items():
            if model not in self.env:
                continue
            Model = self.env[model]
            if not Model.has_access('read') or not all(self._readable_catalog_path(Model, path)
                                                       for path, operator, value in domain):
                continue
            detail = LINE_PROFILE_DETAILS.get(key)
            runtime_date = self._readable_catalog_path(Model, date_field) if date_field else None
            result.append({
                'key': key, 'name': label, 'keywords': keywords, 'model': model,
                'grain': detail[3] if detail else MODEL_GRAINS.get(model, 'Un registro del modelo.'),
                'analytical_date': detail[2] if detail else date_field,
                'dashboard_date_filter': bool(runtime_date and runtime_date.store),
            })
        return result

    def _can_prepare_sources(self):
        return (self.env['bi.data.source'].has_access('create')
                and self.env['bi.data.source.field'].has_access('create'))

    def _available_prepare_profiles(self):
        return [profile['key'] for profile in self._business_profiles()] if self._can_prepare_sources() else []

    @staticmethod
    def _business_model_name_allowed(name):
        return (isinstance(name, str) and name not in RESTRICTED_MODELS
                and not name.startswith(RESTRICTED_MODEL_PREFIXES)
                and not RESTRICTED_MODEL_TERMS.intersection(re.split(r'[._]', name)))

    def _business_model(self, name):
        if not self._business_model_name_allowed(name) or name not in self.env:
            return None
        Model = self.env[name]
        if Model._abstract or Model._transient or not Model.has_access('read'):
            return None
        return Model

    def _search_business_models(self, query='', offset=0):
        self._check_owner()
        words = _catalog_words(query)
        exact = normalized(str(query)[:160].strip())
        aliases = dict(MODEL_BUSINESS_NAMES)
        for label, model, _, _, _, keywords in PROFILES.values():
            aliases.setdefault(model, (label, keywords))
        matches = []
        for name, model_class in self.env.registry.models.items():
            if not self._business_model_name_allowed(name) or model_class._abstract or model_class._transient:
                continue
            if not words and name not in aliases:
                continue
            label, terms = aliases.get(name, (model_class._description, ''))
            score = _catalog_matches(words, f'{name} {label} {model_class._description} {terms}')
            if exact in {normalized(name), normalized(label)} or score or not words:
                matches.append((name, label, score))
        matches.sort(key=lambda item: (
            exact not in {normalized(item[0]), normalized(item[1])}, -item[2], normalized(item[1]), item[0],
        ))
        offset = max(0, min(int(offset), 1000))
        results, skipped = [], 0
        sources = self._sources().grouped('model_name')
        for name, label, _score in matches:
            Model = self._business_model(name)
            if Model is None:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append({
                'model': name, 'label': label,
                'grain': MODEL_GRAINS.get(name, 'Un registro del modelo.'),
                'archive_field': Model._active_name or False,
                'source_ids': sources.get(name, self.env['bi.data.source']).ids[:12],
            })
            if len(results) > 20:
                break
        return {
            'models': results[:20], 'has_more': len(results) > 20, 'next_offset': offset + 20,
            'can_prepare': self._can_prepare_sources(),
        }

    @staticmethod
    def _business_field_name_allowed(name):
        return (name not in TECHNICAL_GENERIC_FIELDS and not name.startswith((
            '_', 'message_', 'activity_', 'access_', 'rating_', 'my_activity_',
        )) and not RESTRICTED_FIELD.search(normalized(name)))

    def _business_field(self, Model, path):
        if not isinstance(path, str) or len(path) > 200 or path.count('.') > 1:
            return None
        parts = path.split('.')
        if not all(self._business_field_name_allowed(part) for part in parts):
            return None
        if len(parts) == 2:
            relation = Model._fields.get(parts[0])
            if not relation or relation.type != 'many2one' or self._business_model(relation.comodel_name) is None:
                return None
        runtime = self._readable_catalog_path(Model, path)
        if not runtime or runtime.type not in DISCOVERABLE_TYPES:
            return None
        if runtime.type == 'selection' and not isinstance(runtime.selection, (list, tuple)):
            return None
        if runtime.type in {'many2one'} | X2MANY_TYPES:
            comodel = runtime.comodel_name
            if comodel != 'res.users' and self._business_model(comodel) is None:
                return None
            if not self.env[comodel].has_access('read'):
                return None
        if runtime.type in X2MANY_TYPES and not is_filterable_collection(runtime):
            return None
        return runtime

    def _business_field_label(self, Model, path, runtime):
        title = HR_FIELD_LABELS.get(runtime.name) if Model._name.startswith('hr.') else None
        if not title:
            title = runtime._description_string(self.env)
        if '.' in path:
            relation = Model._fields[path.split('.', 1)[0]]
            return relation._description_string(self.env) + ' › ' + title
        return title

    def _business_field_payload(self, Model, path, runtime):
        result = {
            'path': path, 'label': self._business_field_label(Model, path, runtime), 'type': runtime.type,
            'stored': bool(runtime.store), 'searchable': bool(runtime.store or runtime.search),
            'period_date': bool(runtime.store and runtime.type in DATE_TYPES and '.' not in path),
        }
        if runtime.type in {'many2one'} | X2MANY_TYPES:
            result['relation'] = runtime.comodel_name
        if runtime.type == 'selection':
            result['selection_values'] = runtime._description_selection(self.env)[:40]
        return result

    def _search_model_fields(self, model, query='', offset=0):
        self._check_owner()
        Model = self._business_model(model)
        if Model is None:
            raise ValidationError(_('El modelo de negocio no está disponible para tu usuario.'))
        words = _catalog_words(query)
        exact = normalized(str(query)[:160].strip())
        paths = {name: field for name, field in Model._fields.items() if field.type in DISCOVERABLE_TYPES}
        if words:
            for name, related in Model._fields.items():
                if (related.type != 'many2one' or not self._business_field_name_allowed(name)
                        or not Model._has_field_access(related, 'read')):
                    continue
                Target = self._business_model(related.comodel_name)
                if Target is not None:
                    paths.update({f'{name}.{field.name}': field for field in Target._fields.values()
                                  if field.type in DISCOVERABLE_TYPES})

        matches = []
        for path, field in paths.items():
            label = self._business_field_label(Model, path, field)
            score = _catalog_matches(words, f'{path} {label}')
            path_exact = normalized(path) == exact
            if path_exact or score or not words:
                matches.append((path, label, path_exact, score))
        matches.sort(key=lambda item: (not item[2], -item[3], '.' in item[0], normalized(item[1]), item[0]))
        offset = max(0, min(int(offset), 1000))
        results, skipped = [], 0
        for path, _label, _exact, _score in matches:
            runtime = self._business_field(Model, path)
            if not runtime:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append(self._business_field_payload(Model, path, runtime))
            if len(results) > 30:
                break
        return {
            'model': model, 'fields': results[:30], 'archive_field': Model._active_name or False,
            'has_more': len(results) > 30, 'next_offset': offset + 30,
        }

    def _generic_condition_value(self, field, operator, value):
        kind = field.type
        if value is None or value is False and kind != 'boolean':
            if operator in {'=', '!=', 'in'}:
                return False
        elif kind in NUMERIC_TYPES and type(value) in (int, float) and abs(value) <= 1e15 and math.isfinite(value):
            if kind != 'integer' or type(value) is int:
                return value
        elif kind == 'boolean' and type(value) is bool:
            return value
        elif kind == 'many2one' and type(value) is int and 0 < value <= 2147483647:
            return value
        elif kind == 'selection' and type(value) in (int, str) and any(
            type(value) is type(option) and option == value for option, _label in field.selection
        ):
            return value
        elif kind in {'char', 'text'} and isinstance(value, str) and len(value) <= 240:
            return value
        elif kind in DATE_TYPES and isinstance(value, str) and 0 < len(value) <= 32:
            try:
                converter = fields.Date if kind == 'date' else fields.Datetime
                return converter.to_string(converter.to_date(value) if kind == 'date' else converter.to_datetime(value))
            except (TypeError, ValueError):
                pass
        raise ValidationError(_('Un valor de filtro no corresponde al tipo del campo seleccionado.'))

    def _generic_source_conditions(self, Model, conditions):
        if not isinstance(conditions, list) or len(conditions) > 12:
            raise ValidationError(_('Usa hasta doce condiciones para la fuente.'))
        result = []
        for condition in conditions:
            if not isinstance(condition, dict) or set(condition) != {'field', 'operator', 'value'}:
                raise ValidationError(_('Cada condición necesita campo, operador y valor.'))
            path, operator, value = (condition[key] for key in ('field', 'operator', 'value'))
            runtime = self._business_field(Model, path)
            if (not runtime or not runtime.store or runtime.type in X2MANY_TYPES
                    or not isinstance(operator, str) or operator not in GENERIC_CONDITION_OPERATORS):
                raise ValidationError(_('El filtro requiere un campo simple almacenado y un operador permitido.'))
            if operator == 'ilike' and runtime.type not in {'char', 'text'}:
                raise ValidationError(_('El filtro de texto requiere un campo de texto.'))
            if operator in RANGE_OPERATORS and runtime.type not in NUMERIC_TYPES | DATE_TYPES:
                raise ValidationError(_('Las comparaciones de rango requieren una fecha o un número.'))
            if operator == 'in':
                if not isinstance(value, list) or not 1 <= len(value) <= 12:
                    raise ValidationError(_('El operador in requiere entre uno y doce valores.'))
                value = [self._generic_condition_value(runtime, operator, item) for item in value]
            else:
                value = self._generic_condition_value(runtime, operator, value)
            result.append((path, operator, value))
        return result

    def _prepare_model_source(self, model, name, field_paths, date_field, conditions):
        self._check_owner()
        Source, SourceField = self.env['bi.data.source'], self.env['bi.data.source.field']
        Source.check_access('create')
        SourceField.check_access('create')
        Model = self._business_model(model)
        if Model is None:
            raise ValidationError(_('El modelo de negocio no está disponible para tu usuario.'))
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise ValidationError(_('Escribe un nombre para la fuente de hasta 100 caracteres.'))
        if (not isinstance(field_paths, list) or not 1 <= len(field_paths) <= 20
                or any(not isinstance(path, str) for path in field_paths) or not isinstance(date_field, str)):
            raise ValidationError(_('Elige entre uno y veinte campos para la fuente.'))
        domain = self._generic_source_conditions(Model, conditions)
        company = self.dashboard_id.company_id or self.env.company
        if 'company_id' in Model._fields:
            runtime = self._business_field(Model, 'company_id')
            if not runtime or runtime.type != 'many2one' or runtime.comodel_name != 'res.company':
                raise ValidationError(_('No se pudo comprobar el campo de compañía de esta fuente.'))
            domain.append(('company_id', 'in', [False, company.id]))
        paths = list(dict.fromkeys([*field_paths, *([date_field] if date_field else [])]))
        descriptors = {path: self._business_field(Model, path) for path in paths}
        if not all(descriptors.values()):
            raise ValidationError(_('Uno de los campos no está disponible para tu usuario.'))

        IrField = self.env['ir.model.fields']
        date_id = False
        if date_field:
            date = descriptors[date_field]
            if date.type not in DATE_TYPES or not date.store or '.' in date_field:
                raise ValidationError(_('El período general requiere una fecha propia del modelo y almacenada.'))
            date_id = IrField._get(model, date_field).id
        label = f'{name.strip()} · {company.name}'
        model_id = self.env['ir.model']._get(model).id
        source = Source.with_context(active_test=False).search([
            ('name', '=', label), ('model_id', '=', model_id),
        ], limit=1)
        if source:
            available = set(source._readable_fields().filtered(lambda field: field.calculation_kind == 'field').mapped('path'))
            if (not source.active or source.reference_table_id or not set(paths) <= available
                    or source.date_field_id.id != date_id or source._parsed_domain() != Domain(domain)):
                raise ValidationError(_('Ya hay una fuente con ese nombre y otra configuración. Usa un nombre distinto.'))
        else:
            definitions = []
            for path, runtime in descriptors.items():
                ir_field = IrField._get(runtime.model_name, runtime.name)
                definitions.append(fields.Command.create({
                    'field_id': ir_field.id, 'path': path, 'is_related': '.' in path,
                    'label': self._business_field_label(Model, path, runtime),
                    'role': 'both' if runtime.type in NUMERIC_TYPES else 'dimension',
                }))
            source = Source.create({
                'name': label, 'model_id': model_id, 'domain': repr(domain), 'date_field_id': date_id,
                'include_related_fields': False, 'field_ids': definitions,
                'description': _('Fuente preparada con campos verificados. Usa tus permisos de Odoo.'),
            })
        return {
            'source_id': source.id, 'name': source.name, 'model': model, 'domain': source.domain,
            'date_filter_configured': bool(date_id), 'dashboard_date_field': date_field or False,
            'fields': [self._business_field_payload(Model, path, runtime) for path, runtime in descriptors.items()],
        }

    def _prepare_crm_request(self, prompt):
        request = normalized(prompt)
        if not CRM_QUERY.search(request):
            return []
        if 'crm.lead' not in self.env:
            return ['CRM no está instalado en esta base. Explica que la fuente requiere el módulo CRM.']
        if not self.env['crm.lead'].has_access('read'):
            return ['CRM está instalado. La sesión no tiene permiso de lectura del modelo de oportunidades de CRM.']

        sources = self._sources().filtered(lambda source: source.model_name == 'crm.lead')
        if not sources and 'opportunities' in self._available_prepare_profiles():
            if re.match(r'^(?:por favor[, ]+)?(?:crea\w*|genera\w*|agrega\w*|anade\w*|construye\w*)\b', request):
                # ask() rolls this back if generation fails or only returns clarification.
                prepared = self._prepare_business_source('opportunities')
                sources = self.env['bi.data.source'].browse(prepared['source_id'])
            else:
                return ['El usuario puede leer CRM. Todavía falta una fuente BI de Oportunidades. '
                        'Si está pidiendo una visual de CRM, usa prepare_data con el perfil opportunities.']
        if not sources:
            return ['El usuario puede leer CRM. Todavía falta una fuente BI activa de Oportunidades. '
                    'Indica que un administrador de OdOne BI debe preparar esa fuente. '
                    'El acceso a CRM ya está verificado.']
        return [
            'El usuario puede leer CRM y las fuentes BI que siguen están disponibles: '
            + ', '.join(f'{source.name} (ID {source.id})' for source in sources)
            + '. Comprueba los campos con search_fields. Usa solo oportunidades. '
            'El perfil opportunities ya filtra type=opportunity.',
            'Si la definición solicitada es oportunidades con cliente, calcula '
            'DIVIDE(COUNTIF(NOT(ISBLANK([partner_id]))), COUNTROWS(), BLANK()) '
            'y muestra el KPI como porcentaje con appearance.value_unit=ratio_percent. '
            'Esto mide el porcentaje con cliente vinculado. Para oportunidades ganadas verifica la etapa de CRM.',
            'Si se pide obtener la fecha mínima o máxima de una oportunidad por contacto, usa una tabla '
            'agrupada por Cliente (partner_id) y la fecha solicitada, con min o max. Distingue creación, '
            'cierre previsto y cierre real. Para fechas de pedidos, elige Ventas en lugar de CRM. '
            'Una fecha agregada por contacto no requiere crear una columna calculada.',
        ]

    def _readable_catalog_path(self, Model, path):
        """Resolve a catalog path through readable scalar relations."""
        parts = path.split('.')
        for index, part in enumerate(parts):
            runtime = Model._fields.get(part)
            if not runtime or not Model._has_field_access(runtime, 'read'):
                return None
            if index == len(parts) - 1:
                return runtime
            if runtime.type != 'many2one':
                return None
            Model = self.env[runtime.comodel_name]
            if not Model.has_access('read'):
                return None

    def _source_grain(self, source):
        if source.reference_table_id:
            return 'Una fila de la tabla manual.'
        for key, detail in LINE_PROFILE_DETAILS.items():
            label, model, date_field, domain, columns, keywords = PROFILES[key]
            if source.model_name == model and source.name.startswith('Datos · ' + label):
                return detail[3]
        return MODEL_GRAINS.get(source.model_name, 'Un registro de ' + source.model_name + '.')

    def _order_date_definition(self, source, path):
        prefix = SALE_ORDER_DATE_PREFIX.get(source.model_name)
        if prefix is not None and path and path.startswith(prefix):
            return SALE_ORDER_DATE_FIELDS.get(path[len(prefix):], {})
        return {}

    def _allowed_fields(self, source, calculations_only=False):
        allowed = super()._allowed_fields(source, calculations_only=calculations_only)
        prefix = SALE_ORDER_DATE_PREFIX.get(source.model_name)
        if calculations_only or (prefix is None and not self._business_model_name_allowed(source.model_name)):
            return allowed
        # A configured creation date may be the basis of a business period.
        # Preserve native access and exclude unrelated technical fields.
        paths = {'create_date'} if prefix is None else {prefix + field_name for field_name in SALE_ORDER_DATE_FIELDS}
        extra = source._readable_fields().filtered(
            lambda field: field.path in paths and field.calculation_kind == 'field' and field.field_type in DATE_TYPES
        )
        return allowed | extra

    def _field_search_terms(self, source, field):
        if field.calculation_kind == 'field':
            if field.path == 'partner_id' and source.model_name in {'sale.order', 'crm.lead'}:
                return ('Cliente', 'Contacto', 'Cliente o contacto')
            if source.model_name == 'crm.lead':
                return CRM_DATE_ALIASES.get(field.path, ())
        if field.path == CONFIRMATION_HOURS and field.formula == CONFIRMATION_HOURS_FORMULA:
            return ('Tiempo promedio de confirmación', 'Tiempo para confirmar', 'Confirmación en horas')
        if source.model_name == 'account.move' and field.path == 'invoice_date' and field.calculation_kind == 'field':
            return ('Fecha de factura', 'Fecha de facturación', 'Invoice date')
        money = self._comparison_money(source, field)
        if money and money['currency'] == 'company':
            tax = 'sin impuestos' if money['tax_basis'] == 'untaxed' else 'con impuestos'
            activity = 'Facturación neta' if money['signed_customer_documents'] else 'Venta confirmada'
            return (f'{activity} {tax}', f'{activity} {tax} en moneda de compañía')
        definition = self._order_date_definition(source, field.path) if field.calculation_kind == 'field' else {}
        return definition.get('aliases', ())

    @staticmethod
    def _order_company_formula(path):
        return 'DIVIDE([' + path + '], [currency_rate], 0)'

    def _comparison_money(self, source, field):
        if source.model_name not in SALES_INVOICE_BASES or field.field_type not in NUMERIC_TYPES:
            return None
        path = field.path
        if source.model_name == 'sale.order' and path in ORDER_COMPANY_TOTALS:
            native, _, tax_basis = ORDER_COMPANY_TOTALS[path]
            if field.calculation_kind == 'column' and field.formula == self._order_company_formula(native):
                return {'currency': 'company', 'tax_basis': tax_basis, 'signed_customer_documents': False}
            return None
        if field.calculation_kind != 'field':
            return None
        if source.model_name == 'account.move' and path in INVOICE_COMPANY_TOTALS:
            return {'currency': 'company', 'tax_basis': INVOICE_COMPANY_TOTALS[path],
                    'signed_customer_documents': True}
        if path in {'amount_untaxed', 'amount_total'}:
            return {'currency': 'document',
                    'tax_basis': 'untaxed' if path == 'amount_untaxed' else 'tax_included',
                    'signed_customer_documents': False}
        return None

    def _comparison_basis(self, source, allowed=None):
        if source.model_name not in SALES_INVOICE_BASES:
            return None
        role, profile, date_path, population = SALES_INVOICE_BASES[source.model_name]
        allowed = self._allowed_fields(source) if allowed is None else allowed
        by_path = {field.path: field for field in allowed}
        runtime = self._readable_catalog_path(self.env[source.model_name], date_path)
        axis_ready = bool(date_path in by_path and by_path[date_path].calculation_kind == 'field'
                          and runtime and runtime.type in DATE_TYPES and runtime.store)
        totals = {}
        expected = ORDER_COMPANY_TOTALS if source.model_name == 'sale.order' else INVOICE_COMPANY_TOTALS
        for path in expected:
            if path not in by_path:
                continue
            money = self._comparison_money(source, by_path[path])
            if money and money['currency'] == 'company':
                totals[money['tax_basis']] = path
        conversions = {}
        if source.model_name == 'sale.order' and 'currency_rate' in by_path and by_path['currency_rate'].calculation_kind == 'field':
            for native, label, tax_basis in ORDER_COMPANY_TOTALS.values():
                if native in by_path and by_path[native].calculation_kind == 'field':
                    conversions[tax_basis] = self._order_company_formula(native)
        return {
            'role': role, 'prepare_profile': profile,
            'recommended_axis_date': date_path,
            'available_axis_date': date_path if axis_ready else False,
            'regular_global_date': source.date_field_id.sudo().name or False,
            'comparison_period_uses_axes': True,
            'common_company_required': True,
            'required_population': population,
            'company_currency_measures': totals,
            'order_currency_conversion_formulas': conversions,
        }

    def _sales_date_dimensions(self, source):
        """Date metadata only. Unconfigured candidates are never usable widget fields."""
        prefix = SALE_ORDER_DATE_PREFIX.get(source.model_name)
        if prefix is None:
            return []
        Model = self.env[source.model_name]
        Order = self.env['sale.order']
        if not Order.has_access('read'):
            return []
        standard = [prefix + name for name in SALE_ORDER_DATE_FIELDS]
        available = {
            field.path: field for field in source.field_ids
            if field.calculation_kind == 'field' and field.field_type in DATE_TYPES
        }
        # Also surface readable Odoo or custom date dimensions that have not yet
        # been set up in this source. Their names alone don't prove business meaning.
        models_and_prefixes = [(Order, prefix)]
        if prefix:
            models_and_prefixes.append((Model, ''))
        candidates = [
            path_prefix + name
            for candidate_model, path_prefix in models_and_prefixes
            for name, field in candidate_model._fields.items()
            if field.type in DATE_TYPES and field.store and name != 'write_date'
        ]
        result = []
        for path in dict.fromkeys([*standard, *available, *sorted(candidates)]):
            runtime = self._readable_catalog_path(Model, path)
            if not runtime or runtime.type not in DATE_TYPES:
                continue
            definition = self._order_date_definition(source, path)
            field = available.get(path)
            result.append({
                'path': path,
                'label': (self.dashboard_id._translated_designer_label(source, field) if field
                          else definition.get('label', runtime._description_string(self.env))),
                'meaning': definition.get('meaning', 'depends_on_configuration'),
                'configured': bool(field),
                'dashboard_period': path == source.date_field_id.sudo().name,
            })
        return result[:16]

    def _relationship_label(self, source, path, runtime, data_field):
        if data_field:
            return self.dashboard_id._translated_designer_label(source, data_field)
        return BUSINESS_RELATION_LABELS.get((source.model_name, path)) or runtime._description_string(self.env)

    def _collection_payload(self, source, path, runtime, sources_by_model, profile_keys, data_field=None):
        Target = self.env[runtime.comodel_name]
        inverse = ''
        if runtime.type == 'one2many' and runtime.inverse_name in Target._fields:
            candidate = Target._fields[runtime.inverse_name]
            if (candidate.type == 'many2one' and candidate.comodel_name == runtime.model_name
                    and Target._has_field_access(candidate, 'read')):
                inverse = candidate.name
        return {
            'path': path, 'label': self._relationship_label(source, path, runtime, data_field), 'type': runtime.type,
            'relation_origin_model': runtime.model_name,
            'target_model': Target._name, 'target_label': Target._description,
            'inverse_field': inverse, 'configured': bool(data_field),
            'relation_has_domain': bool(runtime.domain),
            'filter_membership': bool(data_field),
            'detail_column': bool(data_field),
            'target_sources': [
                {'id': target.id, 'name': target.name, 'grain': self._source_grain(target)}
                for target in sources_by_model.get(Target._name, [])[:8]
            ],
            'prepare_profiles': [key for key, detail in LINE_PROFILE_DETAILS.items()
                                 if key in profile_keys and PROFILES[key][1] == Target._name
                                 and (detail[0], detail[1]) == (source.model_name, path)],
            'guidance': (
                'Conserva una fila por registro origen al filtrar. Para cantidades o importes de los hijos, '
                'usa una fuente de detalle del modelo destino. No sumes importes de cabecera por cada hijo.'
                if runtime.type == 'one2many' else
                'Sirve para filtrar por pertenencia. Las categorías se pueden superponer. '
                'No reparte ni suma importes del origen entre categorías.'
            ),
        }

    def _catalog_manual_relationships(self, source_ids, focus_id=None, words=()):
        result = []
        allowed = set(source_ids)
        for link in self.dashboard_id._manual_relationships_payload():
            endpoints = {link['left_source_id'], link['right_source_id']}
            if not endpoints <= allowed or focus_id is not None and focus_id not in endpoints:
                continue
            labels = ' '.join(link[side + suffix] for side in ('left', 'right')
                              for suffix in ('_source_name', '_field_label', '_field_path'))
            if not words or _catalog_matches(words, labels):
                result.append(link)
        return result

    def _search_relationships(self, source_id, query='', offset=0):
        sources = self._sources()
        source = sources.filtered(lambda candidate: candidate.id == int(source_id))
        if not source:
            raise ValidationError(_('La fuente no está disponible para su usuario.'))
        Model = self.env[source.model_name]
        configured = {field.path: field for field in self._allowed_fields(source)
                      if field.field_type in X2MANY_TYPES and not field.reference_key}
        paths = set(configured)
        paths.update(name for name, field in Model._fields.items() if field.type in X2MANY_TYPES)
        words = _catalog_words(query)
        matches = []
        for path in sorted(paths):
            runtime = self._readable_catalog_path(Model, path)
            if not is_filterable_collection(runtime):
                continue
            target_name = runtime.comodel_name
            if target_name.startswith(('ir.', 'mail.', 'bus.', 'res.groups', 'res.users.apikeys')):
                continue
            Target = self.env[target_name]
            if Target._transient or not Target.has_access('read'):
                continue
            field = configured.get(path)
            label = self._relationship_label(source, path, runtime, field)
            alias = BUSINESS_RELATION_LABELS.get((source.model_name, path), '')
            score = _catalog_matches(words, f'{path} {label} {alias} {runtime.type} {target_name} {Target._description}')
            if score or not words:
                matches.append((path, runtime, field, score))
        matches.sort(key=lambda item: (normalized(item[0]) != normalized(query), -item[3], not item[2], item[0]))
        offset = max(0, min(int(offset), 10000))
        sources_by_model = sources.grouped('model_name')
        profile_keys = self._available_prepare_profiles()
        linked = self._catalog_manual_relationships(sources.ids, source.id, words)
        return {
            'source_id': source.id, 'source_grain': self._source_grain(source),
            'relationships': [self._collection_payload(source, path, runtime, sources_by_model, profile_keys, field)
                              for path, runtime, field, score in matches[offset:offset + 20]],
            'manual_relationships': linked[offset:offset + 20],
            'has_more': max(len(matches), len(linked)) > offset + 20, 'next_offset': offset + 20,
        }

    def _field_payload(self, source, field):
        result = super()._field_payload(source, field)
        money = self._comparison_money(source, field)
        if money:
            result['comparison_money'] = money
        if source.model_name in SALES_INVOICE_BASES and field.calculation_kind == 'measure':
            indicator = PROFILE_INDICATORS[SALES_INVOICE_BASES[source.model_name][1]].get(field.path)
            if indicator and field.formula == indicator[1]:
                result['business_definition'] = indicator[4]
        if field.calculation_kind == 'field':
            key_kind = field._relationship_key_kind()
            if key_kind:
                result['relationship_key_kind'] = key_kind
            if field.field_type in DATE_TYPES:
                definition = self._order_date_definition(source, field.path)
                if definition:
                    result['date_meaning'] = definition['meaning']
                    result['date_description'] = definition['description']
        if field.field_type in X2MANY_TYPES and not field.reference_key:
            runtime = self._readable_catalog_path(self.env[source.model_name], field.path)
            if runtime:
                result['relationship'] = {
                    'target_model': runtime.comodel_name,
                    'usage': ['membership_filter', 'detail_column'],
                    'aggregation': False,
                }
        return result

    def _builder_defaults(self):
        return {'source_id': 0, 'field_ids': [], 'visual_ids': [], 'style': 'executive', **(self.builder_options or {})}

    def _design_settings(self):
        options = self._builder_defaults()
        return STYLES[options['style']] if self.builder_options and options['style'] != 'original' else {}

    def _design_appearance(self):
        if not self._design_settings():
            return {}
        compact = self._builder_defaults()['style'] == 'compact'
        return {'font_size': 12 if compact else 14, 'border_radius': 8, 'border_width': 1,
                'border_color': '#d8dee8', 'table_fit_width': True, 'table_font_size': 11 if compact else 12,
                'table_cell_padding': 3 if compact else 6, 'chart_grid': True, 'grid_color': '#e5e9f0'}

    def _sources(self):
        preferred = self._builder_defaults()['source_id']
        return super()._sources().sorted(key=lambda source: (source.id != preferred, source.name))

    def _reusable_widgets(self, query='', limit=80, offset=0):
        domain = Domain([
            ('dashboard_id.user_id', '=', self.env.uid), ('data_source_id', 'in', self._sources().ids),
            ('widget_type', 'in', list(REUSABLE_TYPES))])
        if query:
            domain &= Domain.OR([Domain('name', 'ilike', word) for word in query.split()])
        return self.env['bi.dashboard.widget'].search(domain, order='write_date desc, id desc', limit=limit, offset=offset)

    def _reuse_widget(self, ident):
        widget = self.env['bi.dashboard.widget'].browse(ident).exists()
        if not widget:
            raise ValidationError(_('Seleccione un gráfico propio con datos disponibles para su usuario.'))
        widget.check_access('read')
        if widget.dashboard_id.user_id != self.env.user or widget.widget_type not in REUSABLE_TYPES or widget.data_source_id not in self._sources():
            raise AccessError(_('Solo puede reutilizar sus propios gráficos con datos disponibles.'))
        allowed = set(self._allowed_fields(widget.data_source_id).ids)
        self._check_reuse_fields(widget, allowed)
        return widget

    def _check_reuse_fields(self, widget, allowed):
        required = {field.id for field in widget.dimension_field_id | widget.measure_field_id | widget.series_field_id | widget.map_city_field_id}
        if widget.widget_type == 'table' and not (widget.finance_metric or widget.payroll_metric):
            required |= {row.get('field_id') for row in widget._effective_table_columns() if row.get('field_id')}
            query_filter = (widget.table_query or {}).get('filter') or {}
            required_paths = {condition['field'] for condition in query_filter.get('conditions', [])}
            if required_paths - set(widget.data_source_id.field_ids.filtered(lambda field: field.id in allowed).mapped('path')):
                raise AccessError(_('La consulta original utiliza campos que su usuario no puede consultar.'))
        if widget.widget_type == 'measure_matrix':
            required |= {row.get('field_id') for row in (widget.matrix_rows or []) if row.get('field_id')}
            if widget.matrix_date_field_id:
                required.add(widget.matrix_date_field_id.id)
        if not required <= allowed:
            raise AccessError(_('El gráfico utiliza indicadores que su usuario no puede consultar.'))
        if widget.comparison_spec and not self._comparison_plan_payload(widget):
            raise AccessError(_('No puedes consultar la segunda fuente del gráfico original.'))

    def write(self, vals):
        if 'builder_options' in vals:
            vals = {**vals, 'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False}
        return super().write(vals)

    def _validate_builder(self, options):
        if (not isinstance(options, dict) or set(options) != {'source_id', 'field_ids', 'visual_ids', 'style'}
                or type(options['source_id']) is not int or options['style'] not in STYLES):
            raise ValidationError(_('Revise los datos y el estilo seleccionados para el informe.'))
        for key, maximum in (('field_ids', 12), ('visual_ids', 8)):
            if not isinstance(options[key], list) or len(options[key]) > maximum or any(type(value) is not int or value <= 0 for value in options[key]):
                raise ValidationError(_('Seleccione hasta 12 indicadores y 8 gráficos propios.'))
        source = self._sources().filtered(lambda source: source.id == options['source_id'])
        if options['source_id'] and not source:
            raise ValidationError(_('Elija una fuente de datos disponible.'))
        allowed = self._allowed_fields(source).filtered(lambda field: field.role in {'measure', 'both'} and field.field_type in {'integer', 'float', 'monetary'}) if source else self.env['bi.data.source.field']
        if not set(options['field_ids']) <= set(allowed.ids):
            raise ValidationError(_('Elija indicadores permitidos de los datos seleccionados.'))
        for ident in options['visual_ids']:
            self._reuse_widget(ident)
        return options

    @api.constrains('builder_options')
    def _check_builder_options(self):
        for session in self:
            if session.builder_options:
                session._validate_builder(session.builder_options)

    def set_builder_options(self, options):
        self._lock()
        options = self._validate_builder(options)
        if options != self.builder_options:
            self.write({'builder_options': options, 'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False})
        return self._payload()

    def _payload(self):
        return {**super()._payload(), 'builder_options': self._builder_defaults()}

    def get_builder_catalog(self, query=''):
        self._check_owner()
        query = normalized(str(query)[:160])
        options = self._builder_defaults()
        sources = self._sources()
        source = sources.filtered(lambda source: source.id == options['source_id'])
        fields_allowed = self._allowed_fields(source).filtered(lambda field: field.role in {'measure', 'both'} and field.field_type in {'float', 'integer', 'monetary'}) if source else self.env['bi.data.source.field']
        fields_allowed = fields_allowed.sorted(key=lambda field: (field.id not in options['field_ids'], field.calculation_kind != 'measure', field.label))
        fields_allowed = fields_allowed.filtered(lambda field: not query or query in normalized(field.label + ' ' + field.path))
        widgets = self._reusable_widgets(query, limit=60)
        visuals, field_cache = [], {}
        for widget in widgets[:60]:
            try:
                if widget.data_source_id.id not in field_cache:
                    field_cache[widget.data_source_id.id] = set(self._allowed_fields(widget.data_source_id).ids)
                self._check_reuse_fields(widget, field_cache[widget.data_source_id.id])
            except AccessError:
                continue
            visuals.append({'id': widget.id, 'name': widget.name, 'dashboard': widget.dashboard_id.name,
                            'source_id': widget.data_source_id.id, 'type': widget.widget_type})
        return {'sources': [{'id': source.id, 'name': source.name, 'description': (source.description or '')[:300],
                             'calculation_count': len(self._allowed_fields(source, calculations_only=True))} for source in sources[:100]],
                'fields': [{'id': field.id, 'label': self.dashboard_id._translated_designer_label(source, field),
                            'calculated': field.calculation_kind != 'field'} for field in fields_allowed[:120]],
                'visuals': visuals, 'profiles': self._business_profiles(), 'styles': [{'key': key, 'label': value['label']} for key, value in STYLES.items()],
                'can_prepare': self._can_prepare_sources()}

    def _visual_blueprint(self, widget):
        allowed = {field.id: field.path for field in self._allowed_fields(widget.data_source_id)}
        return {'id': widget.id, 'name': widget.name, 'type': widget.widget_type, 'source_id': widget.data_source_id.id,
                'appearance': widget._appearance_payload(), 'color': widget.color, 'span': widget.span,
                'dimension': widget.dimension_field_id.path or '', 'measure': widget.measure_field_id.path or '',
                'series': widget.series_field_id.path or '', 'aggregation': widget.aggregation, 'bar_mode': widget.bar_mode,
                'comparison': self._comparison_plan_payload(widget),
                'date_interval': widget.date_interval,
                'finance_metric': widget.finance_metric or '', 'finance_compare': widget.finance_compare,
                'finance_cutoff_date': fields.Date.to_string(widget.finance_cutoff_date) or '',
                'finance_second_cutoff_date': fields.Date.to_string(widget.finance_second_cutoff_date) or '',
                'matrix_date_field': widget.matrix_date_field_id.path or '',
                'table_mode': widget.table_mode,
                'table_query': self._table_query_plan_payload(widget),
                'table_columns': [{'field': allowed.get(column.get('field_id'), ''), 'label': column.get('label', ''), 'aggregation': column.get('aggregation', 'group')}
                                  for column in widget._effective_table_columns()]
                                 if widget.widget_type == 'table' and not (widget.finance_metric or widget.payroll_metric) else [],
                'matrix_rows': [{'field': allowed.get(row.get('field_id'), ''), 'label': row['label'], 'kind': row.get('kind', 'line'),
                                 'aggregation': row.get('aggregation', 'value'), 'sign': row.get('sign', 1)} for row in (widget.matrix_rows or [])]}

    def _expand_reused_visuals(self, plan):
        for visual in plan['visuals']:
            if not visual['reuse_widget_id']:
                continue
            widget = self._reuse_widget(visual['reuse_widget_id'])
            if visual['source_id'] != widget.data_source_id.id or visual['id']:
                raise ValidationError(_('Una copia debe usar los datos del gráfico original y crear una visual nueva.'))
            original = self._visual_blueprint(widget)
            for key in ('dimension', 'measure', 'series', 'aggregation', 'finance_metric', 'finance_compare',
                        'finance_cutoff_date', 'finance_second_cutoff_date', 'table_columns', 'table_mode', 'table_query',
                        'matrix_rows', 'matrix_date_field', 'comparison'):
                visual[key] = original[key]
            if original['comparison']:
                visual['date_interval'] = original['date_interval']
        return plan

    def _context(self, page, model_status=None):
        result = super()._context(page, model_status=model_status)
        options = self._builder_defaults()
        source = self._sources().filtered(lambda source: source.id == options['source_id'])
        selected = self._allowed_fields(source).filtered(lambda field: field.id in options['field_ids']) if source else self.env['bi.data.source.field']
        originals = [self._visual_blueprint(self._reuse_widget(ident)) for ident in options['visual_ids']]
        result.update(builder_selection={'source_id': source.id or False, 'source_name': source.name or '',
                                        'measures': [self._field_payload(source, field) for field in selected], 'visuals': originals},
                      odoo_version=release.major_version,
                      manual_relationships=self._catalog_manual_relationships(
                          [item['id'] for item in result['sources']])[:40],
                      design_system=STYLES[options['style']],
                      business_data_options=self._business_profiles() if self._can_prepare_sources() else [],
                      reusable_visuals=[{'id': widget.id, 'name': widget.name, 'source_id': widget.data_source_id.id, 'type': widget.widget_type,
                                         'dashboard': widget.dashboard_id.name} for widget in self._reusable_widgets()[:40]])
        result['capabilities'].update(measure_matrix=True, reuse_own_visuals=True,
                                      create_data_sources=self._can_prepare_sources(),
                                      prepare_business_sources=self._can_prepare_sources(),
                                      discover_business_models=True,
                                      prepare_generic_sources=self._can_prepare_sources(),
                                      collection_relationship_search=True,
                                      cross_source_date_comparison=True,
                                      manual_source_relationships=True)
        for item in result['sources']:
            source_item = self.env['bi.data.source'].browse(item['id'])
            item['grain'] = self._source_grain(source_item)
            if source_item.model_name in SALE_ORDER_DATE_PREFIX:
                item['sales_date_dimensions'] = self._sales_date_dimensions(source_item)
            comparison_basis = self._comparison_basis(source_item)
            if comparison_basis:
                item['comparison_basis'] = comparison_basis
        if self._can_prepare_sources():
            result['source_creation_scope'] = (
                'Usa prepare_data para perfiles preparados. Para otros modelos de negocio, verifica modelo y '
                'campos con search_business_models y search_model_fields antes de usar prepare_model_source.'
            )
        else:
            result['source_creation_scope'] = (
                'Tu usuario puede consultar fuentes a las que tiene acceso. Si el modelo aparece en el catálogo '
                'pero carece de fuente, un administrador de OdOne BI puede prepararla. La falta de una fuente '
                'no implica que la lectura del modelo esté denegada.'
            )
        return result

    def _search_catalog(self, query='', offset=0):
        words = _catalog_words(query)
        exact = normalized(str(query)[:160].strip())
        ranked = []
        preferred = self._builder_defaults()['source_id']
        for source in self._sources():
            terms = ' '.join(profile[5] for profile in PROFILES.values() if profile[1] == source.model_name)
            allowed = self._allowed_fields(source)
            calculations = allowed.filtered(lambda field: field.calculation_kind != 'field')
            relevant_fields = allowed.filtered(lambda field: not field.is_related or field.calculation_kind != 'field')
            field_names = ' '.join(relevant_fields[:80].mapped('label'))
            model_label = self.env[source.model_name]._description
            score = (3 * _catalog_matches(words, f'{source.name} {source.model_name} {model_label}')
                     + 2 * _catalog_matches(words, ' '.join(calculations.mapped('label')))
                     + _catalog_matches(words, f'{source.description} {field_names} {terms}'))
            if score or not words:
                exact_match = exact in {normalized(source.name), normalized(source.model_name)}
                ranked.append((exact_match, score, source.id == preferred, source, calculations, allowed))
        ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3].name))
        offset = max(0, min(int(offset), 10000))
        visuals = []
        for widget in self._reusable_widgets(' '.join(sorted(words)), limit=8, offset=offset):
            try:
                visuals.append(self._visual_blueprint(self._reuse_widget(widget.id)))
            except AccessError:
                continue
        prepare_options = self._business_profiles() if self._can_prepare_sources() else []
        matches = [(profile, _catalog_matches(words, f"{profile['keywords']} {profile['name']} {profile['model']}"))
                   for profile in prepare_options]
        matches.sort(key=lambda item: -item[1])
        return {
            'visuals': visuals,
            'sources': [
                {'id': source.id, 'name': source.name, 'description': (source.description or '')[:600],
                 'model': source.model_name, 'grain': self._source_grain(source),
                 'domain': (source.domain or '[]')[:2000],
                 'date_filter_configured': bool(source.date_field_id or source.reference_table_id.date_key),
                 'sales_date_dimensions': self._sales_date_dimensions(source),
                 'comparison_basis': self._comparison_basis(source, allowed),
                 'calculations': [self._field_payload(source, field) for field in calculations[:20]]}
                for exact_match, score, is_preferred, source, calculations, allowed in ranked[offset:offset + 12]
            ],
            'has_more': len(ranked) > offset + 12, 'next_offset': offset + 12,
            'prepare_options': [profile for profile, score in matches if score or not words],
        }

    @staticmethod
    def _confirmation_hours_commands(available_dates, configured_paths):
        if CONFIRMATION_HOURS in configured_paths or not {'state', 'date_order', 'create_date'} <= available_dates:
            return []
        return [fields.Command.create({
            'field_id': False, 'path': CONFIRMATION_HOURS, 'label': 'Horas promedio hasta confirmar',
            'calculation_kind': 'measure', 'result_type': 'float', 'role': 'measure',
            'formula': CONFIRMATION_HOURS_FORMULA,
        })]

    def _order_company_commands(self, available, configured):
        return [
            fields.Command.create({
                'field_id': False, 'path': path, 'label': title + ' · Moneda de la compañía',
                'calculation_kind': 'column', 'result_type': 'float', 'role': 'both',
                'formula': self._order_company_formula(native),
            })
            for path, (native, title, _) in ORDER_COMPANY_TOTALS.items()
            if path not in configured and {native, 'currency_rate'} <= available
        ]

    @staticmethod
    def _profile_indicator_commands(profile, available, configured):
        return [
            fields.Command.create({
                'field_id': False, 'path': path, 'label': label,
                'calculation_kind': 'measure', 'result_type': result_type, 'role': 'measure',
                'formula': formula,
            })
            for path, (label, formula, result_type, dependencies, _) in PROFILE_INDICATORS.get(profile, {}).items()
            if path not in configured and dependencies <= available
        ]

    def _upgrade_profile_fields(self, source, profile, columns):
        """Add analysis fields to an existing prepared profile without changing its filters."""
        if (not source.has_access('write')
                or not self.env['bi.data.source.field'].has_access('create')):
            return
        additions = {
            'sales': {'date_order', 'create_date', 'amount_total', 'amount_untaxed', 'currency_rate', 'state'},
            'sales_lines': {'order_id.date_order', 'order_id.create_date'},
            'invoices': {'invoice_date', 'amount_total_signed', 'amount_untaxed_signed', 'state', 'move_type'},
            'opportunities': {'partner_id', 'create_date'},
        }[profile]
        paths = set(source.field_ids.mapped('path'))
        readable = source._readable_fields()
        available = set(readable.filtered(lambda field: field.calculation_kind == 'field').mapped('path'))
        Model = self.env[source.model_name]
        commands = []
        for path, title in columns:
            if path in paths or path not in additions:
                continue
            runtime = self._readable_catalog_path(Model, path)
            if runtime and runtime.type in DISCOVERABLE_TYPES:
                field_id = self.env['ir.model.fields']._get(runtime.model_name, runtime.name).id
                commands.append(fields.Command.create({
                    'field_id': field_id, 'path': path, 'label': title,
                    'is_related': '.' in path,
                    'role': 'measure' if path == 'currency_rate' else 'both' if runtime.type in NUMERIC_TYPES else 'dimension',
                }))
                available.add(path)
        if profile == 'sales':
            commands += self._confirmation_hours_commands(available, paths)
            company_commands = self._order_company_commands(available, paths)
            commands += company_commands
            available.update(command[2]['path'] for command in company_commands)
            for field in readable.filtered(lambda field: field.path in ORDER_COMPANY_TOTALS):
                if self._comparison_money(source, field):
                    available.add(field.path)
        commands += self._profile_indicator_commands(profile, available, paths)
        if commands:
            source.write({'field_ids': commands})

    def _prepare_business_source(self, profile):
        self._check_owner()
        if profile not in {item['key'] for item in self._business_profiles()}:
            raise ValidationError(_('Estos datos no están disponibles para su usuario.'))
        Source = self.env['bi.data.source']
        label, model_name, date_field, domain, columns, keywords = PROFILES[profile]
        Model = self.env[model_name]
        columns = list(columns)
        runtime_date = self._readable_catalog_path(Model, date_field) if date_field else None
        date_field = date_field if runtime_date and runtime_date.store else False
        if date_field and date_field not in {path for path, title in columns}:
            columns.insert(0, (date_field, 'Fecha del informe'))
        if profile == 'purchase_lines' and 'product_uom_id' not in Model._fields:
            columns = [('product_uom' if path == 'product_uom_id' else path, title) for path, title in columns]
        company = self.dashboard_id.company_id or self.env.company
        model_id = self.env['ir.model']._get(model_name).id
        name = 'Datos · ' + label
        if 'company_id' in Model._fields and model_name != 'res.partner':
            name += ' · ' + company.name
            domain = [*domain, ('company_id', 'in', [False, company.id])]
        source = Source.search([('model_id', '=', model_id), ('name', '=', name), ('active', '=', True)], limit=1)
        if not source:
            Source.check_access('create')
            self.env['bi.data.source.field'].check_access('create')
            definitions = []
            available_paths = set()
            for path, title in columns:
                runtime = self._readable_catalog_path(Model, path)
                if not runtime or runtime.type not in DISCOVERABLE_TYPES:
                    continue
                if runtime.type in X2MANY_TYPES and (
                    not is_filterable_collection(runtime) or not self.env[runtime.comodel_name].has_access('read')
                ):
                    continue
                field_id = self.env['ir.model.fields']._get(runtime.model_name, runtime.name).id
                definitions.append(fields.Command.create({
                    'field_id': field_id, 'path': path, 'label': title, 'is_related': '.' in path,
                    'role': 'measure' if path == 'currency_rate' else 'both' if runtime.type in NUMERIC_TYPES else 'dimension',
                }))
                available_paths.add(path)
            if profile == 'sales':
                definitions += self._confirmation_hours_commands(available_paths, available_paths)
            if profile == 'purchases' and 'currency_rate' in Model._fields and Model._has_field_access(Model._fields['currency_rate'], 'read'):
                definitions.append(fields.Command.create({'field_id': self.env['ir.model.fields']._get(model_name, 'currency_rate').id,
                    'label': 'Tasa del pedido', 'role': 'measure'}))
                available_paths.add('currency_rate')
            if profile in {'sales', 'purchases'}:
                company_commands = self._order_company_commands(available_paths, available_paths)
                definitions += company_commands
                available_paths.update(command[2]['path'] for command in company_commands)
            definitions += self._profile_indicator_commands(profile, available_paths, available_paths)
            if profile in {'sales_lines', 'purchase_lines'} and {'price_subtotal', 'order_id.currency_rate'} <= available_paths:
                definitions.append(fields.Command.create({
                    'field_id': False, 'path': 'bi_line_subtotal_company',
                    'label': 'Subtotal sin impuestos · Moneda de la compañía',
                    'calculation_kind': 'column', 'result_type': 'float', 'role': 'both',
                    'formula': 'DIVIDE([price_subtotal], [order_id.currency_rate], 0)',
                }))
            if profile == 'invoice_lines' and 'balance' in available_paths:
                definitions.append(fields.Command.create({
                    'field_id': False, 'path': 'bi_invoiced_net_company',
                    'label': 'Venta neta sin impuestos · Moneda de la compañía',
                    'calculation_kind': 'measure', 'result_type': 'float', 'role': 'measure',
                    'formula': '-SUM([balance])',
                }))
            grain = LINE_PROFILE_DETAILS[profile][3] if profile in LINE_PROFILE_DETAILS else MODEL_GRAINS[model_name]
            source = Source.create({'name': name, 'model_id': model_id, 'domain': repr(domain), 'include_related_fields': False,
                'date_field_id': self.env['ir.model.fields']._get(model_name, date_field).id if date_field else False,
                'description': grain + ' Conserva los permisos y reglas del usuario.',
                'field_ids': definitions})
        elif profile in {'sales', 'sales_lines', 'invoices', 'opportunities'}:
            self._upgrade_profile_fields(source, profile, columns)
        allowed = self._allowed_fields(source)
        return {'source_id': source.id, 'name': source.name, 'domain': source.domain,
                'model': model_name, 'grain': self._source_grain(source),
                'analytical_date': LINE_PROFILE_DETAILS[profile][2] if profile in LINE_PROFILE_DETAILS else date_field,
                'date_filter_configured': bool(source.date_field_id),
                'dashboard_date_field': source.date_field_id.sudo().name or False,
                'sales_date_dimensions': self._sales_date_dimensions(source),
                'comparison_basis': self._comparison_basis(source, allowed),
                'fields': [self._field_payload(source, field) for field in allowed]}

    def prepare_builder_source(self, profile):
        self._lock()
        result = self._prepare_business_source(profile)
        options = {**self._builder_defaults(), 'source_id': result['source_id'], 'field_ids': []}
        self.set_builder_options(options)
        return {**self._payload(), 'catalog': self.get_builder_catalog()}

    def _builder_prompt(self):
        options = self._builder_defaults()
        source = self._sources().filtered(lambda source: source.id == options['source_id'])
        if not source and not options['visual_ids']:
            return ''
        labels = self.env['bi.data.source.field'].browse(options['field_ids']).mapped('label')
        return _('Crea una hoja clara y ordenada usando mis datos e indicadores seleccionados, reutilizando mis gráficos elegidos. Datos: %s. Indicadores: %s. Estilo: %s.',
                 source.name or _('Mis gráficos'), ', '.join(labels) or _('Propón los más útiles'), STYLES[options['style']]['label'])
