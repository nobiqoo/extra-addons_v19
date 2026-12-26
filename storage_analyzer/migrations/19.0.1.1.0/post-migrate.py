# -*- coding: utf-8 -*-
"""Migración 19.0.1.1.0: elimina storage.analysis.trend (su histórico pasa a
cabeceras de storage.analysis), calcula crecimiento/rank/has_detail, limpia
columnas y mensajes obsoletos y aplica la nueva política de purga.

Idempotente. No corre en instalaciones nuevas.
"""
import logging
from datetime import datetime, time

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Analysis = env['storage.analysis'].with_context(tracking_disable=True, mail_notrack=True)

    # a. Pasar el histórico de trend a cabeceras sin detalle
    cr.execute("SELECT to_regclass('storage_analysis_trend')")
    if cr.fetchone()[0]:
        cr.execute("""
            SELECT t.analysis_date, t.database_size, t.filestore_size, t.total_attachments
            FROM storage_analysis_trend t
            WHERE NOT EXISTS (
                SELECT 1 FROM storage_analysis a
                WHERE a.state = 'done' AND a.analysis_date::date = t.analysis_date
            )
            ORDER BY t.analysis_date
        """)
        vals_list = [{
            'state': 'done',
            'analysis_date': datetime.combine(day, time(12, 0)),
            'database_size': database_size or 0.0,
            'filestore_size': filestore_size or 0.0,
            'total_attachments': total_attachments or 0,
            'has_detail': False,
            'note': 'Migrado desde el histórico de tendencias.',
        } for day, database_size, filestore_size, total_attachments in cr.fetchall()]
        if vals_list:
            _logger.info('Migrando %s tendencias a storage.analysis', len(vals_list))
            Analysis.create(vals_list)
    # El crecimiento y is_latest son campos nuevos/cambiados: se recalculan siempre
    done = Analysis.search([('state', '=', 'done')], order='analysis_date, id')
    done._compute_growth_metrics()
    Analysis._recompute_latest()
    cr.execute("DROP TABLE IF EXISTS storage_analysis_trend CASCADE")

    # b. has_detail en análisis que conservan líneas
    cr.execute("""
        UPDATE storage_analysis SET has_detail = TRUE
        WHERE id IN (SELECT analysis_id FROM storage_analysis_table)
           OR id IN (SELECT analysis_id FROM storage_analysis_model_filetype)
    """)

    # c. rank por tamaño dentro de cada análisis
    for table in ('storage_analysis_table', 'storage_analysis_model_filetype'):
        cr.execute("""
            UPDATE %s l SET rank = r.rn
            FROM (
                SELECT id, row_number() OVER (PARTITION BY analysis_id ORDER BY total_size DESC, id) AS rn
                FROM %s
            ) r
            WHERE l.id = r.id
        """ % (table, table))

    # d. Columnas eliminadas
    for table in ('storage_analysis_table', 'storage_analysis_attachment', 'storage_analysis_model_filetype'):
        cr.execute("ALTER TABLE %s DROP COLUMN IF EXISTS is_latest" % table)
    cr.execute("ALTER TABLE storage_analysis DROP COLUMN IF EXISTS ref_id")
    cr.execute("ALTER TABLE storage_analysis DROP COLUMN IF EXISTS table_count")

    # e. Mensajes de tracking y actividades que ya no se generan
    cr.execute("""
        DELETE FROM mail_message
        WHERE model = 'storage.analysis'
          AND id IN (SELECT mail_message_id FROM mail_tracking_value)
    """)
    cr.execute("DELETE FROM mail_activity WHERE res_model = 'storage.analysis'")

    # f. Nueva política de purga (un fallo no debe abortar la actualización)
    try:
        with cr.savepoint():
            env['storage.analysis']._purge_detail_lines()
    except Exception:
        _logger.exception('No se pudo aplicar la purga de detalle de storage.analysis')
