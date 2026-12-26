"""Explicit field matches between the sources of one dashboard."""
from hashlib import sha256

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .bi_scope import source_field


DIRECTIONS = [
    ('left_to_right', 'A filtra B'),
    ('right_to_left', 'B filtra A'),
    ('both', 'Ambas direcciones'),
]
MAX_RELATIONSHIPS = 40
KEY_KINDS = {
    'char': 'text', 'text': 'text', 'integer': 'number', 'float': 'number',
    'monetary': 'number', 'date': 'date', 'datetime': 'datetime', 'boolean': 'boolean',
}


class BiRelationshipField(models.Model):
    _inherit = 'bi.data.source.field'

    def _relationship_key_kind(self):
        self.ensure_one()
        if self.calculation_kind != 'field':
            return ''
        source = self.source_id
        runtime = source_field(source, self.path)
        if not runtime or not (source.reference_table_id or runtime.store or runtime.search):
            return ''
        if not source.reference_table_id:
            Model = self.env[source.model_name]
            for part in self.path.split('.')[:-1]:
                Model = self.env[Model._fields[part].comodel_name]
                if not Model.has_access('read'):
                    return ''
        if runtime.type == 'many2one':
            return 'record:' + runtime.comodel_name if self.env[runtime.comodel_name].has_access('read') else ''
        return KEY_KINDS.get(runtime.type, '')


class BiSourceRelationship(models.Model):
    _name = 'bi.source.relationship'
    _description = 'Relación manual entre fuentes BI'
    _order = 'id'

    dashboard_id = fields.Many2one('bi.dashboard', required=True, index=True, ondelete='cascade')
    left_source_id = fields.Many2one('bi.data.source', required=True, ondelete='cascade')
    right_source_id = fields.Many2one('bi.data.source', required=True, ondelete='cascade')
    left_field_id = fields.Many2one('bi.data.source.field', required=True, ondelete='cascade')
    right_field_id = fields.Many2one('bi.data.source.field', required=True, ondelete='cascade')
    direction = fields.Selection(DIRECTIONS, required=True, default='left_to_right')
    pair_key = fields.Char(compute='_compute_pair_key', store=True, readonly=True)

    _pair_unique = models.Constraint(
        'UNIQUE(dashboard_id, pair_key)', 'Ya existe una relación entre estas dos fuentes en el tablero.',
    )

    @api.depends('left_source_id', 'right_source_id')
    def _compute_pair_key(self):
        for link in self:
            left, right = sorted((link.left_source_id.id or 0, link.right_source_id.id or 0))
            link.pair_key = f'{left}:{right}'

    def _can_read_keys(self):
        self.ensure_one()
        left, right = self.left_source_id, self.right_source_id
        if left == right:
            return False
        for source, key in ((left, self.left_field_id), (right, self.right_field_id)):
            if not source.active or not source.has_access('read') or not key.has_access('read'):
                return False
            if source.reference_table_id and source.reference_table_id.dashboard_id != self.dashboard_id:
                return False
            if not self.env[source.model_name].has_access('read') or key not in source._readable_fields():
                return False
        kind = self.left_field_id._relationship_key_kind()
        return bool(kind and kind == self.right_field_id._relationship_key_kind())

    @api.constrains('dashboard_id', 'left_source_id', 'right_source_id', 'left_field_id', 'right_field_id')
    def _check_keys(self):
        for link in self:
            if not link._can_read_keys():
                raise ValidationError(_('Elige dos fuentes distintas de este tablero y campos legibles de tipo compatible.'))

    @api.model_create_multi
    def create(self, vals_list):
        if any('pair_key' in values for values in vals_list):
            raise ValidationError(_('La clave interna de la relación se genera automáticamente.'))
        for dashboard in self.env['bi.dashboard'].browse([values.get('dashboard_id') for values in vals_list if values.get('dashboard_id')]):
            dashboard._check_can_edit()
        return super().create(vals_list)

    def write(self, vals):
        if 'pair_key' in vals:
            raise ValidationError(_('La clave interna de la relación es de solo lectura.'))
        if 'dashboard_id' in vals and any(link.dashboard_id.id != vals['dashboard_id'] for link in self):
            raise ValidationError(_('Una relación no puede trasladarse a otro tablero.'))
        for dashboard in self.dashboard_id:
            dashboard._check_can_edit()
        return super().write(vals)

    def unlink(self):
        for dashboard in self.dashboard_id:
            dashboard._check_can_edit()
        return super().unlink()


