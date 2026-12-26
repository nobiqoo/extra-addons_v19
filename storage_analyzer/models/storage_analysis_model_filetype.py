# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError

class StorageAnalysisModelFiletype(models.Model):
    _name = 'storage.analysis.model.filetype'
    _description = 'Detalle de Almacenamiento por Modelo y Tipo de Archivo'
    _order = 'total_size desc'

    analysis_id = fields.Many2one(
        'storage.analysis',
        string='Análisis',
        required=True,
        ondelete='cascade',
    )
    analysis_date = fields.Datetime(
        related='analysis_id.analysis_date',
        store=True,
    )
    rank = fields.Integer(
        string='Posición',
        readonly=True,
        help='Posición por tamaño total dentro del análisis (1 = mayor).',
    )
    
    # Contexto y detalles de modelo
    res_model = fields.Char(
        string='Modelo Técnico',
        index=True,
    )
    model_description = fields.Char(
        string='Descripción Modelo',
    )
    
    # Detalle de archivos
    attach_file_type = fields.Char(
        string='Tipo de Archivo',
        index=True,
    )
    file_type = fields.Char(
        string='Categoría Archivo',
        index=True,
    )
    total_size = fields.Float(
        string='Tamaño Total (MB)',
        digits=(16, 2),
    )
    attachment_count = fields.Integer(
        string='Cantidad de Adjuntos',
    )

    # Distribución por tipo de almacenamiento (suman total_size)
    filestore_size = fields.Float(
        string='En Filestore (MB)',
        digits=(16, 2),
        help='Espacio local que se liberaría al exportar estos adjuntos a un almacenamiento externo.',
    )
    external_size = fields.Float(
        string='En Externo (MB)',
        digits=(16, 2),
    )
    db_size = fields.Float(
        string='En BD (MB)',
        digits=(16, 2),
    )
    external_count = fields.Integer(
        string='Adjuntos en Externo',
    )

    def _get_attachment_domain(self):
        """Dominio de los adjuntos que contempla la línea (modelo + mimetype)."""
        self.ensure_one()
        # El análisis agrupa por res_model y mimetype; un mimetype vacío se guardó como ''
        # Por defecto ir.attachment oculta los adjuntos de campos binarios
        # (res_field), pero el análisis sí los cuenta: se piden ambos explícitamente.
        return [
            ('res_model', '=', self.res_model),
            ('mimetype', '=', self.attach_file_type or False),
            '|', ('res_field', '=', False), ('res_field', '!=', False),
        ]

    def action_open_attachment(self):
        """Abre los adjuntos contemplados por la línea."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Adjuntos: %s', self.model_description or self.res_model),
            'res_model': 'ir.attachment',
            'domain': self._get_attachment_domain(),
            'view_mode': 'list,form',
            'target': 'current',
        }

    def action_open_documents(self):
        """Abre los documentos del modelo que tienen esos adjuntos."""
        self.ensure_one()
        if self.res_model not in self.env:
            raise UserError(_('El modelo %s ya no existe en esta base de datos.', self.res_model))
        groups = self.env['ir.attachment']._read_group(
            self._get_attachment_domain() + [('res_id', '>', 0)], groupby=['res_id'])
        res_ids = [group[0] for group in groups]
        if not res_ids:
            raise UserError(_('Los adjuntos de esta línea no están vinculados a ningún documento.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Documentos: %s', self.model_description or self.res_model),
            'res_model': self.res_model,
            'domain': [('id', 'in', res_ids)],
            'view_mode': 'list,form',
            'target': 'current',
        }
