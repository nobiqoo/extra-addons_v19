# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from odoo.addons.hseq_colombia.models.base.permit_to_work import WORK_TYPES


class HseCertificationType(models.Model):
    _name = 'hse.certification.type'
    _description = 'Tipo de certificación SST'
    _order = 'sequence, name'

    name = fields.Char('Nombre', required=True)
    code = fields.Char('Código')
    sequence = fields.Integer(default=10, string='Secuencia')
    active = fields.Boolean(default=True, string='Activo')
    validity_months = fields.Integer(
        'Vigencia (meses)',
        help='0 = no vence o se diligencia la fecha de vencimiento a mano. Ajústela según la norma '
             'aplicable y el certificador.')
    permit_work_type = fields.Selection(WORK_TYPES, 'Exigida en permisos de')
    permit_role = fields.Selection([
        ('worker', 'Para cada ejecutante'),
        ('coordinator', 'Para el coordinador / supervisor'),
    ], string='Rol en el permiso')
    legal_reference = fields.Char('Referencia normativa')
    renewal_type_id = fields.Many2one(
        'hse.certification.type', 'Se mantiene vigente con',
        help='Certificación de actualización que renueva esta. Ejemplo: el curso de 50 horas del SG-SST se '
             'mantiene vigente con la actualización de 20 horas cada 3 años (Res. 4927 de 2016, art. 16).')

    @api.model
    def _hse_setup_normative_updates(self):
        """Ajustes normativos sobre datos noupdate de versiones anteriores (idempotente)."""
        t50 = self.env.ref('hseq_colombia.cert_type_curso_50h', raise_if_not_found=False)
        t20 = self.env.ref('hseq_colombia.cert_type_curso_20h', raise_if_not_found=False)
        if t50 and t20:
            if not t20.renewal_type_id:
                t20.renewal_type_id = t20
            if not t50.renewal_type_id:
                t50.write({'renewal_type_id': t20.id, 'validity_months': t50.validity_months or 36})
        for xmlid in ('regulation_res_2404_2019', 'regulation_res_652_2012'):
            reg = self.env.ref('hseq_colombia.%s' % xmlid, raise_if_not_found=False)
            if reg and reg.status != 'repealed':
                reg.status = 'repealed'

    def _equivalent_types(self):
        """Esta certificación y las que la renuevan (en cadena)."""
        types = self
        current = self.renewal_type_id
        while current and current not in types:
            types |= current
            current = current.renewal_type_id
        return types


class HseEmployeeCertification(models.Model):
    _name = 'hse.employee.certification'
    _description = 'Certificación de un trabajador'
    _order = 'expiry_date desc, id desc'

    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True,
                                  ondelete='cascade')
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    type_id = fields.Many2one('hse.certification.type', 'Certificación', required=True)
    number = fields.Char('N.º de certificado')
    provider_id = fields.Many2one('res.partner', 'Entidad que certifica')
    issue_date = fields.Date('Fecha de expedición', required=True)
    expiry_date = fields.Date('Vence', compute='_compute_expiry_date', store=True, readonly=False)
    attachment = fields.Binary('Soporte', attachment=True)
    attachment_name = fields.Char('Nombre del soporte')
    status = fields.Selection([
        ('valid', 'Vigente'), ('expiring', 'Vence en 30 días'), ('expired', 'Vencida'),
    ], string='Estado', compute='_compute_status', search='_search_status')

    @api.depends('issue_date', 'type_id.validity_months')
    def _compute_expiry_date(self):
        for rec in self:
            if rec.issue_date and rec.type_id.validity_months:
                rec.expiry_date = rec.issue_date + relativedelta(months=rec.type_id.validity_months)
            elif not rec.expiry_date:
                rec.expiry_date = False

    def _compute_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.expiry_date and rec.expiry_date < today:
                rec.status = 'expired'
            elif rec.expiry_date and rec.expiry_date <= today + timedelta(days=30):
                rec.status = 'expiring'
            else:
                rec.status = 'valid'

    def _search_status(self, operator, value):
        if operator != '=':
            raise UserError(_('Operación no soportada.'))
        today = fields.Date.context_today(self)
        soon = today + timedelta(days=30)
        if value == 'expired':
            return [('expiry_date', '<', today)]
        if value == 'expiring':
            return [('expiry_date', '>=', today), ('expiry_date', '<=', soon)]
        return ['|', ('expiry_date', '=', False), ('expiry_date', '>', soon)]

    @api.model
    def _employee_has_valid(self, employee, ctype, day):
        certs = self.search([('employee_id', '=', employee.id), ('type_id', 'in', ctype._equivalent_types().ids)])
        return any(c.is_valid_on(day) for c in certs)

    @api.model
    def _cron_renewal(self):
        """Avisa 60 días antes de que venza una certificación que exige actualización."""
        today = fields.Date.context_today(self)
        for cert in self.search([('type_id.renewal_type_id', '!=', False), ('expiry_date', '!=', False),
                                 ('expiry_date', '<=', today + timedelta(days=60))]):
            newer = self.search_count([('employee_id', '=', cert.employee_id.id),
                                       ('type_id', 'in', cert.type_id._equivalent_types().ids),
                                       ('issue_date', '>', cert.issue_date)])
            if newer:
                continue
            employee = cert.employee_id
            summary = _('Exigir "%s" a %s', cert.type_id.renewal_type_id.name, employee.name)
            if employee.activity_ids.filtered(lambda a: a.summary == summary):
                continue
            user = employee.company_id.hse_responsible_id.user_id or employee.user_id or self.env.user
            employee.activity_schedule('mail.mail_activity_data_todo', date_deadline=cert.expiry_date,
                                       summary=summary, user_id=user.id)

    def is_valid_on(self, day):
        self.ensure_one()
        return bool(self.issue_date and self.issue_date <= day
                    and (not self.expiry_date or self.expiry_date >= day))
