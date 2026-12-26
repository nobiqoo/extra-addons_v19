# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models


class HrApplicant(models.Model):
    _inherit = 'hr.applicant'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición', index='btree_not_null',
        tracking=True, copy=False,
        domain="[('recruitment_job_id', '=', job_id), ('state', '=', 'recruiting')]")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('requisition_id') and vals.get('job_id'):
                job = self.env['hr.job'].browse(vals['job_id'])
                vals['requisition_id'] = job._get_open_requisition().id
        applicants = super().create(vals_list)
        applicants._set_requisition_salary_proposed()
        applicants.requisition_id._check_covered()
        return applicants

    def write(self, vals):
        old_requisitions = self.requisition_id
        res = super().write(vals)
        if 'requisition_id' in vals:
            self._set_requisition_salary_proposed()
        if {'stage_id', 'requisition_id', 'date_closed', 'active'} & set(vals):
            (old_requisitions | self.requisition_id)._check_covered()
        return res

    def _set_requisition_salary_proposed(self):
        """El salario de la requisición (el aprobado por RH si lo hay) se propone en
        el paquete salarial de la postulación, sin reemplazar el que haya
        diligenciado el reclutador."""
        for applicant in self.sudo().filtered(lambda a: a.requisition_id and not a.salary_proposed):
            wage = applicant.requisition_id._get_hiring_wage()
            if wage:
                applicant.salary_proposed = wage

    def _ensure_partner_without_employee(self):
        """El core enlaza el contacto del candidato por su correo. Si ese contacto
        ya pertenece a un empleado de la compañía (p. ej. el correo de un usuario
        interno), la localización no permite crear otro empleado con él: se crea
        un contacto propio para el candidato."""
        self.ensure_one()
        if not self.partner_id:
            return
        company = self.requisition_id.company_id or self.company_id or self.env.company
        employee = self.env['hr.employee'].sudo().with_context(active_test=False).search([
            ('partner_id', '=', self.partner_id.id),
            ('company_id', '=', company.id),
        ], limit=1)
        if not employee:
            return
        old_partner = self.partner_id
        self.partner_id = self.env['res.partner'].sudo().create({
            'name': self.partner_name or old_partner.name,
            'email': self.email_from or old_partner.email,
            'phone': self.partner_phone or old_partner.phone,
        })
        self.message_post(body=_(
            'El contacto %(partner)s ya pertenecía al empleado %(employee)s: se creó un contacto nuevo '
            'para el candidato.', partner=old_partner.display_name, employee=employee.name))

    def _get_employee_create_vals(self):
        vals = super()._get_employee_create_vals()
        vals.setdefault('partner_id', self.partner_id.id)
        requisition = self.requisition_id
        if requisition:
            vals.update(self._get_requisition_employee_vals())
        return vals

    def _get_requisition_employee_vals(self):
        self.ensure_one()
        requisition = self.requisition_id.sudo()
        job = requisition.recruitment_job_id or requisition.job_id
        vals = {
            'requisition_id': requisition.id,
            'company_id': requisition.company_id.id,
            'department_id': requisition.department_id.id,
            'job_id': job.id,
            'job_title': job.name,
            'parent_id': requisition.manager_id.id,
            'work_location_id': requisition.work_location_id.id,
        }
        # Mixto es un perfil de la búsqueda, no un dato del empleado
        if requisition.gender in ('female', 'male'):
            vals['sex'] = requisition.gender
        return {key: value for key, value in vals.items() if value}

    def create_employee_from_applicant(self):
        self._ensure_partner_without_employee()
        action = super().create_employee_from_applicant()
        if self.requisition_id and action.get('res_id'):
            employee = self.env['hr.employee'].browse(action['res_id'])
            # El core reescribe cargo y área con los del candidato: prevalece la requisición
            employee.write(self._get_requisition_employee_vals())
            employee.message_post(body=Markup(_('Empleado creado desde la postulación %(applicant)s de la '
                                                'requisición %(requisition)s.')) % {
                'applicant': self._get_html_link(),
                'requisition': self.requisition_id._get_html_link(),
            })
            employee._schedule_payroll_missing_data_activity()
        return action
