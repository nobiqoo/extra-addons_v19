# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class PersonnelRequisitionWebsite(http.Controller):

    @http.route('/solicitar-personal', type='http', auth='public', website=True, sitemap=False)
    def personnel_requisition_form(self, **kwargs):
        """Entrada del sitio web al formulario de requisición (menú "Solicitar personal").
        Abre la encuesta plantilla RH-F-008 si sigue marcada como formulario de
        requisición; si no, la primera encuesta activa marcada como tal."""
        Survey = request.env['survey.survey'].sudo()
        survey = request.env.ref('hr_payroll_co_recruitment.survey_personnel_requisition',
                                 raise_if_not_found=False)
        if not survey or not survey.sudo().active or not survey.sudo().is_requisition_form:
            survey = Survey.search([('is_requisition_form', '=', True)], order='id', limit=1)
        if not survey:
            raise request.not_found()
        return request.redirect(survey.sudo().get_start_url())
