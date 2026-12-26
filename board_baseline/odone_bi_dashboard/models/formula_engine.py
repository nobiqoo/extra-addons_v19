"""Bounded expression interpreter for BI calculations; never executes Python code."""
import ast
import json
import math
from collections import defaultdict
from datetime import date, datetime
from functools import lru_cache
from statistics import median

from odoo import fields, models, _
from odoo.exceptions import ValidationError

from .bi_response import SentEmailDates


CONDITIONAL_AGGREGATES = {'SUMIF', 'COUNTIF', 'AVERAGEIF'}
STATISTICAL_AGGREGATES = CONDITIONAL_AGGREGATES | {'MEDIAN', 'WEIGHTEDAVERAGE'}
AGGREGATES = {'SUM', 'AVERAGE', 'MIN', 'MAX', 'COUNT', 'DISTINCTCOUNT', 'COUNTROWS', 'SELECTEDVALUE', 'HASONEVALUE'} | STATISTICAL_AGGREGATES
FUNCTIONS = AGGREGATES | {
    'FIELD', 'DIVIDE', 'IF', 'SWITCH', 'COALESCE', 'ROUND', 'ABS', 'INT',
    'YEAR', 'MONTH', 'DAY', 'DATE', 'TODAY', 'DATEDIFF', 'ISBLANK', 'BLANK',
    'TRUE', 'FALSE', 'AND', 'OR', 'NOT', 'UPPER', 'LOWER', 'TRIM', 'LEN',
    'CONCATENATE', 'CALCULATE', 'TOTAL',
    'REFSUM', 'REFVALUE', 'FIRSTSENTEMAIL',
}
ARITY = {
    **{name: (1, 1) for name in AGGREGATES - {'COUNTROWS', 'SELECTEDVALUE'}},
    **{name: (2, 2) for name in {'SUMIF', 'AVERAGEIF', 'WEIGHTEDAVERAGE'}},
    'COUNTROWS': (0, 0), 'SELECTEDVALUE': (1, 2), 'FIELD': (1, 1), 'DIVIDE': (2, 3),
    'IF': (2, 3), 'SWITCH': (3, 41), 'COALESCE': (1, 20), 'ROUND': (1, 2),
    **{name: (1, 1) for name in {'ABS', 'INT', 'YEAR', 'MONTH', 'DAY', 'ISBLANK', 'NOT', 'UPPER', 'LOWER', 'TRIM', 'LEN', 'TOTAL'}},
    **{name: (0, 0) for name in {'TODAY', 'TRUE', 'FALSE', 'BLANK'}},
    'DATE': (3, 3), 'DATEDIFF': (2, 3), 'AND': (2, 20), 'OR': (2, 20),
    'CONCATENATE': (1, 20), 'CALCULATE': (1, 16),
    'REFSUM': (2, 18), 'REFVALUE': (2, 18), 'FIRSTSENTEMAIL': (3, 3),
}
ELAPSED_UNIT_SECONDS = {'HOUR': 3600, 'MINUTE': 60}
DATEDIFF_UNITS = {'DAY', 'MONTH', 'YEAR'} | set(ELAPSED_UNIT_SECONDS)


