# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class SafetyLocation(models.Model):
    """Sede, área o zona donde ocurren eventos, inspecciones y trabajos."""
    _name = 'safety.location'
    _description = 'Ubicación de SST'
    _parent_name = 'parent_id'
    _parent_store = True
    _rec_name = 'complete_name'
    _order = 'complete_name'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True)
    complete_name = fields.Char('Nombre completo', compute='_compute_complete_name', store=True,
                                recursive=True)
    location_type = fields.Selection([
        ('site', 'Sede'), ('area', 'Área'), ('zone', 'Zona / puesto'),
    ], string='Tipo', required=True, default='site')
    parent_id = fields.Many2one('safety.location', 'Pertenece a', index=True, ondelete='restrict',
                                check_company=True)
    parent_path = fields.Char(index=True, string='Ruta jerárquica')
    child_ids = fields.One2many('safety.location', 'parent_id', 'Sububicaciones')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    partner_id = fields.Many2one('res.partner', 'Dirección')
    responsible_id = fields.Many2one('res.users', 'Responsable')
    active = fields.Boolean(default=True, string='Activo')
    notes = fields.Text('Notas')

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for rec in self:
            rec.complete_name = ('%s / %s' % (rec.parent_id.complete_name, rec.name)
                                 if rec.parent_id else rec.name)

    @api.constrains('parent_id')
    def _check_parent(self):
        if self._has_cycle():
            raise ValidationError(_('Una ubicación no puede pertenecer a sí misma.'))
