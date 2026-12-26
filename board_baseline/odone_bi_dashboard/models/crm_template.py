"""Editable CRM template built from the native Odoo models available in the database."""
from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from .crm_template_data import build_crm_template_data


class BiCrmTemplate(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def _load_crm_template(self):
        if not self.env.su and not self.env.user.has_group('odone_bi_dashboard.group_bi_manager'):
            raise AccessError(_('Solo un administrador de OdOne BI puede preparar la plantilla CRM.'))
        if 'crm.lead' not in self.env:
            return False
        self.env['crm.lead'].check_access('read')
        company = self.env.company
        prefix = f'crm_base_{company.id}_'
        identifier = f'odone_bi_dashboard.{prefix}dashboard'
        dashboard = self.env.ref(identifier, raise_if_not_found=False)
        if dashboard and dashboard.exists():
            return dashboard.id
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)', [0x4F444249, company.id])
        dashboard = self.env.ref(identifier, raise_if_not_found=False)
        if dashboard and dashboard.exists():
            return dashboard.id

        def upsert(key, model, values):
            name = prefix + key
            record = self.env.ref(f'odone_bi_dashboard.{name}', raise_if_not_found=False)
            if record and record.exists():
                return record
            record = self.env[model].create(values)
            self.env['ir.model.data'].sudo().create({
                'module': 'odone_bi_dashboard', 'name': name, 'model': model,
                'res_id': record.id, 'noupdate': True,
            })
            return record

        return self._build_crm_template(company, upsert).id

    @api.model
    def action_open_crm_template(self):
        dashboard_id = self._load_crm_template()
        if not dashboard_id:
            raise UserError(_('Instale CRM para preparar su tablero base.'))
        return {
            'type': 'ir.actions.client', 'tag': 'odone_bi_dashboard.dashboard',
            'name': _('CRM · Conversión y seguimiento'), 'params': {'dashboard_id': dashboard_id},
        }

    def _crm_template_sales(self, company, upsert):
        domain = [('company_id', '=', company.id), ('state', '=', 'sale')]
        linked = 'opportunity_id' in self.env['sale.order']._fields
        if linked:
            domain.append(('opportunity_id', '!=', False))
        source = upsert('source_orders', 'bi.data.source', {
            'name': _('CRM base · Pedidos confirmados (%s)', company.name),
            'model_id': self.env['ir.model']._get('sale.order').id,
            'date_field_id': self.env['ir.model.fields']._get('sale.order', 'date_order').id,
            'domain': repr(domain), 'include_related_fields': False,
        })
        for path, label in (
            ('name', _('Pedido')), ('partner_id', _('Cliente')), ('user_id', _('Asesor')),
            ('team_id', _('Equipo')), ('date_order', _('Fecha de confirmación')),
            ('amount_untaxed', _('Importe sin impuestos')), ('currency_rate', _('Tasa del pedido')),
        ):
            field = self.env['ir.model.fields']._get('sale.order', path)
            upsert(f'orders_{path}', 'bi.data.source.field', {
                'source_id': source.id, 'field_id': field.id, 'path': path, 'label': label,
                'role': 'both' if field.ttype in {'float', 'integer', 'monetary'} else 'dimension',
            })
        ticket = upsert('orders_average_ticket', 'bi.data.source.field', {
            'source_id': source.id, 'path': 'average_ticket', 'label': _('Ticket promedio'),
            'calculation_kind': 'measure', 'role': 'measure', 'result_type': 'float',
            'formula': 'AVERAGEIF(DIVIDE([amount_untaxed], [currency_rate], BLANK()), [currency_rate] > 0)',
        })
        return source, ticket, linked

    def _build_crm_template(self, company, upsert):
        data = build_crm_template_data(self.env, company, upsert)
        cohort, crm_fields = data['cohort']
        closed, closed_fields = data['closed']
        sales, ticket, linked = self._crm_template_sales(company, upsert)
        response_formula = 'FIRSTSENTEMAIL([partner_id], [user_id.partner_id], [create_date])'
        response = upsert('cohort_first_response', 'bi.data.source.field', {
            'source_id': cohort.id, 'path': 'first_response_minutes', 'label': _('Primera respuesta (min)'),
            'calculation_kind': 'measure', 'role': 'measure', 'result_type': 'float',
            'formula': f'AVERAGE(DATEDIFF([create_date], {response_formula}, MINUTE))',
        })
        dashboard = upsert('dashboard', 'bi.dashboard', {
            'name': _('CRM · Conversión y seguimiento'),
            'company_id': company.id, 'is_published': False,
            'description': _('Plantilla editable de conversión de leads, ciclo de ventas, primera respuesta, ticket y pérdidas.'),
        })
        page = dashboard.page_ids[:1]
        page.write({'name': _('Resumen CRM'), 'background_color': '#edf2f6', 'show_grid': False})

        def visual(key, source, title, kind, box, measure=None, dimension=None, **options):
            x, y, width, height = box
            return upsert('widget_' + key, 'bi.dashboard.widget', {
                'dashboard_id': dashboard.id, 'page_id': page.id, 'data_source_id': source.id,
                'name': title, 'widget_type': kind, 'color': '#18637a', 'border_radius': 8,
                'layout_positioned': True, 'layout_x': x, 'layout_y': y,
                'layout_width': width, 'layout_height': height,
                'measure_field_id': measure.id if measure else False,
                'dimension_field_id': dimension.id if dimension else False,
                'aggregation': 'value' if measure else 'count', **options,
            })

        for index, path, title in ((0, 'team_id', _('Equipo')), (1, 'user_id', _('Asesor'))):
            visual(path, cohort, title, 'filter', (16 + index * 312, 16, 296, 120),
                   dimension=crm_fields[path], filter_style='dropdown', filter_multi=True, filter_scope='related')
        visual('clear', cohort, _('Limpiar filtros'), 'button', (640, 16, 160, 42),
               show_title=False, button_action='clear_filters', button_icon='fa-filter')
        conversion_title = _('Tasa de conversión de leads')
        visual('conversion', cohort, conversion_title, 'kpi', (16, 148, 280, 126),
               crm_fields['conversion_rate'], value_unit='ratio_percent', decimal_places=1)
        visual('cycle', closed, _('Ciclo de ventas · ganadas'), 'kpi', (312, 148, 280, 126),
               closed_fields['cycle_hours'], value_unit='hours', decimal_places=1)
        visual('response', cohort, _('Tiempo de primera respuesta (min)'), 'kpi', (608, 148, 280, 126),
               response, decimal_places=1)
        visual('ticket', sales, _('Ticket promedio'), 'kpi', (904, 148, 280, 126),
               ticket, currency_field=company.currency_id.name)
        visual('losses', closed, _('Motivos de ventas perdidas'), 'horizontal_bar', (16, 290, 568, 330),
               dimension=closed_fields['lost_reason_id'],
               domain=repr([('won_status', '=', 'lost')]), limit=12, color='#a65027')
        visual('trend', cohort, _('Conversión por mes de ingreso'), 'line', (600, 290, 584, 330),
               crm_fields['conversion_rate'], crm_fields['create_date'], value_unit='ratio_percent',
               date_interval='month', decimal_places=1, limit=24)
        visual('closed', closed, _('Detalle de cierres'), 'table', (16, 636, 1168, 420),
               table_mode='records', limit=100, table_columns=[
                   {'field_id': closed_fields[path].id, 'label': label, 'aggregation': 'group'}
                   for path, label in (
                       ('name', _('Oportunidad')), ('partner_id', _('Cliente')), ('user_id', _('Asesor')),
                       ('won_status', _('Resultado')), ('date_closed', _('Fecha de cierre')), ('lost_reason_id', _('Motivo de pérdida')),
                   )
               ])
        criteria = [
            _('Conversión y respuesta por fecha de ingreso. Ciclo y pérdidas por fecha de cierre. Ticket por confirmación.'),
            _('Convierte un lead con cliente vinculado y pedido confirmado asociado a su oportunidad.') if data['has_sales_evidence'] else
            _('La tasa necesita la integración entre CRM y Ventas para verificar pedidos vinculados.'),
            _('El ciclo mide desde el registro hasta el cierre ganado. La primera respuesta usa correos enviados al cliente y registrados por el asesor asignado.'),
            _('Ticket sin impuestos en moneda de la compañía, por pedido confirmado vinculado a CRM.') if linked else
            _('Ticket sin impuestos en moneda de la compañía, por pedido confirmado.'),
        ]
        visual('criteria', cohort, _('Criterios del tablero'), 'text', (16, 1072, 1168, 126),
               text_content='\n'.join(criteria), show_title=True)
        return dashboard
