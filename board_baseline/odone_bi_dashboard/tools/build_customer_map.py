"""Optional example page using actual customer countries; run inside odoo shell."""
import json


def build_customer_map(env):
    module = 'odone_bi_dashboard'

    def upsert(key, model, values):
        record = env.ref(f'{module}.customer_map_{key}', raise_if_not_found=False)
        if record:
            record.write(values)
        else:
            record = env[model].create(values)
            env['ir.model.data'].create({
                'module': module, 'name': 'customer_map_' + key,
                'model': model, 'res_id': record.id, 'noupdate': True,
            })
        return record

    report = (env.ref(f'{module}.commercial360_dashboard', raise_if_not_found=False)
              or env.ref(f'{module}.ultimo_dashboard', raise_if_not_found=False))
    if not report:
        report = upsert('dashboard', 'bi.dashboard', {
            'name': 'Clientes · Mapa mundial', 'user_id': env.ref('base.user_admin').id,
            'company_id': env.company.id, 'is_published': False,
        })
    source = upsert('source', 'bi.data.source', {
        'name': 'Clientes · Ubicación geográfica', 'model_id': env['ir.model']._get('res.partner').id,
        'domain': repr([('customer_rank', '>', 0), ('company_id', 'in', [False, env.company.id])]),
        'date_field_id': False, 'include_related_fields': True,
        'description': 'Clientes con historial comercial, según el país y ciudad actuales de su ficha.',
    })
    data_fields = {}
    for name, label in [('country_id', 'País'), ('name', 'Cliente'), ('city', 'Ciudad'), ('state_id', 'Departamento'), ('user_id', 'Asesor')]:
        data_fields[name] = upsert('field_' + name, 'bi.data.source.field', {
            'source_id': source.id, 'path': name, 'label': label, 'role': 'dimension',
            'field_id': env['ir.model.fields']._get('res.partner', name).id,
        })
    for compatible in env['bi.data.source'].search([('model_name', 'in', ['sale.order', 'sale.report', 'account.move'])]):
        model = env[compatible.model_name]
        path = 'country_id' if ('country_id' in model._fields and model._fields['country_id'].type == 'many2one'
                                and model._fields['country_id'].comodel_name == 'res.country') else 'partner_id.country_id'
        if not compatible.field_ids.filtered(lambda field: field.path == path):
            env['bi.data.source.field'].create({
                'source_id': compatible.id, 'path': path, 'label': 'País del cliente', 'role': 'dimension',
                'is_related': '.' in path,
                'field_id': env['ir.model.fields']._get(compatible.model_name if '.' not in path else 'res.partner', 'country_id').id,
            })
    if not env.ref(f'{module}.customer_map_page', raise_if_not_found=False) and len(report.page_ids) == 1 and not report.widget_ids:
        env['ir.model.data'].create({
            'module': module, 'name': 'customer_map_page', 'model': 'bi.dashboard.page',
            'res_id': report.page_ids.id, 'noupdate': True,
        })
    page = upsert('page', 'bi.dashboard.page', {
        'dashboard_id': report.id, 'name': 'Mapa de clientes', 'sequence': 110,
        'background_color': '#edf2f6', 'show_grid': False,
    })

    def widget(key, values):
        return upsert('widget_' + key, 'bi.dashboard.widget', {
            'dashboard_id': report.id, 'page_id': page.id, 'data_source_id': source.id,
            'layout_positioned': True, 'color': '#123e67', 'font_size': 13, **values,
        })

    widget('title', {
        'name': 'Clientes por país', 'widget_type': 'text', 'text_content': 'CLIENTES POR PAÍS',
        'layout_x': 16, 'layout_y': 16, 'layout_width': 1168, 'layout_height': 52,
        'background_color': '#123e67', 'text_color': '#ffffff', 'font_size': 22, 'show_title': False,
    })
    widget('total', {
        'name': 'Clientes', 'widget_type': 'kpi', 'aggregation': 'count',
        'layout_x': 16, 'layout_y': 84, 'layout_width': 576, 'layout_height': 120,
    })
    widget('unlocated', {
        'name': 'Clientes sin país', 'widget_type': 'kpi', 'aggregation': 'count',
        'domain': repr([('country_id', '=', False)]),
        'layout_x': 608, 'layout_y': 84, 'layout_width': 576, 'layout_height': 120,
    })
    widget('map', {
        'name': 'Distribución de clientes por país', 'widget_type': 'world_map',
        'aggregation': 'count', 'dimension_field_id': data_fields['country_id'].id, 'world_map_style': 'filled',
        'layout_x': 16, 'layout_y': 220, 'layout_width': 1168, 'layout_height': 560,
    })
    widget('help', {
        'name': 'Cómo consultar el mapa', 'widget_type': 'text', 'show_title': False,
        'text_content': 'Pulse un país para filtrar los clientes de esta hoja; pulse de nuevo para quitar la selección. Use Ver registros para abrir el listado. El mapa muestra el país actual de la ficha del cliente. Complete el país de los clientes sin ubicación.',
        'layout_x': 16, 'layout_y': 796, 'layout_width': 1168, 'layout_height': 86,
    })
    widget('table', {
        'name': 'Clientes y ubicación', 'widget_type': 'table', 'table_mode': 'records', 'limit': 100,
        'table_columns': [{'field_id': data_fields[name].id, 'label': label, 'aggregation': 'group'}
                          for name, label in [('name', 'Cliente'), ('country_id', 'País'), ('state_id', 'Departamento'), ('city', 'Ciudad'), ('user_id', 'Asesor')]],
        'layout_x': 16, 'layout_y': 898, 'layout_width': 1168, 'layout_height': 400,
    })
    return {'dashboard_id': report.id, 'page_id': page.id, 'name': page.name}


if 'env' in globals():
    print(json.dumps(build_customer_map(env), ensure_ascii=False))
