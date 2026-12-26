"""Compare formulas structurally and rewrite references without touching literals."""
import ast
from copy import deepcopy
import re

from odoo.addons.odone_bi_dashboard.models.formula_engine import parse_formula


def formula_signature(formula):
    tree = deepcopy(parse_formula(formula))
    # Function/period names are case insensitive; quoted values and field paths are not.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            node.id = node.id.upper()
    return ast.dump(tree, include_attributes=False)


def _quoted_end(text, start):
    quote, index, value = text[start], start + 1, ''
    while index < len(text):
        if text[index] == quote:
            if index + 1 < len(text) and text[index + 1] == quote:
                value += quote
                index += 2
                continue
            return index + 1, value
        value += text[index]
        index += 1
    return len(text), value  # Syntax is checked by parse_formula before this helper.


def rewrite_references(formula, mapping):
    if not any(source != target for source, target in mapping.items()):
        return formula
    result, index = [], 0
    while index < len(formula):
        char = formula[index]
        if char in {'"', "'"}:
            end, _value = _quoted_end(formula, index)
            result.append(formula[index:end])
            index = end
        elif char == '[':
            end = formula.index(']', index + 1)
            path = formula[index + 1:end].strip()
            result.append('[' + mapping[path] + ']' if path in mapping else formula[index:end + 1])
            index = end + 1
        else:
            # FIELD("path") is also valid in the native engine. Preserve other quoted text.
            call = re.match(r'FIELD\s*\(\s*([\'"])', formula[index:], re.IGNORECASE) if (
                not index or not (formula[index - 1].isalnum() or formula[index - 1] == '_')) else None
            if call:
                end, path = _quoted_end(formula, index + call.end() - 1)
                closing = re.match(r'\s*\)', formula[end:])
                if closing and path in mapping:
                    result.append('[' + mapping[path] + ']')
                    index = end + closing.end()
                    continue
            result.append(char)
            index += 1
    return ''.join(result)
