# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MagMediaLesson(models.Model):
    """Lo que el equipo y el asistente aprenden: correcciones de relaciones de cuentas, reglas de
    la norma, errores de cálculo y criterios del cliente. Las lecciones aprendidas se usan en la
    relación de cuentas (reglas por prefijo) y se le entregan al asistente en cada consulta."""
    _name = 'mag.media.lesson'
    _description = 'Lección aprendida de medios magnéticos'
    _inherit = ['mail.thread']
    _order = 'state, use_count desc, id desc'

    name = fields.Char('Título', required=True, tracking=True)
    content = fields.Text('Lección', required=True, tracking=True,
                          help='Escríbala para que la entienda alguien que no vio el caso: qué pasó y qué hacer.')
    kind = fields.Selection([
        ('correction', 'Corrección de relación de cuentas'),
        ('rule', 'Regla de relación de cuentas'),
        ('norm', 'Regla de la norma'),
        ('calc', 'Cálculo o validación'),
        ('other', 'Otro criterio'),
    ], string='Tipo', required=True, default='other', tracking=True)
    state = fields.Selection([
        ('proposed', 'Propuesta'),
        ('learned', 'Aprendida'),
        ('rejected', 'Descartada'),
    ], string='Estado', required=True, default='proposed', tracking=True)
    origin = fields.Selection([
        ('manual', 'Manual'),
        ('proposal', 'Corrección de una propuesta'),
        ('chat', 'Conversación con el asistente'),
        ('run', 'Hallazgo de una ejecución'),
        ('resolution', 'Resolución'),
    ], string='Origen', default='manual', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', default=lambda self: self.env.company)
    format_code = fields.Char('Formato', help='Código del formato al que aplica (vacío = todos).')
    concept_code = fields.Char('Concepto')
    column_key = fields.Char('Letra')
    account_prefix = fields.Char(
        'Prefijo de cuenta', help='Para reglas de relación: cuentas que empiezan por este prefijo.')
    resolution_id = fields.Many2one('mag.media.resolution', 'Resolución')
    tax_year = fields.Integer('Desde el año gravable', aggregator=None)
    user_id = fields.Many2one('res.users', 'Registrada por', default=lambda self: self.env.user)
    approved_by_id = fields.Many2one('res.users', 'Aprobada por', readonly=True)
    approved_on = fields.Datetime('Aprobada el', readonly=True)
    use_count = fields.Integer('Veces usada', readonly=True)

    @api.constrains('kind', 'account_prefix', 'format_code', 'concept_code', 'column_key')
    def _check_rule(self):
        for lesson in self:
            if lesson.kind == 'rule' and not (lesson.account_prefix and lesson.format_code
                                              and lesson.concept_code and lesson.column_key):
                raise UserError(_('Una regla de relación de cuentas necesita prefijo de cuenta, formato, '
                                  'concepto y letra.'))

    def action_learn(self):
        self.write({'state': 'learned', 'approved_by_id': self.env.user.id, 'approved_on': fields.Datetime.now()})

    def action_reject(self):
        self.write({'state': 'rejected', 'approved_by_id': self.env.user.id, 'approved_on': fields.Datetime.now()})

    def action_reset(self):
        self.write({'state': 'proposed', 'approved_by_id': False, 'approved_on': False})

    @api.model
    def _applicable(self, format_code=None, account_code=None, kinds=None, limit=60):
        domain = [('state', '=', 'learned'), ('company_id', 'in', [False, self.env.company.id])]
        if kinds:
            domain.append(('kind', 'in', kinds))
        lessons = self.search(domain)
        if format_code:
            lessons = lessons.filtered(lambda l: not l.format_code or l.format_code == format_code)
        if account_code:
            lessons = lessons.filtered(
                lambda l: not l.account_prefix or str(account_code).startswith(l.account_prefix))
        return lessons[:limit]

    @api.model
    def _rule_for_account(self, account_code):
        """Regla aprendida más específica (prefijo más largo) para una cuenta."""
        rules = self._applicable(account_code=account_code, kinds=['rule'], limit=500).filtered('account_prefix')
        return rules.sorted(lambda r: len(r.account_prefix), reverse=True)[:1]

    def _serialize(self):
        return [{
            'id': lesson.id,
            'tipo': dict(self._fields['kind'].selection).get(lesson.kind),
            'titulo': lesson.name,
            'leccion': lesson.content,
            'formato': lesson.format_code or '',
            'concepto': lesson.concept_code or '',
            'letra': lesson.column_key or '',
            'prefijo_cuenta': lesson.account_prefix or '',
        } for lesson in self]

    def _mark_used(self):
        for lesson in self:
            lesson.sudo().use_count += 1
