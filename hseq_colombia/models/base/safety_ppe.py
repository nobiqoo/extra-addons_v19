# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class SafetyPPE(models.Model):
    _name = 'safety.ppe'
    _description = 'Elemento de protección personal'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, tracking=True)
    code = fields.Char('Código')
    active = fields.Boolean(default=True, string='Activo')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    ppe_type = fields.Selection([
        ('head', 'Protección de cabeza'),
        ('eye', 'Protección visual / facial'),
        ('respiratory', 'Protección respiratoria'),
        ('hand', 'Protección de manos'),
        ('foot', 'Protección de pies'),
        ('fall', 'Protección contra caídas'),
        ('hearing', 'Protección auditiva'),
        ('body', 'Protección corporal / ropa de trabajo'),
        ('other', 'Otro'),
    ], string='Tipo', required=True, default='other')
    description = fields.Text('Descripción / norma técnica')
    lifespan_days = fields.Integer('Vida útil (días)',
                                   help='Se usa para calcular la fecha de reposición en cada entrega. '
                                        '0 = sin reposición programada.')
    quantity = fields.Integer('Existencias', tracking=True)
    min_quantity = fields.Integer('Existencia mínima')
    low_stock = fields.Boolean('Bajo mínimo', compute='_compute_low_stock', search='_search_low_stock')
    assignment_ids = fields.One2many('safety.ppe.assignment', 'ppe_id', 'Entregas')
    assigned_count = fields.Integer('Entregados vigentes', compute='_compute_assigned_count')
    department_id = fields.Many2one('hr.department', 'Departamento', check_company=True)
    notes = fields.Text('Notas')

    @api.depends('quantity', 'min_quantity')
    def _compute_low_stock(self):
        for rec in self:
            rec.low_stock = rec.quantity <= rec.min_quantity

    def _search_low_stock(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        self.env.cr.execute('SELECT id FROM safety_ppe WHERE quantity <= min_quantity')
        ids = [r[0] for r in self.env.cr.fetchall()]
        positive = (operator == '=') == value
        return [('id', 'in' if positive else 'not in', ids)]

    def _compute_assigned_count(self):
        data = self.env['safety.ppe.assignment']._read_group(
            [('ppe_id', 'in', self.ids), ('state', '=', 'assigned')],
            ['ppe_id'], ['quantity:sum'])
        counts = {ppe.id: qty for ppe, qty in data}
        for rec in self:
            rec.assigned_count = counts.get(rec.id, 0)

    @api.constrains('quantity', 'min_quantity', 'lifespan_days')
    def _check_non_negative(self):
        for rec in self:
            if rec.quantity < 0 or rec.min_quantity < 0 or rec.lifespan_days < 0:
                raise ValidationError(_('Las cantidades y la vida útil no pueden ser negativas.'))

    @api.onchange('quantity', 'min_quantity')
    def _onchange_quantity(self):
        if self.name and self.quantity <= self.min_quantity:
            return {'warning': {
                'title': _('Existencias bajas'),
                'message': _('Las existencias están en el mínimo o por debajo.'),
            }}


class SafetyPPEAssignment(models.Model):
    _name = 'safety.ppe.assignment'
    _description = 'Entrega de EPP'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'issue_date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    ppe_id = fields.Many2one('safety.ppe', 'EPP', required=True, check_company=True, tracking=True)
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, check_company=True,
                                  tracking=True)
    department_id = fields.Many2one('hr.department', related='employee_id.department_id', store=True, string='Departamento')
    quantity = fields.Integer('Cantidad', default=1, required=True)
    issue_date = fields.Date('Fecha de entrega', required=True, default=fields.Date.context_today)
    replacement_date = fields.Date('Fecha de reposición', compute='_compute_replacement_date',
                                   store=True, readonly=False)
    return_date = fields.Date('Fecha de devolución', readonly=True, copy=False)
    reason = fields.Selection([
        ('new', 'Dotación inicial'),
        ('replacement', 'Reposición por vida útil'),
        ('damage', 'Reposición por daño'),
        ('loss', 'Reposición por pérdida'),
    ], string='Motivo', default='new', required=True)
    condition_on_return = fields.Selection([
        ('good', 'Bueno'), ('fair', 'Regular'), ('poor', 'Malo'),
        ('damaged', 'Dañado'), ('lost', 'Perdido'),
    ], string='Estado al devolver', copy=False)
    training_given = fields.Boolean('Se capacitó en uso y mantenimiento')
    signature = fields.Binary('Firma del trabajador', copy=False, attachment=True)
    signed_on = fields.Datetime('Firmado el', readonly=True, copy=False)
    notes = fields.Text('Notas')
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('assigned', 'Entregado'),
        ('returned', 'Devuelto'),
        ('lost', 'Perdido'),
        ('damaged', 'Dañado'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    @api.depends('issue_date', 'ppe_id.lifespan_days')
    def _compute_replacement_date(self):
        for rec in self:
            if rec.issue_date and rec.ppe_id.lifespan_days:
                rec.replacement_date = rec.issue_date + timedelta(days=rec.ppe_id.lifespan_days)
            else:
                rec.replacement_date = False

    @api.constrains('quantity')
    def _check_quantity(self):
        for rec in self:
            if rec.quantity <= 0:
                raise ValidationError(_('La cantidad entregada debe ser mayor que cero.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safety.ppe.assignment') or '/'
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('signature'):
            vals['signed_on'] = fields.Datetime.now()
        return super().write(vals)

    def action_assign(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('La entrega %s ya fue procesada.', rec.name))
            if rec.ppe_id.quantity < rec.quantity:
                raise UserError(_('No hay existencias suficientes de %s (disponibles: %s).',
                                  rec.ppe_id.name, rec.ppe_id.quantity))
            if not rec.signature:
                raise UserError(_('Falta la firma del trabajador en la entrega %s.', rec.name))
            rec.ppe_id.quantity -= rec.quantity
            rec.state = 'assigned'

    def _close(self, state, condition, restock):
        for rec in self:
            if rec.state != 'assigned':
                raise UserError(_('Solo se pueden cerrar entregas vigentes.'))
            if restock:
                rec.ppe_id.quantity += rec.quantity
            rec.write({'state': state, 'return_date': fields.Date.context_today(rec),
                       'condition_on_return': condition or rec.condition_on_return})

    def action_return(self):
        for rec in self:
            reusable = rec.condition_on_return in ('good', 'fair')
            rec._close('returned', rec.condition_on_return or 'good', reusable)

    def action_mark_lost(self):
        self._close('lost', 'lost', False)

    def action_mark_damaged(self):
        self._close('damaged', 'damaged', False)

    @api.model
    def _cron_replacement_reminder(self):
        """Crea una actividad a SST 7 días antes de la fecha de reposición."""
        today = fields.Date.context_today(self)
        limit = today + timedelta(days=7)
        due = self.search([('state', '=', 'assigned'), ('replacement_date', '!=', False),
                           ('replacement_date', '<=', limit)])
        for rec in due:
            if rec.activity_ids:
                continue
            rec.activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=rec.replacement_date,
                summary=_('Reponer EPP a %s', rec.employee_id.name),
                user_id=rec.create_uid.id or self.env.user.id,
            )
