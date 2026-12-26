import ast
import re

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError

from .bi_data_source import X2MANY_TYPES
from .bi_response import can_read_first_sent_email, supports_first_sent_email
from .formula_engine import AGGREGATES, FormulaEngine, formula_references, formula_uses_sent_email, parse_formula


class BiCalculatedField(models.Model):
    _inherit = 'bi.data.source.field'

    field_id = fields.Many2one(required=False)
    calculation_kind = fields.Selection([
        ('field', 'Campo de Odoo'), ('column', 'Columna calculada'), ('measure', 'Medida calculada'),
    ], required=True, default='field')
    formula = fields.Text(string='Fórmula')
    result_type = fields.Selection([
        ('float', 'Número decimal'), ('integer', 'Número entero'), ('char', 'Texto'),
        ('boolean', 'Sí / No'), ('date', 'Fecha'),
    ], default='float', required=True)
    owner_id = fields.Many2one('res.users', string='Autor del cálculo', ondelete='set null')
    field_type = fields.Selection([
        ('boolean', 'Booleano'), ('char', 'Texto'), ('date', 'Fecha'), ('datetime', 'Fecha y hora'),
        ('integer', 'Entero'), ('float', 'Decimal'), ('monetary', 'Monetario'),
        ('many2one', 'Relación'), ('selection', 'Selección'), ('text', 'Texto largo'),
        ('one2many', 'Uno a muchos'), ('many2many', 'Muchos a muchos'),
    ], related=False, compute='_compute_bi_field_type', store=True, readonly=True)

    @api.depends('calculation_kind', 'result_type', 'field_id.ttype')
    def _compute_bi_field_type(self):
        for field in self:
            field.field_type = field.field_id.ttype if field.calculation_kind == 'field' else field.result_type

    @api.constrains('formula', 'calculation_kind', 'result_type', 'path', 'role')
    def _check_calculations(self):
        for field in self.filtered(lambda item: item.calculation_kind != 'field'):
            field._check_calculated_definition()

    def _check_calculated_definition(self, extra_fields=()):
        self.ensure_one()
        if not re.fullmatch(r'[a-z][a-z0-9_]{1,79}', self.path or ''):
            raise ValidationError(_('El código del cálculo debe usar letras minúsculas, números y guion bajo.'))
        if self.calculation_kind == 'measure' and self.role != 'measure':
            raise ValidationError(_('Las medidas calculadas deben tener el rol Medida.'))
        tree = parse_formula(self.formula)
        if self.calculation_kind == 'column' and any(
            isinstance(node, ast.Call) and node.func.id.upper() in AGGREGATES | {'CALCULATE', 'TOTAL', 'REFSUM', 'REFVALUE'}
            for node in ast.walk(tree)
        ):
            raise ValidationError(_('Use una medida para SUM, AVERAGE, CALCULATE u otras agregaciones.'))
        candidates = [field for field in extra_fields if field.source_id == self.source_id and field.path != self.path]
        engine = FormulaEngine(self.source_id, self.env[self.source_id.model_name], [self, *candidates])
        visited, visiting = set(), set()

        def visit(field):
            if field.calculation_kind == 'field' or field.path in visited:
                return
            if field.path in visiting:
                raise ValidationError(_('La fórmula contiene referencias circulares.'))
            visiting.add(field.path)
            if formula_uses_sent_email(field.formula):
                if not supports_first_sent_email(field.source_id):
                    raise ValidationError(_('FIRSTSENTEMAIL solo está disponible en fuentes con historial de mensajes.'))
                if not can_read_first_sent_email(field.source_id):
                    raise AccessError(_('No tiene permiso para consultar los mensajes de esta fuente.'))
            for node in ast.walk(parse_formula(field.formula)):
                if isinstance(node, ast.Call) and node.func.id.upper() in AGGREGATES:
                    for argument in node.args:
                        for reference in ast.walk(argument):
                            if (isinstance(reference, ast.Call) and reference.func.id.upper() == 'FIELD'
                                    and engine.resolve(reference.args[0].value).calculation_kind == 'measure'):
                                raise ValidationError(_('Una agregación requiere una columna. Use la medida directamente entre corchetes.'))
            for name in formula_references(field.formula):
                dependency = engine.resolve(name)
                if dependency.field_type in X2MANY_TYPES:
                    raise ValidationError(_('Use una fuente del modelo relacionado para calcular sobre %s.', dependency.label))
                if field.calculation_kind == 'column' and dependency.calculation_kind == 'measure':
                    raise ValidationError(_('Una columna no puede depender de una medida agregada.'))
                visit(dependency)
            visiting.remove(field.path)
            visited.add(field.path)

        visit(self)

    def _calculated_value(self, records, root_records=None):
        self.ensure_one()
        return FormulaEngine(self.source_id, records if root_records is None else root_records).evaluate(self, records)


