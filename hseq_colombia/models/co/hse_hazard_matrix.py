# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError

ND = [('0', '0 – Bajo (sin valor)'), ('2', '2 – Medio'), ('6', '6 – Alto'), ('10', '10 – Muy alto')]
NE = [('1', '1 – Esporádica'), ('2', '2 – Ocasional'), ('3', '3 – Frecuente'), ('4', '4 – Continua')]
NC = [('10', '10 – Leve'), ('25', '25 – Grave'), ('60', '60 – Muy grave'), ('100', '100 – Mortal o catastrófico')]
NP_LEVEL = [('MA', 'Muy alto'), ('A', 'Alto'), ('M', 'Medio'), ('B', 'Bajo')]
NR_LEVEL = [('I', 'I'), ('II', 'II'), ('III', 'III'), ('IV', 'IV')]
ACCEPTABILITY = {
    'I': 'No aceptable',
    'II': 'No aceptable o aceptable con control específico',
    'III': 'Mejorable',
    'IV': 'Aceptable',
}


def gtc45_probability_level(np_value):
    if np_value >= 24:
        return 'MA'
    if np_value >= 10:
        return 'A'
    if np_value >= 6:
        return 'M'
    return 'B'


def gtc45_risk_level(nr_value):
    if nr_value >= 600:
        return 'I'
    if nr_value >= 150:
        return 'II'
    if nr_value >= 40:
        return 'III'
    return 'IV'


class HseHazardClassification(models.Model):
    _name = 'hse.hazard.classification'
    _description = 'Clasificación de peligros (GTC 45)'
    _order = 'sequence, name'

    name = fields.Char('Clasificación', required=True)
    sequence = fields.Integer(default=10, string='Secuencia')
    type_ids = fields.One2many('hse.hazard.type', 'classification_id', 'Descripciones')


class HseHazardType(models.Model):
    _name = 'hse.hazard.type'
    _description = 'Descripción de peligro (GTC 45)'
    _order = 'classification_id, sequence, name'

    name = fields.Char('Descripción', required=True)
    sequence = fields.Integer(default=10, string='Secuencia')
    classification_id = fields.Many2one('hse.hazard.classification', 'Clasificación', required=True,
                                        ondelete='cascade')
    active = fields.Boolean(default=True, string='Activo')


class HseHazardMatrix(models.Model):
    _name = 'hse.hazard.matrix'
    _description = 'Matriz de peligros y valoración de riesgos (GTC 45)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, default=lambda self: _('Matriz de peligros'))
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True)
    version = fields.Integer('Versión', default=1)
    date = fields.Date('Fecha de elaboración', required=True, default=fields.Date.context_today)
    next_review_date = fields.Date('Próxima revisión')
    responsible_id = fields.Many2one('res.users', 'Responsable', default=lambda self: self.env.user)
    participant_ids = fields.Many2many('hr.employee', string='Participantes',
                                       help='Participación de todos los niveles de la empresa (estándar 4.1.2).')
    arl_support = fields.Boolean('Elaborada con acompañamiento de la ARL')
    line_ids = fields.One2many('hse.hazard.matrix.line', 'matrix_id', 'Peligros', copy=True)
    count_i = fields.Integer('Nivel I', compute='_compute_counts')
    count_ii = fields.Integer('Nivel II', compute='_compute_counts')
    count_iii = fields.Integer('Nivel III', compute='_compute_counts')
    count_iv = fields.Integer('Nivel IV', compute='_compute_counts')
    state = fields.Selection([('draft', 'En elaboración'), ('approved', 'Aprobada'), ('obsolete', 'Reemplazada')],
                             default='draft', required=True, tracking=True, string='Estado')

    @api.depends('line_ids.nr_level')
    def _compute_counts(self):
        for rec in self:
            levels = rec.line_ids.mapped('nr_level')
            rec.count_i = levels.count('I')
            rec.count_ii = levels.count('II')
            rec.count_iii = levels.count('III')
            rec.count_iv = levels.count('IV')

    def action_approve(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('La matriz no tiene peligros identificados.'))
            incomplete = rec.line_ids.filtered(lambda l: not (l.nd and l.ne and l.nc))
            if incomplete:
                raise UserError(_('Hay %s peligros sin valorar (ND, NE o NC).', len(incomplete)))
        self.write({'state': 'approved'})

    def action_new_version(self):
        self.ensure_one()
        new = self.copy({'version': self.version + 1, 'date': fields.Date.context_today(self), 'state': 'draft'})
        self.state = 'obsolete'
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': new.id, 'view_mode': 'form'}

    def action_reset(self):
        self.write({'state': 'draft'})


