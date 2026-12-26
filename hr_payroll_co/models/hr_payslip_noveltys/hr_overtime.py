# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import ValidationError


class HrOvertime(models.Model):
    _name = 'hr.overtime'
    _inherit = 'model.basic.payslip.novelty'
    _description = 'Hora Extra'
    _order = 'name'

    name = fields.Char(string='Secuencia de horas extras')
    overtime_type_id = fields.Many2one(
        comodel_name='hr.overtime.type', string='Categoría Hora Extra', required=True)
    qty = fields.Float(string='Cantidad', required=True)
    payslip_id = fields.Many2one(
        comodel_name='hr.payslip', string='Nómina', readonly=True, index=True)
    period_id = fields.Many2one(
        comodel_name='hr.period', string='Periodo', readonly=True, index=True)
    amount = fields.Float(string='Valor', compute="_compute_value", store=True)
    rate = fields.Float(string='Factor', related='overtime_type_id.rate')
    overtime_sync_id = fields.Many2one(
        comodel_name='hr.overtime.sync', string='Sincronización', readonly=True, index=True, ondelete='set null')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code(
                'seq.hr.overtime') or ''
        return super(HrOvertime, self).create(vals_list)

    @api.depends('qty', 'rate', 'contract_id', 'date_start')
    def _compute_value(self):
        for record in filter(lambda x: x.state == 'draft', self):
            if not all((record.qty, record.rate, record.contract_id, record.date_start)):
                continue

            record._set_amount(record._get_monthly_hours())

    def _is_hourly_worker(self):
        return (self.contract_id.company_id.enable_hourly_payroll
                and self.contract_id.is_hourly_worker)

    def _get_monthly_hours(self):
        """
        Horas mensuales usadas como divisor para obtener el valor hora.
        - Trabajador por horas: horas mensuales configuradas en el contrato.
        - Estándar: variable económica "HORAS DE LA JORNADA LABORAL MAXIMA MENSUAL".
        """
        if self._is_hourly_worker():
            return self.contract_id.get_hourly_schedule(
                self.date_start)['monthly_hours']

        max_hours_work = self.env['economic.variable'].get_value_by_date(
            'MAX_HOURS_WORK', self.date_start)
        if max_hours_work == 0:
            raise ValidationError(
                'Configure en las variables economicas "HORAS DE LA JORNADA LABORAL MAXIMA MENSUAL" para el año %s' % self.date_start.year)
        return max_hours_work

    def _set_amount(self, monthly_hours):
        wage = self.contract_id.get_wage(self.date_start).get('wage', 0)
        self.amount = wage * self.rate * self.qty / monthly_hours

    def to_confirm(self):
        self._compute_value()
        return super(HrOvertime, self).to_confirm()

    def to_validated(self):
        period = self.env['hr.period']
        for record in self:
            if record.state != 'confirm':
                continue
            if not record.contract_id:
                raise ValidationError(
                    "Por favor defina el contrato de la hora extra")
            if not record.date_start:
                raise ValidationError(
                    "Por favor defina la fecha de la hora extra")
            record.period_id = period.get_period(
                record.date_start, False, record.contract_id.schedule_pay)
        return super(HrOvertime, self).to_validated()

    def create_payslip_line(self, payslip_id):
        overtime_type_id = self.overtime_type_id
        payslip_line = {
            'name': overtime_type_id.name,
            'payslip_id': payslip_id,
            'category': overtime_type_id.category,
            'value': self.amount,
            'qty': self.qty,
            'rate': 100,
            'total': self.amount,
            'origin': 'local',
            'concept_id': None,
            'leave_id': None,
            'novelty_id': None,
            'overtime_id': self.id,
        }
        for unique_key in ['rate', 'concept_id', 'leave_id', 'novelty_id', 'overtime_id']:
            if 'unique_key' in payslip_line:
                payslip_line['unique_key'] += str(payslip_line[unique_key])
            else:
                payslip_line['unique_key'] = str(payslip_line[unique_key])
        return payslip_line

    def belongs_category(self, categories):
        return self.overtime_type_id.id in categories
