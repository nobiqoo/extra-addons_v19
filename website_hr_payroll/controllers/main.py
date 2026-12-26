# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import base64
import logging


from odoo import http
from odoo.http import request
from odoo import fields
from odoo.exceptions import UserError
from werkzeug.exceptions import BadRequest
from datetime import date, datetime, timedelta

_logger = logging.getLogger(__name__)


class WebsiteHrPayroll(http.Controller):

    @staticmethod
    def _json_error(message):
        return request.make_json_response({'error': message})

    @staticmethod
    def _json_ok(values):
        return request.make_json_response(values)

    @http.route(['/employee', '/<lang>/employee'], type='http', auth="public", website=True, sitemap=False)
    def website_hr_payroll_employee_root(self, **kwargs):
        return request.redirect('/employee/leave')

    @http.route(['/employee/leave'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_leave(self, team=None, **kwargs):
        leave_types = request.env['hr.leave.type'].sudo().search([
            ('company_id', '=', request.env.company.id),
            ('allow_in_website', '=', True)
        ])
        result = {
            'leave_types': leave_types,
        }
        return request.render("website_hr_payroll.leave", result)

    @http.route(['/employee/detachable'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_detachable(self, team=None, **kwargs):
        leave_types = request.env['hr.leave.type'].sudo().search([
            ('company_id', '=', request.env.company.id),
            ('allow_in_website', '=', True)
        ])
        years, months = self._get_range_years()
        result = {
            'leave_types': leave_types,
            'years': years,
            'months': months
        }
        return request.render("website_hr_payroll.detachable", result)

    @http.route(['/employee/certificate'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_certificate(self, team=None, **kwargs):
        ceritificate_types = {
            'without_salary': 'Sin Salario',
            'with_salary': 'Con Salario',
            'with_variable_salary': 'Con Salario Variable',
        }
        result = {
            'ceritificate_types': ceritificate_types
        }
        return request.render("website_hr_payroll.certificate", result)

    @http.route(['/leave/form', '/<lang>/leave/form'], type='http', auth="public", methods=['POST'], multilang=False)
    def website_hr_payroll_leave_form_emty(self, **kwargs):
        # This is a workaround to don't add language prefix to <form action="/leave/form/" ...>
        return ""

    # Check and insert values from the form on the model <model>
    @http.route(['/leave/form/<string:model_name>', '/<lang>/leave/form/<string:model_name>'], type='http', auth="public", methods=['POST'], website=True, csrf=False)
    def website_hr_payroll_leave_form(self, model_name, **kwargs):
        csrf_token = request.params.pop('csrf_token', None)
        if request.session.uid and not request.validate_csrf(csrf_token):
            raise BadRequest('Session expired (invalid CSRF token)')

        identification_number = kwargs.get('identification_number')
        date_from = kwargs.get('date_from')
        date_to = kwargs.get('date_to')
        leave_type = kwargs.get('leave_type')
        file_leave = kwargs.get('file_leave') or kwargs.get('file_leave[0][0]') or request.httprequest.files.get('file_leave')

        if not identification_number or not date_from or not date_to:
            return self._json_error('Por favor, llene el formulario correctamente.')

        if not leave_type:
            return self._json_error('Por favor, seleccione el TIPO DE AUSENCIA.')

        date_from_obj = fields.Date.to_date(date_from)
        date_to_obj = fields.Date.to_date(date_to)
        if not date_from_obj or not date_to_obj:
            return self._json_error('Por favor, llene el formulario correctamente.')

        if date_to_obj < date_from_obj:
            return self._json_error('La fecha final no puede ser menor a la inicial.')
        
        employee = request.env['hr.employee'].sudo().search([
            ('identification_id', '=', identification_number)
        ], limit=1)

        if not employee:
            return self._json_error('No se ha econtrado información asociada al número de identificación')

        contract = request.env['hr.contract'].sudo().search([
            ('employee_id', '=', employee.id),
            ('state', '=', 'open')
        ], limit=1)
    
        if not contract:
            return self._json_error('No se ha econtrado información asociada al número de identificación.')

        try:
            leave_type_id = int(leave_type)
        except (TypeError, ValueError):
            return self._json_error('Por favor, seleccione el TIPO DE AUSENCIA.')

        leave_type = request.env['hr.leave.type'].sudo().search([
            ('id', '=', leave_type_id),
            ('allow_in_website', '=', True),
        ], limit=1)
        if not leave_type:
            return self._json_error('Por favor, seleccione el TIPO DE AUSENCIA.')

        if leave_type.need_file_in_website and not file_leave:
            return self._json_error('Es necesario adjuntar un archivo.')

        leave = request.env['hr.leave'].sudo().create({
            'company_id': request.env.company.id,
            'contract_id': contract.id,
            'employee_id': employee.id,
            'date_start': date_from_obj,
            'date_end': date_to_obj,
            'leave_type_id': leave_type.id,
        })

        if file_leave:
            attachment_data = base64.b64encode(file_leave.read()).decode('utf-8')
            attachment = request.env['ir.attachment'].sudo().create({
                'name': file_leave.filename,
                'datas': attachment_data,
                'res_model': 'hr.leave',
                'res_id': leave.id,
                'mimetype': file_leave.content_type
            })

            leave.sudo().message_post(
                body="Esta ausencia se creó a través del sitio web.",
                attachment_ids=attachment.ids
            )
        else:
            leave.sudo().message_post(
                body=("Esta ausencia se creó a través del sitio web.")
            )
        self._notify_website_leave(leave)
        return self._json_ok({'id': leave.id})

    def _notify_website_leave(self, leave):
        """Envía las notificaciones configuradas en la compañía al crear una ausencia desde la web.

        Un fallo en el envío no debe impedir el registro de la ausencia, por eso se registra en el log.
        """
        company = leave.company_id
        notifications = (
            (company.leave_notifier_website, 'website_hr_payroll.leave_mail_to_coach',
             leave._get_website_coach_emails()),
            (company.leave_notifier_website_employee, 'website_hr_payroll.leave_mail_to_employee',
             leave._get_website_employee_emails()),
            (company.leave_notifier_payroll_users_website, 'website_hr_payroll.leave_mail_to_payroll_users',
             leave._get_website_payroll_emails()),
        )
        for enabled, template_xmlid, emails in notifications:
            if not enabled or not emails:
                continue
            try:
                request.env.ref(template_xmlid).sudo().send_mail(leave.id, force_send=True)
            except Exception:
                _logger.exception(
                    'No se pudo enviar la notificación %s de la ausencia %s', template_xmlid, leave.id)

    @staticmethod
    def _get_hour_leave_types():
        """Categorías disponibles en el portal, sin repetir nombre.

        La compañía sale del contrato del empleado, que aún no se conoce al mostrar el formulario:
        se listan las de todas las compañías y al registrar se usa la de la compañía del contrato.
        """
        types = request.env['hr.hour.leave.type'].sudo().search([('allow_in_website', '=', True)])
        unique = {}
        for leave_type in types:
            unique.setdefault(leave_type.name.strip().lower(), leave_type)
        return list(unique.values())

    @http.route(['/employee/hour-leave'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_hour_leave(self, **kwargs):
        return request.render("website_hr_payroll.hour_leave", {
            'hour_leave_types': self._get_hour_leave_types(),
        })

    @http.route(['/hour-leave-success'], type='http', auth="public", website=True, sitemap=False)
    def website_hr_payroll_hour_leave_success(self, **kwargs):
        return request.render("website_hr_payroll.hour_leave_success", {})

    @http.route(['/hour-leave/form', '/<lang>/hour-leave/form'], type='http', auth="public", methods=['POST'], multilang=False)
    def website_hr_payroll_hour_leave_form_empty(self, **kwargs):
        # This is a workaround to don't add language prefix to <form action="/hour-leave/form/" ...>
        return ""

    @staticmethod
    def _parse_time(value):
        """'HH:MM' (o 'HH:MM:SS') a horas decimales; None si no es válida."""
        try:
            hours, minutes = [int(part) for part in (value or '').split(':')[:2]]
        except ValueError:
            return None
        if not (0 <= hours < 24 and 0 <= minutes < 60):
            return None
        return hours + minutes / 60

    @http.route(['/hour-leave/form/<string:model_name>', '/<lang>/hour-leave/form/<string:model_name>'], type='http', auth="public", methods=['POST'], website=True, csrf=False)
    def website_hr_payroll_hour_leave_form(self, model_name, **kwargs):
        csrf_token = request.params.pop('csrf_token', None)
        if request.session.uid and not request.validate_csrf(csrf_token):
            raise BadRequest('Session expired (invalid CSRF token)')

        identification_number = (kwargs.get('identification_number') or '').strip()
        try:
            leave_date = fields.Date.to_date(kwargs.get('leave_date'))
        except ValueError:
            leave_date = False
        time_start = self._parse_time(kwargs.get('time_start'))
        time_end = self._parse_time(kwargs.get('time_end'))

        if not identification_number or not leave_date or time_start is None or time_end is None:
            return self._json_error('Por favor, llene el formulario correctamente.')
        if time_end <= time_start:
            return self._json_error('La hora fin debe ser mayor que la hora inicio.')

        type_model = request.env['hr.hour.leave.type'].sudo()
        type_id = kwargs.get('hour_leave_type') or ''
        leave_type = type_model.search([
            ('id', '=', int(type_id) if type_id.isdigit() else 0),
            ('allow_in_website', '=', True),
        ])
        if not leave_type:
            return self._json_error('Por favor, seleccione el TIPO DE AUSENCIA.')

        contract = request.env['hr.contract'].sudo().search([
            ('employee_id.identification_id', '=', identification_number),
            ('state', '=', 'open'),
        ], limit=1)
        if not contract:
            return self._json_error('No se ha encontrado información asociada al número de identificación.')

        company = contract.company_id
        if leave_type.company_id and leave_type.company_id != company:
            name = leave_type.name.strip().lower()
            leave_type = type_model.search([
                ('allow_in_website', '=', True),
                ('company_id', 'in', (company.id, False)),
            ]).filtered(lambda t: t.name.strip().lower() == name)[:1]
            if not leave_type:
                return self._json_error('El tipo de ausencia no está disponible para su compañía.')

        try:
            with request.env.cr.savepoint():
                hour_leave = request.env['hr.hour.leave'].sudo().with_company(company).create({
                    'contract_id': contract.id,
                    'date_start': leave_date,
                    'time_start': time_start,
                    'time_end': time_end,
                    'hour_leave_type_id': leave_type.id,
                })
        except UserError as error:
            return self._json_error(str(error))

        hour_leave.message_post(body="Esta ausencia por horas se creó a través del sitio web.")
        hour_leave._notify_website_creation()
        return self._json_ok({'id': hour_leave.id})

    @http.route(['/detachable/form', '/<lang>/detachable/form'], type='http', auth="public", methods=['POST'], multilang=False)
    def website_hr_payroll_detachable_form_empty(self, **kwargs):
        # This is a workaround to don't add language prefix to <form action="/detachable/form/" ...>
        return ""

    @http.route(['/detachable/form/<string:model_name>', '/<lang>/detachable/form/<string:model_name>'], type='http', auth="public", methods=['POST'], website=True, csrf=False)
    def website_hr_payroll_detachable_form(self, model_name, **kwargs):
        csrf_token = request.params.pop('csrf_token', None)
        if request.session.uid and not request.validate_csrf(csrf_token):
            raise BadRequest('Session expired (invalid CSRF token)')

        identification_number = kwargs.get('identification_number')
        year = kwargs.get('year')
        month = kwargs.get('month')

        if not identification_number or not year or not month:
            return self._json_error('Por favor, llene el formulario correctamente.')
        
        employee = request.env['hr.employee'].sudo().search([
            ('identification_id', '=', identification_number)
        ], limit=1)

        if not employee:
            return self._json_error('No se ha econtrado información asociada al número de identificación.')

        contract = request.env['hr.contract'].sudo().search([
            ('employee_id', '=', employee.id),
            ('state', '=', 'open')
        ], limit=1)
    
        if not contract:
            return self._json_error('No se ha econtrado información asociada al número de identificación.')

        date_from, date_to = self.get_month_start_end(year, month)

        payslips = request.env['hr.payslip'].sudo().search([
            ('contract_id', '=', contract.id),
            ('period_id.start', '>=', date_from),
            ('period_id.end', '<=', date_to),
            ('state', '=', 'paid'),
            ('payslip_type_id.send_in_portal', '=', True),
        ])

        if not payslips:
            return self._json_error('No se ha econtrado información relacionada a los datos ingresados.')

        if not self.send_mail(payslips):
            return self._json_error('No fue posible enviar el correo. Por favor, contacte al área de recursos humanos.')

        return self._json_ok({'id': contract.id})

    @http.route(['/certificate/form', '/<lang>/certificate/form'], type='http', auth="public", methods=['POST'], multilang=False)
    def website_hr_payroll_certificate_form_empty(self, **kwargs):
        # This is a workaround to don't add language prefix to <form action="/certificate/form/" ...>
        return ""

    @http.route(['/certificate/form/<string:model_name>', '/<lang>/certificate/form/<string:model_name>'], type='http', auth="public", methods=['POST'], website=True, csrf=False)
    def website_hr_payroll_certificate_form(self, model_name, **kwargs):
        csrf_token = request.params.pop('csrf_token', None)
        if request.session.uid and not request.validate_csrf(csrf_token):
            raise BadRequest('Session expired (invalid CSRF token)')

        identification_number = kwargs.get('identification_number')
        ceritificate = kwargs.get('ceritificate')

        if not identification_number or not ceritificate:
            return self._json_error('Por favor, llene el formulario correctamente.')
        
        employee = request.env['hr.employee'].sudo().search([
            ('identification_id', '=', identification_number)
        ], limit=1)

        if not employee:
            return self._json_error('No se ha econtrado información asociada al número de identificación.')

        contract = request.env['hr.contract'].sudo().search([
            ('employee_id', '=', employee.id),
            ('state', '=', 'open')
        ], limit=1)
    
        if not contract:
            return self._json_error('No se ha econtrado información asociada al número de identificación.')

        if not self.send_certificate(ceritificate, contract):
            return self._json_error('No fue posible enviar el correo. Por favor, contacte al área de recursos humanos.')

        return self._json_ok({'id': contract.id})

    @http.route(['/leave-success'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_leave_sucess(self, team=None, **kwargs):
        return request.render("website_hr_payroll.leave_success", {})

    @http.route(['/detachable-success'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_detachable_sucess(self, team=None, **kwargs):
        return request.render("website_hr_payroll.detachable_success", {})

    @http.route(['/certificate-success'], type='http', auth="public", website=True, sitemap=True)
    def website_hr_payroll_certificate_sucess(self, team=None, **kwargs):
        return request.render("website_hr_payroll.certificate_success", {})

    def _get_range_years(self, interval=None):
        if not interval:
            param = request.env['ir.config_parameter'].sudo().get_param(
                'website_hr_payroll.range_years_in_website', default='2')
            interval = int(param) if str(param).isdigit() and int(param) > 0 else 2
        months = {
            1: 'Enero',
            2: 'Febrero',
            3: 'Marzo',
            4: 'Abril',
            5: 'Mayo',
            6: 'Junio',
            7: 'Julio',
            8: 'Agosto',
            9: 'Septiembre',
            10: 'Octubre',
            11: 'Noviembre',
            12: 'Diciembre',
        }
        years = {}
        for i in range(interval):
            year = date.today().year - i
            years[year] = year
        return years, months

    def get_month_start_end(self, year, month):
        year = int(year)
        month = int(month)
        month_start = datetime(year, month, 1).date()

        if month == 12:
            next_month_start = datetime(year + 1, 1, 1).date()
        else:
            next_month_start = datetime(year, month + 1, 1).date()

        month_end = next_month_start - timedelta(days=1)

        return month_start, month_end

    def send_mail(self, payslips):
        mail_template = request.env.ref('hr_payroll_co.hr_payroll_co_mail_template')
        for payslip in payslips:
            try:
                mail_template.sudo().send_mail(payslip.id, force_send=True, raise_exception=True)
            except Exception:
                _logger.exception(
                    'Error enviando desprendible de nómina (payslip %s) desde el sitio web', payslip.id)
                return False
        return True

    def send_certificate(self, certificate_type, contract):
        mail_template = request.env.ref('hr_payroll_co.payroll_work_certificate_mail_template')
        try:
            mail_template.sudo().with_context(
                certificate_type=certificate_type).send_mail(contract.id, force_send=True, raise_exception=True)
        except Exception:
            _logger.exception(
                'Error enviando certificado laboral (contrato %s) desde el sitio web', contract.id)
            return False
        return True
