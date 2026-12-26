import ast
import re
from datetime import datetime, time
from urllib.parse import urlparse

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import date_utils, format_date
from .bi_data_source import X2MANY_TYPES
from .formula_engine import FormulaEngine


AGGREGATIONS = {'sum', 'avg', 'min', 'max', 'count', 'value'}
STATISTICAL_TYPES = {'scatter', 'gaussian'}
CHART_TYPES = {
    'kpi', 'bar', 'horizontal_bar', 'line', 'area', 'pie', 'doughnut',
    'radar', 'polar_area', 'table', 'filter', 'button', 'text', 'divider', 'world_map', 'financial_statement', 'measure_matrix',
} | STATISTICAL_TYPES
CONTENT_TYPES = {'button', 'text', 'divider'}
DATE_INTERVALS = {'day', 'week', 'month', 'quarter', 'year'}
CANVAS_WIDTH = 1200
TECHNICAL_FIELD_PREFIXES = (
    'access_', 'activity_', 'message_', 'my_activity_', 'rating_',
    'seo_', 'website_',
)
TECHNICAL_FIELD_NAMES = {
    'create_date', 'write_date', 'display_name', 'has_message',
    'is_follower', 'message_is_follower',
}
RECOMMENDED_RELATIONS = {
    'campaign_id', 'categ_id', 'company_id', 'country_id', 'currency_id',
    'fiscal_position_id', 'medium_id', 'partner_id', 'partner_invoice_id',
    'partner_shipping_id', 'payment_term_id', 'pricelist_id', 'product_id',
    'product_tmpl_id', 'source_id', 'state_id', 'team_id', 'user_id',
    'warehouse_id',
}
RECOMMENDED_RELATED_FIELDS = {
    'active', 'barcode', 'city', 'code', 'commercial_company_name',
    'commercial_partner_id', 'company_id', 'company_name', 'country_id',
    'currency_id', 'customer_rank', 'date', 'default_code', 'email',
    'email_formatted', 'industry_id', 'lang', 'login', 'mobile', 'name',
    'parent_id', 'partner_id', 'phone', 'ref', 'state_id', 'street',
    'street2', 'supplier_rank', 'team_id', 'title', 'type', 'tz', 'user_id',
    'vat', 'website', 'zip',
}
ADVANCED_DIRECT_KEYWORDS = ('procurement', 'purchase', 'supplier', 'vendor')
APPEARANCE_FIELDS = (
    'background_color', 'text_color', 'border_color', 'border_width', 'border_radius',
    'font_size', 'text_align', 'show_title', 'chart_grid', 'grid_color',
    'line_width', 'line_style', 'smooth_line', 'button_text_color', 'button_icon',
    'line_orientation',
    'number_units', 'value_unit', 'decimal_places', 'table_fit_width', 'table_wrap_text',
    'table_font_size', 'table_cell_padding',
    'world_map_style', 'map_level',
    'filter_style', 'filter_multi', 'filter_search', 'filter_scope',
)

NUMBER_UNITS = [
    ('none', 'Sin abreviar'), ('auto', 'Automático'), ('thousands', 'Miles'),
    ('millions', 'Millones'), ('billions', 'Miles de millones'), ('trillions', 'Billones (10¹²)'),
]
VALUE_UNITS = [
    ('none', 'Número o moneda'),
    ('percent', 'Porcentaje (35 → 35 %)'),
    ('ratio_percent', 'Proporción a porcentaje (0,35 → 35 %)'),
    ('hours', 'Horas'), ('days', 'Días'), ('times', 'Veces'),
]


def _check_colors(record, field_names):
    for field_name in field_names:
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', record[field_name] or ''):
            raise ValidationError(_('Seleccione un color válido en formato #RRGGBB.'))


