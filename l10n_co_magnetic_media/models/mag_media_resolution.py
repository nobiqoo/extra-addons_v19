# -*- coding: utf-8 -*-
"""Fase 2: registro de resoluciones, especificación por formato y año, y cambios propuestos.

La especificación la puede cargar el asistente de IA (lee la resolución y sus anexos) o una
persona. La comparación contra la configuración vigente es código, y ningún cambio se aplica sin
que un usuario lo acepte, línea por línea.
"""
import json

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..tools import cleaner, spec_diff
from ..tools import engine as mm_engine
from .mag_media import excel_letter


class MagMediaResolution(models.Model):
    _name = 'mag.media.resolution'
    _description = 'Resolución de información exógena'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char('Resolución', required=True, tracking=True, help='Ej.: Resolución 000233 de 2025')
    number = fields.Char('Número', tracking=True)
    date = fields.Date('Fecha', tracking=True)
    issuer = fields.Selection([('dian', 'DIAN (nacional)'), ('shd', 'Secretaría de Hacienda de Bogotá'),
                               ('municipal', 'Municipio o distrito'), ('other', 'Otra')],
                              string='Ámbito', default='dian', required=True)
    entity = fields.Char('Entidad que la expide', help='Ej.: Departamento Administrativo de Hacienda de Cali.')
    city = fields.Char('Municipio o distrito')
    year_to = fields.Integer('Hasta el año gravable', aggregator=None,
                             help='Vacío mientras siga vigente. Se llena cuando otra resolución la reemplaza.')
    obligated = fields.Text('Obligados a reportar')
    deadlines = fields.Text('Plazos')
    pending_check = fields.Boolean(
        'Datos por confirmar', help='Algún dato se cargó de fuentes secundarias o no se pudo confirmar en la '
                                    'fuente oficial: verifíquelo contra el PDF antes de aplicar cambios.')
    modifies_id = fields.Many2one('mag.media.resolution', 'Modifica a', tracking=True,
                                  help='Resolución anterior que esta modifica o adiciona.')
    modified_by_ids = fields.One2many('mag.media.resolution', 'modifies_id', string='Modificada por')
    year_from = fields.Integer('Rige desde el año gravable', required=True, aggregator=None, tracking=True,
                               help='Los cambios se aplican a la configuración de este año gravable y no '
                                    'modifican la de años anteriores.')
    url = fields.Char('URL')
    text = fields.Text('Texto pegado')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'mag_media_resolution_attachment_rel', 'resolution_id', 'attachment_id',
        string='Resolución y anexos', help='PDF de la resolución, anexos técnicos y especificaciones por formato.')
    xsd_attachment_ids = fields.Many2many(
        'ir.attachment', 'mag_media_resolution_xsd_rel', 'resolution_id', 'attachment_id',
        string='Esquemas XSD')
    format_codes = fields.Char('Formatos a analizar',
                               help='Códigos separados por coma (1001,1003…). Vacío: todos los que traiga la norma.')
    summary = fields.Html('Resumen')
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('analyzed', 'Analizada'),
        ('applied', 'Aplicada'),
        ('cancel', 'Cancelada'),
    ], string='Estado', default='draft', required=True, tracking=True)
    spec_ids = fields.One2many('mag.media.spec', 'resolution_id', string='Especificaciones')
    change_ids = fields.One2many('mag.media.change', 'resolution_id', string='Cambios propuestos')
    spec_count = fields.Integer(compute='_compute_counts')
    change_count = fields.Integer(compute='_compute_counts')
    pending_change_count = fields.Integer(compute='_compute_counts', string='Cambios por decidir')

    @api.depends('spec_ids', 'change_ids.state')
    def _compute_counts(self):
        for resolution in self:
            resolution.spec_count = len(resolution.spec_ids)
            resolution.change_count = len(resolution.change_ids)
            resolution.pending_change_count = len(resolution.change_ids.filtered(lambda c: c.state == 'proposed'))

    def _format_code_list(self):
        self.ensure_one()
        return [c.strip() for c in (self.format_codes or '').split(',') if c.strip()]

    def action_compare(self):
        for resolution in self:
            if not resolution.spec_ids:
                raise UserError(_('La resolución no tiene especificaciones. Cárguelas con el asistente o a mano.'))
            resolution.spec_ids.action_compare()
            resolution.state = 'analyzed'
        return self.action_open_changes()

    def action_open_changes(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_magnetic_media.mag_media_change_action')
        action['domain'] = [('resolution_id', '=', self.id)]
        action['context'] = {'search_default_proposed': 1, 'group_by': ['format_code']}
        return action

    def action_open_specs(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_magnetic_media.mag_media_spec_action')
        action['domain'] = [('resolution_id', '=', self.id)]
        action['context'] = {'default_resolution_id': self.id, 'default_tax_year': self.year_from}
        return action

    def action_cancel(self):
        self.state = 'cancel'

    def action_draft(self):
        self.state = 'draft'

    def _check_done(self):
        for resolution in self:
            if resolution.change_ids and not resolution.change_ids.filtered(lambda c: c.state == 'proposed'):
                resolution.state = 'applied'

    # ── Carga de especificaciones desde JSON (asistente o importación) ──────

    def _load_specs(self, data, source='ai', tax_year=None):
        """Crea o reemplaza las especificaciones de la resolución desde un dict.

        data = {'formats': [{code, name, version, article, threshold_amount, threshold_unit,
                             threshold_article, concepts: [...], columns: [...], rules: [...]}]}
        """
        self.ensure_one()
        tax_year = tax_year or self.year_from
        wanted = set(self._format_code_list())
        specs = self.env['mag.media.spec']
        for fmt in data.get('formats') or []:
            code = str(fmt.get('code') or '').strip()
            if not code or (wanted and code not in wanted):
                continue
            existing = self.spec_ids.filtered(lambda s: s.format_code == code and s.tax_year == tax_year)
            if existing:
                existing.change_ids.filtered(lambda c: c.state == 'proposed').unlink()
                existing.unlink()
            columns = []
            for pos, col in enumerate(fmt.get('columns') or [], start=1):
                col_type = col.get('col_type')
                if col_type not in dict(cleaner.COL_TYPES):
                    col_type = cleaner.guess_col_type(col.get('name')) or cleaner.TEXT
                columns.append((0, 0, {
                    'sequence': pos,
                    'name': (col.get('name') or '').strip() or _('Columna %s') % pos,
                    'col_type': col_type,
                    'size': int(col.get('size') or 0),
                    'required': bool(col.get('required')),
                    'article': col.get('article') or '',
                    'quote': col.get('quote') or '',
                    'action': 'remove' if col.get('action') == 'remove' else 'keep',
                }))
            concepts = [(0, 0, {
                'code': str(c.get('code') or '').strip(),
                'name': (c.get('name') or '').strip(),
                'replaces': str(c.get('replaces') or '').strip(),
                'action': 'remove' if c.get('action') == 'remove' else 'keep',
                'article': c.get('article') or '',
                'quote': c.get('quote') or '',
            }) for c in fmt.get('concepts') or [] if str(c.get('code') or '').strip()]
            rules = [(0, 0, {
                'description': (r.get('description') or '').strip(),
                'article': r.get('article') or '',
                'quote': r.get('quote') or '',
            }) for r in fmt.get('rules') or [] if (r.get('description') or '').strip()]
            unit = fmt.get('threshold_unit') if fmt.get('threshold_unit') in ('cop', 'uvt') else 'cop'
            specs |= self.env['mag.media.spec'].create({
                'resolution_id': self.id,
                'tax_year': tax_year,
                'format_code': code,
                'format_name': fmt.get('name') or code,
                'version_label': str(fmt.get('version') or ''),
                'article': fmt.get('article') or '',
                'has_threshold': fmt.get('threshold_amount') is not None,
                'threshold_amount': float(fmt.get('threshold_amount') or 0.0),
                'threshold_unit': unit,
                'threshold_article': fmt.get('threshold_article') or '',
                'concepts_complete': bool(fmt.get('concepts_complete')),
                'columns_complete': bool(fmt.get('columns_complete')),
                'source': source,
                'raw_json': json.dumps(fmt, ensure_ascii=False, indent=1),
                'concept_ids': concepts,
                'column_ids': columns,
                'rule_ids': rules,
            })
        return specs


class MagMediaSpec(models.Model):
    _name = 'mag.media.spec'
    _description = 'Especificación de formato por año gravable'
    _order = 'tax_year desc, format_code'

    _spec_uniq = models.Constraint(
        'UNIQUE(resolution_id, tax_year, format_code)',
        'Ya existe la especificación de ese formato para el año gravable en esta resolución.',
    )

    name = fields.Char(compute='_compute_name', store=True)
    resolution_id = fields.Many2one('mag.media.resolution', 'Resolución', required=True, ondelete='cascade')
    tax_year = fields.Integer('Año gravable', aggregator=None, required=True, index=True)
    format_code = fields.Char('Formato', required=True)
    format_name = fields.Char('Nombre')
    version_label = fields.Char('Versión')
    article = fields.Char('Fuente')
    has_threshold = fields.Boolean('Define tope')
    threshold_amount = fields.Float('Tope de cuantías menores')
    threshold_unit = fields.Selection([('cop', 'Pesos'), ('uvt', 'UVT')], string='Tope en', default='cop')
    threshold_article = fields.Char('Fuente del tope')
    concepts_complete = fields.Boolean(
        'Lista completa de conceptos', default=True,
        help='Marque si la norma trae todos los conceptos del formato. Si es una modificación parcial, '
             'solo se eliminan los conceptos que la norma elimina expresamente.')
    columns_complete = fields.Boolean('Lista completa de columnas', default=True)
    source = fields.Selection([('ai', 'Asistente de IA'), ('manual', 'Manual'), ('import', 'Importación')],
                              string='Origen', default='manual', required=True)
    state = fields.Selection([('draft', 'Por comparar'), ('compared', 'Comparada')], default='draft', required=True)
    concept_ids = fields.One2many('mag.media.spec.concept', 'spec_id', string='Conceptos')
    column_ids = fields.One2many('mag.media.spec.column', 'spec_id', string='Columnas')
    rule_ids = fields.One2many('mag.media.spec.rule', 'spec_id', string='Reglas')
    change_ids = fields.One2many('mag.media.change', 'spec_id', string='Cambios')
    raw_json = fields.Text('Respuesta original')
    config_id = fields.Many2one('mag.media', 'Comparada contra', readonly=True)

    @api.depends('format_code', 'tax_year', 'resolution_id')
    def _compute_name(self):
        for spec in self:
            spec.name = '%s · %s · %s' % (spec.format_code or '', spec.tax_year or '', spec.resolution_id.name or '')

    def _as_dict(self):
        self.ensure_one()
        return {
            'code': self.format_code,
            'name': self.format_name,
            'version': self.version_label,
            'article': self.article,
            'threshold_amount': self.threshold_amount if self.has_threshold else None,
            'threshold_unit': self.threshold_unit,
            'threshold_article': self.threshold_article,
            'concepts': [{'code': c.code, 'name': c.name, 'replaces': c.replaces, 'article': c.article,
                          'quote': c.quote, 'action': c.action} for c in self.concept_ids],
            'columns': [{'name': c.name, 'col_type': c.col_type, 'size': c.size, 'required': c.required,
                         'article': c.article, 'quote': c.quote, 'action': c.action} for c in self.column_ids],
            'concepts_complete': self.concepts_complete,
            'columns_complete': self.columns_complete,
            'rules': [{'description': r.description, 'article': r.article, 'quote': r.quote}
                      for r in self.rule_ids],
        }

    def action_compare(self):
        """Compara contra la configuración vigente del año (con los cambios ya aplicados de otras
        resoluciones), no contra el texto de la norma anterior."""
        Media = self.env['mag.media']
        for spec in self:
            spec.change_ids.filtered(lambda c: c.state == 'proposed').unlink()
            config = Media._find_config(spec.format_code, spec.tax_year)
            changes = spec_diff.diff(spec._as_dict(), config._config_dict() if config else None)
            decided = spec.resolution_id.change_ids.filtered(lambda c: c.state != 'proposed')
            vals_list = []
            for change in changes:
                key = (change['change_type'], change.get('format_code'), str(change.get('target') or ''))
                if decided.filtered(lambda c: (c.change_type, c.format_code, c.target or '') == key
                                    and c.tax_year == spec.tax_year):
                    continue  # ya se decidió en una comparación anterior
                vals_list.append({
                    'resolution_id': spec.resolution_id.id,
                    'spec_id': spec.id,
                    'tax_year': spec.tax_year,
                    'format_code': change.get('format_code'),
                    'change_type': change['change_type'],
                    'target': str(change.get('target') or ''),
                    'old_value': str(change.get('old_value') or ''),
                    'new_value': str(change.get('new_value') or ''),
                    'summary': change.get('summary') or '',
                    'article': change.get('article') or '',
                    'quote': change.get('quote') or '',
                    'payload': json.dumps(change.get('payload') or {}, ensure_ascii=False),
                    'affected': config._affected_text(change) if config else '',
                })
            self.env['mag.media.change'].create(vals_list)
            spec.write({'state': 'compared', 'config_id': config.id if config else False})
        return True


class MagMediaSpecConcept(models.Model):
    _name = 'mag.media.spec.concept'
    _description = 'Concepto de la especificación'
    _order = 'spec_id, code'

    spec_id = fields.Many2one('mag.media.spec', required=True, ondelete='cascade')
    code = fields.Char('Código', required=True)
    name = fields.Char('Descripción')
    replaces = fields.Char('Reemplaza al código', help='Si el concepto es una renumeración, el código anterior.')
    action = fields.Selection([('keep', 'Vigente'), ('remove', 'Se elimina')], default='keep', required=True,
                              string='En la norma')
    article = fields.Char('Fuente')
    quote = fields.Text('Cita')


class MagMediaSpecColumn(models.Model):
    _name = 'mag.media.spec.column'
    _description = 'Columna de la especificación'
    _order = 'spec_id, sequence, id'

    spec_id = fields.Many2one('mag.media.spec', required=True, ondelete='cascade')
    sequence = fields.Integer('Orden')
    name = fields.Char('Encabezado', required=True)
    col_type = fields.Selection(cleaner.COL_TYPES, string='Tipo', default=cleaner.TEXT)
    size = fields.Integer('Longitud máxima')
    required = fields.Boolean('Obligatoria')
    action = fields.Selection([('keep', 'Vigente'), ('remove', 'Se elimina')], default='keep', required=True,
                              string='En la norma')
    article = fields.Char('Fuente')
    quote = fields.Text('Cita')


class MagMediaSpecRule(models.Model):
    _name = 'mag.media.spec.rule'
    _description = 'Regla o excepción de la especificación'

    spec_id = fields.Many2one('mag.media.spec', required=True, ondelete='cascade')
    description = fields.Text('Regla', required=True)
    article = fields.Char('Fuente')
    quote = fields.Text('Cita')


class MagMediaChange(models.Model):
    _name = 'mag.media.change'
    _description = 'Cambio normativo propuesto'
    _order = 'tax_year desc, format_code, sequence, id'
    _rec_name = 'summary'

    sequence = fields.Integer(default=10)
    resolution_id = fields.Many2one('mag.media.resolution', 'Resolución', required=True, ondelete='cascade',
                                    index=True)
    spec_id = fields.Many2one('mag.media.spec', 'Especificación', ondelete='set null')
    tax_year = fields.Integer('Año gravable', aggregator=None, required=True, help='Año gravable desde el que aplica.')
    format_code = fields.Char('Formato', required=True)
    change_type = fields.Selection(spec_diff.CHANGE_TYPES, string='Tipo de cambio', required=True)
    target = fields.Char('Elemento')
    old_value = fields.Char('Antes')
    new_value = fields.Char('Después')
    summary = fields.Char('Cambio')
    article = fields.Char('Artículo o anexo')
    quote = fields.Text('Cita textual')
    affected = fields.Text('Cuentas afectadas')
    payload = fields.Text('Datos')
    state = fields.Selection([
        ('proposed', 'Por decidir'),
        ('applied', 'Aceptado y aplicado'),
        ('rejected', 'Rechazado'),
    ], string='Estado', default='proposed', required=True, index=True)
    decided_by_id = fields.Many2one('res.users', 'Decidido por', readonly=True)
    decided_on = fields.Datetime('Decidido el', readonly=True)
    applied_format_id = fields.Many2one('mag.media', 'Formato modificado', readonly=True)
    note = fields.Char('Nota')

    def _payload(self):
        self.ensure_one()
        try:
            return json.loads(self.payload or '{}')
        except ValueError:
            return {}

    def action_accept(self):
        """Acepta y aplica un cambio. Solo uno a la vez: la aceptación es línea por línea."""
        if len(self) != 1:
            raise UserError(_('Los cambios normativos se aceptan uno por uno.'))
        change = self
        if change.state != 'proposed':
            raise UserError(_('Este cambio ya fue decidido.'))
        Media = self.env['mag.media']
        if change.change_type == 'format_new':
            target = change._apply_format_new()
        else:
            target = Media._get_year_format(change.format_code, change.tax_year, create=True)
            if not target:
                raise UserError(_('No existe el formato %s para copiarlo al año %s.')
                                % (change.format_code, change.tax_year))
            getattr(change, '_apply_%s' % change.change_type)(target)
        change.write({'state': 'applied', 'decided_by_id': self.env.user.id,
                      'decided_on': fields.Datetime.now(), 'applied_format_id': target.id})
        if change.resolution_id and not target.resolution_id:
            target.resolution_id = change.resolution_id
        target.message_post(body=Markup('<p>%s</p><p>%s %s · %s</p>') % (
            _('Cambio normativo aplicado: %s', change.summary or change.change_type),
            escape(change.resolution_id.name or ''), escape(change.article or ''), escape(self.env.user.name)))
        change.resolution_id._check_done()
        return True

    def action_reject(self):
        for change in self.filtered(lambda c: c.state == 'proposed'):
            change.write({'state': 'rejected', 'decided_by_id': self.env.user.id,
                          'decided_on': fields.Datetime.now()})
        self.resolution_id._check_done()
        return True

    def action_reset(self):
        for change in self.filtered(lambda c: c.state == 'rejected'):
            change.write({'state': 'proposed', 'decided_by_id': False, 'decided_on': False})
        return True

    # ── Aplicación de cada tipo de cambio ───────────────────────────────────

    def _amount_letters(self, target):
        """{letra: (nombre, tipo más común)} de las columnas de conceptos del formato."""
        result = {}
        for concept in target.line_ids.concept_ids:
            if not concept.sequence:
                continue
            name, types = result.get(concept.sequence, (concept.name, {}))
            types[concept.type] = types.get(concept.type, 0) + 1
            result[concept.sequence] = (name, types)
        return {k: (v[0], max(v[1], key=v[1].get)) for k, v in result.items()}

    def _apply_concept_new(self, target):
        data = self._payload()
        if target.line_ids.filtered(lambda l: l.code == self.target):
            return
        line = self.env['mag.media.lines'].create({
            'magnetic_id': target.id, 'code': self.target, 'name': data.get('name') or self.new_value or self.target,
            'article': self.article,
        })
        letters = self._amount_letters(target) or {
            c.amount_key: (c.name, 'd') for c in target.column_ids if c.source == 'amount' and c.amount_key}
        self.env['mag.media.lines.concepts'].create([
            {'line_id': line.id, 'sequence': letter, 'name': name, 'type': ctype}
            for letter, (name, ctype) in sorted(letters.items())])

    def _apply_concept_removed(self, target):
        target.line_ids.filtered(lambda l: l.code == self.target).unlink()

    def _apply_concept_renumbered(self, target):
        data = self._payload()
        line = target.line_ids.filtered(lambda l: l.code == data.get('old_code'))[:1]
        if not line:
            return self._apply_concept_new(target)
        line.write({'code': self.target, 'name': data.get('name') or line.name, 'article': self.article})

    def _apply_concept_modified(self, target):
        target.line_ids.filtered(lambda l: l.code == self.target).write(
            {'name': self._payload().get('name') or self.new_value, 'article': self.article})

    def _apply_column_new(self, target):
        data = self._payload()
        position = int(data.get('position') or len(target.column_ids) + 1)
        for column in target.column_ids.filtered(lambda c: c.sequence >= position):
            column.sequence += 1
        source, letter = mm_engine.guess_source(data.get('name') or self.target, target._letters_by_name())
        col_type = data.get('col_type') if data.get('col_type') in dict(cleaner.COL_TYPES) else \
            (cleaner.guess_col_type(self.target) or cleaner.TEXT)
        self.env['mag.media.column'].create({
            'magnetic_id': target.id, 'sequence': position, 'name': data.get('name') or self.target,
            'col_type': cleaner.AMOUNT if source == 'amount' else col_type,
            'size': int(data.get('size') or 0), 'required': bool(data.get('required')),
            'source': source, 'amount_key': (letter or excel_letter(position)) if source == 'amount' else False,
            'role': mm_engine.guess_role(self.target) if source == 'amount' else False,
            'article': self.article,
        })
        if target.engine == 'sql':
            target.message_post(body=_('La columna "%s" se agregó a la especificación, pero la consulta SQL no la '
                                       'genera: cambie el motor a "Especificación de columnas" o ajuste la '
                                       'consulta.') % self.target)

    def _apply_column_removed(self, target):
        target.column_ids.filtered(lambda c: spec_diff.similar(c.name, self.target)).unlink()

    def _apply_column_modified(self, target):
        data = self._payload()
        column = target.column_ids.filtered(lambda c: spec_diff.similar(c.name, self.target))[:1]
        if not column:
            return
        vals = {'article': self.article}
        if data.get('col_type') in dict(cleaner.COL_TYPES):
            vals['col_type'] = data['col_type']
        if 'size' in data:
            vals['size'] = int(data.get('size') or 0)
        if 'required' in data:
            vals['required'] = bool(data.get('required'))
        column.write(vals)

    def _apply_threshold(self, target):
        data = self._payload()
        if data.get('threshold_unit') == 'uvt':
            target.write({'threshold_unit': 'uvt', 'smaller_amount_uvt': data.get('threshold_amount') or 0.0})
            target._apply_uvt_threshold(target.tax_year)
        else:
            target.write({'threshold_unit': 'cop', 'smaller_amount': data.get('threshold_amount') or 0.0})

    def _apply_version(self, target):
        target.version_label = self.new_value

    def _apply_rule(self, target):
        description = self._payload().get('description') or self.new_value
        target.norm_notes = (target.norm_notes or Markup('')) + Markup('<p><b>%s</b> %s</p>') % (
            self.article or self.resolution_id.name or '', description)
        self.env['mag.media.lesson'].create({
            'name': (description or '')[:80],
            'content': '%s (%s, %s)' % (description, self.resolution_id.name, self.article or ''),
            'kind': 'norm', 'state': 'learned', 'origin': 'resolution', 'format_code': self.format_code,
            'resolution_id': self.resolution_id.id, 'tax_year': self.tax_year,
            'approved_by_id': self.env.user.id, 'approved_on': fields.Datetime.now(), 'company_id': False,
        })

    def _apply_format_new(self):
        Media = self.env['mag.media']
        existing = Media._get_year_format(self.format_code, self.tax_year)
        if existing:
            return existing
        spec = self.spec_id
        if not spec:
            raise UserError(_('El cambio no tiene especificación para crear el formato.'))
        report = Media.create({
            'code': spec.format_code,
            'name': '%s - %s' % (spec.format_code, spec.format_name or ''),
            'tax_year': self.tax_year,
            'engine': 'spec',
            'pending_source': True,
            'version_label': spec.version_label,
            'resolution_id': self.resolution_id.id,
            'threshold_unit': spec.threshold_unit if spec.has_threshold else 'cop',
            'smaller_amount': spec.threshold_amount if spec.has_threshold and spec.threshold_unit == 'cop' else 0.0,
            'smaller_amount_uvt': spec.threshold_amount if spec.has_threshold and spec.threshold_unit == 'uvt' else 0.0,
        })
        letters = {}
        vals = []
        for col in spec.column_ids:
            source, letter = mm_engine.guess_source(col.name)
            letter = excel_letter(col.sequence) if source == 'amount' else False
            if letter:
                letters[letter] = col.name
            vals.append({
                'magnetic_id': report.id, 'sequence': col.sequence, 'name': col.name,
                'col_type': cleaner.AMOUNT if source == 'amount' else col.col_type, 'size': col.size,
                'required': col.required, 'source': source, 'amount_key': letter,
                'role': mm_engine.guess_role(col.name) if source == 'amount' else False, 'article': col.article,
            })
        self.env['mag.media.column'].create(vals)
        report._default_threshold_base()
        for concept in spec.concept_ids:
            line = self.env['mag.media.lines'].create({
                'magnetic_id': report.id, 'code': concept.code, 'name': concept.name or concept.code,
                'article': concept.article})
            self.env['mag.media.lines.concepts'].create([
                {'line_id': line.id, 'sequence': letter, 'name': name, 'type': 'd'}
                for letter, name in sorted(letters.items())])
        report.message_post(body=_('Formato creado desde %s. Falta definir de dónde salen los datos: relacione '
                                   'las cuentas de cada concepto y revise las columnas.') % self.resolution_id.name)
        return report


class MagneticMedia(models.Model):
    _inherit = 'mag.media'

    def _affected_text(self, change):
        """Cuentas relacionadas con el concepto que cambia (para decidir con información)."""
        self.ensure_one()
        if change['change_type'] not in ('concept_removed', 'concept_renumbered', 'concept_modified'):
            return ''
        code = (change.get('payload') or {}).get('old_code') or change.get('target')
        lines = self.line_ids.filtered(lambda l: l.code == str(code))
        accounts = lines.concept_ids.account_ids
        tags = lines.concept_ids.tag_ids
        parts = []
        if accounts:
            parts.append(_('Cuentas: %s') % ', '.join(accounts.mapped('code')))
        if tags:
            parts.append(_('Etiquetas: %s') % ', '.join(tags.mapped('name')))
        return '; '.join(parts)
