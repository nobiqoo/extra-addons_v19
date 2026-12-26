# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class PlanVallejoAllocation(models.Model):
    _name = 'plan.vallejo.allocation'
    _description = 'Asignación Plan Vallejo'
    _inherit = ['mail.thread']
    _order = 'date_start desc, id desc'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    code = fields.Char(string='Código', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        'res.currency', string='Moneda', required=True, tracking=True,
        default=lambda self: self.env.company.currency_id)
    date_start = fields.Date(string='Fecha inicial', required=True, tracking=True)
    date_end = fields.Date(string='Fecha final', required=True, tracking=True)
    amount_assigned = fields.Monetary(
        string='Valor asignado', currency_field='currency_id', required=True, tracking=True)
    state = fields.Selection(
        [('draft', 'Borrador'), ('active', 'Activo'), ('closed', 'Cerrado'), ('cancel', 'Cancelado')],
        string='Estado', default='draft', required=True, copy=False, tracking=True)

    detail_ids = fields.One2many('plan.vallejo.detail', 'allocation_id', string='Detalle')
    detail_count = fields.Integer(string='Movimientos', compute='_compute_detail_count')

    committed_amount = fields.Monetary(
        string='Valor comprometido', currency_field='currency_id',
        compute='_compute_amounts', store=True)
    used_amount = fields.Monetary(
        string='Valor utilizado', currency_field='currency_id',
        compute='_compute_amounts', store=True)
    available_amount = fields.Monetary(
        string='Saldo disponible', currency_field='currency_id',
        compute='_compute_amounts', store=True)
    used_percent = fields.Float(
        string='Porcentaje utilizado', compute='_compute_amounts', store=True, digits=(16, 2))
    last_update = fields.Datetime(
        string='Última actualización', compute='_compute_amounts', store=True)

    _code_company_uniq = models.Constraint(
        'unique(code, company_id)', 'El código de la asignación debe ser único por compañía.')

    # ------------------------------------------------------------------
    # Cálculos
    # ------------------------------------------------------------------
    @api.depends('detail_ids')
    def _compute_detail_count(self):
        counts = {}
        real_ids = [r.id for r in self if isinstance(r.id, int)]
        if real_ids:
            data = self.env['plan.vallejo.detail'].sudo()._read_group(
                [('allocation_id', 'in', real_ids)], ['allocation_id'], ['__count'])
            counts = {alloc.id: count for alloc, count in data}
        for rec in self:
            rec.detail_count = counts.get(rec.id, 0)

    @api.depends('amount_assigned', 'detail_ids.amount_affected',
                 'detail_ids.affectation_type', 'detail_ids.write_date')
    def _compute_amounts(self):
        data = {}
        real_ids = [r.id for r in self if isinstance(r.id, int)]
        if real_ids:
            rows = self.env['plan.vallejo.detail'].sudo()._read_group(
                [('allocation_id', 'in', real_ids)],
                ['allocation_id', 'affectation_type'],
                ['amount_affected:sum', 'write_date:max'])
            for alloc, kind, amount, last in rows:
                entry = data.setdefault(alloc.id, {'committed': 0.0, 'used': 0.0, 'last': False})
                entry[kind] += amount
                if last and (not entry['last'] or last > entry['last']):
                    entry['last'] = last
        for rec in self:
            entry = data.get(rec.id, {})
            committed = entry.get('committed', 0.0)
            used = entry.get('used', 0.0)
            rec.committed_amount = committed
            rec.used_amount = used
            rec.available_amount = rec.amount_assigned - committed - used
            rec.used_percent = (used / rec.amount_assigned * 100.0) if rec.amount_assigned else 0.0
            rec.last_update = entry.get('last') or False

    # ------------------------------------------------------------------
    # Restricciones
    # ------------------------------------------------------------------
    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(_('La fecha final no puede ser anterior a la fecha inicial.'))

    @api.constrains('amount_assigned')
    def _check_amount(self):
        for rec in self:
            if rec.amount_assigned < 0:
                raise ValidationError(_('El valor asignado no puede ser negativo.'))

    @api.constrains('state', 'date_start', 'date_end', 'company_id')
    def _check_active_overlap(self):
        for rec in self.filtered(lambda r: r.state == 'active'):
            other = self.search([
                ('id', '!=', rec.id),
                ('state', '=', 'active'),
                ('company_id', '=', rec.company_id.id),
                ('date_start', '<=', rec.date_end),
                ('date_end', '>=', rec.date_start),
            ], limit=1)
            if other:
                raise ValidationError(_(
                    'No se pueden tener dos asignaciones activas con periodos superpuestos. '
                    'La asignación "%(this)s" (%(start)s - %(end)s) se cruza con '
                    '"%(other)s" (%(ostart)s - %(oend)s).',
                    this=rec.display_name, start=rec.date_start, end=rec.date_end,
                    other=other.display_name, ostart=other.date_start, oend=other.date_end))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_with_details(self):
        for rec in self:
            if rec.detail_ids:
                raise UserError(_(
                    'No se puede eliminar la asignación "%s" porque tiene movimientos.',
                    rec.display_name))

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------
    def action_activate(self):
        self.write({'state': 'active'})

    def action_close(self):
        self.write({'state': 'closed'})

    def action_cancel(self):
        for rec in self:
            if rec.detail_ids:
                raise UserError(_(
                    'No se puede cancelar la asignación "%s" porque tiene movimientos.',
                    rec.display_name))
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def action_view_details(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'purchase_import_plan_vallejo.action_plan_vallejo_detail')
        action['domain'] = [('allocation_id', '=', self.id)]
        action['context'] = {'default_allocation_id': self.id}
        return action

    # ------------------------------------------------------------------
    # Servicios para los documentos
    # ------------------------------------------------------------------
    @api.model
    def _get_active_for_date(self, date, company=None):
        company = company or self.env.company
        return self.search([
            ('state', '=', 'active'),
            ('company_id', '=', company.id),
            ('date_start', '<=', date),
            ('date_end', '>=', date),
        ], limit=1)

    def _plan_vallejo_info(self, new_amount, exclude=None, validated=0.0):
        """Saldo de la asignación sin contar ``exclude`` y exceso de ``new_amount``.

        :param new_amount: valor (en la moneda de la asignación) de la operación
        :param exclude: detalles propios de la operación, ya grabados
        :param validated: valor que la operación ya tenía aceptado antes. Solo
            se considera exceso lo que la propia operación aumenta: un exceso
            causado por otras operaciones no debe bloquearla de nuevo.
        """
        self.ensure_one()
        domain = [('allocation_id', '=', self.id)]
        if exclude:
            domain.append(('id', 'not in', exclude.ids))
        totals = {'committed': 0.0, 'used': 0.0}
        for kind, amount in self.env['plan.vallejo.detail'].sudo()._read_group(
                domain, ['affectation_type'], ['amount_affected:sum']):
            totals[kind] = amount
        available = self.amount_assigned - totals['committed'] - totals['used']
        return {
            'allocation': self,
            'assigned': self.amount_assigned,
            'used': totals['used'],
            'committed': totals['committed'],
            'available': available,
            'new_amount': new_amount,
            'excess': max(0.0, max(0.0, new_amount - available) - max(0.0, validated - available)),
        }
