"""Enable city detail without resetting existing dashboard positions or styles."""
import json


def enable_customer_cities(env):
    source_fields = {}
    for source in env['bi.data.source'].search([]):
        Model = env[source.model_name]
        if Model._name == 'res.partner':
            prefix = ''
        elif 'partner_id' in Model._fields and Model._fields['partner_id'].type == 'many2one' and Model._fields['partner_id'].comodel_name == 'res.partner':
            prefix = 'partner_id.'
        else:
            continue
        partner = env['res.partner']
        name = 'city_id' if 'city_id' in partner._fields else 'city'
        data_field = source.field_ids.filtered(lambda field: field.path == prefix + name)[:1]
        if not data_field:
            data_field = env['bi.data.source.field'].create({
                'source_id': source.id, 'path': prefix + name, 'label': 'Ciudad / municipio del cliente',
                'field_id': env['ir.model.fields']._get('res.partner', name).id,
                'role': 'dimension', 'is_related': bool(prefix),
            })
        source_fields[source.id] = data_field
    widget = env.ref('odone_bi_dashboard.customer_map_widget_map', raise_if_not_found=False)
    if not widget:
        raise ValueError('Cree primero la hoja de ejemplo con build_customer_map.py')
    city = source_fields[widget.data_source_id.id]
    widget.write({'map_level': 'cities', 'map_city_field_id': city.id, 'name': 'Clientes por ciudad y municipio'})
    header = env.ref('odone_bi_dashboard.customer_map_widget_title')
    header.text_content = 'CLIENTES POR CIUDAD Y MUNICIPIO'
    missing = [('country_id.code', '=', 'CO'), ('city', 'in', [False, '', '0', 'N/A', 'NA'])]
    if 'city_id' in env['res.partner']._fields:
        missing.append(('city_id', '=', False))
    env.ref('odone_bi_dashboard.customer_map_widget_unlocated').write({
        'name': 'Sin ciudad registrada (Colombia)', 'domain': repr(missing),
    })
    env.ref('odone_bi_dashboard.customer_map_widget_help').text_content = (
        'Colombia: pulse una ciudad o búsquela en el panel para filtrar sus clientes. '
        'Los puntos representan una ubicación de referencia del municipio. '
        'Use Ver países para volver al mapa mundial y Ver registros para abrir los clientes. '
        'Los valores vacíos o «0» se muestran como Sin ciudad registrada.'
    )
    table = env.ref('odone_bi_dashboard.customer_map_widget_table')
    old_city = widget.data_source_id.field_ids.filtered(lambda field: field.path == 'city')[:1]
    table.table_columns = [{**column, 'field_id': city.id} if column.get('field_id') == old_city.id else column
                           for column in table._effective_table_columns()]
    return {'dashboard_id': widget.dashboard_id.id, 'page_id': widget.page_id.id, 'widget_id': widget.id}


if 'env' in globals():
    print(json.dumps(enable_customer_cities(env)))
