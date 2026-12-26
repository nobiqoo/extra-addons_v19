# -*- coding: utf-8 -*-

from odoo import models, fields, _


class ProjectTaskTemplate(models.Model):
    _name = 'project.task.template'

    name = fields.Char(
        string='Nombre',
        required=True
    )
    template = fields.Html(
        string='Plantilla'
    )
