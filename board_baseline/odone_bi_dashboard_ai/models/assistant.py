import json
import os
import re
import secrets
import unicodedata
from collections import defaultdict
from copy import deepcopy
from datetime import date
from pathlib import Path

from psycopg2.errors import LockNotAvailable
from requests.exceptions import Timeout

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.odone_bi_dashboard.models.formula_engine import parse_formula, formula_references

from .plan_schema import APPEARANCE_SCHEMA, CONDITION_SCHEMA, PLAN_SCHEMA, array, obj, text, enum, validate
from .reference import reference_limits
from .transport import CONNECT_TIMEOUT, DashboardTransport, FINAL_TOOL
from .calculation_plan import formula_signature, rewrite_references
from .layout_plan import fit_layout, arrange_layouts, readable_visual_colors


SERIES_CHARTS = {'bar', 'horizontal_bar', 'line', 'area'}
AGING_REQUEST = re.compile(r'\b(cartera\s+por\s+edades|antiguedad\s+de\s+(?:la\s+)?cartera|edades\s+de\s+(?:la\s+)?cartera)\b')
SPANISH_MONTHS = 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split()
AGING_DATES = re.compile(
    r'\b(?:(?P<iso>\d{4}-\d{2}-\d{2})|(?P<day>\d{1,2})[/-](?P<month>\d{1,2})[/-](?P<year>\d{4})'
    r'|(?P<text_day>\d{1,2}) de (?P<text_month>' + '|'.join(SPANISH_MONTHS)
    + r')(?: de(?:l)?)? (?P<text_year>\d{4}))\b'
)


def normalized(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', str(value)).casefold()
                   if not unicodedata.combining(char))