@lru_cache(maxsize=256)
def parse_formula(expression):
    if not expression or len(expression) > 3000:
        raise ValidationError(_('Escriba una fórmula de hasta 3.000 caracteres.'))
    chunks, index = [], 0
    while index < len(expression):
        char = expression[index]
        if char in {'"', "'"}:
            quote, value = char, ''
            index += 1
            while index < len(expression):
                if expression[index] == quote:
                    if index + 1 < len(expression) and expression[index + 1] == quote:
                        value += quote
                        index += 2
                        continue
                    break
                value += expression[index]
                index += 1
            else:
                raise ValidationError(_('Hay un texto sin comillas de cierre.'))
            chunks.append(json.dumps(value))
        elif char == '[':
            end = expression.find(']', index + 1)
            if end < 0:
                raise ValidationError(_('Falta cerrar la referencia de campo con ].'))
            name = expression[index + 1:end].strip()
            if not name or len(name) > 200:
                raise ValidationError(_('La referencia de campo no es válida.'))
            chunks.append(f'FIELD({json.dumps(name)})')
            index = end
        elif expression[index:index + 2] in {'&&', '||', '<>'}:
            chunks.append({'&&': ' and ', '||': ' or ', '<>': '!='}[expression[index:index + 2]])
            index += 1
        elif char == '=' and (index == 0 or expression[index - 1] not in '<>!=') and expression[index:index + 2] != '==':
            chunks.append('==')
        elif char == ';':
            chunks.append(',')
        else:
            chunks.append(char)
        index += 1
    try:
        tree = ast.parse(''.join(chunks).strip(), mode='eval')
    except (SyntaxError, ValueError) as error:
        raise ValidationError(_('La sintaxis de la fórmula no es válida. Use [campo] y funciones como SUM, IF o DIVIDE.')) from error
    nodes = list(ast.walk(tree))
    allowed = (
        ast.Expression, ast.Constant, ast.Call, ast.Name, ast.Load, ast.BinOp,
        ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Add, ast.Sub, ast.Mult,
        ast.Div, ast.Mod, ast.BitAnd, ast.USub, ast.UAdd, ast.Not, ast.And,
        ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    )
    if len(nodes) > 256 or any(not isinstance(node, allowed) for node in nodes):
        raise ValidationError(_('La fórmula contiene una operación no admitida o es demasiado compleja.'))
    for node in nodes:
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id.upper() not in FUNCTIONS or node.keywords:
                raise ValidationError(_('La fórmula utiliza una función no admitida.'))
            minimum, maximum = ARITY[node.func.id.upper()]
            if not minimum <= len(node.args) <= maximum:
                raise ValidationError(_('Revise la cantidad de argumentos de %s.', node.func.id))
            if node.func.id.upper() == 'FIELD' and (len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str)):
                raise ValidationError(_('Use referencias fijas de campo entre corchetes.'))
            if node.func.id.upper() in {'REFSUM', 'REFVALUE'}:
                if len(node.args) % 2 or any(not isinstance(arg, ast.Constant) or not isinstance(arg.value, str)
                                           for arg in [node.args[0], node.args[1], *node.args[2::2]]):
                    raise ValidationError(_('Use REFSUM("tabla", "columna", "columna de cruce", valor, ...).'))
        elif isinstance(node, ast.Name) and node.id.upper() not in FUNCTIONS | DATEDIFF_UNITS | {'NONE'}:
            raise ValidationError(_('Nombre no admitido: %s. Use [campo] para los campos.', node.id))
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, str) and len(node.value) > 2000:
                raise ValidationError(_('El texto de la fórmula es demasiado largo.'))
            if isinstance(node.value, (int, float)) and (not math.isfinite(node.value) or abs(node.value) > 1e18):
                raise ValidationError(_('La constante numérica está fuera del rango permitido.'))
    return tree.body


def formula_references(expression):
    return [node.args[0].value for node in ast.walk(parse_formula(expression)) if isinstance(node, ast.Call) and node.func.id.upper() == 'FIELD']


def formula_uses_sent_email(expression):
    return any(isinstance(node, ast.Call) and node.func.id.upper() == 'FIRSTSENTEMAIL'
               for node in ast.walk(parse_formula(expression)))


