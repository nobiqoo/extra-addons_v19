from odoo import fields, models


class HseqProcess(models.Model):
    _name = 'hseq.process'
    _description = 'Proceso (mapa de procesos)'
    _order = 'company_id, sequence, name'
    _check_company_auto = True

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Proceso', required=True)
    code = fields.Char(string='Código')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, index=True,
        default=lambda self: self.env.company)
    process_type = fields.Selection([
        ('strategic', 'Estratégico'),
        ('mission', 'Misional'),
        ('support', 'De apoyo'),
        ('evaluation', 'De evaluación y control'),
    ], string='Tipo', required=True, default='mission')
    owner_id = fields.Many2one(
        'res.users', string='Dueño del proceso', domain=[('share', '=', False)])
    parent_id = fields.Many2one(
        'hseq.process', string='Proceso padre', check_company=True, index=True)
    child_ids = fields.One2many('hseq.process', 'parent_id', string='Subprocesos')
    description = fields.Html(string='Objetivo y alcance')

    _code_company_unique = models.Constraint(
        'unique(code, company_id)',
        'El código del proceso ya existe en la compañía.',
    )