def hex_color(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        return value
    if re.fullmatch(r'#[0-9a-fA-F]{3}', value):
        return '#' + ''.join(char * 2 for char in value[1:])
    return None


class RollbackResult(Exception):
    def __init__(self, result):
        self.result = result


class BiDashboard(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def get_ai_assistant(self, dashboard_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero no existe.'))
        dashboard._check_can_edit()
        session = self.env['bi.ai.session'].search([
            ('dashboard_id', '=', dashboard.id), ('user_id', '=', self.env.uid),
        ], limit=1)
        if not session:
            session = self.env['bi.ai.session'].create({'dashboard_id': dashboard.id})
        return {**session._payload(), **session._status()}


class BiAiSession(models.Model):
    _name = 'bi.ai.session'
    _description = 'Conversación del asistente BI'
    _order = 'write_date desc'

    dashboard_id = fields.Many2one('bi.dashboard', required=True, ondelete='cascade', readonly=True)
    user_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user, readonly=True, ondelete='cascade')
    history = fields.Json(default=list, readonly=True)
    draft_plan = fields.Json(readonly=True)
    draft_token = fields.Char(readonly=True)
    preview_token = fields.Char(readonly=True)
    draft_page_id = fields.Many2one('bi.dashboard.page', readonly=True, ondelete='set null')
    reference_ids = fields.One2many('bi.ai.reference', 'session_id', string='Referencias del diseño', readonly=True)
    ai_model_id = fields.Many2one('bi.ai.model', string='Modelo elegido', readonly=True, ondelete='restrict', default=lambda self: self._default_ai_model())
    _owner_dashboard_unique = models.Constraint('UNIQUE(user_id, dashboard_id)', 'Ya existe una conversación para este usuario y tablero.')

    @api.constrains('user_id')
    def _check_session_owner(self):
        if not self.env.su and any(session.user_id != self.env.user for session in self):
            raise AccessError(_('Las conversaciones solo pueden pertenecer al usuario que las crea.'))

    def _check_owner(self):
        self.ensure_one()
        self.check_access('write')
        if self.user_id != self.env.user:
            raise AccessError(_('Esta conversación pertenece a otro usuario.'))
        self.dashboard_id._check_can_edit()

    def _lock(self):
        self._check_owner()
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute('SELECT id FROM bi_ai_session WHERE id = %s FOR UPDATE NOWAIT', [self.id])
        except LockNotAvailable as error:
            raise UserError(_('Ya hay una solicitud en curso. Espere a que termine.')) from error
        self.invalidate_recordset(['history', 'draft_plan', 'draft_token', 'preview_token', 'draft_page_id', 'reference_ids', 'ai_model_id'])

    @api.model
    def _default_ai_model(self):
        raw = self.env['ir.config_parameter'].sudo().get_param('odone_bi_dashboard_ai.default_model_id', '')
        model = self.env['bi.ai.model'].sudo().browse(int(raw) if str(raw).isdigit() else []).exists()
        return model.id if model and model.active and model.enabled and model.provider_id.active and model.provider_id.enabled else False

    def _legacy_metadata(self):
        params = self.env['ir.config_parameter'].sudo()
        return {'id': 0, 'name': params.get_param('odone_bi_dashboard_ai.model', 'gpt-4.1-mini'),
                'code': params.get_param('odone_bi_dashboard_ai.model', 'gpt-4.1-mini'),
                'provider': 'OpenAI · Configuración actual',
                'configured': bool(params.get_param('ai.openai_key') or os.getenv('ODOO_AI_CHATGPT_TOKEN')),
                'images': True, 'pdf': True}

    def _model_catalog(self):
        models = self.env['bi.ai.model'].sudo().search([
            ('active', '=', True), ('enabled', '=', True), ('provider_id.active', '=', True), ('provider_id.enabled', '=', True),
        ])
        return [self._legacy_metadata(), *(model._public_metadata() for model in models)]

    def _status(self):
        params = self.env['ir.config_parameter'].sudo()
        catalog = self._model_catalog()
        selected_id = self.ai_model_id.id or 0
        selected = next((model for model in catalog if model['id'] == selected_id), None)
        return {
            'enabled': params.get_param('odone_bi_dashboard_ai.enabled', 'False').lower() in {'true', '1'},
            'configured': bool(selected and selected['configured']),
            'model': selected['code'] if selected else _('Modelo no disponible'),
            'model_id': selected_id, 'provider': selected['provider'] if selected else '',
            'supports_images': bool(selected and selected['images']), 'supports_pdf': bool(selected and selected['pdf']),
            'available_models': catalog,
            'can_configure': self.env.user.has_group('base.group_system'),
            'reference_limits': reference_limits(),
        }

    def select_model(self, model_id=0):
        self._lock()
        if type(model_id) is not int or model_id < 0 or model_id not in {model['id'] for model in self._model_catalog()}:
            raise ValidationError(_('Seleccione uno de los modelos habilitados por el administrador.'))
        self.write({'ai_model_id': model_id or False})
        return {**self._payload(), **self._status()}

    def write(self, vals):
        if 'ai_model_id' in vals:
            ident = vals['ai_model_id'] or 0
            if type(ident) is not int or ident < 0 or ident not in {model['id'] for model in self._model_catalog()}:
                raise ValidationError(_('El modelo seleccionado no está disponible.'))
            vals = {**vals, 'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False}
        return super().write(vals)

    def _payload(self):
        ready = self._has_plan_changes(self.draft_plan)
        return {'session_id': self.id, 'history': self.history or [], 'plan': self.draft_plan if ready else False,
                'token': self.draft_token if ready else False,
                'previewed': bool(ready and self.preview_token and self.preview_token == self.draft_token),
                'proposal_notice': _('La propuesta anterior no contiene visuales. Pide al asistente que genere los indicadores para abrir la vista previa.')
                    if self.draft_plan and not ready else False,
                'references': [reference._metadata() for reference in self.reference_ids.sorted('id')]}

    @staticmethod
    def _has_plan_changes(plan):
        if not isinstance(plan, dict):
            return False
        if plan.get('new_page'):
            return bool(plan.get('visuals'))
        return bool(plan.get('visuals') or plan.get('calculations') or plan.get('page_background_color'))

    def _invalidate_reference_proposal(self):
        self.write({'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False})

    def upload_references(self, files):
        self._lock()
        if not isinstance(files, list) or not 1 <= len(files) <= reference_limits()['count']:
            raise ValidationError(_('Seleccione entre 1 y 3 imágenes o PDF.'))
        if any(not isinstance(file, dict) or set(file) != {'name', 'data'} for file in files):
            raise ValidationError(_('Los archivos deben incluir únicamente su nombre y contenido.'))
        self.env['bi.ai.reference'].create([{'session_id': self.id, **file} for file in files])
        return self._payload()

    def remove_reference(self, reference_id):
        self._lock()
        reference = self.env['bi.ai.reference'].browse(int(reference_id)).exists()
        if not reference or reference.session_id != self:
            raise AccessError(_('La referencia no pertenece a esta conversación.'))
        reference.unlink()
        return self._payload()

    def _sources(self):
        sources = self.env['bi.data.source'].search([('active', '=', True)])
        allowed = self.env['bi.data.source']
        for source in sources:
            if source.reference_table_id and source.reference_table_id.dashboard_id != self.dashboard_id:
                continue
            try:
                self.env[source.model_name].check_access('read')
            except AccessError:
                continue
            allowed |= source
        return allowed

    def _allowed_fields(self, source, calculations_only=False):
        """Apply native field groups, including all hops and calculation dependencies."""
        candidates = source._readable_fields()
        return candidates.filtered(lambda field: (not calculations_only or field.calculation_kind != 'field')
                                   and not self.dashboard_id._is_technical_designer_field(field))

    def _existing_calculations(self, sources):
        result, budget = [], 24000
        selected = set(self._builder_defaults()['field_ids'])
        for source in sources:
            for field in self._allowed_fields(source, calculations_only=True).sorted(key=lambda field: field.id not in selected):
                if len(result) >= 80 or len(field.formula or '') > budget:
                    return result
                result.append({'source_id': source.id, 'path': field.path, 'label': field.label,
                               'calculation_kind': field.calculation_kind, 'result_type': field.result_type, 'role': field.role,
                               'formula': field.formula})
                budget -= len(field.formula or '')
        return result

    def _field_payload(self, source, field):
        selection = []
        direct = self.env[source.model_name]._fields.get(field.path) if field.calculation_kind == 'field' else None
        if field.calculation_kind == 'field' and field.field_type == 'selection':
            Model = self.env[source.model_name]
            for part in field.path.split('.')[:-1]:
                Model = self.env[Model._fields[part].comodel_name]
            selection = Model._fields[field.path.split('.')[-1]]._description_selection(self.env)
        return {'path': field.path, 'label': self.dashboard_id._translated_designer_label(source, field),
                'type': field.field_type, 'role': field.role, 'kind': field.calculation_kind,
                'stored_direct': bool(direct and direct.store and direct.column_type),
                'formula': (field.formula or '')[:600], 'selection_values': selection[:40]}

    def _search_fields(self, source_id, query='', offset=0):
        source = self._sources().filtered(lambda item: item.id == int(source_id))
        if not source:
            raise ValidationError(_('La fuente no está disponible para su usuario.'))
        words = [word for word in re.findall(r'\w+', normalized(query))
                 if word not in {'de', 'del', 'la', 'el', 'los', 'las', 'por', 'en', 'y'}]
        matches = []
        query_key = normalized(query).strip()
        for field in self._allowed_fields(source):
            label = self.dashboard_id._translated_designer_label(source, field)
            aliases = self._field_search_terms(source, field)
            haystack = normalized(' '.join(str(value or '') for value in (field.path, label, field.label, *aliases)))
            if not words or any(word in haystack for word in words):
                exact = query_key in {normalized(value) for value in (field.path, label, *aliases)}
                matches.append((field, exact, sum(word in haystack for word in words)))
        matches.sort(key=lambda item: (not item[1], -item[2], item[0].is_related, normalized(item[0].label)))
        offset = max(0, min(int(offset), 20000))
        return {'source_id': source.id, 'fields': [self._field_payload(source, item[0]) for item in matches[offset:offset + 32]],
                'has_more': len(matches) > offset + 32, 'next_offset': offset + 32}

    def _context(self, page, model_status=None):
        sources = self._sources()
        used = self.dashboard_id.widget_ids.filtered(lambda widget: widget.page_id == page)
        company = self.dashboard_id.company_id or self.env.company
        layouts = self.dashboard_id._page_widget_layouts(used)
        pages = self.dashboard_id.page_ids.sorted(lambda item: (item.sequence, item.id))[:24]
        visuals_by_page = self.dashboard_id.widget_ids.grouped('page_id')
        model_status = model_status or self._status()
        return {
            'today': str(fields.Date.context_today(self)), 'language': self.env.lang,
            'company': company.display_name, 'currency': company.currency_id.name,
            'dashboard': self.dashboard_id.name, 'page': page.name,
            'report_pages': [{'id': item.id, 'name': item.name,
                              'visuals': [{'name': widget.name, 'type': widget.widget_type}
                                          for widget in visuals_by_page.get(item, ())[:12]]}
                             for item in pages],
            'assistant_connection': {key: model_status[key] for key in ('provider', 'model', 'supports_images', 'supports_pdf')},
            'page_locked': page.is_locked, 'page_visibility': page.visibility,
            'existing_calculations': self._existing_calculations(sources),
            'sources': [{'id': source.id, 'name': source.name, 'model': source.model_name,
                         'date_field': source.date_field_id.sudo().name or False,
                         'date_filter_configured': bool(source.date_field_id or source.reference_table_id.date_key),
                         'domain': (source.domain or '[]')[:2000],
                         'grain': {'account.move': 'Un documento contable, puede ser factura de cliente, proveedor o asiento; revisar move_type y state.',
                                   'account.move.line': 'Un apunte contable; incluye contrapartidas, impuestos y líneas de producto.',
                                   'sale.report': 'Líneas de ventas y cotizaciones; no equivale a líneas facturadas.',
                                   'sale.order': 'Un pedido o cotización; no equivale a una factura.'}.get(source.model_name, 'Un registro del modelo.'),
                         'description': (source.description or '')[:500]} for source in sources[:80]],
            'existing_visuals': [{'id': widget.id, 'name': widget.name, 'type': widget.widget_type,
                                  'source_id': widget.data_source_id.id, 'aggregation': widget.aggregation,
                                  'dimension': widget.dimension_field_id.path or '', 'measure': widget.measure_field_id.path or '',
                                  'series': widget.series_field_id.path or '', 'limit': widget.limit,
                                  'comparison': self._comparison_plan_payload(widget),
                                  'bar_mode': widget.bar_mode, 'number_units': widget.number_units,
                                  'color': widget.color, 'background_color': widget.background_color, 'text_color': widget.text_color,
                                  'domain': widget.domain or '[]', 'visual_filter': widget.visual_filter,
                                  'table_mode': widget.table_mode,
                                  'table_query': self._table_query_plan_payload(widget),
                                  'layout': layouts[widget.id],
                                  'appearance': {key: widget[key] for key in APPEARANCE_SCHEMA['properties']},
                                  'table_columns': [{'field': column['field'].path if column['field'] else '',
                                                     'label': column['label'], 'aggregation': column['aggregation']}
                                                    for column in widget._table_configuration()]
                                                   if widget.widget_type == 'table' and not (widget.finance_metric or widget.payroll_metric) else [],
                                  'finance_metric': widget.finance_metric or '', 'finance_compare': widget.finance_compare,
                                  'finance_cutoff_date': fields.Date.to_string(widget.finance_cutoff_date) or '',
                                  'finance_second_cutoff_date': fields.Date.to_string(widget.finance_second_cutoff_date) or '',
                                  'matrix_rows': self._visual_blueprint(widget)['matrix_rows'] if widget.widget_type == 'measure_matrix' else [],
                                  'matrix_date_field': widget.matrix_date_field_id.path or ''}
                                 for widget in used[:40]],
            'capabilities': {'financial_statement': True, 'historical_receivables': True, 'receivable_aging_chart': True,
                             'receivable_aging_compare_two_cutoffs': True,
                             'mobile_reading': True, 'visual_filters': True, 'chart_and_table_cross_filter': True,
                             'structured_table_queries': True,
                             'edit_existing_visuals': True, 'mandatory_user_filters': True, 'page_audiences': True,
                             'page_design_lock': True, 'presentation': True, 'select_ai_model': True, 'create_data_sources': False,
                             'time_comparison_two_sources': True,
                             'hierarchical_table': False, 'table_subtotals': False, 'conditional_cell_colors': False},
            'current_proposal': self.draft_plan if self._has_plan_changes(self.draft_plan) else False,
            'reference_tables': [{'code': table.code, 'name': table.name, 'source_id': table.source_id.id,
                                  'date_key': table.date_key or '',
                                  'columns': [{**column, 'path': 'values.' + column['key']} for column in table.columns]}
                                 for table in self.dashboard_id.reference_table_ids],
            'design_references': [{key: metadata[key] for key in ('name', 'mimetype', 'pages', 'width', 'height')}
                                  for metadata in (reference._metadata() for reference in self.reference_ids)],
            'business_instructions': self.env['ir.config_parameter'].sudo().get_param('odone_bi_dashboard_ai.instructions', '')[:6000],
        }

    def _request_guidance(self, prompt):
        request = normalized(prompt)
        invoices = r'\b(factur\w*|notas? de credito)\b'
        business_scope = re.compile(invoices + r'|\b(pedidos? confirmados?|cotizaciones|estado (?:de )?resultados|compras|cartera)\b')
        current_scope = business_scope.search(request)
        adds_detail = re.search(r'\b(tambien|agreg\w*|anad\w*|inclu\w*)\b', request)
        if not current_scope and adds_detail:
            for item in reversed((self.history or [])[-12:]):
                if item['role'] == 'user':
                    current_scope = business_scope.search(normalized(item['content']))
                    if current_scope:
                        break
        guidance = []
        if AGING_REQUEST.search(request) and self._aging_comparison_requested(request):
            guidance.append(
                'Compara las dos fotos históricas del mismo indicador con ar_aging y finance_compare=two_cutoffs. '
                'Usa barras horizontales agrupadas (horizontal_bar) o columnas agrupadas (bar). '
                'Pon la fecha anterior en finance_cutoff_date y la posterior en finance_second_cutoff_date, ambas en AAAA-MM-DD. '
                'El visual calcula cada fecha de forma independiente con los seis tramos y sus totales. '
                'Usa Apuntes contables registrados. Deja el eje, la medida, la serie y comparison vacíos. '
                'Si las dos fechas están claras, entrega la comparación en esta respuesta.'
            )
        elif AGING_REQUEST.search(request):
            guidance.append(
                'Para cartera por edades usa el indicador nativo ar_aging sobre Apuntes contables registrados. '
                'Para ver la participación de cada tramo, elige circular (pie) o el anillo solicitado. '
                'El gráfico incluye saldos, porcentajes, fecha de corte y total. Para comparar montos con precisión, '
                'ofrece barras horizontales como opción breve. Usa el corte indicado en finance_cutoff_date (AAAA-MM-DD), '
                'o deja ese campo vacío para seguir Hasta. Deja eje, medida y serie vacíos. '
                'Comprueba o prepara la fuente accounting en esta misma solicitud, y entrega la visual sin pedir confirmación del diseño.'
            )
        if (re.search(r'\b(compar\w*|evolucion|tendencia|series|dos lineas)\b', request)
                and re.search(r'\b(ventas|pedidos?)\b', request) and re.search(invoices, request)):
            guidance.append(
                'Para comparar ventas confirmadas y facturación neta en el mismo gráfico, usa un visual line '
                'con comparison para la segunda fuente, date_interval=month y series="". Usa la fecha del '
                'pedido confirmada y la fecha de factura respectivamente. Para una comparación coherente '
                'selecciona dos importes de la misma compañía, en su moneda y con el mismo criterio de '
                'impuestos. El neto incluye notas crédito con signo. No uses dos veces la fecha como '
                'eje y serie. Cada línea se calcula por separado y comparte el intervalo de fechas.'
            )
        if re.search(r'\b(confirmacion|confirmar|confirmad[oa]s?)\b', request) and re.search(
            r'\b(fecha|tiempo|duracion|plazo|promedio|tard\w*)\b', request
        ):
            guidance.append(
                'En Odoo 19 la confirmación estándar del pedido escribe date_order al cambiar a estado sale. '
                'create_date conserva la fecha y hora de creación de la cotización. Verifica ambos campos '
                'con search_fields en la fuente de pedidos (sale.order), no en una fuente de líneas. '
                'Si faltan campos, busca o prepara el perfil Ventas confirmadas (sales). Revisa primero '
                'un campo de confirmación personalizado si el usuario lo pide explícitamente. '
                'Para tiempo por pedido usa el promedio en horas como valor predeterminado. Si está '
                'disponible la medida bi_confirmation_hours en la fuente elegida, reutilízala con '
                'aggregation=value. Cuando necesites una medida propia, toma solo pedidos confirmados. '
                'Usa AVERAGE(IF([date_order] >= [create_date], '
                'DATEDIFF([create_date], [date_order], HOUR), BLANK())) si esos campos están disponibles; '
                'incluye state=sale si la fuente no lo garantiza. Excluye fechas vacías o invertidas y '
                'respeta la unidad que haya indicado el usuario. '
                'Acota el período por confirmación y aclara la unidad en el título. '
                'Usa la fecha almacenada de la confirmación estándar; no inventes un historial de transiciones. '
                'Si el alcance ya está confirmado, entrega ahora los visuales para Vista previa.'
            )
        if re.search(r'\b(estado (?:de )?resultados|perdidas y ganancias|pyg)\b', request):
            guidance.append(
                'El usuario pidió un Estado de resultados. Localiza Apuntes contables y comprueba su dominio. '
                'Para reproducir el informe contable usa financial_statement, con fecha contable y asientos registrados. '
                'Así obtienes secciones, totales y comparación disponibles sin inventar fórmulas ni subtotales de una tabla plana. '
                'Si solo hay facturación, busca o prepara el perfil accounting antes de pedir ayuda. '
                'Si el usuario quiere sus propias medidas en filas, usa measure_matrix y valida las fórmulas.'
            )
        if re.search(invoices, request) or current_scope and re.fullmatch(invoices, current_scope[0]):
            guidance.append(
                'Conserva el significado de facturación en todo el informe y en las continuaciones. '
                'Para producto o categoría busca líneas de facturas publicadas. '
                'No las sustituyas por pedidos, cantidades pedidas o cotizaciones. '
                'Indica si incluyes notas de crédito, impuestos y qué fecha usas.'
            )
            if re.search(r'\b(net[oa]|brut[oa]|notas? de credito)\b', request):
                guidance.append(
                    'Para facturación neta con impuestos, usa una fuente de documentos contabilizados '
                    'que incluya factura de cliente y nota crédito. Busca el perfil Facturas de clientes (invoices) '
                    'y verifica que su dominio admita los dos tipos. La suma del Total con signo ya resta '
                    'el efecto de las notas crédito. Para bruto y notas crédito crea KPI sobre la misma fuente, '
                    'con la condición de tipo correspondiente. Cuando estén definidos los indicadores, entrega '
                    'los visuales completos en esta respuesta. La vista previa permite al usuario revisar antes de aplicar.'
                )
        if re.search(r'\b(permisos|por usuario|filtros? fijos?|solo sus (?:ventas|datos)|solo ve[an]n? sus)\b', request) or (
            re.search(r'\b(ocult\w*|restring\w*|limitar)\b', request)
            and re.search(r'\b(usuarios?|vendedores?|asesores?|lectores?)\b', request)
        ):
            guidance.append(
                'Los permisos se configuran con Filtros fijos por fuente, seleccionando el asesor y Usuario conectado. '
                'Para ocultar una hoja o permitir usuarios específicos usa Administrar hojas. '
                'Explica la configuración del propietario y no generes un filtro visual como sustituto. '
                'Si también piden un informe, entrega sus visuales y deja distinguida la configuración de acceso.'
            )
        if re.search(r'\b(tablas? manual(?:es)?|relacion\w*|cruz\w*)\b', request):
            guidance.append(
                'Las tablas manuales admiten columnas y filas de cualquier tema. '
                'Consulta las relaciones guardadas y su dirección antes de prometer filtro cruzado. '
                'Si falta la relación, explica qué dos fuentes y campos compatibles elegir en Relaciones. '
                'No inventes coincidencias por nombres de etiqueta ni cambies el nivel de detalle.'
            )
        return guidance

    def _request_native_openai(self, service, headers, body):
        try:
            return service._request('POST', 'responses', headers, body, timeout=(CONNECT_TIMEOUT, None))
        except (Timeout, UserError) as error:
            # The Odoo service wraps network exceptions in UserError.
            network_error = error.__cause__ or error.__context__ or error
            if isinstance(error, Timeout) or isinstance(network_error, Timeout):
                raise UserError(_('Se agotó el tiempo de conexión con OpenAI. Vuelve a enviar la consulta.')) from error
            response = getattr(network_error, 'response', None)
            if response is not None and response.status_code == 401:
                raise UserError(_('OpenAI rechazó la credencial (HTTP 401). Actualiza la clave en OdOne BI → Configuración → Proveedores IA.')) from None
            raise

    def _requests_draft_now(self, prompt):
        request = normalized(prompt)
        advance = re.search(r'\b(ignora\w*|omite\w*|continua|avanza|con lo disponible|sin ese (?:kpi|indicador))\b', request)
        immediate_creation = re.search(r'\b(crea\w*|genera\w*|haz|arma\w*)\b', request) and re.search(r'\bya\b', request)
        visual = re.search(r'\b(tableros?|hojas?|informes?|visual(?:es)?|graficas?|graficos?)\b', request)
        if (advance or immediate_creation) and visual:
            return True
        return bool(advance and any(
            item['role'] == 'user' and re.search(r'\b(tableros?|hojas?|informes?)\b', normalized(item['content']))
            for item in (self.history or [])[-10:]
        ))

    @staticmethod
    def _requests_source_only(prompt):
        request = normalized(prompt)
        return bool(re.search(r'\b(crea\w*|prepara\w*|agrega\w*|configura\w*)\s+(?:una\s+|las?\s+)?fuentes?\b', request)
                    and not re.search(r'\b(tablero|hoja|informe|visual|grafica|grafico)\b', request))

    def _aging_draft_requested(self, prompt):
        request = normalized(prompt)
        return bool(AGING_REQUEST.search(request)
                    and re.search(r'\b(crea\w*|genera\w*|arma\w*|haz|hacer|agrega\w*|quiero|compar\w*)\b', request)
                    and not re.match(r'(?:como|por que)\b', request)
                    and not re.search(r'\b(tabla manual|excel|csv|rangos personalizados|editar|cambia\w*|modifica\w*)\b', request))

    @staticmethod
    def _aging_comparison_requested(request):
        if re.search(r'\b(dos cortes|dos fechas|versus|vs)\b', request):
            return True
        return bool(re.search(r'\bcompar\w*\b', request) and (
            re.search(r'\b(cortes?|fechas?|meses)\b', request) or len(AGING_DATES.findall(request)) > 1
        ))

    @staticmethod
    def _aging_cutoffs_from_request(request):
        found = set()
        for item in AGING_DATES.finditer(request):
            if item['iso']:
                cutoff = date.fromisoformat(item['iso'])
            elif item['year']:
                cutoff = date(int(item['year']), int(item['month']), int(item['day']))
            else:
                cutoff = date(int(item['text_year']), SPANISH_MONTHS.index(item['text_month']) + 1, int(item['text_day']))
            found.add(cutoff.isoformat())
        return sorted(found)

    def _receivable_aging_draft(self, prompt):
        request = normalized(prompt)
        try:
            cutoffs = self._aging_cutoffs_from_request(request)
        except ValueError:
            return None
        compare = self._aging_comparison_requested(request)
        if (compare and len(cutoffs) != 2) or (not compare and len(cutoffs) > 1):
            return None
        cutoff = cutoffs[0] if cutoffs else ''
        if not cutoff and (self.reference_ids or re.search(r'\b\d+ de \w+|\b\d{4}\b|\b(cierre|fin) de\b', request)):
            # Leave relative, incomplete and attachment-only dates to the model.
            return None
        sources = self._sources().filtered(lambda source: source.model_name == 'account.move.line')
        source = next((source for source in sources if all(
            condition.field_expr in {'company_id', 'parent_state'} for condition in source._parsed_domain().iter_conditions()
        )), None)
        if not source and 'accounting' in self._available_prepare_profiles():
            prepared = self._prepare_business_source('accounting')
            source = self.env['bi.data.source'].browse(prepared['source_id'])
        if not source:
            return None
        kind = next((kind for pattern, kind in (
            (r'\bbarras\b', 'horizontal_bar'), (r'\bcolumnas\b', 'bar'), (r'\banillo\b', 'doughnut'),
        ) if re.search(pattern, request)), 'pie')
        if compare and kind not in {'bar', 'horizontal_bar'}:
            kind = 'horizontal_bar'
        units = next((units for pattern, units in (
            (r'\b(sin abreviar|sin escala|valor completo)\b', 'none'), (r'\bmillones\b', 'millions'),
        ) if re.search(pattern, request)), 'thousands')
        visual = {'type': kind, 'name': _('Comparación de cartera por edades') if compare else _('Cartera por edades'),
                  'source_id': source.id, 'finance_metric': 'ar_aging',
                  'finance_compare': 'two_cutoffs' if compare else 'none', 'finance_cutoff_date': cutoff,
                  'finance_second_cutoff_date': cutoffs[1] if compare else '',
                  'dimension': '', 'measure': '', 'series': '', 'aggregation': 'count',
                  'date_interval': 'month', 'limit': 0, 'bar_mode': 'grouped', 'span': '8',
                  'color': '#117e76', 'background_color': '#ffffff', 'text_color': '#172033',
                  'number_units': units,
                  'filter_style': 'dropdown', 'filter_multi': True, 'map_level': 'countries',
                  'city_field': '', 'table_mode': 'grouped', 'table_columns': [], 'conditions': []}
        reply = (_('Preparé la cartera por edades con saldo, participación y total al corte. Revisa la distribución en Vista previa.')
                 if kind in {'pie', 'doughnut'} else
                 _('Preparé las barras de saldo pendiente por tramo al corte. Revisa la distribución en Vista previa.'))
        if compare:
            reply = _('Preparé la comparación de los seis tramos entre los dos cortes. Revisa los saldos y totales en Vista previa.')
        return {'reply': reply,
                'new_page': bool(re.search(r'\b(tablero|informe|(?:nueva hoja|hoja nueva))\b', request)),
                'page_name': _('Cartera por edades'), 'calculations': [], 'visuals': [visual]}

    def _employee_turnover_request(self, prompt, draft_now):
        def matches(content):
            return bool(re.search(r'\brotacion\b', content) and re.search(r'\b(empleados?|personal|gestion humana|headcount)\b', content))

        return matches(normalized(prompt)) or (draft_now and any(
            item['role'] == 'user' and matches(normalized(item['content']))
            for item in (self.history or [])[-10:]
        ))

    def _employee_departure_draft(self, page):
        sources = self._sources().filtered(lambda source: source.model_name == 'hr.employee'
            and source.date_field_id.sudo().name == 'departure_date')
        if not sources and 'employee_departures' in self._available_prepare_profiles():
            result = self._prepare_business_source('employee_departures')
            sources = self.env['bi.data.source'].browse(result['source_id'])
        source = next((source for source in sources if 'departure_date' in self._allowed_fields(source).mapped('path')), None)
        if not source:
            return None
        available = {field.path: field for field in self._allowed_fields(source)}
        conditions = [{'field': 'departure_date', 'operator': '!=', 'value': False}]
        if 'active' in available:
            conditions.append({'field': 'active', 'operator': 'in', 'value': [True, False]})

        def visual(kind, title, dimension='', span='6', **options):
            return {'type': kind, 'name': title, 'source_id': source.id, 'dimension': dimension,
                    'series': '', 'measure': '', 'aggregation': 'count', 'date_interval': 'month',
                    'bar_mode': 'grouped', 'span': span, 'color': '#18637a', 'background_color': '#ffffff',
                    'text_color': '#172033', 'number_units': 'none', 'filter_style': 'dropdown',
                    'filter_multi': True, 'map_level': 'countries', 'city_field': '', 'table_mode': 'grouped',
                    'table_columns': [], 'conditions': conditions, **options}

        visuals = [visual('kpi', _('Salidas registradas'), span='4'),
                   visual('line', _('Salidas por mes'), 'departure_date', '8', limit=36)]
        for path, title in (('department_id', _('Salidas por departamento')), ('departure_reason_id', _('Motivos de salida'))):
            if path in available:
                visuals.append(visual('horizontal_bar', title, path))
        columns = [{'field': path, 'label': available[path].label, 'aggregation': 'group'}
                   for path in ('name', 'departure_date', 'department_id', 'departure_reason_id') if path in available]
        visuals.append(visual('table', _('Detalle de salidas'), span='12', table_mode='records', table_columns=columns, limit=100))
        plan = {'reply': _('Preparé una propuesta con salidas registradas y sus desgloses. La tasa histórica requiere una serie verificable de dotación mensual.'),
                'new_page': True, 'page_name': _('Gestión humana · Rotación'), 'calculations': [], 'visuals': visuals}
        self._check_plan(self._resolve_calculations(plan), page=page)
        return plan

    def _model_preparation_tools(self):
        if not self._can_prepare_sources():
            return {}
        query = {'query': text(160), 'offset': {'type': 'integer'}}
        return {
            'search_models': (self._search_business_models,
                'Busca modelos Odoo instalados y legibles por nombre comercial, incluidos modelos personalizados. Solo devuelve metadatos.',
                obj(query)),
            'search_model_fields': (self._search_model_fields,
                'Busca campos de un modelo devuelto por search_models antes de preparar la fuente. Devuelve metadatos y tipos, nunca registros.',
                obj({'model': text(160), **query})),
            'prepare_model_source': (self._prepare_model_source,
                'Crea o reutiliza una fuente BI con campos ya verificados. Devuelve el ID numérico de la fuente para el plan. Solo configura metadatos.',
                obj({'model': text(160), 'name': text(100), 'field_paths': array(text(200), 20),
                     'date_field': text(200), 'conditions': array(CONDITION_SCHEMA, 12)})),
        }

    @staticmethod
    def _check_model_preparation(action, arguments, models_seen, fields_seen):
        if action not in {'search_model_fields', 'prepare_model_source'}:
            return
        model = arguments['model']
        if model not in models_seen:
            raise ValidationError(_('Usa un modelo encontrado con search_models en esta solicitud.'))
        if action == 'prepare_model_source':
            paths = set(arguments['field_paths']) | {condition['field'] for condition in arguments['conditions']}
            if arguments['date_field']:
                paths.add(arguments['date_field'])
            if not paths <= fields_seen[model]:
                raise ValidationError(_('Comprueba los campos con search_model_fields antes de preparar la fuente.'))

    def _request_openai(self, prompt, page):
        status = self._status()
        if not self.ai_model_id and status['model'] not in dict(self.env['res.config.settings']._bi_ai_models()):
            raise UserError(_('Seleccione un modelo OpenAI admitido en la configuración del asistente.'))
        instructions = (Path(__file__).resolve().parents[1] / 'data' / 'instructions.txt').read_text()
        user_content = [{'type': 'input_text', 'text': prompt}]
        for reference in self.reference_ids.sorted('id'):
            user_content.extend([{'type': 'input_text', 'text': _('Referencia visual del diseño: %s', reference.name)},
                                 reference._openai_content()])
        guidance = self._request_guidance(prompt) + self._prepare_crm_request(prompt)
        draft_now = not self._requests_source_only(prompt) and self._requests_draft_now(prompt)
        aging = not self._requests_source_only(prompt) and self._aging_draft_requested(prompt)
        aging_comparison = aging and self._aging_comparison_requested(normalized(prompt))
        turnover = self._employee_turnover_request(prompt, draft_now)
        if turnover:
            guidance.append('En rotación de personal distingue salidas registradas del promedio histórico de dotación. '
                            'Conserva HEADCOUNT y la regla de solape de contratos si el usuario ya los definió. '
                            'No vuelvas a consultar FTE, cortes o voluntariedad ya resueltos o descartados. '
                            'Si el promedio mensual por empleados distintos no es verificable, entrega las salidas, su evolución, '
                            'departamentos, motivos y detalle con fecha de baja, y señala que la tasa queda pendiente.')
        if draft_now:
            guidance.append('El usuario ha pedido avanzar ya. Entrega visuales utilizables en esta respuesta. '
                            'Conserva las decisiones confirmadas y omite los indicadores que el usuario descartó. '
                            'Si un cálculo restante carece de datos verificables, entrega el resto e indica en una frase qué quedó pendiente. '
                            'Deja choices vacío.')
        inputs = [{'role': 'developer', 'content': instructions},
                  *([{'role': 'developer', 'content': 'Criterios para esta solicitud:\n' + '\n'.join(guidance)}] if guidance else []),
                  {'role': 'developer', 'content': 'Contexto del módulo y negocio: ' + json.dumps(self._context(page, model_status=status), ensure_ascii=False)},
                  *({'role': item['role'], 'content': item['content']} for item in (self.history or [])[-20:]),
                  {'role': 'user', 'content': user_content}]
        tool = {'type': 'function', 'name': 'search_fields', 'strict': True,
                'description': 'Busca campos permitidos de una fuente por ruta o etiqueta. Incluye valores internos de selecciones.',
                'parameters': obj({'source_id': {'type': 'integer'}, 'query': text(160), 'offset': {'type': 'integer'}})}
        formula_tool = {'type': 'function', 'name': 'validate_formula', 'strict': True,
                        'description': 'Valida sintaxis, campos permitidos y reglas de una fórmula sin consultar valores de negocio. Para referencias entre cálculos nuevos, validar la propuesta en la vista previa.',
                        'parameters': obj({'source_id': {'type': 'integer'}, 'formula': text(3000),
                                           'calculation_kind': enum('column measure')})}
        relationship_tool = {'type': 'function', 'name': 'search_relationships', 'strict': True,
                             'description': 'Verifica qué conecta dos fuentes, qué campos de relación múltiple permiten filtrar y qué fuente ofrece el detalle por línea.',
                             'parameters': tool['parameters']}
        tools = {item['name']: item for item in (tool, formula_tool, relationship_tool)}
        tools.update({
            'search_catalog': {'type': 'function', 'name': 'search_catalog', 'strict': True,
                'description': 'Encuentra datos, cálculos existentes y gráficos propios usando palabras del negocio: ventas, compras, cartera, costos. Devuelve configuraciones reutilizables, nunca filas de negocio.',
                'parameters': obj({'query': text(160), 'offset': {'type': 'integer'}})},
        })
        profiles = self._available_prepare_profiles()
        if profiles:
            tools['prepare_data'] = {'type': 'function', 'name': 'prepare_data', 'strict': True,
                'description': 'Prepara una fuente BI con campos básicos y fecha de un área del negocio. Solo si no existe una fuente adecuada y el usuario puede configurar datos. No crea ni modifica registros de negocio.',
                'parameters': obj({'profile': {'type': 'string', 'enum': profiles}})}
        handlers = {'search_fields': self._search_fields, 'validate_formula': self._validate_formula,
                    'search_relationships': self._search_relationships, 'search_catalog': self._search_catalog,
                    'prepare_data': self._prepare_business_source}
        for name, (handler, description, parameters) in self._model_preparation_tools().items():
            tools[name] = {'type': 'function', 'name': name, 'strict': True, 'description': description, 'parameters': parameters}
            handlers[name] = handler
        models_seen, fields_seen = set(), defaultdict(set)
        transport = DashboardTransport(self.env, self.ai_model_id.provider_id, self.ai_model_id) if self.ai_model_id else None
        service = None if transport else LLMApiService(self.env, provider='openai')
        headers = service._get_base_headers() if service else None
        calls = 0
        repaired = False
        for step in range(6):
            final = step >= 4 or repaired
            body = {'model': status['model'], 'input': inputs, 'store': False,
                    'max_output_tokens': 6000, 'tools': list(tools.values()), 'tool_choice': 'none' if final else 'auto',
                    'parallel_tool_calls': False,
                    'text': {'format': {'type': 'json_schema', 'name': 'bi_dashboard_plan', 'schema': PLAN_SCHEMA, 'strict': True}}}
            if status['model'].startswith(('gpt-5', 'gpt-6')):
                body['include'] = ['reasoning.encrypted_content']
            response = (transport.complete(inputs, list(tools.values()), PLAN_SCHEMA, final=final) if transport
                        else self._request_native_openai(service, headers, body))
            if response.get('status') == 'incomplete':
                partial = self._receivable_aging_draft(prompt) if aging else None
                if partial:
                    return partial
                raise UserError(_('La propuesta quedó incompleta. Solicite menos visuales en un solo mensaje.'))
            output = response.get('output', [])
            actions = [item for item in output if item.get('type') == 'function_call']
            submitted = [item for item in actions if item.get('name') == FINAL_TOOL]
            if submitted:
                if len(actions) != 1:
                    raise UserError(_('La IA combinó la propuesta con otras herramientas. Solicite una propuesta más concreta.'))
                raw = submitted[0].get('arguments', '')
            elif actions and not final:
                inputs.extend(output)
                for action in actions:
                    calls += 1
                    name = action['name']
                    try:
                        if name not in tools or calls > 10:
                            raise ValidationError(_('Herramienta no disponible o límite de búsquedas alcanzado.'))
                        arguments = json.loads(action['arguments'])
                        validate(arguments, tools[name]['parameters'], name)
                        self._check_model_preparation(name, arguments, models_seen, fields_seen)
                        with self.env.cr.savepoint():
                            result = handlers[name](**arguments)
                        if name == 'search_models':
                            models_seen.update(item['model'] for item in result['models'])
                        elif name == 'search_model_fields':
                            fields_seen[arguments['model']].update(item['path'] for item in result['fields'])
                    except AccessError:
                        result = {'error': _('Tu usuario puede usar los datos preparados. Un administrador debe habilitar los datos nuevos solicitados.')}
                    except (ValueError, ValidationError) as error:
                        result = {'error': str(error)}
                    inputs.append({'type': 'function_call_output', 'call_id': action['call_id'], 'output': json.dumps(result, ensure_ascii=False)})
                continue
            else:
                content = [part for item in output if item.get('type') == 'message' for part in item.get('content', [])]
                if any(part.get('type') == 'refusal' for part in content):
                    raise UserError(_('La IA no pudo responder esta solicitud. Reformúlela indicando qué tablero necesita.'))
                raw = ''.join(part.get('text', '') for part in content if part.get('type') == 'output_text')
            try:
                candidate = json.loads(raw)
            except (TypeError, ValueError):
                issue = _('La respuesta no contiene JSON válido.')
            else:
                try:
                    resolved = self._resolve_calculations(candidate)
                    self._check_plan(resolved, page=page)
                    if draft_now and not self._has_plan_changes(resolved):
                        raise ValidationError(_('El usuario pidió avanzar. Entrega una propuesta con los datos verificados y omite lo que falte.'))
                    aging_widgets = [visual for visual in resolved['visuals'] if visual['finance_metric'] == 'ar_aging']
                    if aging and not aging_widgets:
                        raise ValidationError(_('Usa el indicador nativo de cartera por edades. Prepara Apuntes contables registrados si falta la fuente.'))
                    if aging_comparison and not any(visual['finance_compare'] == 'two_cutoffs' for visual in aging_widgets):
                        raise ValidationError(_('Para comparar fechas usa un gráfico de barras con los dos cortes de cartera configurados.'))
                    return candidate
                except ValidationError as error:
                    issue = str(error)
            if repaired or step == 5:
                partial = self._receivable_aging_draft(prompt) if aging else None
                if partial:
                    return partial
                if draft_now and turnover:
                    partial = self._employee_departure_draft(page)
                    if partial:
                        return partial
                raise ValidationError(_('La IA no pudo preparar una propuesta válida: %s', issue))
            repaired = True
            repair = _('Corrige la propuesta con los metadatos verificados. Entrega lo que pueda verificarse y señala brevemente lo omitido.') if draft_now else _(
                'Corrige la propuesta con los metadatos verificados. Pregunta únicamente si falta una decisión indispensable.')
            inputs.extend([
                {'role': 'assistant', 'content': str(raw)[:18000]},
                {'role': 'developer', 'content': repair + '\n' + _('Error de validación: %s', issue)},
            ])
        raise UserError(_('No se pudo completar la propuesta. Pida un tablero más sencillo o precise la fuente.'))

    def _validate_formula(self, source_id, formula, calculation_kind):
        source = self._sources().filtered(lambda item: item.id == int(source_id))
        if not source:
            raise ValidationError(_('La fuente no está disponible para su usuario.'))
        allowed = set(self._allowed_fields(source).mapped('path'))
        parse_formula(formula)
        if not set(formula_references(formula)) <= allowed:
            raise ValidationError(_('La fórmula utiliza campos no permitidos o aún no definidos.'))
        candidate = self.env['bi.data.source.field'].new({
            'source_id': source.id, 'path': 'ai_formula_check_' + secrets.token_hex(4), 'label': 'Validación',
            'calculation_kind': calculation_kind, 'role': 'measure' if calculation_kind == 'measure' else 'both',
            'formula': formula, 'result_type': 'float',
        })
        candidate._check_calculated_definition()
        return {'valid': True, 'references': sorted(formula_references(formula))}

    def _fit_visual_style(self, visual):
        defaults = {'color': '#075fc2', 'background_color': '#ffffff', 'text_color': '#172033'}
        Widget = self.env['bi.dashboard.widget']
        original = Widget
        ident = visual.get('id')
        name = visual.get('name')
        name = name.strip() if isinstance(name, str) else ''
        colors = {key: hex_color(visual.get(key)) for key in defaults}
        if type(ident) is int and ident > 0 and (not name or None in colors.values()):
            original = Widget.search([('id', '=', ident), ('dashboard_id', '=', self.dashboard_id.id)], limit=1)
        if not name:
            labels = dict(Widget._fields['widget_type']._description_selection(self.env))
            kind = visual.get('type')
            default_name = labels.get(kind) if isinstance(kind, str) else None
            name = original.name if original else default_name or _('Visualización')
        visual['name'] = name[:160]
        for key, color in colors.items():
            visual[key] = color or (original[key] if original else defaults[key])
        if isinstance(visual.get('appearance'), dict):
            for key in ('border_color', 'grid_color'):
                if key in visual['appearance']:
                    visual['appearance'][key] = hex_color(visual['appearance'][key])

    def _normalized_plan(self, plan, fit_visuals=False):
        # Saved proposals retain their defaults when the schema gains optional features.
        plan = deepcopy(plan)
        if isinstance(plan, dict) and isinstance(plan.get('visuals'), list):
            plan = {'page_background_color': '', 'choices': [], 'assumptions': [], **plan,
                    'visuals': [{'id': 0, 'appearance_only': False, 'appearance': None, 'comparison': None, 'reuse_widget_id': 0, 'limit': 10, 'layout': None, 'matrix_rows': [], 'matrix_date_field': '', 'finance_metric': '',
                                 'finance_compare': 'none' if visual.get('type') == 'measure_matrix' else 'previous_year',
                                 'finance_cutoff_date': '', 'finance_second_cutoff_date': '', 'table_query': None,
                                 **visual} if isinstance(visual, dict) else visual
                                for visual in plan['visuals']]}
            for visual in plan['visuals']:
                if isinstance(visual, dict) and isinstance(visual['appearance'], dict):
                    visual['appearance'] = {'value_unit': None, 'decimal_places': None, 'currency_field': None, **visual['appearance']}
            if fit_visuals:
                plan['page_background_color'] = hex_color(plan['page_background_color']) or ''
                for visual in plan['visuals']:
                    if isinstance(visual, dict):
                        self._fit_visual_style(visual)
                        if visual.get('dimension') and visual.get('series') == visual['dimension']:
                            visual['series'] = ''
                        if visual.get('finance_metric') == 'ar_aging':
                            visual.update(dimension='', measure='', series='')
                        if visual.get('layout') is not None:
                            visual['layout'] = fit_layout(visual.get('type'), visual['layout'])
        validate(plan)
        # Confirmations are conversational even if the provider also supplied a proposed sheet name.
        if plan['new_page'] and plan['choices'] and not (plan['visuals'] or plan['calculations']):
            plan.update(new_page=False, page_name='', page_background_color='')
        return plan

    def _resolve_calculations(self, plan, explain=False):
        original = plan
        plan = self._expand_reused_visuals(self._normalized_plan(plan, fit_visuals=True))
        adjusted = any(visual.get('layout') != original['visuals'][index].get('layout') for index, visual in enumerate(plan['visuals']))
        if explain and adjusted:
            note = '\n\n' + _('Se ajustaron automáticamente los tamaños y posiciones al ancho del informe.')
            plan['reply'] = plan['reply'][:6000 - len(note)].rstrip() + note
        if not plan['calculations']:
            return plan
        by_id = {source.id: source for source in self._sources()}
        occupied, definitions, fields_by_path, pending = {}, {}, {}, {}
        for spec in plan['calculations']:
            source_id, path = spec['source_id'], spec['path']
            if source_id not in by_id:
                raise ValidationError(_('El cálculo «%s» requiere el ID de una fuente BI disponible en el catálogo de esta conversación.', spec['label']))
            if not re.fullmatch(r'[a-z][a-z0-9_]{1,79}', path):
                raise ValidationError(_('El código «%s» debe usar letras minúsculas, números y guion bajo (entre 2 y 80 caracteres).', path))
            key = (source_id, path)
            signature = (spec['calculation_kind'], spec['result_type'], formula_signature(spec['formula']))
            if key in definitions and definitions[key] != signature:
                raise ValidationError(_('La propuesta define «%s» dos veces con fórmulas distintas. Cada cálculo debe tener un código diferente.', path))
            definitions[key], pending[key] = signature, spec
            if source_id not in occupied:
                source = by_id[source_id]
                occupied[source_id] = set(source.field_ids.mapped('path'))
                fields_by_path[source_id] = {field.path: field for field in self._allowed_fields(source, calculations_only=True)}

        # Resolve dependencies first, even when the provider lists them in another order.
        ordered = []
        while pending:
            for key, spec in pending.items():
                dependencies = {(spec['source_id'], path) for path in formula_references(spec['formula'])} - {key}
                if not dependencies.intersection(pending):
                    ordered.append(spec)
                    del pending[key]
                    break
            else:
                raise ValidationError(_('Los cálculos de la propuesta contienen una dependencia circular.'))

        aliases, reserved, prepared, notes = {}, {}, [], []
        for source_id, path in definitions:
            reserved.setdefault(source_id, set()).add(path)
        for spec in ordered:
            source_id, original = spec['source_id'], spec['path']
            mapping = aliases.setdefault(source_id, {})
            formula = rewrite_references(spec['formula'], mapping)
            signature = (spec['calculation_kind'], spec['result_type'], formula_signature(formula))
            candidates = fields_by_path[source_id]
            same_code = candidates.get(original)
            matched = None
            role = 'measure' if spec['calculation_kind'] == 'measure' else 'both' if spec['result_type'] in {'float', 'integer'} else 'dimension'
            for field in ([same_code] if same_code else []) + [field for path, field in candidates.items() if path != original]:
                if field.role == role and (field.calculation_kind, field.result_type, formula_signature(field.formula)) == signature:
                    matched = field
                    break
            if matched:
                mapping[original] = matched.path
                notes.append(_('Se reutiliza el cálculo existente «%s».', matched.path))
                continue
            path, suffix = original, 2
            while path in occupied[source_id] or path != original and path in reserved[source_id]:
                ending = '_' + str(suffix)
                path = original[:80 - len(ending)] + ending
                suffix += 1
            mapping[original] = path
            occupied[source_id].add(path)
            prepared.append({**spec, 'path': path, 'formula': formula})
            if path != original:
                notes.append(_('El nuevo cálculo usa «%s» para conservar intacto «%s».', path, original))

        for visual in plan['visuals']:
            mapping = aliases.get(visual['source_id'], {})
            for key in ('dimension', 'measure', 'series', 'city_field'):
                visual[key] = mapping.get(visual[key], visual[key])
            for column in visual['table_columns']:
                column['field'] = mapping.get(column['field'], column['field'])
            for row in visual['matrix_rows']:
                row['field'] = mapping.get(row['field'], row['field'])
            for condition in visual['conditions']:
                condition['field'] = mapping.get(condition['field'], condition['field'])
            if visual['comparison']:
                comparison = visual['comparison']
                comparison_mapping = aliases.get(comparison['source_id'], {})
                for key in ('dimension', 'measure'):
                    comparison[key] = comparison_mapping.get(comparison[key], comparison[key])
                for condition in comparison['conditions']:
                    condition['field'] = comparison_mapping.get(condition['field'], condition['field'])
        plan['calculations'] = prepared
        if explain and notes:
            explanation = '\n\n' + '\n'.join(dict.fromkeys(notes))
            plan['reply'] = plan['reply'][:max(0, 6000 - len(explanation))].rstrip() + explanation
        return plan

    def _comparison_plan_payload(self, widget):
        spec = widget.comparison_spec
        if not spec:
            return None
        source = self._sources().filtered(lambda source: source.id == spec['source_id'])
        if not source:
            return None
        paths = {field.id: field.path for field in self._allowed_fields(source)}
        dimension = paths.get(spec['dimension_field_id'])
        measure = paths.get(spec.get('measure_field_id'), '')
        if not dimension or spec['aggregation'] != 'count' and not measure:
            return None
        return {'source_id': source.id, 'dimension': dimension, 'measure': measure,
                **{key: spec[key] for key in ('label', 'base_label', 'aggregation')},
                'conditions': spec.get('conditions', [])}

    def _check_comparison_plan(self, visual, sources, metadata):
        comparison = visual['comparison']
        if not comparison:
            return
        if visual['type'] not in {'line', 'area'} or visual['series'] or visual['finance_metric']:
            raise ValidationError(_('Para comparar dos fuentes, usa líneas o área con una fecha como eje y deja la serie vacía.'))
        source_id = comparison['source_id']
        if source_id == visual['source_id'] or source_id not in metadata:
            raise ValidationError(_('Selecciona dos fuentes distintas a las que tengas acceso.'))
        if not comparison['label'].strip() or not comparison['base_label'].strip():
            raise ValidationError(_('Escribe un nombre para cada línea de la comparación.'))
        for configuration in (visual, comparison):
            info = metadata[configuration['source_id']]
            path = configuration['dimension']
            dimension = info.get(path)
            runtime = self.env[sources[configuration['source_id']].model_name]._fields.get(path)
            if (not dimension or dimension[0] not in {'date', 'datetime'} or dimension[2] != 'field'
                    or dimension[1] == 'measure' or not runtime or not runtime.store):
                raise ValidationError(_('Cada fuente de la comparación necesita una fecha directa y almacenada.'))
            aggregation = configuration['aggregation']
            measure = info.get(configuration['measure'])
            if aggregation != 'count' and (
                not measure or measure[0] not in {'float', 'integer', 'monetary'} or measure[1] == 'dimension'
                or (aggregation == 'value') != (measure[2] == 'measure')
            ):
                raise ValidationError(_('Selecciona una medida válida para cada línea de la comparación.'))
            for condition in configuration['conditions']:
                definition = info.get(condition['field'])
                if not definition or definition[2] != 'field' or definition[0] in {'one2many', 'many2many'}:
                    raise ValidationError(_('Las condiciones de comparación requieren un campo simple de su propia fuente.'))
        if (visual['aggregation'] == 'count') != (comparison['aggregation'] == 'count'):
            raise ValidationError(_('Usa la misma unidad para ambas líneas. Compara cantidades con cantidades o importes con importes.'))

    def _check_condition_values(self, conditions):
        for condition in conditions:
            is_list = isinstance(condition['value'], list)
            if condition['operator'] == 'in':
                if not is_list or not condition['value']:
                    raise ValidationError(_('El operador «in» requiere una lista de valores.'))
            elif is_list:
                raise ValidationError(_('Usa el operador «in» para una condición con varios valores.'))

    def _table_query_plan_payload(self, widget):
        query = widget.table_query or {}
        table_filter = query.get('filter') or {}
        conditions = table_filter.get('conditions') or []
        if not table_filter and not query.get('sort'):
            return None
        if conditions and {condition['field'] for condition in conditions} - set(self._allowed_fields(widget.data_source_id).mapped('path')):
            return None
        return {'filter': {'connector': table_filter['connector'], 'conditions': [
                    {key: condition[key] for key in ('field', 'operator', 'value')} for condition in conditions
                ]} if table_filter else None,
                'sort': query.get('sort') or None}

    def _check_table_query_plan(self, visual, source, metadata, widget):
        query = visual['table_query']
        if query is None:
            return
        if visual['type'] != 'table' or visual['finance_metric'] or widget.payroll_metric or widget.presentation_progress:
            raise ValidationError(_('Usa una consulta de tabla en una visual de registros o un resumen normal.'))
        if widget and widget.data_source_id == source and query == self._table_query_plan_payload(widget):
            # An echoed query is remapped to the previous sort column on save.
            return
        table_filter = query['filter']
        if table_filter and table_filter['conditions']:
            for condition in table_filter['conditions']:
                definition = metadata.get(condition['field'])
                if not definition or definition[2] != 'field' or definition[0] in {'many2many', 'one2many'}:
                    raise ValidationError(_('El filtro de la consulta requiere un campo simple y disponible de la fuente.'))
            self.env['bi.dashboard.widget'].new({
                'dashboard_id': self.dashboard_id.id, 'data_source_id': source.id,
            })._visual_filter_domain(table_filter)
        sort = query['sort']
        if sort:
            if sort['column'] >= len(visual['table_columns']):
                raise ValidationError(_('Selecciona una columna incluida en la tabla para ordenar la consulta.'))
            if visual['table_mode'] == 'records':
                path = visual['table_columns'][sort['column']]['field']
                runtime = self.env[source.model_name]._fields.get(path)
                if not runtime or not runtime.store or not runtime.column_type or runtime.type in {'one2many', 'many2many'}:
                    raise ValidationError(_('Para ordenar registros elige una columna almacenada de la propia fuente.'))

    def _check_plan(self, plan, page=None):
        plan = self._expand_reused_visuals(self._normalized_plan(plan))
        if not plan['reply'].strip() or any(not choice['label'].strip() or not choice['request'].strip() for choice in plan['choices']):
            raise ValidationError(_('La respuesta y cada opción deben tener un texto claro para el usuario.'))
        if plan['new_page'] and not plan['page_name'].strip():
            raise ValidationError(_('La hoja nueva necesita un nombre.'))
        if plan['new_page'] and not plan['visuals']:
            raise ValidationError(_('La hoja propuesta debe incluir al menos una visual. Si necesitas una aclaración, responde sin proponer una hoja nueva.'))
        if plan['page_background_color'] and not re.fullmatch(r'#[0-9a-fA-F]{6}', plan['page_background_color']):
            raise ValidationError(_('El fondo de la hoja debe ser un color en formato #RRGGBB.'))
        required_ids = {spec['source_id'] for spec in plan['calculations'] + plan['visuals'] if not spec.get('appearance_only')}
        required_ids.update(visual['comparison']['source_id'] for visual in plan['visuals']
                            if not visual['appearance_only'] and visual['comparison'])
        sources = {source.id: source for source in self._sources() if source.id in required_ids}
        metadata = {ident: {field.path: (field.field_type, field.role, field.calculation_kind)
                            for field in self._allowed_fields(source)} for ident, source in sources.items()}
        catalogs = {ident: set(source_fields) for ident, source_fields in metadata.items()}
        drafts = {}
        DataField = self.env['bi.data.source.field']
        for calculation in plan['calculations']:
            source_id, path = calculation['source_id'], calculation['path']
            if source_id not in catalogs:
                raise ValidationError(_('La fuente del cálculo «%s» no está disponible.', calculation['label']))
            if not re.fullmatch(r'[a-z][a-z0-9_]{1,79}', path):
                raise ValidationError(_('El código «%s» debe usar letras minúsculas, números y guion bajo.', path))
            if path in catalogs[source_id]:
                raise ValidationError(_('El cálculo «%s» ya existe. Reutilice su código o asigne otro a la nueva definición.', path))
            if not calculation['label'].strip():
                raise ValidationError(_('Escribe un nombre para cada cálculo propuesto.'))
            parse_formula(calculation['formula'])
            if any(reference not in catalogs[source_id] for reference in formula_references(calculation['formula'])):
                raise ValidationError(_('El cálculo utiliza campos no disponibles o depende de otro cálculo aún no definido.'))
            catalogs[source_id].add(path)
            role = ('measure' if calculation['calculation_kind'] == 'measure'
                    else 'both' if calculation['result_type'] in {'float', 'integer'} else 'dimension')
            metadata[source_id][path] = (calculation['result_type'],
                                         role, calculation['calculation_kind'])
            drafts.setdefault(source_id, []).append(DataField.new({**calculation, 'role': role}))
        for fields_in_source in drafts.values():
            for field in fields_in_source:
                field._check_calculated_definition(extra_fields=fields_in_source)
        existing_ids = set()
        for visual in plan['visuals']:
            widget = self.env['bi.dashboard.widget']
            if visual['id']:
                widget = self.env['bi.dashboard.widget'].browse(visual['id']).exists()
                if (not widget or widget.dashboard_id != self.dashboard_id or widget.page_id != (page or self.draft_page_id)
                        or plan['new_page'] or widget.id in existing_ids):
                    raise ValidationError(_('Solo puede ajustar una vez cada visual de la hoja original.'))
                widget.check_access('write')
                widget.page_id._check_design_unlocked()
                existing_ids.add(widget.id)
            if not visual['name'].strip() or any(not re.fullmatch(r'#[0-9a-fA-F]{6}', visual[color])
                                                  for color in ('color', 'background_color', 'text_color')):
                raise ValidationError(_('Revise el título y los colores de la visual.'))
            appearance = visual['appearance'] or {}
            currency = appearance.get('currency_field')
            if currency and not re.fullmatch(r'[A-Z]{3}', currency):
                raise ValidationError(_('Selecciona la moneda con su código de tres letras, por ejemplo COP.'))
            if any(appearance.get(key) is not None and not re.fullmatch(r'#[0-9a-fA-F]{6}', appearance[key])
                   for key in ('border_color', 'grid_color')):
                raise ValidationError(_('Use colores #RRGGBB para el borde y las líneas de la cuadrícula.'))
            if visual['appearance_only']:
                if (not visual['id'] or visual['reuse_widget_id'] or visual['table_query'] is not None
                        or widget.widget_type != visual['type'] or widget.data_source_id.id != visual['source_id']):
                    raise ValidationError(_('El rediseño debe apuntar a una visual existente con el mismo tipo y fuente.'))
                continue
            if visual['type'] == 'kpi' and visual['dimension']:
                raise ValidationError(_('Un indicador KPI no agrupa por cliente o asesor. Para un ranking use una tabla o barras con límite 1.'))
            if visual['dimension'] and visual['dimension'] == visual['series']:
                raise ValidationError(_('El eje y la serie deben usar campos diferentes.'))
            if visual['series'] and visual['type'] not in SERIES_CHARTS:
                raise ValidationError(_('«%s» tiene un segundo desglose. Usa barras, columnas, líneas o área para mostrarlo, o elige un solo eje para una gráfica circular.', visual['name']))
            cutoff_values = {}
            for key in ('finance_cutoff_date', 'finance_second_cutoff_date'):
                value = visual[key]
                cutoff_values[key] = False
                if not value:
                    continue
                try:
                    cutoff = date.fromisoformat(value)
                except ValueError:
                    raise ValidationError(_('La fecha de corte debe ser una fecha real en formato AAAA-MM-DD.')) from None
                if visual['finance_metric'] != 'ar_aging' or cutoff.isoformat() != value:
                    raise ValidationError(_('Usa la fecha de corte AAAA-MM-DD en el indicador de cartera por edades.'))
                cutoff_values[key] = cutoff
            if visual['finance_compare'] == 'two_cutoffs' and visual['finance_metric'] != 'ar_aging':
                raise ValidationError(_('La comparación de dos fechas requiere el indicador de cartera por edades.'))
            if cutoff_values['finance_second_cutoff_date'] and visual['finance_compare'] != 'two_cutoffs':
                raise ValidationError(_('La segunda fecha solo se usa al comparar dos cortes de cartera.'))
            self._check_condition_values(visual['conditions'])
            if visual['comparison']:
                self._check_condition_values(visual['comparison']['conditions'])
            layout = visual['layout']
            if layout and (layout['x'] + layout['width'] > 1200
                           or layout['width'] < (120 if visual['type'] == 'kpi' else 180)
                           or layout['height'] < (80 if visual['type'] == 'kpi' else 120)):
                raise ValidationError(_('La posición y el tamaño propuestos deben caber en el lienzo de 1.200 píxeles.'))
            catalog = catalogs.get(visual['source_id'])
            if catalog is None:
                raise ValidationError(_('Una visual utiliza una fuente no disponible.'))
            self._check_comparison_plan(visual, sources, metadata)
            paths = [visual['dimension'], visual['measure'], visual['series'], visual['city_field']]
            paths += [column['field'] for column in visual['table_columns']]
            paths += [row['field'] for row in visual['matrix_rows']]
            paths += [visual['matrix_date_field']]
            paths += [condition['field'] for condition in visual['conditions']]
            if any(path and path not in catalog for path in paths):
                raise ValidationError(_('Una visual utiliza un campo no permitido o que no existe.'))
            info = metadata[visual['source_id']]
            self._check_table_query_plan(visual, sources[visual['source_id']], info, widget)
            collections = {path for path, definition in info.items() if definition[0] in {'one2many', 'many2many'}}
            if (visual['series'] in collections
                    or visual['dimension'] in collections and visual['type'] != 'filter'
                    or any(column['field'] in collections for column in visual['table_columns'])
                        and not (visual['type'] == 'table' and visual['table_mode'] == 'records')):
                raise ValidationError(_('Una relación múltiple puede usarse en un filtro o una tabla de detalle. Para calcular por registro relacionado, usa una fuente con una fila por registro relacionado.'))
            if any(condition['field'] in collections for condition in visual['conditions']):
                raise ValidationError(_('Usa un filtro interactivo para seleccionar registros vinculados sin inventar identificadores.'))
            matrix = visual['type'] == 'measure_matrix'
            financial = visual['type'] == 'financial_statement' or visual['finance_metric'] or matrix
            if financial and not matrix:
                self.env['bi.dashboard.widget'].new({'data_source_id': visual['source_id'], 'widget_type': visual['type'],
                    'finance_metric': visual['finance_metric'] or False, 'finance_compare': visual['finance_compare'],
                    'bar_mode': visual['bar_mode'], **cutoff_values})._check_finance_configuration()
            if visual['type'] == 'financial_statement' or visual['finance_metric'] == 'ar_aging':
                source_domain = sources[visual['source_id']]._parsed_domain()
                paths = {condition.field_expr for condition in source_domain.iter_conditions()}
                paths.update(condition['field'] for condition in visual['conditions'])
                if visual['type'] == 'financial_statement' and paths & {'move_type', 'move_id.move_type', 'display_type', 'invoice_date', 'move_id.invoice_date'}:
                    raise ValidationError(_(
                        'El estado de resultados requiere apuntes contables, incluidos ajustes. '
                        'Elige una fuente sin restricciones al tipo o fecha de factura ni al tipo de línea.'
                    ))
                if visual['finance_metric'] == 'ar_aging' and paths & {
                    'amount_residual', 'amount_residual_currency', 'reconciled',
                    'move_id.payment_state', 'move_id.amount_residual', 'move_id.amount_residual_signed',
                }:
                    raise ValidationError(_(
                        'La cartera histórica requiere apuntes sin filtro por el pago o saldo actual. '
                        'Usa una fuente contable que permita reconstruir el saldo al corte.'
                    ))
            if matrix:
                date_definition = info.get(visual['matrix_date_field'])
                if visual['matrix_date_field'] and (not date_definition or date_definition[0] not in {'date', 'datetime'} or date_definition[2] != 'field'):
                    raise ValidationError(_('Selecciona una fecha disponible para comparar tus indicadores.'))
                if not visual['matrix_rows'] or not any(row['kind'] != 'section' for row in visual['matrix_rows']):
                    raise ValidationError(_('Selecciona los indicadores que quieres mostrar en la tabla.'))
                for row in visual['matrix_rows']:
                    definition = info.get(row['field'])
                    if not row['label'].strip():
                        raise ValidationError(_('Cada fila necesita un título.'))
                    if row['kind'] != 'section' and (not definition and row['aggregation'] != 'count'
                            or definition and (definition[0] not in {'float', 'integer', 'monetary'} or definition[1] not in {'measure', 'both'}
                                               or (row['aggregation'] == 'value') != (definition[2] == 'measure'))):
                        raise ValidationError(_('Usa tus medidas calculadas como Valor o selecciona una operación para un importe.'))
            if not financial and visual['type'] not in {'table', 'kpi'} and not visual['dimension']:
                raise ValidationError(_('Seleccione una dimensión para la visual.'))
            for path in (visual['dimension'], visual['series']):
                if path and (info[path][1] not in {'dimension', 'both'} or info[path][2] == 'measure'):
                    raise ValidationError(_('El eje y la serie deben usar columnas que permitan agrupación.'))
            if not financial and visual['aggregation'] != 'count' and visual['type'] != 'table':
                measure = info.get(visual['measure'])
                if not measure or measure[1] not in {'measure', 'both'}:
                    raise ValidationError(_('Seleccione una medida numérica o calculada válida.'))
                if visual['aggregation'] == 'value' and measure[2] != 'measure':
                    raise ValidationError(_('Valor requiere una medida calculada.'))
                if visual['aggregation'] != 'value' and measure[0] not in {'float', 'integer', 'monetary'}:
                    raise ValidationError(_('La agregación requiere un campo numérico.'))
            if not financial and visual['type'] == 'table' and not visual['table_columns']:
                raise ValidationError(_('La tabla necesita al menos una columna.'))
            if any(not condition['field'] for condition in visual['conditions']):
                raise ValidationError(_('Seleccione un campo para cada condición.'))
        return sources

    def ask(self, message, page_id=False):
        self._lock()
        if not isinstance(message, str) or len(message) > 4000:
            raise ValidationError(_('Escriba una solicitud de hasta 4.000 caracteres.'))
        message = message.strip()
        if not message:
            message = self._builder_prompt()
        if not message:
            if not self.reference_ids:
                raise ValidationError(_('Escriba una solicitud o adjunte una referencia del diseño.'))
            message = _('Crea una propuesta de tablero siguiendo el diseño de las referencias adjuntas y usando los datos disponibles en Odoo.')
        status = self._status()
        if not status['enabled'] or not status['configured']:
            raise UserError(_('Active el asistente y configure la conexión del modelo elegido en Configuración → Proveedores IA.'))
        if any(reference.mimetype == 'application/pdf' and not status['supports_pdf']
               or reference.mimetype.startswith('image/') and not status['supports_images'] for reference in self.reference_ids):
            raise UserError(_('El modelo elegido no admite alguna referencia adjunta. Seleccione un modelo compatible con imágenes/PDF o quite esa referencia.'))
        page = self.dashboard_id._get_page(page_id)
        source_only = self._requests_source_only(message)
        sources_before = self._sources()
        sources_added = False
        try:
            with self.env.cr.savepoint():
                plan = self._resolve_calculations(self._request_openai(message, page), explain=True)
                self._check_plan(plan, page=page)
                has_changes = self._has_plan_changes(plan)
                sources_added = bool(self._sources() - sources_before)
                if not has_changes and not (source_only and sources_added and not plan['choices']):
                    # A clarification must not persist sources prepared while exploring options.
                    sources_added = False
                    raise RollbackResult(plan)
        except RollbackResult as rollback:
            plan = rollback.result
        history_message = message
        if self.reference_ids:
            history_message += '\n\n' + _('Referencias: %s', ', '.join(self.reference_ids.mapped('name')))
        self.write({
            'history': [*(self.history or []), {'role': 'user', 'content': history_message},
                        {'role': 'assistant', 'content': plan['reply'], 'choices': plan['choices'],
                         'model_label': status['provider'] + ' · ' + status['model']}][-20:],
            'draft_plan': plan if has_changes else False, 'draft_token': secrets.token_hex(16) if has_changes else False,
            'preview_token': False, 'draft_page_id': page.id,
        })
        return {**self._payload(), 'sources_added': sources_added}

    def clear_history(self):
        self._lock()
        self.reference_ids.unlink()
        self.write({'history': [], 'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False})
        return self._payload()

    def _check_token(self, token):
        if not self.draft_plan or not self.draft_token or not secrets.compare_digest(self.draft_token, str(token)):
            raise UserError(_('Esta propuesta ya fue aplicada o reemplazada. Genere o abra la propuesta actual.'))
        if not self._has_plan_changes(self.draft_plan):
            raise UserError(_('Esta propuesta no contiene visuales para la hoja. Pide al asistente que genere los indicadores y abre la propuesta nueva.'))

    def _table_query_values(self, query, previous, columns):
        if query is None and not previous:
            return False
        saved = deepcopy(previous.table_query) if previous else False
        if query is not None and (not previous or query != self._table_query_plan_payload(previous)):
            saved = query
        elif saved and saved.get('sort'):
            old_columns = previous._effective_table_columns()
            index = saved['sort']['column']
            old_column = old_columns[index] if index < len(old_columns) else None
            new_index = next((position for position, column in enumerate(columns)
                              if old_column and column['field_id'] == old_column.get('field_id')
                              and column['aggregation'] == old_column.get('aggregation', 'group')), None)
            saved['sort'] = {**saved['sort'], 'column': new_index} if new_index is not None else None
        return {key: value for key, value in (saved or {}).items() if value} or False

    def _materialize(self):
        plan = self._resolve_calculations(self.draft_plan)
        self._check_plan(plan)
        dashboard = self.dashboard_id
        page_values = {'background_color': plan['page_background_color']} if plan.get('page_background_color') else {}
        design = self._design_settings()
        if plan['new_page'] and not page_values and design.get('background'):
            page_values['background_color'] = design['background']
        if plan['new_page']:
            page_id = dashboard.save_report_page(dashboard.id, {'name': plan['page_name'].strip(), **page_values})
        else:
            if not self.draft_page_id:
                raise UserError(_('La hoja original fue eliminada. Genere una nueva propuesta.'))
            page_id = dashboard._get_page(self.draft_page_id.id).id
            self.env['bi.dashboard.page'].browse(page_id)._check_design_unlocked()
            if page_values:
                dashboard.save_report_page(dashboard.id, page_values, page_id)
        page_widgets = self.env['bi.dashboard.widget'].search([('dashboard_id', '=', dashboard.id), ('page_id', '=', page_id)])
        layouts = dashboard._widget_layouts()
        placements = arrange_layouts(plan['visuals'], {widget.id: layouts[widget.id] for widget in page_widgets}, sizes=design)
        for spec in plan['calculations']:
            dashboard.save_calculated_field(dashboard.id, spec['source_id'], {
                key: spec[key] for key in ('path', 'label', 'formula', 'calculation_kind', 'result_type')
            })
        widget_ids = []
        for visual, placement in zip(plan['visuals'], placements):
            appearance = {key: value for key, value in (visual['appearance'] or {}).items() if value is not None}
            if visual['appearance_only']:
                values = {**appearance, **{key: visual[key] for key in ('name', 'color', 'background_color', 'text_color')}}
                values.update(readable_visual_colors({**values, 'widget_type': visual['type']}))
                widget_ids.append(dashboard.save_designer_widget(dashboard.id, values, visual['id'],
                                                                 layout=placement if visual['layout'] else None))
                continue
            source = self.env['bi.data.source'].browse(visual['source_id'])
            by_path = {field.path: field.id for field in self._allowed_fields(source)}
            original = self._reuse_widget(visual['reuse_widget_id']) if visual['reuse_widget_id'] else self.env['bi.dashboard.widget']
            values = {
                **(original._appearance_payload() if original else {}),
                **self._design_appearance(),
                **appearance,
                'name': visual['name'], 'data_source_id': source.id, 'widget_type': visual['type'],
                'limit': visual.get('limit', 10),
                'finance_metric': visual['finance_metric'] or False, 'finance_compare': visual['finance_compare'],
                'finance_cutoff_date': visual['finance_cutoff_date'] or False,
                'finance_second_cutoff_date': visual['finance_second_cutoff_date'] or False,
                'matrix_date_field_id': by_path.get(visual['matrix_date_field'], False),
                'page_id': page_id, 'dimension_field_id': by_path.get(visual['dimension'], False),
                'measure_field_id': by_path.get(visual['measure'], False), 'series_field_id': by_path.get(visual['series'], False),
                'map_city_field_id': by_path.get(visual['city_field'], False),
                **{key: visual[key] for key in ('aggregation', 'date_interval', 'bar_mode', 'span', 'color',
                                                'background_color', 'text_color', 'number_units', 'filter_style',
                                                'filter_multi', 'map_level', 'table_mode')},
            }
            if original and original.widget_type == 'financial_statement':
                values['finance_account_prefixes'] = original.finance_account_prefixes
            comparison = visual['comparison']
            values['comparison_spec'] = False
            if comparison:
                other = self.env['bi.data.source'].browse(comparison['source_id'])
                other_fields = {field.path: field.id for field in self._allowed_fields(other)}
                values['comparison_spec'] = {
                    'dimension_field_id': other_fields[comparison['dimension']],
                    'measure_field_id': other_fields.get(comparison['measure'], False),
                    **{key: comparison[key] for key in ('source_id', 'label', 'base_label', 'aggregation', 'conditions')},
                }
            if original and self._builder_defaults()['style'] == 'original':
                values.update(color=original.color, background_color=original.background_color, text_color=original.text_color)
            else:
                values.update(readable_visual_colors(values))
            if visual['type'] == 'measure_matrix':
                values['matrix_rows'] = [{'field_id': by_path.get(row['field'], False),
                    **{key: row[key] for key in ('label', 'kind', 'aggregation', 'sign')}} for row in visual['matrix_rows']]
            if visual['type'] == 'table' and not visual['finance_metric']:
                previous = self.env['bi.dashboard.widget'].browse(visual.get('id') or visual['reuse_widget_id'] or []).exists()
                same_table = previous and previous.widget_type == 'table' and previous.data_source_id == source
                remaining = list(previous._effective_table_columns()) if same_table else []
                columns = []
                for column in visual['table_columns']:
                    ident = by_path.get(column['field'], False)
                    old = next((item for item in remaining if item.get('field_id') == ident and item.get('aggregation') == column['aggregation']), {})
                    if old:
                        remaining.remove(old)
                    columns.append({**old, 'field_id': ident, 'label': column['label'], 'aggregation': column['aggregation']})
                values['table_columns'] = columns
                values['table_query'] = self._table_query_values(visual['table_query'], previous if same_table else False, columns)
            else:
                values['table_query'] = False
            widget_id = dashboard.save_designer_widget(dashboard.id, values, visual.get('id') or False, layout=placement)
            widget = self.env['bi.dashboard.widget'].browse(widget_id)
            proposed_domain = Domain([(condition['field'], condition['operator'], condition['value']) for condition in visual['conditions']])
            if original:
                proposed_domain &= original._parsed_domain() & original.dashboard_id._fixed_user_domain(original.data_source_id)
                widget.visual_filter = original.visual_filter
            widget.domain = repr(list(proposed_domain))
            widget_ids.append(widget_id)
        return {'page_id': page_id, 'widget_ids': widget_ids, 'calculation_count': len(plan['calculations'])}

    def _preview_period(self, period):
        if not period:
            return {}
        if not isinstance(period, dict) or set(period) - {'date_from', 'date_to'}:
            raise ValidationError(_('Revisa el período de la vista previa.'))
        dates = {}
        for key, value in period.items():
            if value in (None, False, ''):
                continue
            try:
                if not isinstance(value, str) or fields.Date.to_string(fields.Date.to_date(value)) != value:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValidationError(_('El período necesita fechas válidas.')) from None
            dates[key] = value
        if dates.get('date_from') and dates.get('date_to') and dates['date_from'] > dates['date_to']:
            raise ValidationError(_('La fecha inicial debe ser anterior o igual a la final.'))
        return dates

    def preview_plan(self, token, period=None):
        self._lock()
        self._check_token(token)
        filters = self._preview_period(period)
        try:
            with self.env.cr.savepoint():
                result = self._materialize()
                widgets = self.env['bi.dashboard.widget'].browse(result['widget_ids'])
                layouts = self.dashboard_id._widget_layouts()
                payloads = []
                for widget in widgets:
                    payload = widget._get_widget_payload(filters)
                    source = widget.data_source_id
                    date_ready = bool(source.date_field_id or source.reference_table_id.date_key or widget.matrix_date_field_id
                                      or widget.comparison_spec or widget.finance_metric or widget.widget_type == 'financial_statement')
                    payload.update({'id': False, 'layout': layouts[widget.id], 'source_name': widget.data_source_id.name,
                                    'dimension_label': widget.dimension_field_id.label or '',
                                    'measure_label': (_('Saldo al corte') if widget.finance_metric == 'ar_aging'
                                                      else widget.measure_field_id.label or _('Cantidad de registros')),
                                    'period_not_applied': bool(filters and not date_ready)})
                    if widget.widget_type not in {'financial_statement', 'measure_matrix'}:
                        payload['rows'] = payload.get('rows', [])[:6]
                    payloads.append(payload)
                page = self.env['bi.dashboard.page'].browse(result['page_id'])
                unchanged = self.dashboard_id.widget_ids.filtered(lambda item: item.page_id == page) - widgets
                context_tiles = [
                    {'name': item.name, 'layout': layouts[item.id], 'existing': True}
                    for item in unchanged
                ]
                changed_tiles = [
                    {key: item[key] for key in ('name', 'layout', 'type', 'background_color', 'text_color')}
                    for item in payloads
                ]
                tiles = sorted(context_tiles + changed_tiles, key=lambda item: (item['layout']['y'], item['layout']['x']))
                raise RollbackResult({'widgets': payloads, 'calculation_count': result['calculation_count'],
                                       'layout_tiles': tiles,
                                       'period': filters,
                                       'changes_page_background': bool(self.draft_plan.get('page_background_color')),
                                       'page_background_color': page.background_color, 'canvas_width': 1200,
                                       'canvas_height': max((item['layout']['y'] + item['layout']['height'] + 16 for item in tiles), default=400)})
        except RollbackResult as rollback:
            result = rollback.result
        except (TypeError, ValueError) as error:
            raise ValidationError(_('La vista previa detectó un campo, una fórmula o una condición incompatible: %s', str(error))) from error
        self.write({'preview_token': token})
        return result

    def apply_plan(self, token, period=None):
        self._lock()
        self._check_token(token)
        if self.preview_token != token:
            raise UserError(_('Abra primero la vista previa de esta propuesta.'))
        filters = self._preview_period(period)
        try:
            with self.env.cr.savepoint():
                result = self._materialize()
                # Evaluate before committing: unsupported formulas/domains roll back the entire plan.
                for widget in self.env['bi.dashboard.widget'].browse(result['widget_ids']):
                    widget._get_widget_payload(filters)
                self.write({'history': [*(self.history or []), {'role': 'assistant', 'content': _(
                    'Propuesta aplicada: %s visuales y %s cálculos.', len(result['widget_ids']), result['calculation_count'])}][-20:],
                            'draft_plan': False, 'draft_token': False, 'preview_token': False, 'draft_page_id': False})
        except (TypeError, ValueError) as error:
            raise ValidationError(_('No se pudo aplicar la propuesta. Revise los campos, fórmulas y condiciones: %s', str(error))) from error
        return {**result, **self._payload()}
