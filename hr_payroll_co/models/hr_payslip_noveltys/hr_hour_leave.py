# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import ValidationError


class HrHourLeave(models.Model):
    _name = 'hr.hour.leave'
    _inherit = 'model.basic.payslip.novelty'
    _description = 'Ausencia por horas'
    _order = 'name'

    state = fields.Selection(tracking=True)
    date_start = fields.Date(string='Fecha permiso')
    hour_leave_type_id = fields.Many2one(
        comodel_name='hr.hour.leave.type', string='Categoría de ausencia por horas',
        required=True, index=True, tracking=True)
    time_start = fields.Float(string='Hora inicio', required=True)
    time_end = fields.Float(string='Hora fin', required=True)
    qty = fields.Float(
        string='Cantidad de horas', compute='_compute_amount', store=True)
    hour_value = fields.Float(
        string='Valor hora', compute='_compute_amount', store=True)
    amount = fields.Float(
        string='Valor', compute='_compute_amount', store=True)
    period_id = fields.Many2one(
        comodel_name='hr.period', string='Periodo de nómina',
        compute='_compute_period_id', store=True, index=True)
    payslip_id = fields.Many2one(
        comodel_name='hr.payslip', string='Nómina', readonly=True, index=True, copy=False)

    @api.constrains('time_start', 'time_end')
    def _check_times(self):
        for record in self:
            if not (0 <= record.time_start < 24 and 0 < record.time_end <= 24):
                raise ValidationError('Las horas deben estar entre las 00:00 y las 24:00.')
            if record.time_end <= record.time_start:
                raise ValidationError('La hora fin debe ser mayor que la hora inicio.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code(
                'seq.hr.hour.leave') or ''
            self._set_contract_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._set_contract_vals(vals)
        return super().write(vals)

    def _set_contract_vals(self, vals):
        """El empleado y la compañía siempre son los del contrato."""
        if vals.get('contract_id'):
            contract = self.env['hr.contract'].browse(vals['contract_id'])
            vals['employee_id'] = contract.employee_id.id
            vals['company_id'] = contract.company_id.id

    @api.onchange('contract_id')
    def _onchange_contract_company(self):
        if self.contract_id:
            self.company_id = self.contract_id.company_id

    @api.depends('contract_id', 'date_start', 'time_start', 'time_end')
    def _compute_amount(self):
        for record in self:
            if record.state not in (False, 'draft'):
                # Solo se recalcula en borrador: conserva los valores guardados
                record.qty = record.qty
                record.hour_value = record.hour_value
                record.amount = record.amount
                continue
            qty = max(record.time_end - record.time_start, 0)
            hour_value = 0
            if qty and record.contract_id and record.date_start:
                wage = record.contract_id.get_wage(record.date_start)['wage']
                hour_value = wage / record._get_monthly_hours()
            record.qty = qty
            record.hour_value = hour_value
            record.amount = hour_value * qty

    @api.depends('contract_id', 'date_start')
    def _compute_period_id(self):
        for record in self:
            contract = record.contract_id
            record.period_id = self.env['hr.period'].with_company(contract.company_id).get_period(
                record.date_start, False, contract.schedule_pay)[:1] if contract else False

    def _get_monthly_hours(self):
        """Horas mensuales con las que se obtiene el valor hora en la fecha del permiso."""
        self.ensure_one()
        contract = self.contract_id
        if contract.company_id.enable_hourly_payroll and contract.is_hourly_worker:
            monthly_hours = contract.get_hourly_schedule(self.date_start)['monthly_hours']
        else:
            monthly_hours = self.env['economic.variable'].get_effective_value(
                'MAX_HOURS_WORK', self.date_start, contract.company_id)
        if not monthly_hours:
            raise ValidationError(
                'Configure en las variables económicas "HORAS DE LA JORNADA LABORAL MAXIMA MENSUAL" '
                '(MAX_HOURS_WORK) con vigencia para la fecha %s.' % self.date_start.strftime('%d/%m/%Y'))
        return monthly_hours

    def to_confirm(self):
        drafts = self.filtered(lambda r: r.state == 'draft')
        drafts._compute_amount()
        drafts._compute_period_id()
        return super().to_confirm()

    def to_validated(self):
        for record in self.filtered(lambda r: r.state == 'confirm'):
            record._compute_period_id()
            if not record.period_id:
                raise ValidationError(
                    'No se encontró un periodo de nómina para la fecha del permiso de la ausencia %s. '
                    'Por favor, cree el periodo.' % record.name)
            if self.search_count([
                ('id', '!=', record.id),
                ('contract_id', '=', record.contract_id.id),
                ('date_start', '=', record.date_start),
                ('state', 'in', ('validated', 'paid')),
                ('time_start', '<', record.time_end),
                ('time_end', '>', record.time_start),
            ], limit=1):
                raise ValidationError(
                    'La ausencia %s se cruza con otra ausencia por horas del mismo empleado.' % record.name)
            # Una a una, para detectar cruces dentro del mismo lote
            super(HrHourLeave, record).to_validated()

    def to_draft(self):
        self.filtered(lambda r: r.state != 'paid').payslip_id = False
        return super().to_draft()

    def to_cancel(self):
        self.filtered(lambda r: r.state != 'paid').payslip_id = False
        return super().to_cancel()

    def belongs_category(self, categories):
        return self.hour_leave_type_id.id in categories

    def create_payslip_line(self, payslip_id):
        return {
            'name': self.hour_leave_type_id.name,
            'payslip_id': payslip_id,
            'category': self.hour_leave_type_id.category,
            'value': self.hour_value,
            'qty': self.qty,
            'rate': 100,
            'total': self.amount,
            'origin': 'local',
            'concept_id': None,
            'leave_id': None,
            'novelty_id': None,
            'overtime_id': None,
            'hour_leave_id': self.id,
            'unique_key': f'hour_leave_{self.id}',
        }

    @api.model
    def _get_basic_discount(self, contract, period, payslip_id):
        """Valor que se resta del sueldo básico en el periodo.

        Incluye lo que ya se pagó en otra nómina del mismo periodo, porque el básico descuenta
        después lo pagado antes. Se redondea igual que la línea de nómina para que el neto cuadre.
        """
        records = self.search([
            ('contract_id', '=', contract.id),
            ('period_id', '=', period.id),
            ('hour_leave_type_id.subtract_from_basic', '=', True),
            '|', ('state', '=', 'paid'),
            '&', ('state', '=', 'validated'), ('payslip_id', '=', payslip_id),
        ])
        return sum(round(record.amount) for record in records)
