# -*- coding: utf-8 -*-
import re

from odoo import _, fields, models
from odoo.exceptions import UserError

from ..models.fs_template import SECTIONS
from ..models.fs_tools import clean_code, normalize_header
from .fs_excel import find_sheet, load_workbook, read_table

HOMO_COLUMNS = {
    'code': ['codigo', 'cuenta', 'codigo cuenta', 'prefijo', 'code'],
    'name': ['nombre', 'nombre cuenta', 'descripcion', 'name'],
    'category': ['rubro'],
    'classification': ['clasificacion', 'clasificacion niif'],
    'note': ['nota', 'no nota', 'numero nota'],
    'detail': ['detalle'],
    'order': ['orden', 'orden detalle', 'orden del detalle'],
    'section': ['seccion', 'naturaleza'],
}
NOTE_COLUMNS = {
    'number': ['numero', 'nota', 'no'],
    'title': ['titulo', 'nombre'],
    'type': ['tipo'],
    'base_text': ['texto base', 'texto'],
    'policy': ['politica', 'politica contable'],
    'ai_instructions': ['instrucciones ia', 'instrucciones'],
}
SECTION_BY_DIGIT = {'1': 'asset', '2': 'liability', '3': 'equity', '4': 'income', '5': 'expense', '6': 'cost',
                    '7': 'cost'}
SECTION_WORDS = {normalize_header(label): key for key, label in SECTIONS}
SECTION_WORDS.update({'activos': 'asset', 'pasivos': 'liability', 'ingresos': 'income', 'gastos': 'expense',
                      'costos': 'cost'})


def _note_number(value):
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    match = re.search(r'\d+', str(value))
    return int(match.group()) if match else None


def _text_to_html(value):
    if value in (None, ''):
        return False
    text = str(value).strip()
    if text.startswith('<'):
        return text
    return ''.join('<p>%s</p>' % line.strip() for line in text.split('\n') if line.strip())


class OdoneFsImportMapping(models.TransientModel):
    _name = 'odone.fs.import.mapping'
    _description = "Importar homologación de EEFF"

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True)
    file = fields.Binary(string="Archivo Excel", required=True)
    file_name = fields.Char(string="Nombre del archivo")
    create_standard = fields.Boolean(
        string="Crear estados estándar", default=True,
        help="Crea ESF, ERI, ECP, EFE, las validaciones de cuadre y las notas narrativas que no existan.")

    def action_download_template(self):
        return {
            'type': 'ir.actions.act_url',
            'url': '/odone_eeff_notas/static/xlsx/plantilla_homologacion_eeff.xlsx',
            'target': 'self',
        }

    def action_import(self):
        self.ensure_one()
        template = self.template_id
        workbook = load_workbook(self.file)
        sheet = find_sheet(workbook, ['homo', 'homologacion'])
        if not sheet:
            raise UserError(_("El archivo no tiene la hoja 'homo'."))
        rows, __ = read_table(sheet, HOMO_COLUMNS, required=['code', 'classification'])
        if rows is None:
            raise UserError(_("No se encontró el encabezado de la hoja %s: debe tener al menos las columnas "
                              "Código y Clasificación.", sheet.title))

        notes_data = {}
        notes_sheet = find_sheet(workbook, ['notas'])
        if notes_sheet:
            note_rows, __ = read_table(notes_sheet, NOTE_COLUMNS, required=['number', 'title'])
            for row in note_rows or []:
                number = _note_number(row.get('number'))
                if number:
                    notes_data[number] = row

        Classification = self.env['odone.fs.classification']
        classifications = {c.name: c for c in template.classification_ids}
        notes = {n.number: n for n in template.note_ids}
        mappings = {m.code: m for m in template.mapping_ids}
        stats = {'created': 0, 'updated': 0, 'classifications': 0, 'notes': 0}
        errors = []

        def get_note(number, default_title):
            note = notes.get(number)
            row = notes_data.get(number) or {}
            vals = {}
            if row.get('title'):
                vals['title'] = str(row['title']).strip()
            if row.get('type'):
                vals['note_type'] = 'narrative' if 'narrativ' in normalize_header(row['type']) else 'figures'
            for key in ('base_text', 'policy'):
                if row.get(key):
                    vals[key] = _text_to_html(row[key])
            if row.get('ai_instructions'):
                vals['ai_instructions'] = str(row['ai_instructions']).strip()
            if note:
                if vals:
                    note.write(vals)
                return note
            vals.setdefault('title', default_title)
            note = self.env['odone.fs.note'].create(dict(vals, template_id=template.id, number=number))
            notes[number] = note
            stats['notes'] += 1
            return note

        for index, row in enumerate(rows, 1):
            code = clean_code(row.get('code'))
            classification_name = str(row.get('classification') or '').strip()
            if not code:
                continue
            if not re.fullmatch(r'[0-9A-Za-z]+', code):
                continue
            if not classification_name:
                errors.append(_("Fila %(row)s: la cuenta %(code)s no tiene clasificación.", row=index, code=code))
                continue
            section = SECTION_WORDS.get(normalize_header(row.get('section'))) or SECTION_BY_DIGIT.get(code[0])
            category = str(row.get('category') or '').strip() or False
            classification = classifications.get(classification_name)
            if not classification:
                if not section:
                    errors.append(_("Fila %(row)s: no se pudo deducir la sección de la cuenta %(code)s.",
                                    row=index, code=code))
                    continue
                classification = Classification.create({
                    'template_id': template.id, 'name': classification_name, 'category': category,
                    'section': section, 'sequence': len(classifications) + 1,
                })
                classifications[classification_name] = classification
                stats['classifications'] += 1
            elif category and not classification.category:
                classification.category = category
            number = _note_number(row.get('note'))
            note = get_note(number, classification_name) if number else False
            vals = {
                'name': str(row.get('name') or '').strip() or False,
                'classification_id': classification.id,
                'note_id': note.id if note else False,
                'detail': str(row.get('detail') or '').strip() or False,
                'detail_sequence': int(row['order']) if isinstance(row.get('order'), (int, float)) else 10,
            }
            mapping = mappings.get(code)
            if mapping:
                mapping.write(vals)
                stats['updated'] += 1
            else:
                mappings[code] = self.env['odone.fs.mapping'].create(dict(vals, template_id=template.id, code=code))
                stats['created'] += 1
        # notes of the Notas sheet without accounts (narrative notes)
        for number, row in notes_data.items():
            if number not in notes:
                get_note(number, str(row.get('title') or '').strip() or _("Nota %s", number))

        if errors and not (stats['created'] or stats['updated']):
            raise UserError('\n'.join(errors[:20]))
        created_structure = template._create_standard_structure() if self.create_standard else []
        body = _(
            "Homologación importada de %(file)s: %(created)s cuentas creadas, %(updated)s actualizadas, "
            "%(classifications)s clasificaciones y %(notes)s notas nuevas.",
            file=self.file_name or 'Excel', **stats)
        if errors:
            body += ' ' + _("Filas omitidas: %s", '; '.join(errors[:20]))
        template.message_post(body=body)
        return {'type': 'ir.actions.act_window_close'} if not created_structure else {
            'type': 'ir.actions.act_window', 'res_model': 'odone.fs.template', 'res_id': template.id,
            'view_mode': 'form', 'target': 'current'}
