# -*- coding: utf-8 -*-

from odoo import models, fields


class ProjectProcess(models.Model):
    _name = 'project.process'
    _description = 'Proceso de Proyecto'
    _order = 'sequence, name'

    name = fields.Char(
        string='Nombre',
        required=True,
    )
    sequence = fields.Integer(
        string='Secuencia',
        default=10,
    )
    active = fields.Boolean(
        string='Activo',
        default=True,
    )

    _name_uniq = models.Constraint(
        'UNIQUE (name)',
        'El nombre del proceso debe ser único.',
    )
