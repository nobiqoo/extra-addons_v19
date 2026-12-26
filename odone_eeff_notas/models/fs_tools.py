# -*- coding: utf-8 -*-
"""Pure helpers of the financial statements engine: formulas, prefixes and number format."""
import ast
import re
import unicodedata

from odoo.tools import float_round
from odoo.tools.safe_eval import safe_eval

SECTION_SIGN = {
    'asset': 1,
    'expense': 1,
    'cost': 1,
    'liability': -1,
    'equity': -1,
    'income': -1,
}
RESULT_SECTIONS = ('income', 'expense', 'cost')
FORMULA_FUNCTIONS = {'abs': abs, 'min': min, 'max': max, 'round': round}
PREV_SUFFIX = '_prev'
CODE_PATTERN = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
VARIABLE_PATTERN = re.compile(r'\{(\w+)\}')
FORMULA_TRANSLATION = str.maketrans({'×': '*', '÷': '/', '−': '-', '–': '-'})


class FormulaError(Exception):
    pass


def normalize_formula(expression):
    return (expression or '').translate(FORMULA_TRANSLATION).strip()


def formula_names(expression):
    """Line codes used by a formula, as written (with the _prev suffix). Raise FormulaError."""
    expression = normalize_formula(expression)
    if not expression:
        return set()
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError as e:
        raise FormulaError(str(e.msg)) from e
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in FORMULA_FUNCTIONS:
            if node.id.startswith('_'):
                raise FormulaError("Nombre no permitido: %s" % node.id)
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            raise FormulaError("No se permiten atributos en las fórmulas")
    return names


def split_name(name):
    """('ESF_CXC', True) for ESF_CXC_prev."""
    if name.endswith(PREV_SUFFIX):
        return name[:-len(PREV_SUFFIX)], True
    return name, False


def eval_formula(expression, values):
    """Evaluate with safe_eval. ``values`` maps every name of the formula to a number."""
    context = dict(FORMULA_FUNCTIONS)
    context.update(values)
    try:
        return float(safe_eval(normalize_formula(expression), context))
    except ZeroDivisionError:
        return 0.0


def parse_prefixes(spec):
    """'1105, 1110, -111099' -> (['1105', '1110'], ['111099'])."""
    include, exclude = [], []
    for token in re.split(r'[,;\s]+', spec or ''):
        token = token.strip()
        if not token:
            continue
        if token.startswith('-'):
            exclude.append(token[1:].strip())
        else:
            include.append(token.lstrip('+').strip())
    return include, exclude


def match_prefixes(code, include, exclude):
    return any(code.startswith(p) for p in include) and not any(code.startswith(p) for p in exclude)


def longest_prefix(code, by_prefix):
    """The value of ``by_prefix`` (dict prefix -> value) whose key is the longest prefix of code."""
    for length in range(len(code), 0, -1):
        value = by_prefix.get(code[:length])
        if value is not None:
            return value
    return None


def round_amount(value, scale=1):
    if value is None:
        return None
    return float_round(value / (scale or 1), precision_digits=0)


def format_amount(value, scale=1):
    """Thousands with dot, no decimals, negatives in parentheses and zero as '-'."""
    if value is None:
        return ''
    value = round_amount(value, scale)
    if not value:
        return '-'
    text = '{:,.0f}'.format(abs(value)).replace(',', '.')
    return '(%s)' % text if value < 0 else text


def format_number(value, digits=0):
    """Signed number with dot for thousands and comma for decimals: -1.234,5."""
    return '{:,.{digits}f}'.format(value, digits=digits).replace(',', 'X').replace('.', ',').replace('X', '.')


def format_percent(value):
    if value is None:
        return ''
    text = '%s%%' % format_number(abs(value), 1)
    return '(%s)' % text if value < 0 else text


def variation(current, previous):
    """(difference, percentage) between two periods; the percentage is None when previous is zero."""
    if current is None or previous is None:
        return None, None
    difference = current - previous
    percent = difference / abs(previous) * 100 if previous else None
    return difference, percent


def render_variables(text, values):
    """Replace {variable} keeping the unknown ones as written."""
    if not text:
        return text
    return VARIABLE_PATTERN.sub(lambda m: str(values.get(m.group(1), m.group(0))), str(text))


def normalize_header(value):
    """Lowercase ASCII text used to recognize Excel headers."""
    text = unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def clean_code(value):
    """Account code from an Excel cell: 110505.0 -> '110505'."""
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r'[\s.\-]', '', str(value).strip())


def to_number(value):
    if value in (None, ''):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace('$', '').replace(' ', '')
    negative = text.startswith('(') and text.endswith(')')
    text = text.strip('()')
    if text.count(',') and text.count('.'):
        # 1.234.567,89 or 1,234,567.89: the last separator is the decimal one
        if text.rfind(',') > text.rfind('.'):
            text = text.replace('.', '').replace(',', '.')
        else:
            text = text.replace(',', '')
    elif text.count(',') == 1 and len(text.split(',')[1]) != 3:
        text = text.replace(',', '.')
    elif text.count('.') > 1:
        text = text.replace('.', '')
    else:
        text = text.replace(',', '')
    try:
        number = float(text)
    except ValueError:
        return 0.0
    return -number if negative else number
