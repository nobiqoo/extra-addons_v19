"""Mandatory dashboard scopes. Client filters can only narrow these domains."""
from types import SimpleNamespace

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .bi_data_source import X2MANY_TYPES


def source_field(source, path):
    if source.reference_table_id:
        column = next((column for column in source.reference_table_id.columns if 'values.' + column['key'] == path), None)
        if column:
            return SimpleNamespace(type={'user': 'many2one', 'partner': 'many2one'}.get(column['type'], column['type']),
                                   comodel_name={'user': 'res.users', 'partner': 'res.partner'}.get(column['type']))
        return None
    Model = source.env[source.model_name]
    for index, part in enumerate(path.split('.')):
        field = Model._fields.get(part)
        if not field:
            return None
        if index < len(path.split('.')) - 1:
            if field.type != 'many2one':
                return None
            Model = source.env[field.comodel_name]
    return field


class BiDashboardScope(models.Model):
    _name = 'bi.dashboard.scope'
    _description = 'Filtro obligatorio por usuario del tablero BI'
    _order = 'id'

    dashboard_id = fields.Many2one('bi.dashboard', required=True, ondelete='cascade')
    source_id = fields.Many2one('bi.data.source', required=True, ondelete='cascade')
    field_id = fields.Many2one('bi.data.source.field', required=True, ondelete='restrict')
    user_id = fields.Many2one('res.users', string='Aplicar al usuario', ondelete='cascade')
    mode = fields.Selection([('current_user', 'Usuario conectado'), ('fixed', 'Valor fijo')], default='current_user', required=True)
    value_json = fields.Json(string='Valor fijo')

    @api.constrains('dashboard_id', 'source_id', 'field_id', 'mode', 'value_json')
    def _validate_scope(self):
        for rule in self:
            if rule.field_id.source_id != rule.source_id or rule.field_id.calculation_kind != 'field':
                raise ValidationError(_('El filtro fijo debe utilizar un campo de su fuente.'))
            if rule.source_id.reference_table_id and rule.source_id.reference_table_id.dashboard_id != rule.dashboard_id:
                raise ValidationError(_('La tabla manual pertenece a otro tablero.'))
            field = source_field(rule.source_id, rule.field_id.path)
            if not field:
                raise ValidationError(_('El campo del filtro no está disponible.'))
            if field.type in X2MANY_TYPES:
                raise ValidationError(_('Para un filtro fijo, utilice un valor simple o el campo inverso del modelo relacionado.'))
            if rule.mode == 'current_user':
                if field.type != 'many2one' or field.comodel_name != 'res.users':
                    raise ValidationError(_('Usuario conectado requiere un campo de asesor o usuario de Odoo.'))
            else:
                value = rule.value_json
                valid = (type(value) is int and value > 0 if field.type == 'many2one' else
                         type(value) in (int, float) if field.type in {'integer', 'float', 'monetary'} else
                         type(value) is bool if field.type == 'boolean' else isinstance(value, str) and bool(value.strip()))
                if not valid:
                    raise ValidationError(_('El valor fijo no coincide con el tipo del campo.'))
                if field.type == 'many2one':
                    target = self.env[field.comodel_name].browse(value).exists()
                    target.check_access('read')
                    if not target:
                        raise ValidationError(_('El registro del valor fijo no existe.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self.env['bi.dashboard'].browse(vals.get('dashboard_id'))._check_can_edit()
        records = super().create(vals_list)
        self.env.registry.clear_cache()
        return records

    def write(self, vals):
        for dashboard in self.dashboard_id:
            dashboard._check_can_edit()
        if vals.get('dashboard_id'):
            self.env['bi.dashboard'].browse(vals['dashboard_id'])._check_can_edit()
        result = super().write(vals)
        self.env.registry.clear_cache()
        return result

    def unlink(self):
        for dashboard in self.dashboard_id:
            dashboard._check_can_edit()
        result = super().unlink()
        self.env.registry.clear_cache()
        return result


class BiDashboard(models.Model):
    _inherit = 'bi.dashboard'

    scope_enabled = fields.Boolean(string='Aplicar filtros fijos a los lectores', default=False)
    scope_ids = fields.One2many('bi.dashboard.scope', 'dashboard_id', string='Filtros fijos', copy=True)

    def _is_scope_editor(self):
        return self._can_edit_dashboard()

    def _fixed_user_domain(self, source):
        self.ensure_one()
        self.check_access('read')
        if not self.scope_enabled or self._is_scope_editor():
            return Domain.TRUE
        # Only configuration metadata is elevated; queries always run as the reader.
        rules = self.sudo().scope_ids.filtered(lambda rule: rule.source_id.id == source.id)
        personal = rules.filtered(lambda rule: rule.user_id.id == self.env.uid)
        rules = personal or rules.filtered(lambda rule: not rule.user_id)
        if not rules:
            return Domain.FALSE
        conditions = []
        for rule in rules:
            value = self.env.uid if rule.mode == 'current_user' else rule.value_json
            # Properties relations need `in` for consistent SQL and in-memory access checks.
            relational = rule.field_id.field_type == 'many2one'
            conditions.append(Domain(rule.field_id.path, 'in' if relational else '=', [value] if relational else value))
        return Domain.AND(conditions)

    def write(self, vals):
        result = super().write(vals)
        if {'scope_enabled', 'user_id', 'administrator_ids', 'is_published', 'company_id'} & vals.keys():
            self.env.registry.clear_cache()
        return result

    @api.model
    def get_scope_configuration(self, dashboard_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        sources = []
        for source in self.env['bi.data.source'].search([('active', '=', True)]):
            if source.reference_table_id and source.reference_table_id.dashboard_id != dashboard:
                continue
            fields_payload = []
            for field in source.field_ids:
                if field.calculation_kind != 'field' or self._is_advanced_designer_field(field) or self._is_technical_designer_field(field):
                    continue
                runtime = source_field(source, field.path)
                if not runtime or getattr(runtime, 'groups', False) and not any(self.env.user.has_group(group.strip()) for group in runtime.groups.split(',')):
                    continue
                if runtime.type in X2MANY_TYPES:
                    continue
                fields_payload.append({'id': field.id, 'label': self._translated_designer_label(source, field),
                    'path': field.path, 'type': field.field_type,
                    'comodel': runtime.comodel_name if runtime.type == 'many2one' else False})
            sources.append({'id': source.id, 'name': source.name, 'fields': fields_payload,
                            'used': source in dashboard.widget_ids.data_source_id})
        return {'enabled': dashboard.scope_enabled, 'published': dashboard.is_published,
                'can_manage_access': dashboard._can_manage_dashboard_access(), 'sources': sources,
                'rules': [{'id': rule.id, 'source_id': rule.source_id.id, 'field_id': rule.field_id.id,
                           'user_id': rule.user_id.id or False, 'user_name': rule.user_id.display_name or '',
                           'mode': rule.mode, 'value': rule.value_json,
                           'value_name': self.env[source_field(rule.source_id, rule.field_id.path).comodel_name].browse(rule.value_json).display_name
                           if rule.mode == 'fixed' and rule.field_id.field_type == 'many2one' and rule.value_json else ''}
                          for rule in dashboard.scope_ids]}

    @api.model
    def save_scope_configuration(self, dashboard_id, enabled, published, rules):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        if type(enabled) is not bool or type(published) is not bool or not isinstance(rules, list) or len(rules) > 100:
            raise ValidationError(_('Revise la configuración de filtros fijos.'))
        prepared = []
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) != {'source_id', 'field_id', 'user_id', 'mode', 'value'}:
                raise ValidationError(_('La estructura del filtro fijo no es válida.'))
            prepared.append(fields.Command.create({'source_id': rule['source_id'], 'field_id': rule['field_id'],
                'user_id': rule['user_id'] or False, 'mode': rule['mode'], 'value_json': rule['value']}))
        values = {'scope_enabled': enabled, 'scope_ids': [fields.Command.clear(), *prepared]}
        if published != dashboard.is_published:
            values['is_published'] = published
        dashboard.write(values)
        return dashboard.get_scope_configuration(dashboard.id)

    @api.model
    def get_dashboard_data(self, dashboard_id, filters=None):
        result = super().get_dashboard_data(dashboard_id, filters)
        dashboard = self.browse(int(dashboard_id))
        result['fixed_scope'] = bool(dashboard.scope_enabled and not dashboard._is_scope_editor())
        return result


class BiWidgetScope(models.Model):
    _inherit = 'bi.dashboard.widget'

    def _query_domain(self, filters, unlinked=None):
        domain = super()._query_domain(filters, unlinked)
        if self.dashboard_id:
            domain &= self.dashboard_id._fixed_user_domain(self.data_source_id)
        return domain
