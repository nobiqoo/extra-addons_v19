# -*- coding: utf-8 -*-
"""Compara la especificación de un formato (lo que dice la norma) contra la
configuración vigente (lo que tiene Odoo) y devuelve la lista de cambios.

La IA solo extrae la especificación; este cálculo es determinístico, así que
la misma norma contra la misma configuración siempre da los mismos cambios.

Forma de los dicts (spec y config):
{
    'code': '1001', 'name': '...', 'version': '10',
    'threshold_amount': 100000.0, 'threshold_unit': 'cop' | 'uvt',
    'concepts': [{'code', 'name', 'article', 'quote', 'replaces', 'action'}],
    'columns': [{'name', 'col_type', 'size', 'required', 'article', 'action'}],
    'rules': [{'description', 'article', 'quote'}],
    'concepts_complete': True | False,
    'columns_complete': True | False,
}
action: 'keep' (vigente) o 'remove' (la norma lo elimina expresamente).
Solo se infiere que un concepto o columna se eliminó cuando la norma trae la lista completa
(concepts_complete / columns_complete); si es una modificación parcial, solo cuentan las
eliminaciones expresas.
config puede ser None (el formato no existe en Odoo).
"""

import re
import unicodedata

CHANGE_TYPES = [
    ('format_new', 'Formato nuevo'),
    ('version', 'Versión del formato'),
    ('threshold', 'Tope de cuantías menores'),
    ('concept_new', 'Concepto nuevo'),
    ('concept_removed', 'Concepto eliminado'),
    ('concept_renumbered', 'Concepto renumerado'),
    ('concept_modified', 'Concepto modificado'),
    ('column_new', 'Columna nueva'),
    ('column_removed', 'Columna eliminada'),
    ('column_modified', 'Columna modificada'),
    ('rule', 'Regla o excepción'),
]


def norm(text):
    """Texto comparable: sin tildes, minúsculas, sin signos ni dobles espacios."""
    text = unicodedata.normalize('NFKD', str(text or ''))
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r'[^a-z0-9ñ]+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def _words(text):
    stop = {'de', 'del', 'la', 'el', 'los', 'las', 'y', 'o', 'en', 'a', 'por', 'para', 'con', 'al', 'que'}
    return {w for w in norm(text).split() if w not in stop}


