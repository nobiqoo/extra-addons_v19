# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from .hr_pila_account_map import PILA_SUBSYSTEM

_logger = logging.getLogger(__name__)

EMPLOYEE_TREATMENT = [
    ('expense', 'Gasto empresa'),
    ('charge', 'Cobrar al empleado'),
    ('refund', 'Devolver al empleado'),
    ('settlement', 'Pendiente liquidación'),
    ('pending', 'Pendiente'),
]

EMPLOYEE_LINE_STATE = [
    ('proposed', 'Propuesta'),
    ('approved', 'Aprobada'),
    ('applied', 'Aplicada en nómina'),
    ('cancel', 'Anulada'),
]


class HrPilaPaymentEmployeeLine(models.Model):
    _name = 'hr.pila.payment.employee.line'
    _description = 'Diferencia de aportes PILA por empleado'
    _order = 'payment_id, employee_id, subsystem'

    payment_line_id = fields.Many2one(
        comodel_name='hr.pila.payment.line', string='Línea de entidad', required=True,
        ondelete='cascade', index=True)
    payment_id = fields.Many2one(
        related='payment_line_id.payment_id', store=True, index=True)
    company_id = fields.Many2one(related='payment_line_id.company_id', store=True)
    currency_id = fields.Many2one(related='payment_line_id.currency_id')
    payment_state = fields.Selection(related='payment_id.state', string='Estado del pago')
    entity_partner_id = fields.Many2one(
        related='payment_line_id.partner_id', string='Entidad', store=True)
    subsystem = fields.Selection(selection=PILA_SUBSYSTEM, string='Subsistema', required=True)
    employee_id = fields.Many2one(comodel_name='hr.employee', string='Empleado', required=True)
    contract_id = fields.Many2one(comodel_name='hr.contract', string='Contrato')
    employee_partner_id = fields.Many2one(
        comodel_name='res.partner', string='Tercero del empleado',
        compute='_compute_employee_partner_id', store=True)
    form_employee_amount = fields.Monetary(
        string='Aporte empleado en planilla',
        help='Aporte a cargo del empleado que liquida la planilla.')
    payslip_amount = fields.Monetary(string='Descontado en nómina')
    difference = fields.Monetary(
        string='Diferencia', help='Planilla − descontado en nómina. Positiva: la '
                                  'planilla cobra más; negativa: se descontó de más.')
    liability_effect = fields.Monetary(
        string='Efecto en el pasivo',
        help='Parte de lo descontado que supera el total de la planilla y queda '
             'en el pasivo de la entidad.')
    employee_active = fields.Boolean(string='Empleado activo')
    treatment = fields.Selection(
        selection=EMPLOYEE_TREATMENT, string='Tratamiento', required=True, default='pending')
    justification = fields.Char(string='Justificación')
    approved_by = fields.Many2one(comodel_name='res.users', string='Aprobado por', readonly=True)
    state = fields.Selection(
        selection=EMPLOYEE_LINE_STATE, string='Estado', default='proposed', required=True)
    input_id = fields.Many2one(
        comodel_name='hr.novelty', string='Novedad', readonly=True, copy=False)
    voucher_move_line_id = fields.Many2one(
        comodel_name='account.move.line', string='Apunte en el egreso',
        readonly=True, copy=False)

    @api.depends('employee_id')
    def _compute_employee_partner_id(self):
        for line in self:
            line.employee_partner_id = line.employee_id.partner_id

    def write(self, vals):
        if {'treatment', 'justification'} & set(vals):
            if any(line.payment_id.state != 'consolidated' for line in self):
                raise UserError('El tratamiento solo se cambia con el pago consolidado.')
            self.payment_id._check_group('hr_payroll_co.group_pila_payment_consolidator')
            if 'treatment' in vals and 'state' not in vals:
                # Cambiar el tratamiento vuelve a pedir aprobación del jefe de nómina
                for line in self:
                    min_amount = line.company_id.pila_employee_min_amount
                    needs_approval = abs(line.difference) >= min_amount
                    super(HrPilaPaymentEmployeeLine, line).write({
                        'state': 'proposed' if needs_approval else 'approved',
                        'approved_by': False,
                    })
        return super().write(vals)

    def _check_treatment(self):
        for line in self:
            label = '%s (%s)' % (line.employee_id.name, dict(PILA_SUBSYSTEM)[line.subsystem])
            if line.treatment == 'pending':
                raise UserError('%s: defina el tratamiento.' % label)
            if line.treatment == 'charge' and line.difference <= 0:
                raise UserError('%s: solo se cobra cuando la planilla cobra más.' % label)
            if line.treatment == 'refund' and line.difference >= 0:
                raise UserError('%s: solo se devuelve lo descontado de más.' % label)
            if line.treatment in ('charge', 'refund') and not line.employee_active:
                raise UserError('%s: el empleado está retirado; use "Pendiente liquidación".'
                                % label)
            if (line.treatment == 'expense'
                    and abs(line.difference) >= line.company_id.pila_employee_min_amount
                    and not line.justification):
                raise UserError('%s: justifique por qué la empresa asume la diferencia.' % label)

    def action_approve(self):
        """ Aprobación del jefe de nómina """
        if not self.env.su and not self.env.user.has_group('hr_payroll_co.manager_payslip'):
            raise UserError('Solo el jefe de nómina aprueba diferencias por empleado.')
        lines = self.filtered(lambda l: l.state == 'proposed')
        if any(line.payment_id.state not in ('consolidated', 'approved') for line in lines):
            raise UserError('El pago debe estar consolidado.')
        lines._check_treatment()
        lines.sudo().write({'state': 'approved', 'approved_by': self.env.uid})
        for line in lines.filtered(
                lambda l: l.treatment in ('charge', 'refund', 'settlement')):
            template = line.company_id.pila_employee_mail_template_id
            if template:
                template.send_mail(line.id)
        return True

    def _voucher_comment(self):
        self.ensure_one()
        return 'Diferencia aportes %s %s - %s' % (
            dict(PILA_SUBSYSTEM)[self.subsystem], self.payment_id.name, self.employee_id.name)

    def _create_novelty(self):
        """ Novedad de deducción o devolución para la próxima nómina (PPG-15) """
        self.ensure_one()
        if self.input_id and self.input_id.state != 'cancel':
            return self.input_id
        company = self.company_id
        novelty_type = (company.pila_deduction_novelty_type_id if self.difference > 0
                        else company.pila_refund_novelty_type_id)
        if not novelty_type:
            self.payment_id.message_post(
                body='No se creó la novedad de %s: configure la categoría de novedad '
                     'en los ajustes de pago de PILA.' % self.employee_id.name)
            return False
        novelty = self.env['hr.novelty'].sudo().create({
            'contract_id': self.contract_id.id,
            'employee_id': self.employee_id.id,
            'novelty_type_id': novelty_type.id,
            'date_start': self.payment_id.payment_date,
            'amount': abs(self.difference),
            'company_id': company.id,
            'pila_employee_line_id': self.id,
        })
        novelty.to_confirm()
        self.input_id = novelty
        return novelty

    def _reconcile_with_payslip(self, payslip_move):
        """ Al aplicar la novedad en nómina, concilia la cuenta por cobrar o por pagar """
        for line in self.filtered(lambda l: l.voucher_move_line_id):
            counterpart = payslip_move.line_ids.filtered(
                lambda m: m.account_id == line.voucher_move_line_id.account_id
                and m.partner_id == line.employee_partner_id and not m.reconciled)
            to_reconcile = (line.voucher_move_line_id | counterpart).filtered(
                lambda m: not m.reconciled)
            if counterpart and len(to_reconcile) > 1:
                to_reconcile.reconcile()
            else:
                line.payment_id.message_post(
                    body='La novedad de %s se aplicó en nómina pero no se encontró la '
                         'contrapartida en la cuenta %s para conciliar.' % (
                             line.employee_id.name, line.voucher_move_line_id.account_id.display_name))
        self.write({'state': 'applied'})
