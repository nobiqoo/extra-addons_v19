"""Arrange proposed visuals on the report canvas without overlapping them."""
from itertools import groupby
import math

from odoo import _
from odoo.exceptions import ValidationError


WIDTH, MAX_Y, GAP = 1200, 20000, 16
TABLE_TYPES = {'table', 'financial_statement', 'measure_matrix'}
VISUAL_ORDER = {'filter': 0, 'kpi': 1, **dict.fromkeys(TABLE_TYPES, 3)}


def _luminance(color):
    channels = (int(color[start:start + 2], 16) / 255 for start in (1, 3, 5))
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(color, background):
    high, low = sorted((_luminance(color), background), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable_visual_colors(values):
    """Keep usable proposed colors and recover labels and data on low-contrast cards."""
    background = _luminance(values['background_color'])
    fallback = max(('#000000', '#ffffff'), key=lambda color: _contrast(color, background))
    text_color = values['text_color']
    if _contrast(text_color, background) < 4.5:
        text_color = fallback
    accent = values['color']
    minimum = 4.5 if values['widget_type'] == 'kpi' else 3
    if _contrast(accent, background) < minimum:
        accent = next(color for color in ('#075fc2', '#77b8ff', fallback)
                      if _contrast(color, background) >= minimum)
    return {'text_color': text_color, 'color': accent}


def fit_layout(kind, layout):
    if not isinstance(layout, dict) or set(layout) != {'x', 'y', 'width', 'height'}:
        return layout
    # Geometry is cosmetic; malformed types and unreasonable values still go through schema validation.
    if not all(type(value) in {int, float} and abs(value) <= 1000000 and math.isfinite(value) for value in layout.values()):
        return layout
    values = {key: round(value) for key, value in layout.items()}
    min_width, min_height = (120, 80) if kind == 'kpi' else (180, 120)
    x = min(max(0, values['x']), WIDTH - min_width)
    return {'x': x, 'y': min(MAX_Y, max(0, values['y'])),
            'width': min(WIDTH - x, max(min_width, values['width'])),
            'height': min(1600, max(min_height, values['height']))}


def overlaps(left, right):
    return (left['x'] < right['x'] + right['width'] and right['x'] < left['x'] + left['width']
            and left['y'] < right['y'] + right['height'] and right['y'] < left['y'] + left['height'])


def _free_position(layout, occupied):
    for start in dict.fromkeys((layout['y'], 0)):
        candidate = {**layout, 'y': start}
        while candidate['y'] <= MAX_Y:
            covered = [other for other in occupied if overlaps(candidate, other)]
            if not covered:
                return candidate
            candidate['y'] = max(other['y'] + other['height'] + GAP for other in covered)
    raise ValidationError(_('No queda espacio para estas visuales en la hoja. Cree otra hoja para continuar el informe.'))


def _automatic_size(visual, sizes):
    kind = visual['type']
    span = int(visual['span'])
    if kind == 'filter':
        return span, {'dropdown': 128, 'list': 224}.get(visual.get('filter_style'), 176)
    if kind == 'kpi':
        return span, sizes.get('kpi_height', 140)
    if kind in TABLE_TYPES:
        columns = len(visual.get('table_columns', []))
        if kind != 'table' or visual.get('finance_metric') == 'ar_detail' or columns >= 5:
            span = 12
        default = 480 if kind == 'table' else 560
        return max(span, 6), sizes.get('table_height', default)
    height = sizes.get('chart_height', 320)
    if visual.get('finance_compare') == 'two_cutoffs':
        return max(span, 8), max(height, 420)
    if visual.get('finance_metric') == 'ar_aging' and kind in {'pie', 'doughnut'}:
        return max(span, 6), max(height, 480)
    if kind == 'world_map':
        return max(span, 8), max(height, 400)
    if kind == 'horizontal_bar':
        categories = visual.get('limit') or 12
        height = max(height, min(500, 90 + 26 * categories))
    return max(span, 4), height


def _automatic_rows(visuals, result, sizes):
    # Group controls, summary, charts and detail. Each band's original order is stable.
    pending = [(index, visual) for index, visual in enumerate(visuals) if result[index] is None]

    def priority(item):
        return VISUAL_ORDER.get(item[1]['type'], 2)

    for _, band in groupby(sorted(pending, key=priority), key=priority):
        row, columns = [], 0
        for index, visual in band:
            span, height = _automatic_size(visual, sizes)
            if columns + span > 12:
                yield row
                row, columns = [], 0
            row.append((index, span, height))
            columns += span
        if row:
            yield row


def arrange_layouts(visuals, existing, sizes=None):
    updated = {visual['id'] for visual in visuals if visual.get('id')}
    occupied = [dict(layout) for ident, layout in existing.items() if ident not in updated]
    result = [None] * len(visuals)

    # Keep unchanged widgets and unchanged placements exactly where the user left them.
    for index, visual in enumerate(visuals):
        if visual.get('id') and not visual.get('layout'):
            result[index] = dict(existing[visual['id']])
            occupied.append(result[index])
    for index, visual in enumerate(visuals):
        if visual.get('id') and visual.get('layout'):
            result[index] = _free_position(fit_layout(visual['type'], visual['layout']), occupied)
            occupied.append(result[index])

    base_y = max((layout['y'] + layout['height'] + GAP for layout in occupied), default=0)
    for index, visual in enumerate(visuals):
        if not visual.get('id') and visual.get('layout'):
            layout = fit_layout(visual['type'], visual['layout'])
            result[index] = _free_position({**layout, 'y': base_y + layout['y']}, occupied)
            occupied.append(result[index])

    y = max((layout['y'] + layout['height'] + GAP for layout in occupied), default=GAP)
    grid_width = WIDTH - GAP
    for row in _automatic_rows(visuals, result, sizes or {}):
        height = max(height for _, _, height in row)
        columns = sum(span for _, span, _ in row)
        # Find room for the row as a whole to preserve alignment near occupied space.
        row_box = _free_position({'x': GAP, 'y': y, 'width': grid_width * columns // 12 - GAP,
                                  'height': height}, occupied)
        column = 0
        for index, span, _ in row:
            start = grid_width * column // 12
            column += span
            placement = {'x': GAP + start, 'y': row_box['y'],
                         'width': grid_width * column // 12 - start - GAP, 'height': height}
            result[index] = placement
            occupied.append(placement)
        y = row_box['y'] + height + GAP
    return result
