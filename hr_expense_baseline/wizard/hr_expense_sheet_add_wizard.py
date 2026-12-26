# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..models.hr_expense_sheet import EXPENSE_TYPES


class HrExpenseSheetAddWizard(models.TransientModel):
    """RF-05: agrega gastos seleccionados a un reporte nuevo o existente en borrador."""
    _name = 'hr.expense.sheet.add.wizard'
    _description = 'Agregar gastos al reporte'

    expense_ids = fields.Many2many(comodel_name='hr.expense', string='Gastos', readonly=True)
    mode = fields.Selection(
        selection=[
            ('new', 'Crear un reporte nuevo'),
            ('existing', 'Agregar a un reporte existente'),
        ],
        string='Acción',
        required=True,
        default='new',
    )
    employee_id = fields.Many2one(comodel_name='hr.employee', string='Empleado', compute='_compute_common_values')
    company_id = fields.Many2one(comodel_name='res.company', string='Compañía', compute='_compute_common_values')
    expense_type = fields.Selection(selection=EXPENSE_TYPES, string='Tipo', compute='_compute_common_values')
    advance_id = fields.Many2one(comodel_name='hr.expense.advance', string='Anticipo', compute='_compute_common_values')
    petty_cash_responsible_id = fields.Many2one(
        comodel_name='res.partner', string='Responsable caja menor', compute='_compute_common_values')
    payment_mode = fields.Selection(
        selection=[('own_account', 'Empleado (a reembolsar)'), ('company_account', 'Empresa')],
        string='Pagado por', compute='_compute_common_values')
    total_amount = fields.Float(string='Total', compute='_compute_common_values')
    name = fields.Char(string='Nombre del reporte')
    sheet_id = fields.Many2one(
        comodel_name='hr.expense.sheet',
        string='Reporte',
        domain="[('state', '=', 'draft'), ('employee_id', '=', employee_id), "
               "('company_id', '=', company_id), ('expense_type', '=', expense_type), "
               "('payment_mode', '=', payment_mode)]",
    )

    @api.depends('expense_ids')
    def _compute_common_values(self):
        for wizard in self:
            expenses = wizard.expense_ids
            wizard.employee_id = expenses.employee_id[:1]
            wizard.company_id = expenses.company_id[:1]
            wizard.expense_type = (set(expenses.mapped('type')) - {False} or {False}).pop()
            wizard.advance_id = expenses.advance_id[:1]
            wizard.petty_cash_responsible_id = expenses.petty_cash_responsible_id[:1]
            wizard.payment_mode = expenses[:1].payment_mode
            wizard.total_amount = sum(expenses.mapped('total_amount'))

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        expense_ids = res.get('expense_ids') or self.env.context.get('default_expense_ids') or []
        if expense_ids and 'name' in fields_list:
            ids = expense_ids[0][2] if expense_ids and isinstance(expense_ids[0], (list, tuple)) else expense_ids
            expenses = self.env['hr.expense'].browse(ids)
            res['name'] = expenses[:1].name if len(expenses) == 1 else _(
                "Legalización %(employee)s %(date)s",
                employee=expenses.employee_id[:1].name or '',
                date=fields.Date.to_string(max(expenses.mapped('date'), default=fields.Date.context_today(self))),
            )
        return res

    @api.model
    def _check_expenses(self, expenses):
        """Validaciones de RF-05. Si alguna falla no se crea nada."""
        if not expenses:
            raise UserError(_("Seleccione al menos un gasto."))
        if len(expenses.employee_id) > 1:
            raise UserError(_("Todos los gastos seleccionados deben ser del mismo empleado."))
        if len(expenses.company_id) > 1:
            raise UserError(_("Todos los gastos seleccionados deben ser de la misma compañía."))
        in_sheet = expenses.filtered('sheet_id')
        if in_sheet:
            raise UserError(_(
                "Estos gastos ya pertenecen a un reporte:\n%s",
                "\n".join(f"- {e.name} ({e.sheet_id.name})" for e in in_sheet),
            ))
        not_draft = expenses.filtered(lambda e: e.state != 'draft')
        if not_draft:
            raise UserError(_(
                "Solo se pueden agregar al reporte gastos en borrador:\n%s",
                "\n".join(f"- {e.name}" for e in not_draft),
            ))
        if len(set(expenses.mapped('payment_mode'))) > 1:
            raise UserError(_("Todos los gastos seleccionados deben tener el mismo 'Pagado por' (empleado o empresa)."))
        types = set(expenses.mapped('type'))
        if len(types) > 1:
            raise UserError(_(
                "Todos los gastos seleccionados deben ser del mismo tipo "
                "(no se pueden mezclar anticipos, reembolsos y caja menor)."
            ))
        if not types.pop() and expenses[:1].payment_mode != 'company_account':
            raise UserError(_("Defina el tipo (anticipo, reembolso o caja menor) de los gastos seleccionados."))
        if len(expenses.advance_id) > 1:
            raise UserError(_("Los gastos seleccionados legalizan anticipos distintos."))
        if len(expenses.petty_cash_responsible_id) > 1:
            raise UserError(_("Los gastos seleccionados son de cajas menores distintas."))
        return True

    def action_confirm(self):
        self.ensure_one()
        expenses = self.expense_ids
        self._check_expenses(expenses)
        if self.mode == 'existing':
            sheet = self.sheet_id
            if not sheet:
                raise UserError(_("Seleccione el reporte al que se agregarán los gastos."))
            if sheet.state != 'draft':
                raise UserError(_("Solo se pueden agregar gastos a un reporte en borrador."))
            if sheet.employee_id != self.employee_id or sheet.expense_type != self.expense_type \
                    or sheet.payment_mode != self.payment_mode:
                raise UserError(_("El reporte debe ser del mismo empleado, tipo y 'Pagado por' de los gastos."))
            sheet.write({'expense_line_ids': [(4, expense.id) for expense in expenses]})
        else:
            sheet = self.env['hr.expense.sheet'].create({
                'name': self.name or _("Reporte de gastos"),
                'employee_id': self.employee_id.id,
                'company_id': self.company_id.id,
                'expense_type': self.expense_type,
                'expense_advance_id': self.advance_id.id,
                'expense_petty_cash_responsible_id': self.petty_cash_responsible_id.id,
                'payment_mode': self.payment_mode,
                'payment_method_line_id': (
                    expenses.payment_method_line_id.id if len(expenses.payment_method_line_id) == 1 else False
                ),
                'vendor_id': expenses.vendor_id.id if len(expenses.vendor_id) == 1 else False,
                'expense_line_ids': [(4, expense.id) for expense in expenses],
            })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Reporte de gastos"),
            'res_model': 'hr.expense.sheet',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'res_id': sheet.id,
            'target': 'current',
        }
