# -*- coding: utf-8 -*-
from odoo import models, fields, _


class StorageAnalysisStorage(models.Model):
    """Espacio de adjuntos por almacenamiento en cada análisis.

    Una línea por tipo/almacenamiento: base de datos, filestore y cada
    fs.storage (fs_attachment). Son pocas líneas por análisis y no se purgan:
    forman la serie histórica para comparar el comportamiento en el tiempo.
    """
    _name = 'storage.analysis.storage'
    _description = 'Detalle de Adjuntos por Almacenamiento'
    _order = 'analysis_date desc, total_size desc'

    analysis_id = fields.Many2one(
        'storage.analysis',
        string='Análisis',
        required=True,
        ondelete='cascade',
        index=True,
    )
    analysis_date = fields.Datetime(
        related='analysis_id.analysis_date',
        store=True,
    )
    storage_kind = fields.Selection([
        ('db', 'Base de Datos'),
        ('filestore', 'Filestore'),
        ('external', 'Almacenamiento Externo'),
    ], string='Tipo de Almacenamiento', required=True, index=True)
    storage_code = fields.Char(
        string='Código',
        help='Código del fs.storage (vacío para la base de datos y el filestore estándar).',
    )
    storage_name = fields.Char(
        string='Almacenamiento',
        index=True,
    )
    protocol = fields.Char(
        string='Protocolo',
    )
    attachment_count = fields.Integer(
        string='Adjuntos',
    )
    file_count = fields.Integer(
        string='Archivos',
        help='Archivos físicos distintos. Es menor que los adjuntos cuando varios '
             'adjuntos comparten el mismo contenido.',
    )
    total_size = fields.Float(
        string='Espacio (MB)',
        digits=(16, 2),
        help='Espacio real ocupado: cada archivo físico se cuenta una sola vez.',
    )
    logical_size = fields.Float(
        string='Tamaño Lógico (MB)',
        digits=(16, 2),
        help='Suma del tamaño de cada adjunto, aunque compartan archivo.',
    )
    size_percentage = fields.Float(
        string='% de Adjuntos',
        digits=(5, 4),
        aggregator='avg',
        help='Participación en el espacio total de adjuntos del análisis.',
    )

    def _get_attachment_domain(self):
        """Dominio de los adjuntos de la línea (incluye los de campos binarios)."""
        self.ensure_one()
        domain = [('type', '=', 'binary'), '|', ('res_field', '=', False), ('res_field', '!=', False)]
        if self.storage_kind == 'db':
            return domain + [('db_datas', '!=', False)]
        if self.storage_code:
            return domain + [('store_fname', '=like', '%s://%%' % self.storage_code)]
        return domain + [('store_fname', '!=', False), ('store_fname', 'not like', '://')]

    def action_open_attachments(self):
        """Abre los adjuntos actuales de este almacenamiento."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Adjuntos: %s', self.storage_name),
            'res_model': 'ir.attachment',
            'domain': self._get_attachment_domain(),
            'view_mode': 'list,form',
            'target': 'current',
        }
