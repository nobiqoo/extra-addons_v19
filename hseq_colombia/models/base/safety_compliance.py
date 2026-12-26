# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class SafetyRegulation(models.Model):
    """Norma o requisito aplicable."""
    _name = 'safety.regulation'
    _description = 'Norma / requisito legal'
    _inherit = ['mail.thread']
    _order = 'year desc, name'

    name = fields.Char('Norma', required=True, help='Ej.: Resolución 0312 de 2019')
    title = fields.Char('Título / asunto', required=True)
    year = fields.Integer('Año')
    issuer = fields.Char('Entidad que la expide')
    country_id = fields.Many2one('res.country', 'País')
    category = fields.Selection([
        ('sst', 'Seguridad y salud en el trabajo'),
        ('environment', 'Ambiental'),
        ('quality', 'Calidad'),
        ('road_safety', 'Seguridad vial'),
        ('other', 'Otra'),
    ], string='Categoría', default='sst', required=True)
    status = fields.Selection([
        ('in_force', 'Vigente'), ('partially_repealed', 'Derogada parcialmente'),
        ('repealed', 'Derogada'),
    ], string='Vigencia', default='in_force', required=True, tracking=True)
    url = fields.Char('Enlace')
    description = fields.Text('Descripción')
    active = fields.Boolean(default=True, string='Activo')
    compliance_ids = fields.One2many('safety.compliance', 'regulation_id', 'Evaluaciones')

    @api.depends('name', 'title')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = ' – '.join(filter(None, [rec.name, rec.title]))


class SafetyCompliance(models.Model):
    """Evaluación de cumplimiento de una norma."""
    _name = 'safety.compliance'
    _description = 'Evaluación de cumplimiento legal'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    date = fields.Date('Fecha de evaluación', required=True, default=fields.Date.context_today)
    regulation_id = fields.Many2one('safety.regulation', 'Norma', required=True)
    article = fields.Char('Artículo(s)')
    requirement = fields.Text('Requisito')
    evidence = fields.Text('Evidencia de cumplimiento')
    compliance_status = fields.Selection([
        ('compliant', 'Cumple'), ('partial', 'Cumple parcialmente'),
        ('non_compliant', 'No cumple'), ('not_applicable', 'No aplica'),
    ], string='Resultado', required=True, default='compliant', tracking=True)
    assessor_id = fields.Many2one('res.users', 'Evaluador', default=lambda self: self.env.user)
    responsible_id = fields.Many2one('res.users', 'Responsable del requisito')
    next_assessment_date = fields.Date('Próxima evaluación')
    action_ids = fields.One2many('safety.action', 'compliance_id', 'Acciones')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safety.compliance') or '/'
        return super().create(vals_list)

    def action_create_action(self):
        self.ensure_one()
        return {
            'name': _('Nueva acción'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.action',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_compliance_id': self.id,
                'default_company_id': self.company_id.id,
                'default_name': _('Cerrar brecha: %s', self.regulation_id.display_name),
            },
        }
