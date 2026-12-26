# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición de origen',
        readonly=True, copy=False, index='btree_not_null', groups='hr.group_hr_user')
    payroll_missing_data = fields.Char(
        string='Datos pendientes para nómina', compute='_compute_payroll_missing_data',
        groups='hr.group_hr_user')
    requisition_contract_missing = fields.Boolean(
        compute='_compute_payroll_missing_data', groups='hr.group_hr_user')

    @api.depends('requisition_id', 'partner_id.vat', 'bank_account_ids', 'contract_ids.state',
                 'contract_ids.eps_id', 'contract_ids.afp_pension_id')
    def _compute_payroll_missing_data(self):
        for employee in self:
            # Contratos y requisición con sudo: RH puede no tener acceso a hr.contract
            employee_sudo = employee.sudo()
            requisition = employee_sudo.requisition_id
            employee.payroll_missing_data = ', '.join(employee_sudo._get_payroll_missing_data())
            employee.requisition_contract_missing = bool(
                requisition
                and requisition.hiring_type != 'fees'
                and not employee_sudo.contract_ids.filtered(lambda c: c.state in ('draft', 'open')))

    def _get_payroll_missing_data(self):
        self.ensure_one()
        missing = []
        if not self.partner_id.vat:
            missing.append(_('Número de documento'))
        if not self.bank_account_ids:
            missing.append(_('Cuenta de pago'))
        contract = self.contract_ids.filtered(lambda c: c.state in ('draft', 'open'))[:1]
        if not contract:
            missing.append(_('Contrato'))
        else:
            if not contract.eps_id:
                missing.append(_('EPS'))
            if not contract.afp_pension_id and contract.contract_type_id.type_class != 'apr':
                missing.append(_('Fondo de pensiones'))
        return missing

    def _schedule_payroll_missing_data_activity(self):
        for employee in self:
            missing = employee.sudo()._get_payroll_missing_data()
            if not missing:
                continue
            requisition = employee.sudo().requisition_id
            responsible = requisition.company_id.requisition_recruiter_id or requisition.recruitment_job_id.user_id
            employee.activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                user_id=(responsible or self.env.user).id,
                summary=_('Completar datos para nómina'),
                note=_('Datos pendientes: %s', ', '.join(missing)),
            )

    def action_create_requisition_contract(self):
        """Abre el contrato de la localización precargado con la requisición."""
        self.ensure_one()
        requisition = self.sudo().requisition_id
        if not requisition:
            raise UserError(_('El empleado no proviene de una requisición de personal.'))
        if requisition.hiring_type == 'fees':
            raise UserError(_('La requisición es por honorarios: no genera contrato de nómina.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Contrato'),
            'res_model': 'hr.contract',
            'view_mode': 'form',
            'target': 'current',
            'context': requisition._prepare_contract_defaults(self),
        }

    def action_view_requisition(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.personnel.requisition',
            'res_id': self.requisition_id.id,
            'view_mode': 'form',
        }