class BiDashboard(models.Model):
    _name = 'bi.dashboard'
    _description = 'Tablero BI'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence, name'

    name = fields.Char(required=True, tracking=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    description = fields.Text()
    user_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user, tracking=True)
    administrator_ids = fields.Many2many(
        'res.users', 'bi_dashboard_administrator_rel', 'dashboard_id', 'user_id',
        string='Administradores adicionales', copy=False, tracking=True,
        domain=[('share', '=', False), ('active', '=', True)],
        help='Usuarios de OdOne BI que pueden diseñar este tablero y administrar sus hojas y datos.',
    )
    can_manage_access = fields.Boolean(compute='_compute_can_manage_access')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, tracking=True)
    is_published = fields.Boolean(string='Publicado', default=False, tracking=True)
    refresh_interval = fields.Selection([
        ('0', 'Sin actualización automática'),
        ('60', 'Cada minuto'),
        ('300', 'Cada 5 minutos'),
        ('900', 'Cada 15 minutos'),
    ], default='0', required=True)
    page_ids = fields.One2many('bi.dashboard.page', 'dashboard_id', string='Hojas', copy=True)
    widget_ids = fields.One2many('bi.dashboard.widget', 'dashboard_id', string='Componentes', copy=True)
    widget_count = fields.Integer(compute='_compute_widget_count')

    @api.depends('widget_ids')
    def _compute_widget_count(self):
        for rec in self:
            rec.widget_count = len(rec.widget_ids)

    @api.depends('user_id')
    @api.depends_context('uid')
    def _compute_can_manage_access(self):
        for dashboard in self:
            dashboard.can_manage_access = dashboard._can_manage_dashboard_access()

    @api.constrains('administrator_ids', 'company_id')
    def _check_dashboard_administrators(self):
        for dashboard in self:
            # Eligibility requires user-group and company metadata, never business data.
            administrators = dashboard.with_context(active_test=False).administrator_ids.sudo()
            if any(
                not user.active or user.share or not user.has_group('odone_bi_dashboard.group_bi_user')
                for user in administrators
            ):
                raise ValidationError(_('Seleccione usuarios internos activos con acceso a OdOne BI.'))
            if dashboard.company_id and any(dashboard.company_id not in user.company_ids for user in administrators):
                raise ValidationError(_('Cada administrador debe tener acceso a la compañía del tablero.'))

    @api.model_create_multi
    def create(self, vals_list):
        widget_commands = []
        for vals in vals_list:
            widget_commands.append(vals.pop('widget_ids', False))
            if not vals.get('page_ids'):
                vals['page_ids'] = [fields.Command.create({'name': _('Hoja 1')})]
        dashboards = super().create(vals_list)
        for dashboard, commands in zip(dashboards, widget_commands):
            if commands:
                dashboard.write({'widget_ids': commands})
        return dashboards

    def write(self, vals):
        access_fields = {'administrator_ids', 'user_id', 'company_id', 'is_published', 'active'}
        if access_fields & vals.keys():
            self.check_access('write')
            if any(not dashboard._can_manage_dashboard_access() for dashboard in self):
                raise AccessError(_('Solo el propietario o un administrador de OdOne BI puede cambiar el acceso al tablero.'))
        return super().write(vals)

    def copy(self, default=None):
        self.ensure_one()
        self.check_access('read')
        restricted_pages = self.env['bi.dashboard.page'].sudo().search_count([
            ('dashboard_id', '=', self.id), ('visibility', '!=', 'all')])
        if self.reference_table_ids or self.scope_enabled or self.relationship_ids or restricted_pages:
            self._check_can_edit()
        defaults = dict(default or {})
        defaults.setdefault('name', _('%s (copia)', self.name))
        defaults.setdefault('user_id', self.env.user.id)
        defaults.update({'page_ids': [], 'widget_ids': [], 'scope_ids': []})
        copied = self.create(self.copy_data(defaults)[0])
        references = self._copy_reference_data(copied)
        page_map, locked_pages = {}, []
        for index, page in enumerate(self.page_ids.sorted(key=lambda item: (item.sequence, item.id))):
            vals = page.copy_data({'dashboard_id': copied.id})[0]
            vals['is_locked'] = False
            if index == 0:
                target = copied.page_ids[:1]
                target.write(vals)
            else:
                target = self.env['bi.dashboard.page'].create(vals)
            page_map[page.id] = target.id
            if page.is_locked:
                locked_pages.append(target.id)
        for widget in self.widget_ids:
            widget.copy({
                'dashboard_id': copied.id, 'page_id': page_map[widget.page_id.id],
                'target_page_id': page_map.get(widget.target_page_id.id, False),
                **references['widgets'].get(widget.id, {}),
            })
        for rule in self.scope_ids:
            rule.copy({'dashboard_id': copied.id, 'source_id': references['sources'].get(rule.source_id.id, rule.source_id.id),
                       'field_id': references['fields'].get(rule.field_id.id, rule.field_id.id)})
        for link in self.relationship_ids:
            values = {'dashboard_id': copied.id}
            for side in ('left', 'right'):
                source_key, field_key = f'{side}_source_id', f'{side}_field_id'
                source_id, field_id = link[source_key].id, link[field_key].id
                values[source_key] = references['sources'].get(source_id, source_id)
                values[field_key] = references['fields'].get(field_id, field_id)
            link.copy(values)
        self.env['bi.dashboard.page'].browse(locked_pages).write({'is_locked': True})
        return copied

    def init(self):
        self.env.registry.post_init(self._initialize_pages)

    def _initialize_pages(self):
        for dashboard in self.with_context(active_test=False).search([]):
            page = dashboard.page_ids.sorted('sequence')[:1]
            if not page:
                page = self.env['bi.dashboard.page'].create({'name': _('Hoja 1'), 'dashboard_id': dashboard.id})
            dashboard.widget_ids.filtered(lambda widget: not widget.page_id).write({'page_id': page.id})

    def _get_page(self, page_id=False):
        self.ensure_one()
        page = self.env['bi.dashboard.page'].browse(int(page_id)).exists() if page_id else self.page_ids.sorted('sequence')[:1]
        if not page or page.dashboard_id != self:
            raise ValidationError(_('La hoja no pertenece al informe.'))
        page.check_access('read')
        return page

    def _pages_payload(self):
        return [{
            'id': page.id, 'name': page.name, 'background_color': page.background_color,
            'show_grid': page.show_grid, 'grid_color': page.grid_color,
        } for page in self.page_ids.sorted(key=lambda item: (item.sequence, item.id))]

    def action_open_dashboard(self):
        self.ensure_one()
        self.check_access('read')
        return {
            'type': 'ir.actions.client',
            'tag': 'odone_bi_dashboard.dashboard',
            'name': self.name,
            'params': {'dashboard_id': self.id},
        }

    def _can_manage_dashboard_access(self):
        self.ensure_one()
        return (
            self.env.su or self.user_id == self.env.user
            or self.env.user.has_group('odone_bi_dashboard.group_bi_manager')
        )

    def _can_edit_dashboard(self):
        self.ensure_one()
        return self._can_manage_dashboard_access() or self.env.user in self.administrator_ids

    def _check_can_edit(self):
        self.ensure_one()
        self.check_access('write')
        if not self._can_edit_dashboard():
            raise ValidationError(_('No tiene permisos para diseñar este tablero.'))

    @api.model
    def get_available_dashboards(self):
        dashboards = self.search([])
        return [{
            'id': dashboard.id,
            'name': dashboard.name,
            'can_edit': dashboard._can_edit_dashboard(),
        } for dashboard in dashboards]

    @api.model
    def get_dashboard_data(self, dashboard_id, filters=None):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard.check_access('read')
        filters = filters or {}
        designer = bool(filters.get('designer_mode'))
        pages = dashboard._visible_pages(designer=designer)
        page = dashboard._get_page(filters['page_id']) if filters.get('page_id') else pages[:1]
        if page and page not in pages:
            raise AccessError(_('La hoja no está disponible en esta vista del informe.'))
        layouts = dashboard._widget_layouts()
        widgets = self.env['bi.dashboard.widget'].search([('dashboard_id', '=', dashboard.id), ('page_id', '=', page.id)], order='sequence, id') if page else self.env['bi.dashboard.widget']
        return {
            'id': dashboard.id,
            'name': dashboard.name,
            'description': dashboard.description or '',
            'refresh_interval': int(dashboard.refresh_interval or 0),
            'can_edit': dashboard._can_edit_dashboard(),
            'canvas_width': CANVAS_WIDTH,
            'pages': dashboard._pages_payload(designer=designer), 'page_id': page.id or False,
            'empty_message': _('No hay hojas visibles para tu usuario. Consulta al propietario del tablero.') if not page else '',
            'widgets': [{**widget._get_widget_payload(filters), 'layout': layouts[widget.id]} for widget in widgets],
        }

    def _widget_layouts(self):
        self.ensure_one()
        result = {}
        pages = self.env['bi.dashboard.page'].search([('dashboard_id', '=', self.id)], order='sequence, id')
        widgets = self.env['bi.dashboard.widget'].search([('dashboard_id', '=', self.id)])
        for page in pages:
            result.update(self._page_widget_layouts(widgets.filtered(lambda item: item.page_id == page)))
        return result

    def _page_widget_layouts(self, widgets):
        layouts = {
            widget.id: {
                'x': widget.layout_x, 'y': widget.layout_y,
                'width': widget.layout_width, 'height': widget.layout_height,
            }
            for widget in widgets if widget.layout_positioned
        }
        y = max((item['y'] + item['height'] + 16 for item in layouts.values()), default=0)
        x = 0
        for widget in widgets.sorted(key=lambda item: (item.sequence, item.id)):
            if widget.id in layouts:
                continue
            slot_width = CANVAS_WIDTH * int(widget.span) // 12
            if x + slot_width > CANVAS_WIDTH:
                x = 0
                y += 316
            layouts[widget.id] = {'x': x, 'y': y, 'width': slot_width - 16, 'height': 300}
            x += slot_width
        return layouts

    def _freeze_widget_layouts(self):
        layouts = self._widget_layouts()
        for widget in self.widget_ids.filtered(lambda item: not item.layout_positioned and not item.page_id.is_locked):
            widget.write({
                **{f'layout_{key}': value for key, value in layouts[widget.id].items()},
                'layout_positioned': True,
            })
        return layouts

    @api.model
    def get_designer_data(self, dashboard_id, page_id=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        page = dashboard._get_page(page_id)
        layouts = dashboard._widget_layouts()
        sources_payload = []
        for source in self.env['bi.data.source'].search([('active', '=', True)]):
            if source.reference_table_id and source.reference_table_id.dashboard_id != dashboard:
                continue
            field_payload = []
            for field in source._readable_fields().sorted(key=lambda item: (item.label, item.id)):
                metadata = field.field_id.sudo()
                runtime_field = self.env[metadata.model]._fields.get(field.name) if metadata else None
                groups = [
                    group.strip()
                    for group in (runtime_field.groups or '').split(',')
                    if group.strip()
                ] if runtime_field else []
                if groups and not any(self.env.user.has_group(group) for group in groups):
                    continue
                field_payload.append({
                    'id': field.id,
                    'label': self._translated_designer_label(source, field),
                    'path': field.path,
                    'type': field.field_type,
                    'role': field.role,
                    'collection': field.field_type in X2MANY_TYPES,
                    'related': field.is_related,
                    'technical': self._is_technical_designer_field(field),
                    'advanced': self._is_advanced_designer_field(field),
                    'orderable': bool(
                        field.calculation_kind == 'field' and '.' not in field.path
                        and runtime_field and runtime_field.store and runtime_field.column_type
                        and field.field_type not in X2MANY_TYPES
                    ),
                    'geographic': bool(metadata and (
                        metadata.relation == 'res.country' or metadata.model == 'res.country'
                    )),
                    'city_geographic': bool(metadata and (metadata.relation == 'res.city' or metadata.name == 'city')),
                    'calculation_kind': field.calculation_kind,
                    'formula': field.formula or '', 'result_type': field.result_type,
                    'can_edit_calculation': field.calculation_kind != 'field' and (
                        field.owner_id == self.env.user or self.env.user.has_group('odone_bi_dashboard.group_bi_manager')
                    ),
                })
            field_payload.sort(key=lambda item: item['label'].casefold())
            sources_payload.append({
                'id': source.id,
                'name': source.name,
                'model': source.model_name,
                'date_filter_configured': bool(source.date_field_id or source.reference_table_id.date_key),
                'fields': field_payload,
            })
        widgets_payload = [{
            'id': widget.id,
            'name': widget.name,
            'source_id': widget.data_source_id.id,
            'type': widget.widget_type,
            'dimension_id': widget.dimension_field_id.id or False,
            'measure_id': widget.measure_field_id.id or False,
            'aggregation': widget.aggregation,
            'date_interval': widget.date_interval,
            'limit': widget.limit,
            'span': widget.span,
            'color': widget.color,
            'currency': widget.currency_field or '',
            'text_content': widget.text_content or '',
            'button_action': widget.button_action,
            'bar_mode': widget.bar_mode,
            'series_id': widget.series_field_id.id or False,
            'comparison_spec': widget.comparison_spec or False,
            'layout': layouts[widget.id],
            'page_id': page.id,
            'target_page_id': widget.target_page_id.id or False,
            'button_url': widget.button_url or '',
            'table_mode': widget.table_mode,
            'table_columns': widget._effective_table_columns() if widget.widget_type == 'table' else False,
            'table_query': widget.table_query or False,
            'finance_metric': widget.finance_metric or '',
            'payroll_metric': widget.payroll_metric or '',
            'presentation_progress': widget.presentation_progress,
            'finance_compare': widget.finance_compare,
            'finance_cutoff_date': fields.Date.to_string(widget.finance_cutoff_date),
            'finance_second_cutoff_date': fields.Date.to_string(widget.finance_second_cutoff_date),
            'matrix_rows': widget.matrix_rows,
            'matrix_date_field_id': widget.matrix_date_field_id.id or False,
            'map_city_field_id': widget.map_city_field_id.id or False,
            **widget._appearance_payload(),
        } for widget in dashboard.widget_ids.filtered(lambda item: item.page_id == page).sorted(key=lambda item: (item.sequence, item.id))]
        return {
            'sources': sources_payload,
            'widgets': widgets_payload,
            'canvas_width': CANVAS_WIDTH,
            'pages': dashboard._pages_payload(designer=True), 'page_id': page.id,
        }

    @api.model
    def _is_technical_designer_field(self, data_field):
        if data_field.calculation_kind != 'field':
            return False
        if data_field.path == data_field.source_id.date_field_id.sudo().name:
            return False
        name = (data_field.path or data_field.name or '').split('.')[-1]
        return (
            name in TECHNICAL_FIELD_NAMES
            or name.endswith('_count')
            or name.startswith(TECHNICAL_FIELD_PREFIXES)
        )

    @api.model
    def _is_advanced_designer_field(self, data_field):
        if data_field.calculation_kind != 'field' or data_field.reference_key:
            return False
        parts = (data_field.path or data_field.name or '').split('.')
        final_name = parts[-1]
        if len(parts) == 1:
            return any(keyword in final_name for keyword in ADVANCED_DIRECT_KEYWORDS)
        return not (
            parts[0] in RECOMMENDED_RELATIONS
            and (
                final_name in RECOMMENDED_RELATED_FIELDS
                or final_name.startswith('x_')
            )
        )

    @api.model
    def _translated_designer_label(self, source, data_field):
        if data_field.calculation_kind != 'field':
            return data_field.label
        Model = self.env[source.model_name]
        labels, original_labels = [], []
        english = self.with_context(lang='en_US').env
        for part in (data_field.path or data_field.name or '').split('.'):
            runtime_field = Model._fields.get(part)
            if not runtime_field:
                return data_field.label
            labels.append(runtime_field._description_string(self.env))
            original_labels.append(runtime_field._description_string(english))
            if runtime_field.type == 'many2one':
                Model = self.env[runtime_field.comodel_name]
        translated, original = ' › '.join(labels), ' › '.join(original_labels)
        # Translate automatically prepared labels; keep the business names chosen by the user.
        if data_field.label and data_field.label not in {translated, original}:
            return data_field.label
        return translated

    @api.model
    def _designer_widget_values(self, values):
        allowed = {
            'name', 'data_source_id', 'widget_type', 'dimension_field_id',
            'measure_field_id', 'aggregation', 'date_interval', 'limit',
            'span', 'color', 'currency_field',
            'text_content', 'button_action',
            'bar_mode', 'series_field_id', 'comparison_spec',
            'page_id', 'target_page_id', 'button_url',
            'table_mode', 'table_columns', 'table_query', 'map_city_field_id', 'finance_metric', 'finance_compare', 'payroll_metric', 'presentation_progress',
            'finance_cutoff_date', 'finance_second_cutoff_date', 'matrix_rows', 'matrix_date_field_id', 'finance_account_prefixes',
        } | set(APPEARANCE_FIELDS)
        vals = {key: value for key, value in values.items() if key in allowed}
        for key in ('data_source_id', 'dimension_field_id', 'measure_field_id', 'series_field_id', 'limit', 'page_id', 'target_page_id', 'map_city_field_id', 'matrix_date_field_id'):
            if key in vals:
                vals[key] = int(vals[key]) if vals[key] else False
        return vals

    @api.model
    def get_designer_preview(self, dashboard_id, values, filters=None):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        vals = self._designer_widget_values(values)
        source = self.env['bi.data.source'].browse(vals.get('data_source_id') or []).exists()
        if not source:
            raise ValidationError(_('Seleccione una fuente de datos válida.'))
        source.check_access('read')
        dimension = self.env['bi.data.source.field'].browse(
            vals.get('dimension_field_id') or []
        ).exists()
        measure = self.env['bi.data.source.field'].browse(
            vals.get('measure_field_id') or []
        ).exists()
        if dimension and dimension.source_id != source:
            raise ValidationError(_('La dimensión no pertenece a la fuente seleccionada.'))
        if measure and measure.source_id != source:
            raise ValidationError(_('La medida no pertenece a la fuente seleccionada.'))
        widget_type = vals.get('widget_type', 'kpi')
        aggregation = vals.get('aggregation', 'count')
        custom_table = widget_type == 'table' and isinstance(vals.get('table_columns'), list)
        specialized = widget_type in {'financial_statement', 'measure_matrix'} or vals.get('finance_metric') or vals.get('payroll_metric') or vals.get('presentation_progress')
        if custom_table and not vals['table_columns'] and not specialized:
            return {'ready': False}
        if widget_type in STATISTICAL_TYPES and (not dimension or widget_type == 'scatter' and not measure):
            return {'ready': False}
        if not specialized and not custom_table and widget_type not in CONTENT_TYPES | {'kpi'} and not dimension:
            return {'ready': False}
        if not specialized and not custom_table and widget_type not in CONTENT_TYPES | STATISTICAL_TYPES and aggregation != 'count' and not measure:
            return {'ready': False}
        vals.update({
            'name': vals.get('name') or _('Vista previa'),
            'dashboard_id': dashboard.id,
            'domain': '[]',
            'page_id': dashboard._get_page(vals.get('page_id')).id,
        })
        widget = self.env['bi.dashboard.widget'].new(vals)
        widget._check_configuration()
        payload = widget._get_widget_payload(filters or {})
        payload['id'] = False
        payload['ready'] = True
        return payload

    @api.model
    def save_designer_widget(self, dashboard_id, values, widget_id=False, layout=None):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        vals = self._designer_widget_values(values)
        vals['dashboard_id'] = dashboard.id
        placement = {}
        if layout is not None:
            if (not isinstance(layout, dict) or set(layout) != {'x', 'y', 'width', 'height'}
                    or any(type(value) is not int for value in layout.values())):
                raise ValidationError(_('Las coordenadas y tamaños deben ser números enteros.'))
            placement = {f'layout_{key}': value for key, value in layout.items()} | {'layout_positioned': True}
        if widget_id:
            widget = self.env['bi.dashboard.widget'].browse(int(widget_id)).exists()
            if not widget or widget.dashboard_id != dashboard:
                raise ValidationError(_('El componente no pertenece al tablero.'))
            if placement:
                dashboard._freeze_widget_layouts()
            widget.write({**vals, **placement})
        else:
            page = dashboard._get_page(vals.get('page_id'))
            vals['page_id'] = page.id
            layouts = dashboard._freeze_widget_layouts()
            vals.update({
                'layout_positioned': True, 'layout_x': 0,
                'layout_y': max((layouts[item.id]['y'] + layouts[item.id]['height'] + 16 for item in dashboard.widget_ids if item.page_id == page), default=0),
                'layout_width': CANVAS_WIDTH * int(vals.get('span', '6')) // 12 - 16,
            })
            if vals.get('finance_metric') == 'ar_aging' and vals.get('widget_type') in {'pie', 'doughnut'}:
                vals['layout_height'] = 480
            if vals.get('finance_compare') == 'two_cutoffs':
                vals['layout_height'] = 420
            vals['sequence'] = max(dashboard.widget_ids.mapped('sequence'), default=0) + 10
            vals.update(placement)
            widget = self.env['bi.dashboard.widget'].create(vals)
        return widget.id

    @api.model
    def save_widget_layout(self, dashboard_id, widget_id, layout):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        widget = self.env['bi.dashboard.widget'].browse(int(widget_id)).exists()
        if not widget or widget.dashboard_id != dashboard:
            raise ValidationError(_('El componente no pertenece al tablero.'))
        if set(layout) != {'x', 'y', 'width', 'height'} or any(
            not isinstance(value, int) or isinstance(value, bool) for value in layout.values()
        ):
            raise ValidationError(_('Las coordenadas y tamaños deben ser números enteros.'))
        # Freeze legacy grid positions before moving one visual so the others stay put.
        dashboard._freeze_widget_layouts()
        widget.write({f'layout_{key}': value for key, value in layout.items()} | {'layout_positioned': True})
        return layout

    @api.model
    def delete_designer_widget(self, dashboard_id, widget_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        widget = self.env['bi.dashboard.widget'].browse(int(widget_id)).exists()
        if not widget or widget.dashboard_id != dashboard:
            raise ValidationError(_('El componente no pertenece al tablero.'))
        widget.unlink()
        return True

    @api.model
    def save_report_page(self, dashboard_id, values, page_id=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El informe solicitado no existe.'))
        dashboard._check_can_edit()
        vals = {key: value for key, value in values.items() if key in {'name', 'background_color', 'show_grid', 'grid_color'}}
        if page_id:
            page = dashboard._get_page(page_id)
            page.write(vals)
        else:
            vals.update({
                'dashboard_id': dashboard.id,
                'sequence': max(dashboard.page_ids.mapped('sequence'), default=0) + 10,
            })
            page = self.env['bi.dashboard.page'].create(vals)
        return page.id

    @api.model
    def duplicate_report_page(self, dashboard_id, page_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        page = dashboard._get_page(page_id)
        copy = page.copy({
            'name': _('%s (copia)', page.name),
            'sequence': max(dashboard.page_ids.mapped('sequence'), default=0) + 10,
        })
        for widget in dashboard.widget_ids.filtered(lambda item: item.page_id == page):
            widget.copy({'page_id': copy.id, 'target_page_id': copy.id if widget.target_page_id == page else widget.target_page_id.id})
        return copy.id

    @api.model
    def delete_report_page(self, dashboard_id, page_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        page = dashboard._get_page(page_id)
        if len(dashboard.page_ids) < 2:
            raise ValidationError(_('El informe debe conservar al menos una hoja.'))
        dashboard.widget_ids.filtered(lambda item: item.page_id == page).unlink()
        page.unlink()
        return True

    @api.model
    def reorder_designer_widgets(self, dashboard_id, widget_ids):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        ordered_ids = [int(widget_id) for widget_id in widget_ids]
        if set(ordered_ids) != set(dashboard.widget_ids.ids):
            raise ValidationError(_('El orden recibido no coincide con los componentes del tablero.'))
        for sequence, widget_id in enumerate(ordered_ids, start=1):
            dashboard.widget_ids.browse(widget_id).sequence = sequence * 10
        return True


class BiDashboardPage(models.Model):
    _name = 'bi.dashboard.page'
    _description = 'Hoja de informe BI'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    dashboard_id = fields.Many2one('bi.dashboard', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    background_color = fields.Char(default='#f9fafc', required=True)
    show_grid = fields.Boolean(default=False)
    grid_color = fields.Char(default='#cbd3df', required=True)

    @api.constrains('background_color', 'grid_color', 'name')
    def _check_page_style(self):
        for page in self:
            _check_colors(page, ('background_color', 'grid_color'))
            if not page.name or not page.name.strip():
                raise ValidationError(_('Escriba un nombre para la hoja.'))

    @api.ondelete(at_uninstall=False)
    def _unlink_keep_at_least_one_page(self):
        for dashboard in self.mapped('dashboard_id'):
            if not dashboard.page_ids - self:
                raise ValidationError(_('El informe debe conservar al menos una hoja.'))


class BiDashboardWidget(models.Model):
    _name = 'bi.dashboard.widget'
    _description = 'Componente de tablero BI'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    dashboard_id = fields.Many2one('bi.dashboard', required=True, ondelete='cascade')
    page_id = fields.Many2one('bi.dashboard.page', string='Hoja', ondelete='cascade')
    data_source_id = fields.Many2one('bi.data.source', required=True, ondelete='restrict')
    widget_type = fields.Selection([
        ('kpi', 'Indicador KPI'),
        ('bar', 'Barras'),
        ('horizontal_bar', 'Barras horizontales'),
        ('line', 'Líneas'),
        ('area', 'Área'),
        ('pie', 'Circular'),
        ('doughnut', 'Anillo'),
        ('radar', 'Radar'),
        ('polar_area', 'Área polar'),
        ('scatter', 'Dispersión'),
        ('gaussian', 'Distribución gaussiana'),
        ('world_map', 'Mapa mundial'),
        ('table', 'Tabla'),
        ('financial_statement', 'Estado de resultados desplegable'),
        ('measure_matrix', 'Tabla de indicadores propios'),
        ('filter', 'Segmentador / filtro'),
        ('button', 'Botón'),
        ('text', 'Texto'),
        ('divider', 'Línea / separador'),
    ], required=True, default='kpi')
    dimension_field_id = fields.Many2one(
        'bi.data.source.field', string='Dimensión', ondelete='restrict',
        domain="[('source_id', '=', data_source_id), ('role', 'in', ['dimension', 'both'])]",
    )
    measure_field_id = fields.Many2one(
        'bi.data.source.field', string='Medida', ondelete='restrict',
        domain="[('source_id', '=', data_source_id), ('role', 'in', ['measure', 'both'])]",
    )
    series_field_id = fields.Many2one(
        'bi.data.source.field', string='Serie / leyenda', ondelete='restrict',
        domain="[('source_id', '=', data_source_id), ('role', 'in', ['dimension', 'both'])]",
    )
    bar_mode = fields.Selection([
        ('grouped', 'Agrupadas'), ('stacked', 'Apiladas'), ('percent', '100 % apiladas'),
    ], default='grouped', required=True)
    layout_positioned = fields.Boolean(default=False)
    layout_x = fields.Integer(default=0)
    layout_y = fields.Integer(default=0)
    layout_width = fields.Integer(default=584)
    layout_height = fields.Integer(default=300)
    aggregation = fields.Selection([
        ('count', 'Cantidad'),
        ('sum', 'Suma'),
        ('avg', 'Promedio'),
        ('min', 'Mínimo'),
        ('max', 'Máximo'),
        ('value', 'Valor de medida calculada'),
    ], required=True, default='count')
    date_interval = fields.Selection([
        ('day', 'Día'), ('week', 'Semana'), ('month', 'Mes'),
        ('quarter', 'Trimestre'), ('year', 'Año'),
    ], string='Intervalo de fecha', default='month')
    domain = fields.Text(default='[]', required=True)
    limit = fields.Integer(default=10, help='Cantidad de categorías o filas. Use 0 para mostrar todos los resultados.')
    span = fields.Selection([
        ('3', '25%'), ('4', '33%'), ('6', '50%'),
        ('8', '67%'), ('12', '100%'),
    ], default='6', required=True)
    color = fields.Char(default='#075fc2')
    show_legend = fields.Boolean(default=True)
    show_values = fields.Boolean(default=True)
    currency_field = fields.Char(
        help='Código ISO fijo para indicadores monetarios, por ejemplo COP o USD.',
    )
    text_content = fields.Text(string='Contenido')
    background_color = fields.Char(default='#ffffff', required=True)
    text_color = fields.Char(default='#172033', required=True)
    border_color = fields.Char(default='#d8dee8', required=True)
    border_width = fields.Integer(default=1)
    border_radius = fields.Integer(default=9)
    font_size = fields.Integer(default=14)
    number_units = fields.Selection(NUMBER_UNITS, string='Unidades de visualización', default='none', required=True)
    value_unit = fields.Selection(
        VALUE_UNITS, string='Formato del valor', default='none', required=True,
        help='Indica cómo mostrar el valor calculado. El formato de proporción convierte 0,35 en 35 %. '
             'Las unidades no cambian la fórmula ni los datos originales.',
    )
    decimal_places = fields.Integer(string='Decimales', default=2)
    table_fit_width = fields.Boolean(string='Ajustar tabla al ancho', default=True)
    table_wrap_text = fields.Boolean(string='Texto en varias líneas', default=True)
    table_font_size = fields.Integer(string='Letra de tabla', default=12)
    table_cell_padding = fields.Integer(string='Espaciado de filas', default=4)
    world_map_style = fields.Selection([
        ('filled', 'Países coloreados'), ('bubbles', 'Burbujas proporcionales'),
    ], string='Estilo del mapa', default='filled', required=True)
    map_level = fields.Selection([('countries', 'Países'), ('cities', 'Ciudades de Colombia')],
                                 string='Detalle geográfico', default='countries', required=True)
    map_city_field_id = fields.Many2one('bi.data.source.field', string='Ciudad del cliente', ondelete='set null')
    filter_style = fields.Selection([
        ('chips', 'Botones'), ('dropdown', 'Selector desplegable'), ('list', 'Lista con casillas'),
    ], string='Diseño del filtro', default='chips', required=True)
    filter_multi = fields.Boolean(string='Permitir varios valores', default=True)
    filter_search = fields.Boolean(string='Mostrar búsqueda', default=True)
    filter_scope = fields.Selection([
        ('related', 'Fuentes relacionadas'), ('source', 'Solo esta fuente'),
    ], string='Aplicar filtro a', default='related', required=True)
    text_align = fields.Selection([('left', 'Izquierda'), ('center', 'Centro'), ('right', 'Derecha')], default='left', required=True)
    show_title = fields.Boolean(default=True)
    chart_grid = fields.Boolean(default=True)
    grid_color = fields.Char(default='#e5e9f0', required=True)
    line_width = fields.Integer(default=2)
    line_style = fields.Selection([('solid', 'Continua'), ('dashed', 'Discontinua'), ('dotted', 'Punteada')], default='solid', required=True)
    smooth_line = fields.Boolean(default=True)
    line_orientation = fields.Selection([('horizontal', 'Horizontal'), ('vertical', 'Vertical')], default='horizontal', required=True)
    button_text_color = fields.Char(default='#ffffff', required=True)
    button_icon = fields.Selection([
        ('none', 'Sin icono'), ('fa-arrow-left', 'Flecha izquierda'), ('fa-arrow-right', 'Flecha derecha'),
        ('fa-home', 'Inicio'), ('fa-refresh', 'Actualizar'), ('fa-filter', 'Filtro'), ('fa-external-link', 'Enlace'),
    ], default='none', required=True)
    target_page_id = fields.Many2one('bi.dashboard.page', string='Hoja destino', ondelete='set null')
    button_url = fields.Char(string='Enlace del botón')
    button_action = fields.Selection([
        ('refresh', 'Actualizar informe'),
        ('clear_filters', 'Limpiar filtros'),
        ('open_records', 'Abrir registros'),
        ('go_to_page', 'Ir a una hoja'),
        ('open_url', 'Abrir enlace'),
    ], default='refresh', required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('page_id') and vals.get('dashboard_id'):
                vals['page_id'] = self.env['bi.dashboard'].browse(vals['dashboard_id'])._get_page().id
        return super().create(vals_list)

    def _appearance_payload(self):
        self.ensure_one()
        return {field_name: self[field_name] for field_name in APPEARANCE_FIELDS}

    @api.constrains(*APPEARANCE_FIELDS, 'button_url', 'color')
    def _check_appearance(self):
        for widget in self:
            _check_colors(widget, ('background_color', 'text_color', 'border_color', 'grid_color', 'button_text_color', 'color'))
            if not (0 <= widget.border_width <= 12 and 0 <= widget.border_radius <= 80
                    and 10 <= widget.font_size <= 72 and 1 <= widget.line_width <= 16):
                raise ValidationError(_('Revise el tamaño de letra, bordes o grosor de línea.'))
            if not (0 <= widget.decimal_places <= 6 and 8 <= widget.table_font_size <= 32
                    and 0 <= widget.table_cell_padding <= 16):
                raise ValidationError(_('Use de 0 a 6 decimales, letra de tabla de 8 a 32 px y espaciado de 0 a 16 px.'))
            if widget.button_url and (urlparse(widget.button_url).scheme not in {'http', 'https'} or not urlparse(widget.button_url).netloc):
                raise ValidationError(_('El enlace del botón debe comenzar con http:// o https://.'))

    @api.constrains('page_id', 'target_page_id', 'dashboard_id')
    def _check_pages(self):
        for widget in self:
            for page in widget.page_id | widget.target_page_id:
                if page.dashboard_id != widget.dashboard_id:
                    raise ValidationError(_('La hoja seleccionada pertenece a otro informe.'))

    @api.onchange('data_source_id')
    def _onchange_data_source(self):
        self.dimension_field_id = False
        self.measure_field_id = False
        self.series_field_id = False
        self.map_city_field_id = False
        self.table_columns = False

    @api.constrains('layout_x', 'layout_y', 'layout_width', 'layout_height')
    def _check_layout(self):
        for rec in self:
            minimum_width, minimum_height = (60, 24) if rec.widget_type in CONTENT_TYPES else (120, 80) if rec.widget_type == 'kpi' else (180, 120)
            if not (0 <= rec.layout_x <= CANVAS_WIDTH - rec.layout_width
                    and 0 <= rec.layout_y <= 20000
                    and minimum_width <= rec.layout_width <= CANVAS_WIDTH
                    and minimum_height <= rec.layout_height <= 1600):
                raise ValidationError(_('El visual debe permanecer dentro del lienzo y tener un tamaño válido.'))

    @api.constrains(
        'widget_type', 'data_source_id', 'dimension_field_id', 'measure_field_id',
        'aggregation', 'limit', 'domain', 'series_field_id', 'bar_mode', 'payroll_metric',
    )
    def _check_configuration(self):
        for rec in self:
            if rec.widget_type not in CHART_TYPES:
                raise ValidationError(_('El tipo de componente no es válido.'))
            if rec.limit < 0 or rec.limit > 10000:
                raise ValidationError(_('Use de 1 a 10.000 elementos, o 0 para mostrar todos.'))
            if rec.dimension_field_id and rec.dimension_field_id.source_id != rec.data_source_id:
                raise ValidationError(_('La dimensión no pertenece a la fuente seleccionada.'))
            if rec.measure_field_id and rec.measure_field_id.source_id != rec.data_source_id:
                raise ValidationError(_('La medida no pertenece a la fuente seleccionada.'))
            if rec.series_field_id and rec.series_field_id.source_id != rec.data_source_id:
                raise ValidationError(_('La serie no pertenece a la fuente seleccionada.'))
            if rec.widget_type in STATISTICAL_TYPES:
                rec._check_statistical_configuration()
                rec._parsed_domain()
                continue
            if rec.series_field_id and rec.series_field_id == rec.dimension_field_id:
                raise ValidationError(_('El eje y la serie deben usar campos diferentes.'))
            if rec.measure_field_id.field_type in X2MANY_TYPES or rec.series_field_id.field_type in X2MANY_TYPES:
                raise ValidationError(_('Para calcular sobre una colección, utilice el modelo relacionado como fuente de datos.'))
            if rec.dimension_field_id.field_type in X2MANY_TYPES and rec.widget_type != 'filter' and (
                rec.widget_type != 'table' or rec.table_mode != 'records'
            ):
                raise ValidationError(_('Use las colecciones como filtros o columnas de una tabla de registros.'))
            specialized = rec.widget_type in {'financial_statement', 'measure_matrix'} or rec.finance_metric or rec.payroll_metric
            if rec.widget_type == 'table' and not specialized:
                rec._table_configuration()
            if not specialized and rec.widget_type not in CONTENT_TYPES | {'kpi', 'table'} and not rec.dimension_field_id:
                raise ValidationError(_('Las gráficas y tablas requieren una dimensión.'))
            if not specialized and rec.widget_type not in CONTENT_TYPES | {'table'} and rec.aggregation != 'count' and not rec.measure_field_id:
                raise ValidationError(_('Seleccione una medida para esta agregación.'))
            if rec.measure_field_id.calculation_kind == 'measure' and rec.measure_field_id.field_type == 'char' and rec.widget_type not in {'kpi', 'table'}:
                raise ValidationError(_('Las medidas de texto se muestran en KPI o tablas.'))
            if rec.aggregation == 'value' and rec.measure_field_id.calculation_kind != 'measure' and rec.widget_type not in CONTENT_TYPES | {'table'}:
                raise ValidationError(_('La agregación Valor requiere una medida calculada.'))
            rec._parsed_domain()

    def _parsed_domain(self):
        self.ensure_one()
        try:
            domain = ast.literal_eval(self.domain or '[]')
            if not isinstance(domain, (list, tuple)):
                raise ValueError
            return Domain(domain)
        except (SyntaxError, ValueError, TypeError) as error:
            raise ValidationError(_('El dominio del componente no es válido.')) from error

    def _query_domain(self, filters, unlinked=None):
        self.ensure_one()
        domain = Domain.AND([
            self.data_source_id._parsed_domain(),
            self._parsed_domain(),
        ])
        date_field = self.data_source_id.date_field_id.sudo()
        if date_field:
            if filters.get('date_from'):
                value = fields.Date.to_date(filters['date_from'])
                if date_field.ttype == 'datetime':
                    value = datetime.combine(value, time.min)
                domain &= Domain(date_field.name, '>=', value)
            if filters.get('date_to'):
                value = fields.Date.to_date(filters['date_to'])
                if date_field.ttype == 'datetime':
                    value = datetime.combine(value, time.max)
                domain &= Domain(date_field.name, '<=', value)
        for source_filter in filters.get('source_filters', []):
            if int(source_filter.get('widget_id') or 0) == self.id:
                continue
            filter_domain = source_filter.get('domain') or []
            if not isinstance(filter_domain, list):
                raise ValidationError(_('El filtro interactivo no es válido.'))
            translated = self._interactive_filter_domain(source_filter, Domain(filter_domain), filters)
            if translated is not None:
                domain &= translated
            elif unlinked is not None and self.widget_type not in CONTENT_TYPES:
                origin = self.browse(int(source_filter.get('widget_id') or 0))
                if origin.filter_scope == 'related':
                    unlinked.append(origin.name)
        return domain

    def _serialize_label(self, value, Model=None, field_name=None):
        self.ensure_one()
        if isinstance(value, models.BaseModel):
            return value.display_name
        if isinstance(value, (list, tuple)) and len(value) == 2:
            return value[1]
        if value in (False, None, ''):
            return _('Sin valor')
        if Model is not None and field_name:
            field = Model._fields[field_name]
            if field.type == 'selection':
                return dict(field._description_selection(self.env)).get(value, value)
        return str(value)

    def _formula_engine(self, records, extra_fields=()):
        return FormulaEngine(self.data_source_id, records, extra_fields, dashboard=self.dashboard_id,
                             filters=self.env.context.get('bi_query_filters', {}))

    def _get_path_value(self, record, data_field, engine=None):
        if data_field.reference_key:
            return data_field._reference_value(record)
        if data_field.calculation_kind != 'field':
            return (engine or self._formula_engine(record)).evaluate(data_field, record)
        value = record
        for part in data_field.path.split('.'):
            if isinstance(value, models.BaseModel) and not value:
                return False
            value = value[part]
        return value

    def _aggregate_field(self, records, data_field, aggregation, root_records=None, engine=None):
        if data_field and data_field.calculation_kind == 'measure':
            return (engine or self._formula_engine(records if root_records is None else root_records)).evaluate(data_field, records)
        if aggregation == 'count':
            return len(records)
        if data_field.calculation_kind == 'column' and engine is None:
            engine = self._formula_engine(records if root_records is None else root_records)
        values = [self._get_path_value(record, data_field, engine) for record in records]
        if self._shows_missing_kpi_value(aggregation):
            values = [value for value in values if type(value) in (int, float)]
            if not values:
                return None
        return self._aggregate_values(values, aggregation)

    def _shows_missing_kpi_value(self, aggregation):
        return self.widget_type == 'kpi' and self.value_unit != 'none' and aggregation in {'avg', 'min', 'max'}

    @staticmethod
    def _aggregate_values(values, aggregation):
        numeric = [value for value in values if isinstance(value, (int, float))]
        if aggregation == 'count':
            return len(values)
        if not numeric:
            return 0
        if aggregation == 'sum':
            return sum(numeric)
        if aggregation == 'avg':
            return sum(numeric) / len(numeric)
        if aggregation == 'min':
            return min(numeric)
        if aggregation == 'max':
            return max(numeric)
        return 0

    def _format_fallback_dimension(self, value, data_field):
        if isinstance(value, models.BaseModel):
            return value.display_name if value else _('Sin valor'), value.id or False
        if data_field.field_type == 'boolean' and type(value) is bool:
            return _('Sí') if value else _('No'), value
        if value is False or value is None or value == '':
            return _('Sin valor'), False
        if data_field.field_type in {'date', 'datetime'}:
            pattern = {'month': 'MMM yyyy', 'quarter': 'QQQ yyyy', 'year': 'yyyy'}.get(self.date_interval, 'dd MMM yyyy')
            return format_date(self.env, fields.Date.to_date(value), date_format=pattern), value
        if data_field.field_type == 'selection':
            Target = self.env[data_field.field_id.sudo().model]
            selection = dict(Target._fields[data_field.name]._description_selection(self.env))
            return selection.get(value, value), value
        return str(value), value

    def _fallback_payload(self, Model, domain, dimension_field, measure_field, aggregation):
        records = Model.search(domain, limit=100001)
        if len(records) > 100000:
            raise ValidationError(_('Filtre el período para calcular hasta 100.000 registros con campos relacionados o calculados.'))
        engine = self._formula_engine(records)
        if self.widget_type == 'kpi':
            return self._aggregate_field(records, measure_field, aggregation, records), []

        groups = {}
        for record in records:
            raw_dimension = self._get_path_value(record, dimension_field)
            domain_value = raw_dimension
            if isinstance(raw_dimension, models.BaseModel):
                group_key = ('record', raw_dimension.id or 0)
            elif dimension_field.field_type in ('date', 'datetime') and raw_dimension:
                interval = self.date_interval if self.date_interval in DATE_INTERVALS else 'month'
                raw_dimension = date_utils.start_of(raw_dimension, interval)
                group_key = ('date', str(raw_dimension))
                domain_value = raw_dimension
            else:
                group_key = ('value', str(raw_dimension))
            bucket = groups.setdefault(group_key, {
                'raw': raw_dimension,
                'domain_value': domain_value,
                'values': [],
                'ids': [],
            })
            bucket['ids'].append(record.id)

        rows = []
        for bucket in groups.values():
            raw = bucket['raw']
            if dimension_field.field_type in ('date', 'datetime') and raw:
                interval = self.date_interval if self.date_interval in DATE_INTERVALS else 'month'
                end = date_utils.end_of(raw, interval)
                row_domain = [
                    (dimension_field.path, '>=', raw),
                    (dimension_field.path, '<=', end),
                ]
                label, _domain_value = self._format_fallback_dimension(raw, dimension_field)
                sort_key = raw
            else:
                label, domain_value = self._format_fallback_dimension(raw, dimension_field)
                row_domain = [(dimension_field.path, '=', domain_value)]
                sort_key = None
            rows.append({
                'label': label,
                'value': self._aggregate_field(Model.browse(bucket['ids']), measure_field, aggregation, records, engine),
                'domain': [('id', 'in', bucket['ids'])] if dimension_field.calculation_kind != 'field' else row_domain,
                '_sort': sort_key,
            })
        if dimension_field.field_type in ('date', 'datetime'):
            rows.sort(key=lambda row: row['_sort'] or '')
        else:
            rows.sort(key=lambda row: row['value'] or 0, reverse=True)
        for row in rows:
            row.pop('_sort', None)
        rows = rows[:self.limit] if self.limit else rows
        return sum(row['value'] for row in rows if isinstance(row['value'], (int, float))), rows

    def _get_widget_payload(self, filters):
        self = self.with_context(bi_query_filters=filters)
        self.ensure_one()
        self.check_access('read')
        source = self.data_source_id
        Model = self.env[source.model_name]
        Model.check_access('read')
        unlinked = []
        common_payload = {
            'id': self.id,
            'name': self.name,
            'type': self.widget_type,
            'source_id': source.id,
            'limit': self.limit,
            'dimension_path': self.dimension_field_id.path or False,
            'unlinked_filters': unlinked,
            'span': int(self.span),
            'color': self.color or '#075fc2',
            'show_legend': self.show_legend,
            'show_values': self.show_values,
            'currency': self.currency_field or False,
            'text_content': self.text_content or '',
            'button_action': self.button_action,
            'bar_mode': self.bar_mode,
            'page_id': self.page_id.id or False,
            'target_page_id': self.target_page_id.id or False,
            'button_url': self.button_url or '',
            **self._appearance_payload(),
        }
        if self.payroll_metric:
            return {**common_payload, **self._payroll_payload(filters)}
        if self.comparison_spec:
            return {**common_payload, **self._comparison_payload(filters)}
        domain = self._query_domain(filters, unlinked)
        if self.widget_type == 'measure_matrix':
            return {**common_payload, **self._measure_matrix_payload(filters)}
        if self.widget_type == 'financial_statement' or self.finance_metric:
            return {**common_payload, **self._financial_payload(filters)}
        if self.widget_type in CONTENT_TYPES:
            return {
                **common_payload,
                'value': 0,
                'rows': [],
            }
        if self.widget_type == 'table':
            return {**common_payload, **self._table_payload(Model, domain)}
        if self.widget_type in STATISTICAL_TYPES:
            return {**common_payload, **self._statistical_payload(Model, domain)}
        if self.widget_type == 'filter':
            return {**common_payload, **self._filter_options_payload(Model, domain)}
        if self.widget_type == 'world_map':
            level = (filters.get('map_levels') or {}).get(str(self.id), self.map_level)
            if level not in {'countries', 'cities'}:
                raise ValidationError(_('Seleccione un nivel geográfico válido.'))
            return {**common_payload, **self._world_map_payload(Model, domain, level)}
        if self.series_field_id and self.widget_type in {'bar', 'horizontal_bar', 'line', 'area'}:
            return {**common_payload, **self._series_payload(Model, domain)}
        dimension = self.dimension_field_id.path
        measure = self.measure_field_id.path
        aggregation = self.aggregation
        dimension_fast = (
            not self.dimension_field_id
            or self.dimension_field_id.calculation_kind == 'field'
            and '.' not in dimension
            and Model._fields[dimension].store
            and self.dimension_field_id.field_id.sudo().model == source.model_name
        )
        measure_fast = (
            not self.measure_field_id
            or self.measure_field_id.calculation_kind == 'field'
            and '.' not in measure
            and Model._fields[measure].store
            and self.measure_field_id.field_id.sudo().model == source.model_name
        )
        if not dimension_fast or not measure_fast:
            value, rows_payload = self._fallback_payload(
                Model, domain, self.dimension_field_id, self.measure_field_id, aggregation,
            )
            return {
                **common_payload,
                'value': value,
                'rows': rows_payload,
            }

        if self.widget_type == 'kpi':
            if aggregation == 'count':
                value = Model.search_count(domain)
            else:
                aggregate = f'{measure}:{aggregation}'
                rows = Model.formatted_read_group(domain, aggregates=[aggregate])
                value = rows[0].get(aggregate) if rows else None
                if value is False or value is None:
                    value = None if self._shows_missing_kpi_value(aggregation) else 0
            rows_payload = []
        else:
            groupby = dimension
            if self.dimension_field_id.field_type in ('date', 'datetime'):
                interval = self.date_interval if self.date_interval in DATE_INTERVALS else 'month'
                groupby = f'{dimension}:{interval}'
            aggregate = '__count' if aggregation == 'count' else f'{measure}:{aggregation}'
            groups = Model.formatted_read_group(
                domain, groupby=[groupby], aggregates=[aggregate], limit=self.limit or None,
                order=f'{aggregate} DESC' if self.dimension_field_id.field_type not in {'date', 'datetime'} else None,
            )
            rows_payload = [{
                'label': self._serialize_label(group.get(groupby), Model, dimension),
                'value': group.get(aggregate) or 0,
                'domain': group.get('__extra_domain', []),
            } for group in groups]
            value = sum(row['value'] for row in rows_payload)

        return {
            **common_payload,
            'value': value,
            'rows': rows_payload,
        }

    @staticmethod
    def _series_group_key(value):
        if isinstance(value, models.BaseModel):
            return ('record', value._name, tuple(value.ids))
        if isinstance(value, (list, tuple)):
            return tuple(BiDashboardWidget._series_group_key(item) for item in value)
        if isinstance(value, dict):
            return tuple((key, BiDashboardWidget._series_group_key(item)) for key, item in sorted(value.items()))
        return (type(value).__name__, str(value))

    def _series_payload(self, Model, domain):
        dimension, series, measure = self.dimension_field_id, self.series_field_id, self.measure_field_id
        aggregate = '__count' if self.aggregation == 'count' else f'{measure.path}:{self.aggregation}'
        fast = all(
            field.calculation_kind == 'field' and '.' not in field.path and Model._fields[field.path].store
            for field in (dimension | series | measure)
        )
        cells = []
        if fast:
            groupby = [
                f'{field.path}:{self.date_interval}' if field.field_type in {'date', 'datetime'} else field.path
                for field in (dimension, series)
            ]
            groups = Model.formatted_read_group(domain, groupby=groupby, aggregates=[aggregate], limit=5001)
            if len(groups) > 5000:
                raise ValidationError(_('Hay demasiadas combinaciones. Aplique un filtro para reducir los datos.'))
            for group in groups:
                cells.append({
                    'dimension_key': self._series_group_key(group.get(groupby[0])),
                    'series_key': self._series_group_key(group.get(groupby[1])),
                    'dimension': self._serialize_label(group.get(groupby[0]), Model, dimension.path),
                    'series': self._serialize_label(group.get(groupby[1]), Model, series.path),
                    'value': group.get(aggregate) or 0,
                    'domain': group.get('__extra_domain', []),
                })
        else:
            records = Model.search(domain, limit=50001)
            engine = self._formula_engine(records)
            if len(records) > 50000:
                raise ValidationError(_('Use un filtro de fecha para comparar series relacionadas de más de 50.000 registros.'))
            buckets = {}
            for record in records:
                labels, keys, cell_domains = [], [], []
                for field in (dimension, series):
                    raw = self._get_path_value(record, field, engine)
                    if field.field_type in {'date', 'datetime'} and raw:
                        start = date_utils.start_of(raw, self.date_interval)
                        keys.append(self._series_group_key(start))
                        labels.append(str(start))
                        cell_domains.extend([(field.path, '>=', start), (field.path, '<=', date_utils.end_of(raw, self.date_interval))])
                    else:
                        keys.append(self._series_group_key(raw))
                        label, value = self._format_fallback_dimension(raw, field)
                        labels.append(label)
                        cell_domains.append((field.path, '=', value))
                bucket = buckets.setdefault(tuple(keys), {'ids': [], 'domain': cell_domains, 'labels': labels})
                bucket['ids'].append(record.id)
            cells = [{
                'dimension_key': keys[0], 'series_key': keys[1],
                'dimension': bucket['labels'][0], 'series': bucket['labels'][1],
                'value': self._aggregate_field(Model.browse(bucket['ids']), measure, self.aggregation, records, engine) or 0,
                'domain': [('id', 'in', bucket['ids'])],
            } for keys, bucket in buckets.items()]
        dimension_labels = {cell['dimension_key']: cell['dimension'] for cell in cells}
        dimension_totals = dict.fromkeys(dimension_labels, 0)
        for cell in cells:
            dimension_totals[cell['dimension_key']] += cell['value'] or 0
        dimension_keys = list(dimension_labels)
        if dimension.field_type not in {'date', 'datetime'}:
            dimension_keys.sort(key=lambda key: dimension_totals[key], reverse=True)
        elif not fast:
            dimension_keys.sort()
        if self.limit:
            dimension_keys = dimension_keys[:self.limit]
        visible_keys = set(dimension_keys)
        cells = [cell for cell in cells if cell['dimension_key'] in visible_keys]
        series_labels = {cell['series_key']: cell['series'] for cell in cells}
        point_count = len(dimension_keys) * len(series_labels)
        if point_count > 250000:
            raise ValidationError(_(
                'Esta comparación genera %s puntos entre el eje y la leyenda. '
                'Para consultar todos los productos, use producto en el eje y deje la leyenda sin agrupación, '
                'o consulte el detalle en una tabla.', point_count))
        indexed_series = {}
        indexed_domains = {key: [] for key in dimension_keys}
        for cell in cells:
            indexed_series.setdefault(cell['series_key'], {})[cell['dimension_key']] = cell
            indexed_domains[cell['dimension_key']].append(cell['domain'])
        datasets = []
        for series_key, series_label in series_labels.items():
            indexed = indexed_series[series_key]
            datasets.append({
                'label': series_label,
                'values': [indexed.get(key, {}).get('value', 0) for key in dimension_keys],
                'domains': [indexed.get(key, {}).get('domain', [('id', '=', 0)]) for key in dimension_keys],
            })
        rows = [{
            'label': dimension_labels[key],
            'value': dimension_totals[key],
            'domain': list(Domain.OR(indexed_domains[key])),
        } for key in dimension_keys]
        return {'value': sum(row['value'] for row in rows), 'rows': rows, 'datasets': datasets}

    @api.model
    def get_detail_action(self, widget_id, row_domain=None, filters=None):
        widget = self.browse(int(widget_id)).exists()
        if not widget:
            raise ValidationError(_('El componente solicitado no existe.'))
        filters = filters or {}
        widget = widget.with_context(bi_query_filters=filters)
        widget.check_access('read')
        Model = self.env[widget.data_source_id.model_name]
        Model.check_access('read')
        domain = widget._query_domain(filters)
        if widget.widget_type == 'world_map' and (filters.get('map_levels') or {}).get(str(widget.id), widget.map_level) == 'cities':
            if widget.dimension_field_id.calculation_kind == 'field' and widget.dimension_field_id.field_type == 'many2one':
                scope = [(widget.dimension_field_id.path, '=', self.env.ref('base.co').id)]
            else:
                scope = widget._city_map_payload(Model, domain)['map_scope_domain']
            domain = Domain.AND([domain, scope])
        if row_domain:
            domain = Domain.AND([domain, row_domain])
        return {
            'type': 'ir.actions.act_window',
            'name': widget.name,
            'res_model': widget.data_source_id.model_name,
            'view_mode': 'list,form',
            'views': [[False, 'list'], [False, 'form']],
            'domain': list(domain),
            'context': {'create': False},
        }