class BiCalculationDesigner(models.Model):
    _inherit = 'bi.dashboard'

    def _calculation_context(self, dashboard_id, source_id, values, field_id=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El informe no existe.'))
        dashboard._check_can_edit()
        source = self.env['bi.data.source'].browse(int(source_id)).exists()
        if not source:
            raise ValidationError(_('La fuente no existe.'))
        source.check_access('read')
        self.env[source.model_name].check_access('read')
        existing = self.env['bi.data.source.field'].browse(int(field_id)).exists() if field_id else self.env['bi.data.source.field']
        if existing and (existing.source_id != source or existing.calculation_kind == 'field'):
            raise ValidationError(_('El campo no es un cálculo de esta fuente.'))
        if existing and existing.owner_id != self.env.user and not self.env.user.has_group('odone_bi_dashboard.group_bi_manager'):
            raise ValidationError(_('Solo el autor o un administrador puede modificar este cálculo.'))
        vals = {key: value for key, value in values.items() if key in {'label', 'path', 'formula', 'calculation_kind', 'result_type'}}
        if not isinstance(vals.get('label'), str) or not vals['label'].strip():
            raise ValidationError(_('Escriba un nombre para el cálculo.'))
        if vals.get('calculation_kind') not in {'column', 'measure'}:
            raise ValidationError(_('Seleccione columna calculada o medida.'))
        vals.update({'source_id': source.id, 'field_id': False, 'owner_id': self.env.user.id})
        vals['role'] = 'measure' if vals['calculation_kind'] == 'measure' else 'both' if vals.get('result_type', 'float') in {'float', 'integer'} else 'dimension'
        if existing and vals.get('path') != existing.path:
            raise ValidationError(_('El código no puede cambiar después de crear el cálculo.'))
        candidate = self.env['bi.data.source.field'].new(vals)
        candidate._check_calculated_definition()
        return source, existing, vals, candidate

    @api.model
    def preview_calculated_field(self, dashboard_id, source_id, values, filters=None, field_id=False):
        source, existing, vals, candidate = self._calculation_context(dashboard_id, source_id, values, field_id)
        widget = self.env['bi.dashboard.widget'].new({'data_source_id': source.id, 'domain': '[]', 'dashboard_id': int(dashboard_id)})
        records = self.env[source.model_name].search(widget._query_domain(filters or {}), limit=100001)
        if len(records) > 100000:
            raise ValidationError(_('Filtre el período para calcular hasta 100.000 registros.'))
        engine = FormulaEngine(source, records, [candidate], dashboard=widget.dashboard_id, filters=filters or {})
        if candidate.calculation_kind == 'measure':
            return {'value': engine.evaluate(candidate), 'record_count': len(records), 'samples': []}
        return {
            'record_count': len(records),
            'samples': [{'name': record.display_name, 'value': engine.evaluate(candidate, record)} for record in records[:5]],
        }

    @api.model
    def save_calculated_field(self, dashboard_id, source_id, values, field_id=False):
        source, existing, vals, candidate = self._calculation_context(dashboard_id, source_id, values, field_id)
        # Only calculation metadata is elevated; all data evaluation uses the actual user's ORM.
        if existing:
            existing.sudo().write(vals)
            return existing.id
        return self.env['bi.data.source.field'].sudo().create(vals).id
