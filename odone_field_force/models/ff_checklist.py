# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

CHECKLIST_STAGES = [
    ('before', 'Cómo encontré el punto'),
    ('after', 'Cómo entregué el punto'),
]


class FfChecklistTemplate(models.Model):
    _name = 'ff.checklist.template'
    _description = 'Checklist de visita'
    _order = 'stage, sequence, id'

    name = fields.Char(string='Checklist', required=True)
    sequence = fields.Integer(default=10)
    stage = fields.Selection(CHECKLIST_STAGES, string='Momento', required=True, default='before')
    partner_ids = fields.Many2many(
        'res.partner', 'ff_checklist_partner_rel', 'template_id', 'partner_id',
        string='Clientes o cadenas',
        help="Clientes a cuyos puntos aplica. Vacío: aplica a los puntos que no tengan uno propio.")
    min_photos = fields.Integer(string='Mínimo de fotos', default=1)
    question_ids = fields.One2many('ff.checklist.question', 'template_id', string='Preguntas', copy=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Compañía', default=lambda self: self.env.company)

    @api.constrains('min_photos')
    def _check_min_photos(self):
        for template in self:
            if template.min_photos < 0:
                raise ValidationError(_("El mínimo de fotos no puede ser negativo."))

    @api.model
    def _for_partner(self, partner, stage):
        """Checklist que aplica a un punto: el de su cliente o, si no hay, el general."""
        templates = self.search([('stage', '=', stage)])
        owners = partner | partner.commercial_partner_id
        specific = templates.filtered(lambda t: t.partner_ids & owners)
        return (specific or templates.filtered(lambda t: not t.partner_ids))[:1]


class FfChecklistQuestion(models.Model):
    _name = 'ff.checklist.question'
    _description = 'Pregunta del checklist'
    _order = 'sequence, id'

    template_id = fields.Many2one('ff.checklist.template', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Pregunta', required=True)
    answer_type = fields.Selection([
        ('yesno', 'Sí / No'),
        ('number', 'Número'),
        ('selection', 'Lista'),
        ('text', 'Texto'),
    ], string='Tipo de respuesta', required=True, default='yesno')
    options = fields.Text(string='Opciones', help="Para preguntas de lista: una opción por línea.")
    required = fields.Boolean(string='Obligatoria', default=True)

    @api.constrains('answer_type', 'options')
    def _check_options(self):
        for question in self:
            if question.answer_type == 'selection' and not question._option_list():
                raise ValidationError(_("La pregunta «%s» es de lista y necesita opciones.", question.name))

    def _option_list(self):
        self.ensure_one()
        return [line.strip() for line in (self.options or '').splitlines() if line.strip()]


class FfVisitAnswer(models.Model):
    _name = 'ff.visit.answer'
    _description = 'Respuesta del checklist'
    _order = 'visit_id, stage, sequence, id'

    visit_id = fields.Many2one('ff.visit', string='Visita', required=True, ondelete='cascade', index=True)
    question_id = fields.Many2one('ff.checklist.question', string='Pregunta', required=True, ondelete='restrict')
    stage = fields.Selection(related='question_id.template_id.stage', string='Momento', store=True)
    sequence = fields.Integer(related='question_id.sequence', store=True)
    value = fields.Char(string='Respuesta')
    value_number = fields.Float(string='Valor numérico')

    _visit_question_uniq = models.Constraint(
        'unique(visit_id, question_id)', 'La pregunta ya tiene respuesta en esta visita.')
