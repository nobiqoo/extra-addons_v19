# -*- coding: utf-8 -*-
"""Migración 19.0.1.2.0: desglose del almacenamiento por tipo (BD, filestore,
almacenamiento externo).

Los análisis anteriores no tienen desglose (has_storage_breakdown = False):
su attachments_store_size incluía también los adjuntos externos y no se puede
reconstruir. Sí se recalcula el crecimiento diario de BD y filestore, que se
obtiene de campos que ya existían.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    done = env['storage.analysis'].search([('state', '=', 'done')], order='analysis_date, id')
    _logger.info('Recalculando crecimiento por tipo de almacenamiento en %s análisis', len(done))
    done._compute_growth_metrics()