class FormulaEngine:
    def __init__(self, source, root_records, extra_fields=(), dashboard=None, filters=None):
        self.source = source
        self.root = root_records
        self.steps = 0
        extra_fields = list(extra_fields)
        extra_paths = {field.path for field in extra_fields}
        self._fields_by_path = defaultdict(list)
        self._fields_by_label = defaultdict(list)
        for field in [field for field in source.field_ids if field.path not in extra_paths] + extra_fields:
            self._fields_by_path[(field.path or '').casefold()].append(field)
            self._fields_by_label[(field.label or '').casefold()].append(field)
        self.cache = {}
        self.stack = set()
        self.dashboard = dashboard
        self.filters = filters or {}

    def resolve(self, name):
        key = name.casefold()
        matches = self._fields_by_path.get(key) or self._fields_by_label.get(key) or []
        if len(matches) != 1:
            raise ValidationError(_('El campo [%s] no existe en esta fuente o su nombre es ambiguo.', name))
        return matches[0]

    def evaluate(self, data_field, records=None):
        records = self.root if records is None else records
        key = (data_field.path, tuple(records.ids))
        if key in self.cache:
            return self.cache[key]
        if key in self.stack or len(self.stack) > 24:
            raise ValidationError(_('La fórmula contiene referencias circulares.'))
        self.stack.add(key)
        try:
            result = self.eval(parse_formula(data_field.formula), records, records if data_field.calculation_kind == 'column' else None)
            if result is not None:
                kind = data_field.result_type
                if kind in {'float', 'integer'}:
                    if not isinstance(result, (int, float)) or not math.isfinite(result):
                        raise ValidationError(_('El resultado del cálculo %s debe ser numérico.', data_field.label))
                    result = int(result) if kind == 'integer' else float(result)
                elif kind == 'char':
                    result = str(result)[:2000]
                elif kind == 'boolean':
                    result = bool(result)
                elif kind == 'date':
                    if data_field.calculation_kind == 'measure' and isinstance(result, datetime):
                        result = fields.Datetime.context_timestamp(self.source, result)
                    result = fields.Date.to_date(result)
            self.cache[key] = result
            return result
        except (TypeError, ValueError, ArithmeticError, OverflowError) as error:
            raise ValidationError(_('No se pudo calcular %s. Revise los tipos de datos y las divisiones.', data_field.label)) from error
        finally:
            self.stack.discard(key)

    def field_value(self, data_field, records, row):
        if data_field.calculation_kind == 'measure':
            return self.evaluate(data_field, records)
        if row is not None:
            if data_field.calculation_kind == 'column':
                return self.evaluate(data_field, row)
            if data_field.reference_key:
                value = data_field._reference_value(row)
                return value.id if isinstance(value, models.BaseModel) else value
            value = row
            for part in data_field.path.split('.'):
                if isinstance(value, models.BaseModel) and not value:
                    return None
                value = value[part]
            return value.id if isinstance(value, models.BaseModel) else value
        values = [self.field_value(data_field, records, record) for record in records]
        distinct = list(dict.fromkeys(values))
        if len(distinct) > 1:
            raise ValidationError(_('Use SUM, AVERAGE o SELECTEDVALUE para leer [%s] dentro de una medida.', data_field.path))
        return distinct[0] if distinct else None

    @staticmethod
    def _numeric_observation(value, name):
        if value is None or value is False or value == '':
            return None
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValidationError(_('%s requiere observaciones numéricas.', name))
        return value

    def _statistic(self, name, args, records):
        def observe(node, record):
            return self._numeric_observation(self.eval(node, records, record), name)

        if name == 'WEIGHTEDAVERAGE':
            pairs = []
            for record in records:
                value = observe(args[0], record)
                if value is None:
                    continue
                weight = observe(args[1], record)
                if weight is not None:
                    pairs.append((value, weight))
            total_weight = math.fsum(weight for _value, weight in pairs)
            return math.fsum(value * weight for value, weight in pairs) / total_weight if total_weight else None

        rows = records
        if name in CONDITIONAL_AGGREGATES:
            rows = (record for record in records if self.eval(args[-1], records, record))
        if name == 'COUNTIF':
            return sum(1 for record in rows)
        values = [value for record in rows if (value := observe(args[0], record)) is not None]
        if name == 'SUMIF':
            return sum(values)
        if not values:
            return None
        return median(values) if name == 'MEDIAN' else math.fsum(values) / len(values)

    @staticmethod
    def _extreme(name, values):
        present = [value for value in values if value is not None and value is not False and value != '']
        if not present:
            return None
        select = min if name == 'MIN' else max
        if any(isinstance(value, date) for value in present):
            if not all(isinstance(value, date) for value in present):
                raise ValidationError(_('%s no puede comparar fechas con otros tipos de valor.', name))
            # Retain the actual value. A Datetime must keep its time component for
            # later calculations. A Date compares at the start of its day.
            return select(present, key=fields.Datetime.to_datetime)
        return select(present)

    def eval(self, node, records, row=None):
        self.steps += 1
        if self.steps > 5_000_000:
            raise ValidationError(_('La fórmula necesita demasiados cálculos. Reduzca el período o simplifique la expresión.'))
        ev = lambda child: self.eval(child, records, row)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id.upper() in DATEDIFF_UNITS:
                return node.id.upper()
            if node.id in {'True', 'False', 'None'}:
                return {'True': True, 'False': False, 'None': None}[node.id]
            raise ValidationError(_('Nombre no admitido: %s. Use [campo] para los campos.', node.id))
        if isinstance(node, ast.BinOp):
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.BitAnd):
                return (str(left if left is not None else '') + str(right if right is not None else ''))[:2000]
            left, right = left if left is not None else 0, right if right is not None else 0
            if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
                raise ValidationError(_('Las operaciones aritméticas requieren números. Use & para concatenar texto.'))
            if isinstance(node.op, ast.Add): return left + right
            if isinstance(node.op, ast.Sub): return left - right
            if isinstance(node.op, ast.Mult): return left * right
            if isinstance(node.op, ast.Div): return left / right
            if isinstance(node.op, ast.Mod): return left % right
        if isinstance(node, ast.UnaryOp):
            value = ev(node.operand)
            if isinstance(node.op, ast.Not): return not value
            return -value if isinstance(node.op, ast.USub) else +value
        if isinstance(node, ast.BoolOp):
            return all(ev(value) for value in node.values) if isinstance(node.op, ast.And) else any(ev(value) for value in node.values)
        if isinstance(node, ast.Compare):
            left = ev(node.left)
            for operator, comparator in zip(node.ops, node.comparators):
                right = ev(comparator)
                if isinstance(operator, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) and (
                    left is None or left is False or left == '' or right is None or right is False or right == ''
                ):
                    return False
                result = {
                    ast.Eq: lambda: left == right, ast.NotEq: lambda: left != right,
                    ast.Lt: lambda: left < right, ast.LtE: lambda: left <= right,
                    ast.Gt: lambda: left > right, ast.GtE: lambda: left >= right,
                }[type(operator)]()
                if not result: return False
                left = right
            return True
        if not isinstance(node, ast.Call):
            raise ValidationError(_('Operación no admitida.'))
        name, args = node.func.id.upper(), node.args
        if name == 'FIELD': return self.field_value(self.resolve(args[0].value), records, row)
        if name == 'FIRSTSENTEMAIL':
            if row is None or row._name != self.source.model_name:
                raise ValidationError(_('FIRSTSENTEMAIL requiere una fila. Use una columna o una agregación.'))
            recipient, author, since = (ev(arg) for arg in args)
            if not recipient or not author or not since:
                return None
            if any(type(partner) is not int or partner < 1 for partner in (recipient, author)):
                raise ValidationError(_('FIRSTSENTEMAIL necesita un contacto destinatario y un contacto autor.'))
            key = ('sent_email_dates',)
            if key not in self.cache:
                self.cache[key] = SentEmailDates(self.source, self.root)
            return self.cache[key].first(row.id, recipient, author, fields.Datetime.to_datetime(since))
        if name in {'REFSUM', 'REFVALUE'}:
            if not self.dashboard:
                raise ValidationError(_('Evalúe la referencia desde un tablero para identificar su tabla manual.'))
            self.dashboard.check_access('read')
            table = self.dashboard.reference_table_ids.filtered(lambda table: table.code == args[0].value)
            if not table:
                raise ValidationError(_('La tabla manual «%s» no está disponible en este tablero.', args[0].value))

            def column(key):
                matches = [col for col in table.columns if col['key'] == key or col['label'] == key]
                if len(matches) != 1:
                    raise ValidationError(_('La columna «%s» no existe o es ambigua en la tabla manual.', key))
                return matches[0]

            result_column = column(args[1].value)
            if name == 'REFSUM' and result_column['type'] not in {'float', 'integer'}:
                raise ValidationError(_('REFSUM necesita una columna numérica.'))
            widget = self.source.env['bi.dashboard.widget'].new({'dashboard_id': self.dashboard.id,
                'data_source_id': table.source_id.id, 'widget_type': 'kpi', 'aggregation': 'count', 'domain': '[]'})
            domain = widget._query_domain(self.filters)
            from odoo.fields import Domain
            for index in range(2, len(args), 2):
                match_column, value = column(args[index].value), ev(args[index + 1])
                if isinstance(value, models.BaseModel):
                    value = value.id or False
                if isinstance(value, date):
                    value = fields.Date.to_string(value)
                domain &= Domain('values.' + match_column['key'], '=', value if value is not None else False)
            cache_key = ('reference', name, table.id, result_column['key'], repr(list(domain)))
            if cache_key not in self.cache:
                matching = self.source.env['bi.reference.row'].search(domain, limit=2001)
                if len(matching) > 2000:
                    raise ValidationError(_('La referencia supera el máximo de 2.000 filas.'))
                if name == 'REFVALUE' and len(matching) > 1:
                    raise ValidationError(_('REFVALUE encontró varias filas. Agregue criterios o utilice REFSUM.'))
                values = [record._raw_values().get(result_column['key']) for record in matching]
                self.cache[cache_key] = sum(value or 0 for value in values) if name == 'REFSUM' else values[0] if values else None
            return self.cache[cache_key]
        if name == 'IF':
            return ev(args[1]) if ev(args[0]) else ev(args[2]) if len(args) > 2 else None
        if name == 'CALCULATE':
            selected = records.filtered(lambda record: all(self.eval(predicate, records, record) for predicate in args[1:]))
            return self.eval(args[0], selected)
        if name == 'TOTAL': return self.eval(args[0], self.root)
        if name == 'SWITCH':
            value = ev(args[0])
            for index in range(1, len(args) - 1, 2):
                if value == ev(args[index]): return ev(args[index + 1])
            return ev(args[-1]) if len(args) % 2 == 0 else None
        if name == 'COALESCE':
            return next((value for value in (ev(arg) for arg in args) if value is not None), None)
        if name in STATISTICAL_AGGREGATES:
            return self._statistic(name, args, records)
        if name in AGGREGATES:
            if name == 'COUNTROWS': return len(records)
            values = [self.eval(args[0], records, record) for record in records]
            if name in {'MIN', 'MAX'}:
                return self._extreme(name, values)
            present = [value for value in values if value is not None and value is not False]
            if name == 'COUNT': return len(present)
            if name == 'DISTINCTCOUNT': return len(set(values))
            if name == 'HASONEVALUE': return len(set(values)) == 1
            if name == 'SELECTEDVALUE': return values[0] if values and len(set(values)) == 1 else ev(args[1]) if len(args) > 1 else None
            if not present: return 0 if name == 'SUM' else None
            if name == 'SUM': return sum(present)
            if name == 'AVERAGE': return sum(present) / len(present)
        values = [ev(arg) for arg in args]
        if name == 'DIVIDE': return values[0] / values[1] if values[1] else values[2] if len(values) > 2 else None
        if name == 'ROUND': return round(values[0], int(values[1]) if len(values) > 1 else 0)
        if name == 'ABS': return abs(values[0])
        if name == 'INT': return int(values[0])
        if name == 'TRUE': return True
        if name == 'FALSE': return False
        if name == 'BLANK': return None
        if name == 'ISBLANK': return values[0] is None or values[0] is False or values[0] == ''
        if name == 'AND': return all(values)
        if name == 'OR': return any(values)
        if name == 'NOT': return not values[0]
        if name == 'UPPER': return str(values[0] or '').upper()
        if name == 'LOWER': return str(values[0] or '').lower()
        if name == 'TRIM': return str(values[0] or '').strip()
        if name == 'LEN': return len(str(values[0] or ''))
        if name == 'CONCATENATE': return ''.join(str(value) for value in values if value is not None)[:2000]
        if name == 'TODAY': return fields.Date.context_today(self.source)
        if name == 'DATE': return date(int(values[0]), int(values[1]), int(values[2]))
        if name in {'YEAR', 'MONTH', 'DAY'}:
            value = fields.Date.to_date(values[0]) if values[0] else None
            return getattr(value, name.lower()) if value else None
        if name == 'DATEDIFF':
            unit = str(values[2]).strip().upper() if len(values) > 2 else 'DAY'
            if unit in ELAPSED_UNIT_SECONDS:
                start, end = (fields.Datetime.to_datetime(value) for value in values[:2])
                return (end - start).total_seconds() / ELAPSED_UNIT_SECONDS[unit] if start and end else None
            start, end = fields.Date.to_date(values[0]), fields.Date.to_date(values[1])
            if not start or not end: return None
            if unit == 'YEAR': return end.year - start.year
            if unit == 'MONTH': return (end.year - start.year) * 12 + end.month - start.month
            return (end - start).days
        raise ValidationError(_('Función no admitida: %s', name))