class HseHazardMatrixLine(models.Model):
    _name = 'hse.hazard.matrix.line'
    _description = 'Peligro identificado (GTC 45)'
    _order = 'matrix_id, sequence, id'

    matrix_id = fields.Many2one('hse.hazard.matrix', required=True, ondelete='cascade', index=True, string='Matriz')
    company_id = fields.Many2one(related='matrix_id.company_id', store=True, string='Compañía')
    sequence = fields.Integer(default=10, string='Secuencia')
    process = fields.Char('Proceso', required=True)
    zone = fields.Char('Zona / lugar')
    activity = fields.Char('Actividad', required=True)
    task = fields.Char('Tarea')
    routine = fields.Boolean('Rutinaria', default=True)
    job_ids = fields.Many2many('hr.job', string='Cargos expuestos')
    exposed_count = fields.Integer('N.º de expuestos')
    classification_id = fields.Many2one('hse.hazard.classification', 'Clasificación', required=True)
    hazard_type_id = fields.Many2one('hse.hazard.type', 'Peligro',
                                     domain="[('classification_id', '=', classification_id)]")
    description = fields.Char('Descripción del peligro', required=True)
    effects = fields.Text('Efectos posibles')
    control_source = fields.Text('Controles existentes: fuente')
    control_medium = fields.Text('Controles existentes: medio')
    control_individual = fields.Text('Controles existentes: individuo')
    nd = fields.Selection(ND, 'Nivel de deficiencia (ND)')
    ne = fields.Selection(NE, 'Nivel de exposición (NE)')
    np_value = fields.Integer('Nivel de probabilidad (NP)', compute='_compute_levels', store=True)
    np_level = fields.Selection(NP_LEVEL, 'Interpretación NP', compute='_compute_levels', store=True)
    nc = fields.Selection(NC, 'Nivel de consecuencia (NC)')
    nr_value = fields.Integer('Nivel de riesgo (NR)', compute='_compute_levels', store=True)
    nr_level = fields.Selection(NR_LEVEL, 'Interpretación NR', compute='_compute_levels', store=True)
    acceptability = fields.Char('Aceptabilidad', compute='_compute_levels', store=True)
    worst_consequence = fields.Char('Peor consecuencia')
    legal_requirement = fields.Boolean('Existe requisito legal específico')
    ctrl_elimination = fields.Text('Eliminación')
    ctrl_substitution = fields.Text('Sustitución')
    ctrl_engineering = fields.Text('Controles de ingeniería')
    ctrl_administrative = fields.Text('Controles administrativos, señalización, advertencias')
    ctrl_ppe = fields.Text('EPP')
    action_ids = fields.One2many('safety.action', 'hse_hazard_line_id', 'Acciones')

    @api.depends('nd', 'ne', 'nc')
    def _compute_levels(self):
        for rec in self:
            if rec.nd and rec.ne:
                np_value = int(rec.nd) * int(rec.ne)
                rec.np_value = np_value
                rec.np_level = gtc45_probability_level(np_value)
            else:
                rec.np_value = 0
                rec.np_level = False
            if rec.nd and rec.ne and rec.nc:
                nr_value = rec.np_value * int(rec.nc)
                rec.nr_value = nr_value
                rec.nr_level = gtc45_risk_level(nr_value)
                rec.acceptability = ACCEPTABILITY[rec.nr_level]
            else:
                rec.nr_value = 0
                rec.nr_level = False
                rec.acceptability = False

    @api.onchange('hazard_type_id')
    def _onchange_hazard_type(self):
        if self.hazard_type_id and not self.description:
            self.description = self.hazard_type_id.name

    def action_create_action(self):
        self.ensure_one()
        return {
            'name': _('Nueva acción'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.action',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_hse_hazard_line_id': self.id,
                'default_company_id': self.company_id.id,
                'default_action_type': 'preventive',
                'default_name': _('Intervenir: %s', self.description),
            },
        }
