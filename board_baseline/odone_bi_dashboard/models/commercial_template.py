"""Installable commercial template. Existing templates are kept as user-owned designs."""
from odoo import api, fields, models
from odoo.exceptions import AccessError


PAGE_NAMES = ['Análisis ventas', 'Indicadores por comercial', 'Detalle Análisis ventas',
              'Tooltip NC', 'Comparativo', 'Operativo Producto', 'Operativo cliente', 'Cartera', 'Inventario']


def _has_fields(env, model, names):
    return model in env and names <= set(env[model]._fields)


def _commercial_template_record(env, key, model, values):
    name = f'commercial360_{key}'
    module = 'odone_bi_dashboard'
    record = env.ref(f'{module}.{name}', raise_if_not_found=False)
    if record and record.exists():
        return record
    record = env[model].create(values)
    env['ir.model.data'].create({'module': module, 'name': name, 'model': model,
                                 'res_id': record.id, 'noupdate': True})
    return record


def _add_commercial_sales_map(dashboard):
    env = dashboard.env
    sales = (env.ref('odone_bi_dashboard.commercial360_source_sales', raise_if_not_found=False)
             or env.ref('odone_bi_dashboard.ultimo_source_sales', raise_if_not_found=False))
    if not sales or not sales.active or sales.model_name != 'sale.report':
        return

    client_page = env.ref('odone_bi_dashboard.commercial360_page_6', raise_if_not_found=False)
    if not client_page or client_page not in dashboard.page_ids:
        client_page = dashboard.page_ids.filtered(lambda item: item.name == 'Operativo cliente')[:1]
    audience = {}
    if client_page:
        audience = {'visibility': client_page.visibility,
                    'allowed_user_ids': [fields.Command.set(client_page.allowed_user_ids.ids)]}
    page = _commercial_template_record(env, 'page_sales_municipality', 'bi.dashboard.page', {
        'name': 'Ventas por municipio', 'dashboard_id': dashboard.id,
        'sequence': max(dashboard.page_ids.mapped('sequence'), default=0) + 10,
        'background_color': '#edf2f6', 'show_grid': False, **audience,
    })
    if page.dashboard_id != dashboard or page.is_locked:
        return
    widgets = dashboard.widget_ids.filtered(lambda item: item.page_id == page)
    old_map = env.ref('odone_bi_dashboard.commercial360_widget_sales_map', raise_if_not_found=False)
    replacement = env.ref('odone_bi_dashboard.commercial360_widget_municipality_sales_map', raise_if_not_found=False)
    if (old_map and old_map in widgets or replacement and replacement in widgets
            or any(widget.widget_type == 'world_map' for widget in widgets)):
        return
    layouts = dashboard._page_widget_layouts(widgets)
    y = max((layout['y'] + layout['height'] + 16 for layout in layouts.values()), default=16)
    if y > 20000:
        return

    fields_by_path = {field.path: field for field in sales.field_ids}
    definitions = [('country_id', 'País del cliente', 'dimension'),
                   ('price_subtotal', 'Venta sin impuestos', 'both')]
    if _has_fields(env, 'res.partner', {'city'}):
        definitions.append(('partner_id.city', 'Ciudad del cliente', 'dimension'))
        if _has_fields(env, 'res.partner', {'state_id'}):
            definitions.append(('partner_id.state_id', 'Departamento del cliente', 'dimension'))
    pending = []
    for path, label, role in definitions:
        if path in fields_by_path:
            continue
        related = '.' in path
        ir_field = env['ir.model.fields']._get('res.partner' if related else 'sale.report', path.rsplit('.', 1)[-1])
        pending.append({'source_id': sales.id, 'path': path, 'label': label, 'role': role,
                        'field_id': ir_field.id, 'is_related': related})
    if pending:
        fields_by_path.update({field.path: field for field in env['bi.data.source.field'].create(pending)})

    city = fields_by_path.get('partner_id.city')
    if (old_map and old_map.widget_type == 'world_map' and old_map.dashboard_id == dashboard
            and old_map.page_id == client_page and not client_page.is_locked and old_map.data_source_id == sales):
        # Keep the existing visual's measures, filters and appearance during the move.
        city = old_map.map_city_field_id or city
        old_map.write({'page_id': page.id, 'layout_y': y, 'map_level': 'cities' if city else 'countries',
                       'map_city_field_id': city.id if city else False})
        return

    key = 'widget_municipality_sales_map' if old_map else 'widget_sales_map'
    _commercial_template_record(env, key, 'bi.dashboard.widget', {
        'name': 'Ventas confirmadas por ubicación', 'dashboard_id': dashboard.id, 'page_id': page.id,
        'data_source_id': sales.id, 'widget_type': 'world_map', 'aggregation': 'sum',
        'dimension_field_id': fields_by_path['country_id'].id, 'measure_field_id': fields_by_path['price_subtotal'].id,
        'map_city_field_id': city.id if city else False, 'map_level': 'cities' if city else 'countries', 'world_map_style': 'filled',
        'domain': repr([('state', '=', 'sale')]), 'limit': 0, 'span': '12',
        'currency_field': (dashboard.company_id or env.company).currency_id.name, 'number_units': 'auto',
        'color': '#123e67', 'border_radius': 6, 'border_width': 1, 'font_size': 13,
        'layout_positioned': True, 'layout_x': 16, 'layout_y': y, 'layout_width': 1168, 'layout_height': 560,
    })


