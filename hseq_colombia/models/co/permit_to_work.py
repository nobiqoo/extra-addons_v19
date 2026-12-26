# -*- coding: utf-8 -*-
from odoo import fields, models, _
from odoo.exceptions import UserError


class PermitToWork(models.Model):
    _inherit = 'permit.to.work'

    hse_coordinator_id = fields.Many2one('hr.employee', 'Coordinador / supervisor de la tarea')
    # Los ejecutores pueden ser solo trabajadores del contratista.
    worker_ids = fields.Many2many(required=False)
    hse_contractor_worker_ids = fields.Many2many(
        'hse.contractor.worker', 'permit_to_work_contractor_worker_rel', 'permit_id', 'worker_id',
        'Trabajadores del contratista', domain="[('partner_id', '=', contractor_id)]")

    def _has_executors(self):
        return super()._has_executors() or bool(self.hse_contractor_worker_ids)

    def _check_before_approval(self):
        super()._check_before_approval()
        CertType = self.env['hse.certification.type']
        Cert = self.env['hse.employee.certification'].sudo()
        for rec in self:
            company = rec.company_id
            problems = []
            day = rec.date_end.date()
            types = CertType.search([('permit_work_type', '=', rec.work_type)])
            if company.hse_permit_require_certifications and types:
                worker_types = types.filtered(lambda t: t.permit_role == 'worker')
                coord_types = types.filtered(lambda t: t.permit_role == 'coordinator')
                for employee in rec.worker_ids:
                    for ctype in worker_types:
                        if not Cert._employee_has_valid(employee, ctype, day):
                            problems.append(_('%s: sin "%s" vigente', employee.name, ctype.name))
                if coord_types:
                    if not rec.hse_coordinator_id:
                        problems.append(_('Falta el coordinador / supervisor de la tarea'))
                    else:
                        for ctype in coord_types:
                            if not Cert._employee_has_valid(rec.hse_coordinator_id, ctype, day):
                                problems.append(_('%s: sin "%s" vigente', rec.hse_coordinator_id.name, ctype.name))
            if company.hse_permit_require_medical and types:
                for employee in rec.worker_ids:
                    exam = employee.sudo()._hse_latest_medical_exam()
                    ok = exam and exam.concept in ('fit', 'fit_restrictions') and (
                        not exam.next_exam_date or exam.next_exam_date >= day)
                    if not ok:
                        # No se muestra el concepto: es información médica confidencial.
                        problems.append(_('%s: sin concepto médico vigente que lo habilite', employee.name))
            problems += rec._hse_contractor_problems(day)
            if problems:
                raise UserError(_('No se puede aprobar %s:\n- %s', rec.name, '\n- '.join(problems)))

    def _hse_contractor_problems(self, day):
        """Decreto 1072, art. 2.2.4.6.28: verificación del contratista y de cada trabajador."""
        self.ensure_one()
        problems = []
        partner = self.contractor_id.commercial_partner_id
        if self.hse_contractor_worker_ids and not self.contractor_id:
            problems.append(_('Indique el contratista de los trabajadores externos'))
        if partner and partner.hse_is_contractor:
            problems += ['%s: %s' % (partner.name, issue) for issue in partner._hse_contractor_company_issues(day, company=self.company_id)]
            if not self.hse_contractor_worker_ids and not self.worker_ids:
                problems.append(_('Registre los trabajadores del contratista que ejecutan el trabajo'))
        center = self.location_id._hse_effective_work_center() if self.location_id else False
        required = (center.risk_class if center else False) or partner.hse_contractor_risk_class
        for worker in self.hse_contractor_worker_ids:
            if worker.partner_id.commercial_partner_id != partner:
                problems.append(_('%s no pertenece al contratista del permiso', worker.name))
                continue
            problems += ['%s: %s' % (worker.name, issue) for issue in worker._hse_issues(
                day, work_type=self.work_type, required_risk=required, work_center=center, include_company=False)]
        return problems