class BiRelationshipDashboard(models.Model):
    _inherit = 'bi.dashboard'

    relationship_ids = fields.One2many('bi.source.relationship', 'dashboard_id', string='Relaciones', copy=False)

    def _manual_relationship(self, source, target):
        self.ensure_one()
        if not source or not target or source == target:
            return self.env['bi.source.relationship']
        left, right = sorted((source.id, target.id))
        return self.env['bi.source.relationship'].search([
            ('dashboard_id', '=', self.id), ('pair_key', '=', f'{left}:{right}'),
        ], limit=1)

    def _manual_relationships_payload(self):
        self.ensure_one()
        self.check_access('read')
        result = []
        for link in self.relationship_ids:
            if not link._can_read_keys():
                continue
            row = {'id': link.id, 'direction': link.direction, 'key': link.left_field_id._relationship_key_kind()}
            for side in ('left', 'right'):
                source = link[f'{side}_source_id']
                field = link[f'{side}_field_id']
                row.update({
                    f'{side}_source_id': source.id,
                    f'{side}_source_name': source.reference_table_id.name or source.name,
                    f'{side}_field_id': field.id,
                    f'{side}_field_label': self._translated_designer_label(source, field),
                    f'{side}_field_path': field.path,
                })
            result.append(row)
        return result

    def _relationship_revision(self):
        return sha256(repr([
            (link.id, link.left_field_id.id, link.right_field_id.id, link.direction)
            for link in self.relationship_ids.sorted('id')
        ]).encode()).hexdigest()

    @api.model
    def get_manual_relationships(self, dashboard_id):
        dashboard = self.browse(dashboard_id).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        sources = []
        for source in self.env['bi.data.source'].search([('active', '=', True)]):
            table = source.reference_table_id
            if table and table.dashboard_id != dashboard or not self.env[source.model_name].has_access('read'):
                continue
            keys = []
            for field in source._readable_fields():
                kind = field._relationship_key_kind()
                if kind and not dashboard._is_technical_designer_field(field):
                    keys.append({'id': field.id, 'path': field.path, 'key': kind, 'type': field.field_type,
                                 'label': dashboard._translated_designer_label(source, field)})
            if keys:
                sources.append({'id': source.id, 'name': table.name or source.name, 'manual': bool(table), 'fields': keys})
        return {'relationships': dashboard._manual_relationships_payload(), 'sources': sources,
                'revision': dashboard._relationship_revision()}

    @api.model
    def save_manual_relationships(self, dashboard_id, relationships, revision=None):
        dashboard = self.browse(dashboard_id).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        if not isinstance(relationships, list) or len(relationships) > MAX_RELATIONSHIPS:
            raise ValidationError(_('Guarda hasta %s relaciones por tablero.', MAX_RELATIONSHIPS))
        link_fields = {'left_source_id', 'right_source_id', 'left_field_id', 'right_field_id', 'direction'}
        with self.env.cr.savepoint():
            self.env.cr.execute('SELECT id FROM bi_dashboard WHERE id = %s FOR UPDATE', [dashboard.id])
            dashboard.invalidate_recordset(['relationship_ids'])
            if revision is not None and revision != dashboard._relationship_revision():
                raise ValidationError(_('Las relaciones cambiaron desde que abriste el editor. Vuelve a abrirlo para ver la versión actual.'))
            visible = self.env['bi.source.relationship'].search([('dashboard_id', '=', dashboard.id)]).filtered(
                lambda link: link._can_read_keys())
            by_id = {link.id: link for link in visible}
            kept = self.env['bi.source.relationship']
            creating, pairs, seen_ids = [], set(), set()
            for row in relationships:
                if not isinstance(row, dict) or not link_fields <= row.keys() or row.keys() - link_fields - {'id'}:
                    raise ValidationError(_('Revisa los campos de la relación.'))
                if (not isinstance(row['direction'], str) or row['direction'] not in dict(DIRECTIONS)
                        or any(type(row[key]) is not int or row[key] <= 0 for key in link_fields - {'direction'})):
                    raise ValidationError(_('Selecciona las dos fuentes, sus campos y la dirección.'))
                ident = row.get('id') or 0
                if type(ident) is not int or ident and (ident not in by_id or ident in seen_ids):
                    raise ValidationError(_('La relación ya no está disponible. Vuelve a abrir el editor.'))
                if ident:
                    seen_ids.add(ident)
                pair = tuple(sorted((row['left_source_id'], row['right_source_id'])))
                if pair in pairs:
                    raise ValidationError(_('Configura una sola relación entre cada par de fuentes.'))
                pairs.add(pair)
                values = {key: row[key] for key in link_fields}
                old = by_id.get(ident)
                if old and all(old[key].id == values[key] for key in link_fields - {'direction'}):
                    if old.direction != values['direction']:
                        old.direction = values['direction']
                    kept |= old
                else:
                    creating.append({'dashboard_id': dashboard.id, **values})
            (visible - kept).unlink()
            if creating:
                self.env['bi.source.relationship'].create(creating)
        return self.get_manual_relationships(dashboard.id)