class BiCommercialTemplate(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def _load_commercial_template(self):
        """Called by module data on install/upgrade; never rebuild a customized report."""
        if not self.env.su and not self.env.user.has_group('odone_bi_dashboard.group_bi_manager'):
            raise AccessError('Solo un administrador BI puede cargar las plantillas.')
        self._remove_legacy_template_branding()
        dashboard = self.env.ref('odone_bi_dashboard.commercial360_dashboard', raise_if_not_found=False)
        if not dashboard:
            dashboard = self.env.ref('odone_bi_dashboard.ultimo_dashboard', raise_if_not_found=False)
            if dashboard and dashboard.exists():
                self.env['ir.model.data'].create({'module': 'odone_bi_dashboard', 'name': 'commercial360_dashboard',
                    'model': 'bi.dashboard', 'res_id': dashboard.id, 'noupdate': True})
        if dashboard and dashboard.exists():
            _add_commercial_sales_map(dashboard)
            return {'dashboard_id': dashboard.id, 'name': dashboard.name, 'pages': len(dashboard.page_ids),
                    'widgets': len(dashboard.widget_ids), 'created': False}
        return {**build_commercial_template(self.env), 'created': True}

    @api.model
    def _remove_legacy_template_branding(self):
        # Limit migration to module-owned XML IDs and known, untouched default labels.
        replacements = {title + ' · ART HOME': title for title in [
            'ROTACIÓN DE CARTERA', 'ESTADO DE RESULTADOS', 'CLIENTES POR PAÍS',
            'CLIENTES POR CIUDAD Y MUNICIPIO', *(name.upper() for name in PAGE_NAMES)]}
        ids = self.env['ir.model.data'].search([('module', '=', 'odone_bi_dashboard'),
                                               ('model', '=', 'bi.dashboard.widget')]).mapped('res_id')
        widgets = self.env['bi.dashboard.widget'].browse(ids).exists()
        for widget in widgets:
            vals = {key: replacements[widget[key]] for key in ('name', 'text_content') if widget[key] in replacements}
            if not vals:
                continue
            locked = widget.page_id.filtered('is_locked')
            if locked:
                locked.write({'is_locked': False})
            try:
                widget.write(vals)
            finally:
                if locked:
                    locked.write({'is_locked': True})
        for ident in ('ultimo_dashboard', 'commercial360_dashboard'):
            dashboard = self.env.ref('odone_bi_dashboard.' + ident, raise_if_not_found=False)
            if dashboard and dashboard.exists() and dashboard.name == 'Último cambios · Arthome (adaptación PBI)':
                dashboard.write({'name': 'Gestión comercial 360'})
        for key in ('sales', 'invoices', 'credits', 'customers', 'budget', 'stock'):
            source = self.env.ref('odone_bi_dashboard.ultimo_source_' + key, raise_if_not_found=False)
            if source and source.exists() and source.name.startswith('Último · '):
                source.write({'name': source.name.replace('Último · ', 'Comercial 360 · ', 1)})


def build_commercial_template(env):
    module = 'odone_bi_dashboard'
    owner = env.ref('base.user_admin')
    company = env.company
    blue = '#123e67'
    orange = '#ef8d24'
    currency = company.currency_id.name

    source_keys = {}

    def upsert(key, model, values):
        return _commercial_template_record(env, key, model, values)

    def source(key, model, name, domain, date=None):
        record = upsert('source_' + key, 'bi.data.source', {
            'name': name, 'model_id': env['ir.model']._get(model).id,
            'domain': repr(domain), 'include_related_fields': True,
            'date_field_id': env['ir.model.fields']._get(model, date).id if date else False,
            'description': 'Plantilla comercial con campos seleccionados para este informe; puede preparar campos adicionales.',
        })
        source_keys[record.id] = key
        return record

    def native(src, path, label):
        model = env[src.model_name]
        for part in path.split('.')[:-1]:
            model = env[model._fields[part].comodel_name]
        ir_field = env['ir.model.fields']._get(model._name, path.split('.')[-1])
        return upsert(f'field_{source_keys[src.id]}_{path.replace(".", "_")}', 'bi.data.source.field', {
            'source_id': src.id, 'field_id': ir_field.id, 'path': path,
            'label': label, 'calculation_kind': 'field',
            'role': 'both' if ir_field.ttype in {'float', 'integer', 'monetary'} else 'dimension',
            'is_related': '.' in path,
        })

    def calc(src, code, label, formula, kind='measure', result='float'):
        return upsert(f'calc_{source_keys[src.id]}_{code}', 'bi.data.source.field', {
            'source_id': src.id, 'field_id': False, 'path': code, 'label': label,
            'calculation_kind': kind, 'formula': formula, 'result_type': result,
            'role': 'measure' if kind == 'measure' else 'both' if result in {'float', 'integer'} else 'dimension',
            'owner_id': owner.id,
        })

    sales = source('sales', 'sale.report', 'Comercial 360 · Ventas y cotizaciones', [('company_id', '=', company.id)], 'date')
    sf = {path: native(sales, path, label) for path, label in [
        ('name', 'Pedido'), ('date', 'Fecha del pedido'), ('partner_id', 'Cliente'),
        ('user_id', 'Asesor'), ('team_id', 'Equipo'), ('state', 'Estado del pedido'),
        ('invoice_status', 'Estado de facturación'), ('product_id', 'Producto'),
        ('categ_id', 'Categoría'), ('product_uom_id', 'Unidad'),
        ('price_subtotal', 'Venta sin impuestos'), ('product_uom_qty', 'Cantidad pedida'),
        ('qty_delivered', 'Cantidad entregada'), ('qty_invoiced', 'Cantidad facturada'),
    ]}
    for code, label, formula in [
        ('ventas', 'Ventas confirmadas', 'CALCULATE(SUM([price_subtotal]), [state] = "sale")'),
        ('ordenes', 'Pedidos distintos', 'DISTINCTCOUNT([name])'),
        ('clientes', 'Clientes con venta', 'CALCULATE(DISTINCTCOUNT([partner_id]), [state] = "sale")'),
        ('cotizados', 'Clientes cotizados', 'DISTINCTCOUNT([partner_id])'),
        ('facturados', 'Pedidos totalmente facturados', 'CALCULATE(DISTINCTCOUNT([name]), [state] = "sale", [invoice_status] = "invoiced")'),
        ('por_facturar', 'Pedidos por facturar', 'CALCULATE(DISTINCTCOUNT([name]), [state] = "sale", [invoice_status] = "to invoice")'),
        ('abiertos', 'Cotizaciones abiertas', 'CALCULATE(DISTINCTCOUNT([name]), OR([state] = "draft", [state] = "sent"))'),
        ('cantidad', 'Cantidad entregada', 'CALCULATE(SUM([qty_delivered]), [state] = "sale")'),
        ('participacion', 'Participación ventas (%)', 'DIVIDE([ventas], TOTAL([ventas]), 0) * 100'),
        ('conversion', 'Conversión clientes (%)', 'DIVIDE([clientes], [cotizados], 0) * 100'),
    ]:
        sf[code] = calc(sales, code, label, formula)
    sf['estado_final'] = calc(sales, 'estado_final', 'Estado comercial',
        'SWITCH([state], "sale", "Cerrado", "draft", "Abierto", "sent", "Enviado", "cancel", "Cancelado", "Otro")', 'column', 'char')

    invoices = source('invoices', 'account.move', 'Comercial 360 · Facturas y cartera', [
        ('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', '=', 'out_invoice'),
    ], 'invoice_date_due')
    af = {path: native(invoices, path, label) for path, label in [
        ('name', 'Factura'), ('partner_id', 'Cliente'), ('invoice_user_id', 'Asesor'),
        ('invoice_date', 'Fecha factura'), ('invoice_date_due', 'Vencimiento'),
        ('amount_total_signed', 'Total en moneda compañía'), ('amount_residual_signed', 'Saldo pendiente'),
        ('payment_state', 'Estado de pago'),
    ]}
    for code, label, formula in [
        ('cartera', 'Cartera pendiente', 'SUM([amount_residual_signed])'),
        ('vencida', 'Saldo vencido hoy', 'CALCULATE(SUM([amount_residual_signed]), [invoice_date_due] < TODAY(), [amount_residual_signed] > 0)'),
        ('pagadas', 'Total facturas pagadas', 'CALCULATE(SUM([amount_total_signed]), [payment_state] = "paid")'),
        ('cantidad_facturas', 'Facturas emitidas', 'COUNTROWS()'),
        ('cant_pagadas', 'Facturas pagadas', 'CALCULATE(COUNTROWS(), [payment_state] = "paid")'),
    ]:
        af[code] = calc(invoices, code, label, formula)
    af['dias'] = calc(invoices, 'dias', 'Días de vencimiento',
            'IF([amount_residual_signed] > 0, IF([invoice_date_due] < TODAY(), DATEDIFF([invoice_date_due], TODAY(), DAY), 0), 0)', 'column', 'integer')

    credits = source('credits', 'account.move', 'Comercial 360 · Notas crédito', [
        ('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', '=', 'out_refund'),
    ], 'invoice_date')
    cf = {path: native(credits, path, label) for path, label in [
        ('name', 'Nota crédito'), ('partner_id', 'Cliente'), ('invoice_date', 'Fecha'),
        ('amount_total_signed', 'Total firmado'), ('invoice_user_id', 'Asesor'),
    ]}

    dashboard = upsert('dashboard', 'bi.dashboard', {
        'name': 'Gestión comercial 360', 'user_id': owner.id,
        'company_id': company.id, 'is_published': False,
        'description': 'Plantilla de análisis comercial con ventas, clientes, facturas, cartera, inventario y ventas por municipio.',
    })
    page_names = PAGE_NAMES
    pages = {}
    for index, name in enumerate(page_names):
        existing = env.ref(f'{module}.commercial360_page_{index}', raise_if_not_found=False)
        if not existing and index == 0 and len(dashboard.page_ids) == 1 and not dashboard.widget_ids:
            existing = dashboard.page_ids
            existing.write({
                'name': name, 'sequence': (index + 1) * 10,
                'background_color': '#edf2f6', 'show_grid': False,
            })
            env['ir.model.data'].create({'module': module, 'name': f'commercial360_page_{index}',
                'model': 'bi.dashboard.page', 'res_id': existing.id, 'noupdate': True})
        pages[name] = upsert(f'page_{index}', 'bi.dashboard.page', {
            'name': name, 'sequence': (index + 1) * 10, 'dashboard_id': dashboard.id,
            'background_color': '#edf2f6', 'show_grid': False,
        })

    def widget(key, page, src, title, typ, box, field=None, dim=None, **extra):
        values = {
            'name': title, 'dashboard_id': dashboard.id, 'page_id': pages[page].id,
            'data_source_id': src.id, 'widget_type': typ, 'color': blue,
            'layout_positioned': True, 'layout_x': box[0], 'layout_y': box[1],
            'layout_width': box[2], 'layout_height': box[3],
            'aggregation': 'value' if field and field.calculation_kind == 'measure' else 'sum' if field else 'count',
            'measure_field_id': field.id if field else False, 'dimension_field_id': dim.id if dim else False,
            'border_radius': 6, 'border_width': 1, 'font_size': 13, 'limit': 20,
        }
        values.update(extra)
        if typ == 'button':
            values['show_title'] = False
        return upsert('widget_' + key, 'bi.dashboard.widget', values)

    def text(key, page, content, box, **extra):
        return widget(key, page, sales, content[:70], 'text', box, text_content=content, show_title=False, **extra)

    def table(key, page, src, title, box, cols, **extra):
        return widget(key, page, src, title, 'table', box, table_columns=[{
            'field_id': field.id, 'label': label,
            'aggregation': 'value' if field.calculation_kind == 'measure' else aggregate,
        } for field, label, aggregate in cols], **extra)

    for index, name in enumerate(page_names):
        text(f'title_{index}', name, name.upper(), (16, 16, 1168, 52),
             background_color=blue, text_color='#ffffff', font_size=22)
        widget(f'home_{index}', name, sales, 'Inicio', 'button', (16, 78, 120, 34),
               button_action='go_to_page', target_page_id=pages[page_names[0]].id, button_icon='fa-home')
        widget(f'clear_{index}', name, sales, 'Limpiar filtros', 'button', (144, 78, 160, 34),
               button_action='clear_filters', button_icon='fa-filter')

    page = page_names[0]
    for index, code in enumerate(['ventas', 'clientes', 'ordenes', 'conversion']):
        widget('analysis_' + code, page, sales, sf[code].label, 'kpi', (16 + index * 296, 128, 280, 130), sf[code],
               currency_field=currency if code == 'ventas' else False)
    widget('analysis_seller', page, sales, 'Ventas por asesor', 'doughnut', (16, 274, 380, 284), sf['ventas'], sf['user_id'], currency_field=currency)
    widget('analysis_month', page, sales, 'Ventas por mes', 'line', (412, 274, 772, 284), sf['ventas'], sf['date'], currency_field=currency, limit=36)
    table('analysis_table', page, sales, 'Detalle comercial', (16, 574, 1168, 330), [
        (sf['user_id'], 'Asesor', 'group'), (sf['partner_id'], 'Cliente', 'group'),
        (sf['ordenes'], 'Pedidos', 'value'), (sf['ventas'], 'Ventas', 'value'),
        (sf['participacion'], '% participación', 'value'),
    ])
    text('analysis_missing', page, 'Adaptación con datos Odoo. Costos, margen, metas de utilidad y cohortes de clientes del PBIX requieren información adicional. Los segmentadores filtran su propia fuente.', (16, 920, 1168, 78))

    page = page_names[1]
    widget('seller_filter', page, sales, 'Seleccione asesor', 'filter', (16, 128, 280, 470), dim=sf['user_id'])
    for index, code in enumerate(['ventas', 'clientes', 'facturados', 'por_facturar']):
        widget('seller_' + code, page, sales, sf[code].label, 'kpi', (312 + index % 2 * 444, 128 + index // 2 * 146, 428, 130), sf[code],
               currency_field=currency if code == 'ventas' else False)
    widget('seller_categories', page, sales, 'Venta por categoría', 'horizontal_bar', (312, 420, 872, 300), sf['ventas'], sf['categ_id'], currency_field=currency)
    text('seller_notice', page, 'Indicadores de pedidos: ventas sin impuestos y clientes distintos, con la fecha del pedido. Pulse una categoría para consultar su origen.', (16, 736, 1168, 72))

    page = page_names[2]
    table('detail_sales', page, sales, 'Pedidos, clientes y productos', (16, 128, 1168, 590), [
        (sf['name'], 'Pedido', 'group'), (sf['partner_id'], 'Cliente', 'group'),
        (sf['user_id'], 'Asesor', 'group'), (sf['product_id'], 'Producto', 'group'),
        (sf['estado_final'], 'Estado comercial', 'group'), (sf['invoice_status'], 'Facturación', 'group'),
        (sf['ventas'], 'Venta confirmada', 'value'), (sf['qty_delivered'], 'Cantidad entregada', 'sum'),
    ], limit=100)

    page = page_names[3]
    table('credits', page, credits, 'Notas crédito registradas', (16, 128, 1168, 530), [
        (cf['name'], 'Documento', 'group'), (cf['invoice_date'], 'Fecha', 'group'),
        (cf['partner_id'], 'Cliente', 'group'), (cf['invoice_user_id'], 'Asesor', 'group'),
        (cf['amount_total_signed'], 'Valor firmado', 'sum'),
    ], table_mode='records', limit=100)
    text('credits_note', page, 'La página Tooltip NC se adapta como detalle navegable. No se ha implementado una página emergente al pasar el cursor.', (16, 674, 1168, 70))

    page = page_names[4]
    widget('compare_time', page, sales, 'Comparación de ventas por mes y asesor', 'bar', (16, 128, 1168, 360), sf['ventas'], sf['date'],
           series_field_id=sf['user_id'].id, limit=36, currency_field=currency)
    table('compare_products', page, sales, 'Comparación por producto y mes', (16, 504, 1168, 420), [
        (sf['product_id'], 'Producto', 'group'), (sf['date'], 'Mes', 'group'),
        (sf['ventas'], 'Venta confirmada', 'value'), (sf['cantidad'], 'Entregadas', 'value'),
    ], limit=100)
    text('compare_note', page, 'Comparación en un mismo rango de fechas. Los dos períodos independientes y los selectores desconectados del PBIX quedan pendientes.', (16, 940, 1168, 70))

    page = page_names[5]
    for index, code in enumerate(['ordenes', 'facturados', 'por_facturar', 'abiertos']):
        widget('oper_product_' + code, page, sales, sf[code].label, 'kpi', (16 + index * 296, 128, 280, 130), sf[code])
    table('product_oper', page, sales, 'Operación por producto', (16, 274, 1168, 470), [
        (sf['product_id'], 'Producto', 'group'), (sf['categ_id'], 'Categoría', 'group'),
        (sf['product_uom_id'], 'Unidad', 'group'), (sf['product_uom_qty'], 'Pedida', 'sum'),
        (sf['qty_delivered'], 'Entregada', 'sum'), (sf['qty_invoiced'], 'Facturada', 'sum'),
        (sf['ventas'], 'Ventas', 'value'),
    ], limit=100)

    page = page_names[6]
    table('client_oper', page, sales, 'Seguimiento comercial por cliente', (16, 128, 1168, 430), [
        (sf['partner_id'], 'Cliente', 'group'), (sf['user_id'], 'Asesor', 'group'),
        (sf['estado_final'], 'Estado', 'group'), (sf['ordenes'], 'Pedidos', 'value'),
        (sf['ventas'], 'Ventas', 'value'), (sf['conversion'], '% conversión', 'value'),
    ], limit=100)
    if {'x_customer_activity_status', 'x_last_sale_date'} <= set(env['res.partner']._fields):
        customers = source('customers', 'res.partner', 'Comercial 360 · Actividad actual de clientes', [('customer_rank', '>', 0)])
        pf = {path: native(customers, path, label) for path, label in [
            ('name', 'Cliente'), ('email', 'Correo'), ('x_last_sale_date', 'Última venta'),
            ('x_customer_activity_status', 'Actividad actual'), ('user_id', 'Asesor'),
        ]}
        table('client_activity', page, customers, 'Actividad actual · no es cohorte histórica', (16, 574, 1168, 360), [
            (pf['name'], 'Cliente', 'group'), (pf['email'], 'Correo', 'group'),
            (pf['x_last_sale_date'], 'Última venta', 'group'),
            (pf['x_customer_activity_status'], 'Actividad', 'group'), (pf['user_id'], 'Asesor', 'group'),
        ], table_mode='records', limit=100)
    else:
        text('client_missing', page, 'Actividad, reactivación y cohortes históricas requieren definir el período y disponer del historial correspondiente.', (16, 574, 1168, 90))

    page = page_names[7]
    for index, code in enumerate(['cartera', 'vencida', 'pagadas', 'cant_pagadas']):
        widget('portfolio_' + code, page, invoices, af[code].label, 'kpi', (16 + index * 296, 128, 280, 130), af[code],
               currency_field=currency if code != 'cant_pagadas' else False, color=orange if code == 'vencida' else blue)
    widget('portfolio_status', page, invoices, 'Estado de pago', 'filter', (16, 274, 280, 350), dim=af['payment_state'])
    table('portfolio_clients', page, invoices, 'Saldo por cliente', (312, 274, 872, 350), [
        (af['partner_id'], 'Cliente', 'group'), (af['cartera'], 'Saldo', 'value'),
        (af['vencida'], 'Vencido hoy', 'value'), (af['dias'], 'Días vencido (máx.)', 'max'),
        (af['cant_pagadas'], 'Pagadas', 'value'),
    ])
    table('portfolio_invoices', page, invoices, 'Facturas pagadas y pendientes', (16, 640, 1168, 400), [
        (af['name'], 'Factura', 'group'), (af['partner_id'], 'Cliente', 'group'),
        (af['invoice_date_due'], 'Vencimiento', 'group'), (af['payment_state'], 'Pago', 'group'),
        (af['amount_total_signed'], 'Total', 'sum'), (af['amount_residual_signed'], 'Pendiente', 'sum'),
    ], table_mode='records', limit=100)
    text('portfolio_note', page, 'Fecha global = vencimiento. Saldos y pago son el estado ACTUAL; no reconstruyen un corte histórico. Total pagadas suma facturas en estado Pagada del rango de vencimiento, no pagos recibidos en ese rango. Días de pago promedio del PBIX queda pendiente.', (16, 1056, 1168, 96))

    if _has_fields(env, 'sale.budget.monthly', {'company_id', 'state', 'date_start', 'amount_total_budget', 'amount_real_sales', 'user_id', 'cartera_real_collected'}):
        budget = source('budget', 'sale.budget.monthly', 'Comercial 360 · Presupuestos comerciales', [('company_id', '=', company.id), ('state', '=', 'confirmed')], 'date_start')
        bf = {path: native(budget, path, label) for path, label in [
            ('amount_total_budget', 'Meta venta'), ('amount_real_sales', 'Venta real según presupuesto'),
            ('user_id', 'Asesor'), ('cartera_real_collected', 'Recaudo registrado'),
        ]}
        bf['cumplimiento'] = calc(budget, 'cumplimiento', 'Cumplimiento venta presupuesto (%)',
            'DIVIDE(SUM([amount_real_sales]), SUM([amount_total_budget]), 0) * 100')
        for index, code in enumerate(['amount_total_budget', 'cumplimiento', 'cartera_real_collected']):
            widget('budget_' + code, page_names[1], budget, bf[code].label, 'kpi', (16 + index * 394, 824, 380, 130), bf[code],
                   currency_field=currency if code != 'cumplimiento' else False)
        text('budget_note', page_names[1], 'Metas y recaudo: presupuesto mensual confirmado. Cada fuente conserva sus filtros propios; el selector de asesor de Ventas no modifica estos tres indicadores. Para filtrar el presupuesto agregue su propio segmentador.', (16, 970, 1168, 92))

    page = page_names[8]
    if _has_fields(env, 'stock.quant', {'company_id', 'location_id', 'quantity', 'reserved_quantity', 'available_quantity', 'product_id'}):
        stock = source('stock', 'stock.quant', 'Comercial 360 · Inventario interno actual', [
            ('company_id', '=', company.id), ('location_id.usage', '=', 'internal'), ('quantity', '!=', 0),
        ])
        qf = {path: native(stock, path, label) for path, label in [
            ('product_id', 'Producto'), ('location_id', 'Ubicación'), ('quantity', 'A mano'),
            ('reserved_quantity', 'Reservada'), ('available_quantity', 'Disponible'),
            ('product_id.categ_id', 'Categoría'), ('product_id.uom_id', 'Unidad'),
            ('product_id.standard_price', 'Costo actual unitario'),
        ]}
        qf['valor_actual'] = calc(stock, 'valor_actual', 'Valor a costo actual', '[quantity] * [product_id.standard_price]', 'column')
        for index, code in enumerate(['quantity', 'reserved_quantity', 'available_quantity', 'valor_actual']):
            widget('inventory_' + code, page, stock, qf[code].label, 'kpi', (16 + index * 296, 128, 280, 130), qf[code],
                   currency_field=currency if code == 'valor_actual' else False)
        widget('inventory_category', page, stock, 'Disponible por categoría', 'doughnut', (16, 274, 380, 360), qf['available_quantity'], qf['product_id.categ_id'])
        table('inventory_products', page, stock, 'Inventario por producto y ubicación', (412, 274, 772, 500), [
            (qf['product_id'], 'Producto', 'group'), (qf['location_id'], 'Ubicación', 'group'),
            (qf['product_id.uom_id'], 'Unidad', 'group'), (qf['quantity'], 'A mano', 'sum'),
            (qf['reserved_quantity'], 'Reservada', 'sum'), (qf['available_quantity'], 'Disponible', 'sum'),
        ], limit=100)
        text('inventory_note', page, 'Inventario actual en ubicaciones internas. El rango de fechas no cambia esta fotografía. Valor = cantidad a mano × costo actual del producto; no es valoración contable histórica. Las cantidades globales mezclan unidades: revise la unidad en el detalle.', (16, 790, 1168, 96))
    else:
        text('inventory_missing', page, 'Inventario requiere el módulo de existencias. No se han inventado cantidades ni costos.', (16, 128, 1168, 120))

    _add_commercial_sales_map(dashboard)
    summary = {'dashboard_id': dashboard.id, 'name': dashboard.name, 'pages': len(dashboard.page_ids),
               'widgets': len(dashboard.widget_ids), 'sources': len(dashboard.widget_ids.data_source_id)}
    return summary