def similarity(a, b):
    """0 a 1. Cero si una frase niega ("no deducible") y la otra no."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 1.0 if norm(a) == norm(b) else 0.0
    if ('no' in wa) != ('no' in wb):
        return 0.0
    inter = len(wa & wb)
    if inter / max(len(wa), len(wb)) < 0.5:
        return 0.0
    return inter / min(len(wa), len(wb))


def similar(a, b):
    """Igualdad tolerante: mismas palabras significativas (ignora conectores y complementos como
    "del informado"), sin confundir "deducible" con "no deducible"."""
    return norm(a) == norm(b) or similarity(a, b) >= 0.8


def _change(ctype, spec, **vals):
    vals.setdefault('format_code', spec.get('code'))
    vals.setdefault('article', '')
    vals.setdefault('quote', '')
    vals['change_type'] = ctype
    return vals


def diff(spec, config):
    changes = []
    if not config:
        changes.append(_change(
            'format_new', spec, target=spec.get('code'), new_value=spec.get('name') or '',
            article=spec.get('article') or '', quote=spec.get('quote') or '',
            summary='Formato %s nuevo: %s conceptos y %s columnas' % (
                spec.get('code'), len(spec.get('concepts') or []), len(spec.get('columns') or []))))
        return changes

    # Versión
    if spec.get('version') and str(spec['version']).strip() != str(config.get('version') or '').strip():
        changes.append(_change(
            'version', spec, target=spec['code'], old_value=config.get('version') or '',
            new_value=str(spec['version']), article=spec.get('article') or '',
            summary='Versión %s → %s' % (config.get('version') or '(sin versión)', spec['version'])))

    # Tope
    s_amount = float(spec.get('threshold_amount') or 0.0)
    s_unit = spec.get('threshold_unit') or 'cop'
    c_amount = float(config.get('threshold_amount') or 0.0)
    c_unit = config.get('threshold_unit') or 'cop'
    if spec.get('threshold_amount') is not None and (round(s_amount, 2) != round(c_amount, 2) or s_unit != c_unit):
        unit_label = {'cop': 'pesos', 'uvt': 'UVT'}
        changes.append(_change(
            'threshold', spec, target=spec['code'],
            old_value='%s %s' % (c_amount, unit_label.get(c_unit, c_unit)),
            new_value='%s %s' % (s_amount, unit_label.get(s_unit, s_unit)),
            article=spec.get('threshold_article') or spec.get('article') or '',
            quote=spec.get('threshold_quote') or '',
            payload={'threshold_amount': s_amount, 'threshold_unit': s_unit},
            summary='Tope de cuantías menores: %s %s → %s %s' % (
                c_amount, unit_label.get(c_unit), s_amount, unit_label.get(s_unit))))

    # Conceptos
    c_concepts = {str(c['code']).strip(): c for c in config.get('concepts') or []}
    s_all = [c for c in spec.get('concepts') or [] if str(c.get('code') or '').strip()]
    removed = {str(c['code']).strip(): c for c in s_all if c.get('action') == 'remove'}
    s_concepts = {str(c['code']).strip(): c for c in s_all if c.get('action') != 'remove'}
    complete = spec.get('concepts_complete', True)
    renumbered_old = set()
    for code, concept in removed.items():
        if code in c_concepts:
            renumbered_old.add(code)
            changes.append(_change(
                'concept_removed', spec, target=code, old_value=c_concepts[code].get('name') or '',
                article=concept.get('article') or '', quote=concept.get('quote') or '',
                summary='La norma elimina el concepto %s: %s' % (code, c_concepts[code].get('name') or '')))
    for code, concept in s_concepts.items():
        old_code = str(concept.get('replaces') or '').strip()
        if code not in c_concepts and old_code and old_code in c_concepts:
            renumbered_old.add(old_code)
            changes.append(_change(
                'concept_renumbered', spec, target=code, old_value=old_code, new_value=code,
                article=concept.get('article') or '', quote=concept.get('quote') or '',
                payload={'old_code': old_code, 'name': concept.get('name')},
                summary='Concepto %s pasa a %s (%s): se proponen las mismas cuentas' % (
                    old_code, code, concept.get('name') or '')))
        elif code not in c_concepts:
            changes.append(_change(
                'concept_new', spec, target=code, new_value=concept.get('name') or '',
                article=concept.get('article') or '', quote=concept.get('quote') or '',
                payload={'name': concept.get('name')},
                summary='Concepto nuevo %s: %s' % (code, concept.get('name') or '')))
        elif concept.get('name') and not similar(concept['name'], c_concepts[code].get('name')):
            changes.append(_change(
                'concept_modified', spec, target=code, old_value=c_concepts[code].get('name') or '',
                new_value=concept['name'], article=concept.get('article') or '',
                quote=concept.get('quote') or '', payload={'name': concept['name']},
                summary='Concepto %s cambia de descripción' % code))
    if s_concepts and complete:  # solo con la lista completa se infiere eliminación
        for code, concept in c_concepts.items():
            if code not in s_concepts and code not in renumbered_old:
                changes.append(_change(
                    'concept_removed', spec, target=code, old_value=concept.get('name') or '',
                    article=spec.get('article') or '',
                    summary='Concepto %s ya no aparece en la norma: %s' % (code, concept.get('name') or '')))

    # Columnas (se comparan por nombre normalizado y, si no, por posición)
    c_columns = list(config.get('columns') or [])
    s_columns = [c for c in spec.get('columns') or [] if c.get('action') != 'remove']
    used = set()
    for col in [c for c in spec.get('columns') or [] if c.get('action') == 'remove']:
        match = next((i for i, c in enumerate(c_columns) if i not in used and similar(c.get('name'), col.get('name'))), None)
        if match is not None:
            used.add(match)
            changes.append(_change(
                'column_removed', spec, target=c_columns[match].get('name'), old_value=c_columns[match].get('name'),
                article=col.get('article') or '', quote=col.get('quote') or '',
                summary='La norma elimina la columna %s' % c_columns[match].get('name')))
    # Sin columnas en Odoo (ni en la consulta) no hay contra qué comparar
    if s_columns and c_columns:
        for pos, col in enumerate(s_columns):
            match = next((i for i, c in enumerate(c_columns)
                          if i not in used and similar(c.get('name'), col.get('name'))), None)
            if match is None:
                changes.append(_change(
                    'column_new', spec, target=col.get('name'), new_value=col.get('name'),
                    article=col.get('article') or '', quote=col.get('quote') or '',
                    payload=dict(col, position=pos + 1),
                    summary='Columna nueva: %s' % col.get('name')))
                continue
            used.add(match)
            current = c_columns[match]
            diffs = []
            for key, label in (('col_type', 'tipo'), ('size', 'longitud'), ('required', 'obligatoria')):
                if col.get(key) in (None, '') or key not in col:
                    continue
                if (col.get(key) or False) != (current.get(key) or False):
                    diffs.append('%s %s → %s' % (label, current.get(key), col.get(key)))
            if diffs:
                changes.append(_change(
                    'column_modified', spec, target=current.get('name'), old_value=current.get('name'),
                    new_value=col.get('name'), article=col.get('article') or '',
                    payload=dict(col), summary='Columna %s: %s' % (current.get('name'), ', '.join(diffs))))
        for i, col in enumerate(c_columns):
            if i not in used and spec.get('columns_complete', True):
                changes.append(_change(
                    'column_removed', spec, target=col.get('name'), old_value=col.get('name'),
                    article=spec.get('article') or '',
                    summary='La columna %s ya no aparece en la norma' % col.get('name')))

    # Reglas y excepciones (las que no estén ya registradas)
    known = [norm(r) for r in config.get('rules') or []]
    for rule in spec.get('rules') or []:
        desc = rule.get('description') or ''
        if desc and not any(similar(desc, k) for k in known):
            changes.append(_change(
                'rule', spec, target=spec['code'], new_value=desc, article=rule.get('article') or '',
                quote=rule.get('quote') or '', payload={'description': desc},
                summary='Regla: %s' % desc))
    return changes
