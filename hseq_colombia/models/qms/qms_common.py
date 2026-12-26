# -*- coding: utf-8 -*-
"""Constantes y utilidades compartidas del Sistema de Gestión de Calidad."""
from odoo import fields

MANAGEMENT_SYSTEMS = [
    ('sst', 'SST (Decreto 1072 / ISO 45001)'),
    ('quality', 'Calidad (ISO 9001)'),
    ('environment', 'Ambiental (ISO 14001)'),
    ('integrated', 'Integrado (HSEQ)'),
]
QUALITY_SYSTEMS = ('quality', 'integrated')
SST_SYSTEMS = ('sst', 'integrated')

PROCESS_TYPES = [
    ('strategic', 'Estratégico'),
    ('missional', 'Misional'),
    ('support', 'De apoyo'),
    ('evaluation', 'De evaluación y mejora'),
]


def management_system_field(default='sst', **kw):
    return fields.Selection(MANAGEMENT_SYSTEMS, string='Sistema de gestión', default=default, required=True,
                            index=True, tracking=kw.pop('tracking', False), **kw)


def html_is_empty(value):
    if not value:
        return True
    from odoo.tools import html2plaintext
    return not html2plaintext(value).strip()
