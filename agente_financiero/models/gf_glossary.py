# -*- coding: utf-8 -*-
from odoo import fields, models


class GfGlossary(models.Model):
    _name = 'gf.glossary'
    _description = 'Glosario financiero'
    _order = 'name'

    name = fields.Char(string='Término', required=True, translate=True)
    definition = fields.Text(string='Explicación en una línea', required=True, translate=True)
