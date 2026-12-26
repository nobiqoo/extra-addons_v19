# -*- coding: utf-8 -*-
import os
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import models, fields, api, _
from odoo.exceptions import UserError
from odoo.tools import config

_logger = logging.getLogger(__name__)

MB = 1024.0 * 1024.0

# Adjuntos binarios con contenido, clasificados por dónde vive el archivo:
#   db        -> contenido en ir_attachment.db_datas (cuenta en el tamaño de la BD)
#   filestore -> archivo local: filestore estándar de Odoo o un fs.storage con
#                protocolo odoofs (subcarpeta del mismo filestore)
#   external  -> fs.storage externo (fs_attachment / fs_attachment_baseline):
#                store_fname = '<código>://<ruta>'; no ocupa espacio en el servidor
# file_key identifica el archivo físico: varios adjuntos con el mismo contenido
# comparten store_fname (deduplicación por checksum o reutilización remota), así
# que el espacio real se mide una vez por file_key.
# Requiere el parámetro %(local_codes)s (lista de códigos de fs.storage locales).
CLASSIFIED_ATTACHMENTS_CTE = """
    WITH raw AS (
        SELECT
            a.id, a.name, a.res_model, a.res_id, a.mimetype, a.create_date,
            a.db_datas IS NOT NULL AS in_db,
            CASE WHEN a.db_datas IS NULL AND a.store_fname LIKE '%%://%%'
                 THEN split_part(a.store_fname, '://', 1) ELSE '' END AS storage_code,
            CASE WHEN a.db_datas IS NOT NULL THEN 'id:' || a.id
                 ELSE a.store_fname END AS file_key,
            CASE WHEN a.db_datas IS NOT NULL THEN octet_length(a.db_datas)
                 ELSE COALESCE(a.file_size, 0) END AS size
        FROM ir_attachment a
        WHERE a.type = 'binary'
          AND (a.db_datas IS NOT NULL OR COALESCE(a.store_fname, '') <> '')
    ), classified AS (
        SELECT raw.*,
            CASE WHEN in_db THEN 'db'
                 WHEN storage_code = '' OR storage_code = ANY(%(local_codes)s::varchar[]) THEN 'filestore'
                 ELSE 'external' END AS storage_kind
        FROM raw
    )
"""


class StorageAnalysis(models.Model):
    _name = 'storage.analysis'
    _description = 'Análisis de Almacenamiento'
    _order = 'analysis_date desc, id desc'
    _inherit = ['mail.thread']

    name = fields.Char(
        string='Nombre',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('Nuevo'),
    )
    analysis_date = fields.Datetime(
        string='Fecha Análisis',
        default=fields.Datetime.now,
        readonly=True,
        aggregator='max',
    )
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('running', 'En Ejecución'),
        ('done', 'Completado'),
        ('error', 'Error'),
    ], string='Estado', default='draft', readonly=True)

    # Totales de almacenamiento local (BD + filestore: lo que cuenta para el límite)
    database_size = fields.Float(
        string='DB (MB)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    filestore_size = fields.Float(
        string='Filestore (MB)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    total_size = fields.Float(
        string='Total (MB)',
        compute='_compute_total_size',
        store=True,
        digits=(16, 2),
        aggregator='avg',
        help='Espacio local: base de datos + filestore. Es lo que cuenta para el '
             'límite contratado; no incluye el almacenamiento externo.',
    )
    total_size_gb = fields.Float(
        string='Total (GB)',
        compute='_compute_total_size_gb',
        store=True,
        digits=(16, 2),
        aggregator='avg',
    )

    # Adjuntos
    total_attachments = fields.Integer(
        string='N° Adjuntos',
        readonly=True,
        aggregator='avg',
    )
    attachments_store_size = fields.Float(
        string='Adjuntos en Filestore (MB)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
        help='Espacio de los archivos locales referenciados por adjuntos, contando '
             'una sola vez los archivos compartidos.\n'
             'Antes de la versión 19.0.1.2.0 incluía también los adjuntos en '
             'almacenamiento externo y los archivos compartidos se contaban varias veces.',
    )
    attachments_db_size = fields.Float(
        string='Adjuntos en BD (MB)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    attachments_external_size = fields.Float(
        string='Adjuntos en Externo (MB)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
        help='Archivos en almacenamientos externos (fs_attachment), contando una sola '
             'vez los archivos compartidos. No ocupan espacio en el servidor.',
    )
    attachments_store_count = fields.Integer(
        string='Adjuntos en Filestore',
        readonly=True,
        aggregator='avg',
    )
    attachments_db_count = fields.Integer(
        string='Adjuntos en BD',
        readonly=True,
        aggregator='avg',
    )
    attachments_external_count = fields.Integer(
        string='Adjuntos en Externo',
        readonly=True,
        aggregator='avg',
    )
    has_storage_breakdown = fields.Boolean(
        string='Con Desglose por Almacenamiento',
        readonly=True,
        copy=False,
        help='El análisis separa filestore, base de datos y almacenamiento externo. '
             'Los análisis anteriores a la versión 19.0.1.2.0 no tienen este desglose.',
    )
    filestore_orphan_size = fields.Float(
        string='Filestore sin Referencia (MB)',
        compute='_compute_storage_kpis',
        store=True,
        digits=(16, 2),
        aggregator='avg',
        help='Diferencia entre el tamaño físico del filestore y los archivos que los '
             'adjuntos referencian: archivos que ya no usa ningún adjunto (p. ej. '
             'recién exportados a un almacenamiento externo). El autovacuum diario '
             'de Odoo los elimina; si el valor no baja, conviene revisarlo.',
    )
    external_percentage = fields.Float(
        string='Adjuntos en Externo (%)',
        compute='_compute_storage_kpis',
        store=True,
        digits=(5, 2),
        aggregator='avg',
        help='Porcentaje del espacio de adjuntos que está en almacenamiento externo.',
    )
    grand_total_size = fields.Float(
        string='Total incl. Externo (MB)',
        compute='_compute_storage_kpis',
        store=True,
        digits=(16, 2),
        aggregator='avg',
        help='Espacio local (BD + filestore) más el almacenamiento externo.',
    )

    # Crecimiento respecto al análisis completado anterior
    daily_growth_rate = fields.Float(
        string='Crecimiento Diario (MB/día)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    growth_percentage = fields.Float(
        string='Crecimiento Diario (%)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    projected_full_date = fields.Date(
        string='Fecha Estimada de Llenado',
        readonly=True,
        aggregator='max',
    )
    database_daily_growth = fields.Float(
        string='Crecimiento BD (MB/día)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    filestore_daily_growth = fields.Float(
        string='Crecimiento Filestore (MB/día)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
    )
    external_daily_growth = fields.Float(
        string='Crecimiento Externo (MB/día)',
        readonly=True,
        digits=(16, 2),
        aggregator='avg',
        help='Solo se calcula entre dos análisis con desglose por almacenamiento.',
    )

    # Líneas de detalle
    has_detail = fields.Boolean(
        string='Con Detalle',
        default=False,
        readonly=True,
        index=True,
        copy=False,
        help='Indica si el análisis conserva sus líneas de detalle por tabla y modelo.',
    )
    table_line_ids = fields.One2many(
        'storage.analysis.table',
        'analysis_id',
        string='Detalle por Tabla',
        readonly=True,
    )
    attachment_line_ids = fields.One2many(
        'storage.analysis.attachment',
        'analysis_id',
        string='Detalle de Adjuntos',
        readonly=True,
    )
    model_filetype_line_ids = fields.One2many(
        'storage.analysis.model.filetype',
        'analysis_id',
        string='Detalle por Modelo y Tipo',
        readonly=True,
    )
    storage_line_ids = fields.One2many(
        'storage.analysis.storage',
        'analysis_id',
        string='Detalle por Almacenamiento',
        readonly=True,
    )

    # Notas
    note = fields.Text(
        string='Notas',
    )

    # Cálculos de alerta
    usage_percentage = fields.Float(
        string='Porcentaje de Uso',
        compute='_compute_usage_percentage',
        digits=(5, 2),
    )
    alert_level = fields.Selection([
        ('normal', 'Normal'),
        ('warning', 'Advertencia'),
        ('critical', 'Crítico'),
    ], string='Nivel de Alerta', compute='_compute_alert_level')

    # Marca del último análisis completado. Solo un registro tiene
    # is_latest = True; el dashboard la usa como filtro único para mostrar
    # siempre el análisis más reciente.
    is_latest = fields.Boolean(
        string='Último análisis',
        default=False,
        index=True,
        readonly=True,
        copy=False,
        help='Marca interna que indica el último análisis completado.\n'
             'Solo un registro de storage.analysis puede tener este campo activo.',
    )

    @api.depends('database_size', 'filestore_size')
    def _compute_total_size(self):
        for analysis in self:
            analysis.total_size = analysis.database_size + analysis.filestore_size

    @api.depends('total_size')
    def _compute_total_size_gb(self):
        for analysis in self:
            analysis.total_size_gb = analysis.total_size / 1024.0

    @api.depends('has_storage_breakdown', 'total_size', 'filestore_size',
                 'attachments_store_size', 'attachments_db_size', 'attachments_external_size')
    def _compute_storage_kpis(self):
        for analysis in self:
            analysis.grand_total_size = analysis.total_size + analysis.attachments_external_size
            # Sin desglose, attachments_store_size incluía lo externo: los KPIs no son fiables
            if not analysis.has_storage_breakdown:
                analysis.filestore_orphan_size = 0.0
                analysis.external_percentage = 0.0
                continue
            analysis.filestore_orphan_size = max(
                analysis.filestore_size - analysis.attachments_store_size, 0.0)
            attachments_total = (analysis.attachments_store_size + analysis.attachments_db_size
                                 + analysis.attachments_external_size)
            analysis.external_percentage = (
                analysis.attachments_external_size / attachments_total * 100.0
                if attachments_total else 0.0)

    def _compute_usage_percentage(self):
        params = self.env['ir.config_parameter'].sudo()
        limit_mb = float(params.get_param('storage_analyzer.storage_limit_mb', 0))
        for analysis in self:
            if limit_mb > 0:
                analysis.usage_percentage = (analysis.total_size / limit_mb) * 100
            else:
                analysis.usage_percentage = 0.0

    def _compute_alert_level(self):
        params = self.env['ir.config_parameter'].sudo()
        warning_pct = float(params.get_param('storage_analyzer.threshold_warning', 70))
        critical_pct = float(params.get_param('storage_analyzer.threshold_critical', 85))
        for analysis in self:
            if analysis.usage_percentage >= critical_pct:
                analysis.alert_level = 'critical'
            elif analysis.usage_percentage >= warning_pct:
                analysis.alert_level = 'warning'
            else:
                analysis.alert_level = 'normal'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('Nuevo')) == _('Nuevo'):
                vals['name'] = self.env['ir.sequence'].next_by_code('storage.analysis') or _('Nuevo')
        res = super().create(vals_list)
        res._recompute_latest()
        return res

    def write(self, vals):
        res = super().write(vals)
        if {'analysis_date', 'state', 'is_latest'} & set(vals):
            self._recompute_latest()
        return res

    def unlink(self):
        had_latest = any(self.mapped('is_latest'))
        res = super().unlink()
        if had_latest:
            self._recompute_latest()
        return res

    def _recompute_latest(self):
        """Deja is_latest = True solo en el análisis completado más reciente
        (``analysis_date desc, id desc``).

        Corre con sudo para no depender de los permisos del usuario. El flag
        de reentrada evita bucles: los writes sobre is_latest vuelven a
        invocar write -> _recompute_latest.
        """
        if self.env.context.get('_storage_analysis_recompute_guard'):
            return
        Model = self.env['storage.analysis'].sudo().with_context(_storage_analysis_recompute_guard=True)
        latest = Model.search([('state', '=', 'done')], limit=1)
        marked = Model.search([('is_latest', '=', True)])
        (marked - latest).write({'is_latest': False})
        (latest - marked).write({'is_latest': True})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_run(self):
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_('Solo se puede ejecutar análisis en estado borrador.'))
        self.run_analysis()
        return True

    # ============================================================
    # MÉTODOS DE RECOLECCIÓN DE MÉTRICAS
    # ============================================================

    def _get_database_size(self):
        """Obtiene el tamaño total de la base de datos en MB."""
        self.env.cr.execute("""
            SELECT pg_database_size(current_database()) / 1024.0 / 1024.0
        """)
        result = self.env.cr.fetchone()
        return result[0] if result else 0.0
    
    def _get_filestore_size(self):
        """Calcula el tamaño del directorio filestore en MB."""
        filestore_path = os.path.join(
            config['data_dir'],
            'filestore',
            self.env.cr.dbname
        )
        
        total_size = 0
        if os.path.exists(filestore_path):
            try:
                for dirpath, dirnames, filenames in os.walk(filestore_path):
                    for filename in filenames:
                        filepath = os.path.join(dirpath, filename)
                        if os.path.isfile(filepath):
                            total_size += os.path.getsize(filepath)
            except (OSError, IOError) as e:
                _logger.warning('Error al calcular tamaño de filestore: %s', str(e))
        
        return total_size / 1024.0 / 1024.0
    def _analyze_tables(self):
        """Analiza todas las tablas de la base de datos.

        Utiliza ``to_regclass()`` para filtrar únicamente relaciones que
        realmente existen.  ``pg_tables`` puede contener entradas que ya
        no son resolubles (p.ej. tablas temporales de otras sesiones o
        catálogo inconsistente), lo que provocaría errores en las
        funciones ``pg_*_size``.
        """
        self.env.cr.execute("""
            SELECT 
                schemaname,
                tablename,
                pg_total_relation_size(schemaname||'.'||tablename) / 1024.0 / 1024.0 as total_size,
                pg_relation_size(schemaname||'.'||tablename) / 1024.0 / 1024.0 as table_size,
                pg_indexes_size(schemaname||'.'||tablename) / 1024.0 / 1024.0 as index_size,
                COALESCE(pg_total_relation_size(schemaname||'.'||tablename) - 
                         pg_relation_size(schemaname||'.'||tablename) - 
                         pg_indexes_size(schemaname||'.'||tablename), 0) / 1024.0 / 1024.0 as toast_size
            FROM pg_tables
            WHERE schemaname = 'public'
              AND to_regclass(schemaname||'.'||tablename) IS NOT NULL
            ORDER BY pg_total_relation_size(schemaname||'.'||tablename) DESC
            LIMIT 20
        """)
        return self.env.cr.fetchall()
    

    def _get_registry_info(self):
        """Mapa modelo -> (tabla, descripción) con un único recorrido del registro."""
        return {
            name: (cls._table, cls._description or name)
            for name, cls in self.env.registry.items()
            if not cls._abstract
        }

    def _get_model_counts(self, table_names, registry_info):
        """Cuenta registros solo de las tablas indicadas (top 20 por tamaño).

        Evita COUNT(*) en tablas grandes: si el estimado de PostgreSQL es
        >= 50.000 filas se usa el estimado.
        """
        table_models = {
            table: (model_name, desc)
            for model_name, (table, desc) in registry_info.items()
            if table in table_names
        }

        self.env.cr.execute("""
            SELECT c.relname, c.reltuples
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind = 'r' AND n.nspname = 'public' AND c.relname = ANY(%s)
        """, (list(table_names),))
        estimates = {row[0]: int(row[1]) for row in self.env.cr.fetchall()}

        counts = {}
        for table, (model_name, model_desc) in table_models.items():
            estimate = estimates.get(table, 0)
            if estimate < 50000:
                try:
                    with self.env.cr.savepoint():
                        self.env.cr.execute('SELECT COUNT(*) FROM "%s"' % table)
                        count = self.env.cr.fetchone()[0]
                except Exception as e:
                    _logger.warning('No se pudo contar registros de tabla %s: %s', table, e)
                    count = max(estimate, 0)
            else:
                count = estimate
            counts[table] = {
                'count': count,
                'model_name': model_name,
                'model_desc': model_desc,
            }
        return counts

    def _get_fs_storages(self):
        """Almacenamientos de fs_storage: código -> datos.

        Devuelve {} si fs_storage no está instalado. Los storages con protocolo
        ``odoofs`` guardan en una subcarpeta del filestore: se tratan como locales.
        """
        if 'fs.storage' not in self.env:
            return {}
        return {
            storage.code: {
                'name': storage.name,
                'protocol': storage.protocol or '',
                'local': storage.protocol == 'odoofs',
            }
            for storage in self.env['fs.storage'].sudo().search([])
        }

    def _analyze_attachments(self, fs_storages):
        """Analiza los adjuntos por tipo de almacenamiento.

        Devuelve los totales de cabecera y una fila por almacenamiento
        (tipo, código, adjuntos, archivos físicos, espacio real y lógico).
        """
        cr = self.env.cr
        cr.execute("SELECT COUNT(*) FROM ir_attachment")
        total = cr.fetchone()[0]

        local_codes = [code for code, info in fs_storages.items() if info['local']]
        cr.execute(CLASSIFIED_ATTACHMENTS_CTE + """
            SELECT storage_kind, storage_code,
                   SUM(attachment_count), COUNT(*), SUM(file_size), SUM(logical_size)
            FROM (
                SELECT storage_kind, storage_code, file_key,
                       COUNT(*) AS attachment_count,
                       MAX(size) AS file_size,
                       SUM(size) AS logical_size
                FROM classified
                GROUP BY storage_kind, storage_code, file_key
            ) files
            GROUP BY storage_kind, storage_code
            ORDER BY SUM(file_size) DESC
        """, {'local_codes': local_codes})
        storages = [{
            'storage_kind': kind,
            'storage_code': code or '',
            'attachment_count': int(attachment_count or 0),
            'file_count': int(file_count or 0),
            'size': (size or 0) / MB,
            'logical_size': (logical_size or 0) / MB,
        } for kind, code, attachment_count, file_count, size, logical_size in cr.fetchall()]

        stats = {'total': total, 'storages': storages, 'local_codes': local_codes}
        for kind in ('db', 'filestore', 'external'):
            rows = [row for row in storages if row['storage_kind'] == kind]
            stats['%s_size' % kind] = sum(row['size'] for row in rows)
            stats['%s_count' % kind] = sum(row['attachment_count'] for row in rows)
        return stats

    def _create_storage_lines(self, attachment_stats, fs_storages):
        """Una línea por almacenamiento (BD, filestore y cada fs.storage)."""
        kind_names = dict(self.env['storage.analysis.storage']._fields['storage_kind'].selection)
        attachments_total = sum(row['size'] for row in attachment_stats['storages'])
        lines = []
        for row in attachment_stats['storages']:
            code = row['storage_code']
            info = fs_storages.get(code, {})
            if not code:
                name = kind_names[row['storage_kind']]
            elif info:
                name = info['name']
            else:
                name = _('%s (sin configurar)', code)
            lines.append((0, 0, {
                'storage_kind': row['storage_kind'],
                'storage_code': code,
                'storage_name': name,
                'protocol': info.get('protocol', ''),
                'attachment_count': row['attachment_count'],
                'file_count': row['file_count'],
                'total_size': row['size'],
                'logical_size': row['logical_size'],
                'size_percentage': row['size'] / attachments_total if attachments_total else 0.0,
            }))
        return lines

    def _create_table_lines(self, table_data, model_counts):
        """Crea las líneas de detalle por tabla (ya vienen ordenadas por tamaño)."""
        lines = []
        total_db_size = sum((row[2] or 0.0) for row in table_data)

        for rank, row in enumerate(table_data, start=1):
            schemaname, tablename, total_size, table_size, index_size, toast_size = row
            total_size = total_size or 0.0

            model_info = model_counts.get(tablename, {'count': 0, 'model_name': '', 'model_desc': ''})

            percentage = 0.0
            if total_db_size > 0:
                percentage = min(100.0, max((total_size / total_db_size) * 100.0, 0.0))

            lines.append((0, 0, {
                'rank': rank,
                'table_name': tablename,
                'model_name': model_info['model_name'],
                'model_description': model_info['model_desc'],
                'row_count': model_info['count'],
                'table_size': table_size,
                'index_size': index_size,
                'toast_size': toast_size,
                'total_size': total_size,
                'size_percentage': percentage / 100,
            }))

        return lines

    def _create_attachment_lines(self, attachment_stats):
        """Top 20 adjuntos individuales por tamaño en cada tipo de almacenamiento.

        Va por SQL para incluir los adjuntos de campos binarios (res_field), que
        la búsqueda del ORM oculta, y para no leer el contenido de los guardados en BD.
        """
        self.env.cr.execute(CLASSIFIED_ATTACHMENTS_CTE + """
            SELECT id, name, size, storage_kind, storage_code, res_model, res_id,
                   mimetype, create_date
            FROM (
                SELECT classified.*,
                       row_number() OVER (PARTITION BY storage_kind ORDER BY size DESC, id) AS rn
                FROM classified
                WHERE size >= %(min_size)s
            ) ranked
            WHERE rn <= 20
            ORDER BY size DESC
        """, {'local_codes': attachment_stats['local_codes'], 'min_size': int(0.01 * MB)})

        lines = []
        for (attachment_id, name, size, kind, code, res_model, res_id,
             mimetype, create_date) in self.env.cr.fetchall():
            lines.append((0, 0, {
                'attachment_id': attachment_id,
                'name': name,
                'file_size': size / MB,
                'storage_type': kind,
                'storage_code': code,
                'res_model': res_model,
                'res_id': res_id,
                'mimetype': mimetype,
                'create_date': create_date,
            }))
        return lines

    def _create_model_filetype_lines(self, registry_info, attachment_stats):
        """Desglose de adjuntos por modelo y tipo de archivo (top 20), separando
        el espacio por tipo de almacenamiento.

        Suma el tamaño de cada adjunto (un archivo compartido por varios adjuntos
        cuenta en cada uno), para atribuir el espacio a los modelos que lo generan.
        """
        self.env.cr.execute(CLASSIFIED_ATTACHMENTS_CTE + """
            SELECT
                res_model,
                mimetype,
                COUNT(*),
                SUM(size),
                COALESCE(SUM(size) FILTER (WHERE storage_kind = 'db'), 0),
                COALESCE(SUM(size) FILTER (WHERE storage_kind = 'filestore'), 0),
                COALESCE(SUM(size) FILTER (WHERE storage_kind = 'external'), 0),
                COUNT(*) FILTER (WHERE storage_kind = 'external')
            FROM classified
            WHERE res_model IS NOT NULL AND res_model <> ''
            GROUP BY res_model, mimetype
            ORDER BY SUM(size) DESC
            LIMIT 20
        """, {'local_codes': attachment_stats['local_codes']})
        rows = self.env.cr.fetchall()

        lines = []
        for (res_model, mimetype, count, size_bytes, db_bytes, filestore_bytes,
             external_bytes, external_count) in rows:
            total_size_mb = size_bytes / MB
            if total_size_mb < 0.01:  # Ignorar registros insignificantes
                continue
            o_mimetype = mimetype or ''
            # Normalizar tipo de archivo con agrupaciones informativas
            mimetype = o_mimetype.lower()
            if 'video' in mimetype:
                file_type = 'Video (.mp4, .avi, ...)'
            elif 'pdf' in mimetype:
                file_type = 'PDF (.pdf)'
            elif 'image' in mimetype:
                file_type = 'Imagen (.png, .jpg, ...)'
            elif any(x in mimetype for x in ['zip', 'compressed', 'tar', 'rar', '7z']):
                file_type = 'Comprimido (.zip, .rar, ...)'
            elif 'xml' in mimetype:
                file_type = 'XML (.xml)'
            elif any(x in mimetype for x in ['spreadsheet', 'excel', 'sheet', 'word', 'document', 'csv', 'plain']):
                file_type = 'Documentos (.xlsx, .docx, ...)'
            else:
                file_type = 'Otros'

            lines.append((0, 0, {
                'rank': len(lines) + 1,
                'res_model': res_model,
                'model_description': registry_info.get(res_model, (None, res_model))[1],
                'attach_file_type': o_mimetype,
                'file_type': file_type,
                'total_size': total_size_mb,
                'attachment_count': count,
                'db_size': db_bytes / MB,
                'filestore_size': filestore_bytes / MB,
                'external_size': external_bytes / MB,
                'external_count': external_count,
            }))
        return lines

    # ============================================================
    # CRECIMIENTO Y PURGA
    # ============================================================

    def _compute_growth_metrics(self):
        """Calcula crecimiento diario y fecha de llenado frente al análisis
        completado inmediatamente anterior. Procesa en orden de fecha, por lo
        que sirve también para recalcular en lote.
        """
        limit_mb = float(self.env['ir.config_parameter'].sudo().get_param(
            'storage_analyzer.storage_limit_mb', 0) or 0)
        for analysis in self.sorted(lambda a: (a.analysis_date, a.id)):
            previous = self.search([
                ('state', '=', 'done'),
                ('analysis_date', '<', analysis.analysis_date),
            ], limit=1)
            days = 0.0
            if previous:
                days = (analysis.analysis_date - previous.analysis_date).total_seconds() / 86400.0
            rate = percentage = 0.0
            database_rate = filestore_rate = external_rate = 0.0
            projected = False
            if previous and days >= 1 / 24:
                rate = (analysis.total_size - previous.total_size) / days
                database_rate = (analysis.database_size - previous.database_size) / days
                filestore_rate = (analysis.filestore_size - previous.filestore_size) / days
                # Antes del desglose el externo no se medía: compararlo daría un salto falso
                if analysis.has_storage_breakdown and previous.has_storage_breakdown:
                    external_rate = (analysis.attachments_external_size
                                     - previous.attachments_external_size) / days
                if previous.total_size > 0:
                    percentage = rate / previous.total_size * 100.0
                today = analysis.analysis_date.date()
                if limit_mb > 0:
                    if analysis.total_size >= limit_mb:
                        projected = today
                    elif rate > 0:
                        remaining_days = (limit_mb - analysis.total_size) / rate
                        if remaining_days < 36500:  # evita desbordar el rango de fechas
                            projected = today + timedelta(days=remaining_days)
            analysis.write({
                'daily_growth_rate': rate,
                'growth_percentage': percentage,
                'projected_full_date': projected,
                'database_daily_growth': database_rate,
                'filestore_daily_growth': filestore_rate,
                'external_daily_growth': external_rate,
            })

    def _purge_detail_lines(self):
        """Purga las líneas de detalle; las cabeceras nunca se borran.

        - Adjuntos individuales: solo se conservan los del análisis is_latest.
        - Tablas y adjuntos por modelo: completos para los últimos
          ``retention_days`` días; para los más antiguos, solo el último
          análisis de cada mes calendario y el is_latest.
        """
        cr = self.env.cr
        latest = self.search([('is_latest', '=', True)], limit=1)
        if latest:
            cr.execute(
                'DELETE FROM storage_analysis_attachment WHERE analysis_id <> %s',
                (latest.id,))

        retention_days = int(self.env['ir.config_parameter'].sudo().get_param(
            'storage_analyzer.retention_days', 30) or 0)
        if retention_days > 0:
            cutoff = fields.Datetime.now() - timedelta(days=retention_days)
            analyses = self.search([('state', '=', 'done'), ('has_detail', '=', True)],
                                   order='analysis_date desc, id desc')
            keep_months = set()
            seen_days = set()
            to_purge = self.browse()
            for analysis in analyses:
                month = (analysis.analysis_date.year, analysis.analysis_date.month)
                day = analysis.analysis_date.date()
                # Un solo detalle por día (el más reciente): las líneas se suman
                # al agrupar, así que dos análisis el mismo día duplicarían los totales.
                if day in seen_days:
                    to_purge |= analysis
                    continue
                seen_days.add(day)
                if analysis.is_latest or analysis.analysis_date >= cutoff:
                    # Los conservados también cubren su mes (evita guardar dos por mes).
                    keep_months.add(month)
                    continue
                if month in keep_months:
                    to_purge |= analysis
                else:
                    keep_months.add(month)
            if to_purge:
                _logger.info('Purgando detalle de %s análisis de almacenamiento antiguos...', len(to_purge))
                cr.execute('DELETE FROM storage_analysis_table WHERE analysis_id IN %s', (tuple(to_purge.ids),))
                cr.execute('DELETE FROM storage_analysis_model_filetype WHERE analysis_id IN %s', (tuple(to_purge.ids),))
                cr.execute('UPDATE storage_analysis SET has_detail = FALSE WHERE id IN %s', (tuple(to_purge.ids),))
        self.env.invalidate_all()

    def run_analysis(self):
        """Ejecuta el análisis completo de almacenamiento."""
        self.ensure_one()
        self.write({'state': 'running'})

        try:
            _logger.info('Iniciando análisis de almacenamiento: %s', self.name)

            # 1. Tamaño de la base de datos
            _logger.info('Calculando tamaño de base de datos...')
            db_size = self._get_database_size()

            # 2. Tamaño del filestore
            _logger.info('Calculando tamaño de filestore...')
            filestore_size = self._get_filestore_size()

            # 3. Análisis de tablas
            _logger.info('Analizando tablas...')
            table_data = self._analyze_tables()

            # 4. Conteos de modelos (solo las tablas del top 20)
            _logger.info('Contando registros por modelo...')
            registry_info = self._get_registry_info()
            model_counts = self._get_model_counts({row[1] for row in table_data}, registry_info)

            # 5. Análisis de adjuntos por tipo de almacenamiento
            _logger.info('Analizando adjuntos...')
            fs_storages = self._get_fs_storages()
            attachment_stats = self._analyze_attachments(fs_storages)

            # 6. Crear líneas de detalle
            _logger.info('Creando líneas de análisis...')
            table_lines = self._create_table_lines(table_data, model_counts)
            attachment_lines = self._create_attachment_lines(attachment_stats)
            model_filetype_lines = self._create_model_filetype_lines(registry_info, attachment_stats)
            storage_lines = self._create_storage_lines(attachment_stats, fs_storages)

            # 7. Actualizar registro principal
            self.write({
                'database_size': db_size,
                'filestore_size': filestore_size,
                'total_attachments': attachment_stats['total'],
                'attachments_store_size': attachment_stats['filestore_size'],
                'attachments_db_size': attachment_stats['db_size'],
                'attachments_external_size': attachment_stats['external_size'],
                'attachments_store_count': attachment_stats['filestore_count'],
                'attachments_db_count': attachment_stats['db_count'],
                'attachments_external_count': attachment_stats['external_count'],
                'has_storage_breakdown': True,
                'table_line_ids': [(5, 0, 0)] + table_lines,
                'attachment_line_ids': [(5, 0, 0)] + attachment_lines,
                'model_filetype_line_ids': [(5, 0, 0)] + model_filetype_lines,
                'storage_line_ids': [(5, 0, 0)] + storage_lines,
                'has_detail': True,
                'state': 'done',
                'note': _('Análisis completado exitosamente.'),
            })

            # 8. Crecimiento frente al análisis anterior
            self._compute_growth_metrics()

            # 9. Verificar umbrales de alerta
            self._check_thresholds()

            # 10. Purgar líneas de detalle antiguas
            self._purge_detail_lines()

            _logger.info('Análisis de almacenamiento completado: %s', self.name)

        except Exception as e:
            _logger.error('Error en análisis de almacenamiento: %s', str(e), exc_info=True)
            self.write({
                'state': 'error',
                'note': _('Error: %s') % str(e),
            })
            raise UserError(_('Error durante el análisis: %s') % str(e))

        return True

    def _check_thresholds(self):
        """Verifica los umbrales configurados y envía alertas si es necesario."""
        params = self.env['ir.config_parameter'].sudo()
        limit_mb = float(params.get_param('storage_analyzer.storage_limit_mb', 0))
        
        if not limit_mb:
            return
        
        warning_pct = float(params.get_param('storage_analyzer.threshold_warning', 70))
        critical_pct = float(params.get_param('storage_analyzer.threshold_critical', 85))
        
        usage_pct = (self.total_size / limit_mb) * 100
        
        if usage_pct >= critical_pct:
            self._send_alert('critical', usage_pct, limit_mb)
        elif usage_pct >= warning_pct:
            self._send_alert('warning', usage_pct, limit_mb)
    
    def _send_alert(self, level, usage_pct, limit_mb):
        """Envía una notificación de alerta.

        Solo envía el correo si la opción "Enviar correo de alerta" está activa
        en los ajustes. Los destinatarios configurados tienen prioridad; si no
        hay destinatarios explícitos, se recae en notificar a los
        administradores del sistema (comportamiento anterior).
        """
        params = self.env['ir.config_parameter'].sudo()
        if not params.get_param('storage_analyzer.enable_alert_email', 'True').lower() in ('1', 'true', 'yes'):
            _logger.info('Alerta de almacenamiento omitida: envío de correos deshabilitado.')
            return

        subject = _('Alerta de Almacenamiento: %s') % self.name

        # Destinatarios explícitos desde ir.config_parameter
        recipient_ids_str = params.get_param('storage_analyzer.alert_email_recipient_ids', '')
        recipient_ids = []
        if recipient_ids_str:
            try:
                recipient_ids = [int(x) for x in recipient_ids_str.split(',') if x.strip().isdigit()]
            except (ValueError, TypeError):
                _logger.warning('IDs de destinatarios de alerta inválidos: %s', recipient_ids_str)
                recipient_ids = []

        if recipient_ids:
            partners = self.env['res.partner'].sudo().browse(recipient_ids).exists()
        else:
            _logger.warning('No se enviará alerta de almacenamiento: no hay destinatarios configurados.')
            return

        if not partners:
            _logger.warning('No se encontraron destinatarios para la alerta de almacenamiento.')
            return

        if level == 'critical':
            body = _('''
                <p><strong>¡ALERTA CRÍTICA DE ALMACENAMIENTO!</strong></p>
                <p>El análisis <strong>%s</strong> ha detectado que el almacenamiento está al <strong>%.2f%%</strong> de su capacidad.</p>
                <ul>
                    <li>Límite configurado: %.2f MB (%.2f GB)</li>
                    <li>Uso actual: %.2f MB (%.2f GB)</li>
                    <li>Base de datos: %.2f MB</li>
                    <li>Filestore: %.2f MB</li>
                    <li>Almacenamiento externo (no cuenta para el límite): %.2f MB</li>
                </ul>
                <p>Se recomienda tomar acción inmediata para liberar espacio o aumentar el límite contratado.</p>
            ''') % (self.name, usage_pct, limit_mb, limit_mb/1024, 
                   self.total_size, self.total_size_gb,
                   self.database_size, self.filestore_size,
                   self.attachments_external_size)
        else:
            body = _('''
                <p><strong>Advertencia de Almacenamiento</strong></p>
                <p>El análisis <strong>%s</strong> ha detectado que el almacenamiento está al <strong>%.2f%%</strong> de su capacidad.</p>
                <ul>
                    <li>Límite configurado: %.2f MB (%.2f GB)</li>
                    <li>Uso actual: %.2f MB (%.2f GB)</li>
                    <li>Base de datos: %.2f MB</li>
                    <li>Filestore: %.2f MB</li>
                    <li>Almacenamiento externo (no cuenta para el límite): %.2f MB</li>
                </ul>
                <p>Monitoree el crecimiento y considere acciones preventivas.</p>
            ''') % (self.name, usage_pct, limit_mb, limit_mb/1024,
                   self.total_size, self.total_size_gb,
                   self.database_size, self.filestore_size,
                   self.attachments_external_size)
        
        self.message_post(
            body=Markup(body),
            subject=subject,
            partner_ids=partners.ids,
            message_type='notification',
        )
    

    @api.model
    def cron_daily_analysis(self):
        """Cron job para análisis diario automático."""
        enabled = self.env['ir.config_parameter'].sudo().get_param(
            'storage_analyzer.enable_auto_analysis', 'True')
        if str(enabled).lower() not in ('1', 'true', 'yes'):
            _logger.info('Análisis automático deshabilitado en los ajustes, omitiendo cron.')
            return True

        # Verificar si ya existe un análisis para hoy
        today = fields.Date.today()
        existing = self.search([
            ('analysis_date', '>=', today),
            ('state', '=', 'done'),
        ], limit=1)

        if existing:
            _logger.info('Ya existe un análisis para hoy, omitiendo cron.')
            return True

        # Crear nuevo análisis y ejecutarlo
        analysis = self.create({
            'analysis_date': fields.Datetime.now(),
        })

        try:
            analysis.run_analysis()
        except Exception as e:
            _logger.error('Error en análisis automático: %s', str(e))

        return True

    def action_view_spreadsheet_dashboard(self):
        """Abre directamente el Spreadsheet Dashboard correspondiente a Almacenamiento."""
        dashboard = self.env.ref('storage_analyzer.spreadsheet_dashboard_storage', raise_if_not_found=False)
        return {
            'type': 'ir.actions.client',
            'tag': 'action_spreadsheet_dashboard',
            'params': {
                'dashboard_id': dashboard.id if dashboard else False,
            },
            'context': {
                'params': {
                    'dashboard_id': dashboard.id if dashboard else False,
                }
            }
        }
