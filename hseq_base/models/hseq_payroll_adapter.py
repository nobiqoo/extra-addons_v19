from datetime import datetime, time

from odoo import api, fields, models


class HseqPayrollAdapter(models.AbstractModel):
    """Puente entre HSEQ y la nómina.

    El núcleo HSEQ solo habla con este modelo. La implementación de aquí lee
    Empleados (población y horas programadas); el módulo hseq_hr_payroll_co la reemplaza
    (por herencia) para leer hr_payroll_co. Si un cliente usa otra nómina se
    escribe otro puente sin tocar el núcleo.

    `employee_domain` sirve de dimensión de análisis (sede, cargo, área...).
    """
    _name = 'hseq.payroll.adapter'
    _description = 'Puente HSEQ - nómina'

    @api.model
    def _employees(self, company, employee_domain=None):
        domain = [('company_id', '=', company.id)] + (employee_domain or [])
        return self.env['hr.employee'].sudo().search(domain)

    @api.model
    def get_headcount(self, company, date_from, date_to, employee_domain=None):
        """Población trabajadora del periodo (denominador de los indicadores).

        Sin historial de contratos, se toman los empleados activos que ya
        existían al cierre del periodo.
        """
        date_to = fields.Date.to_date(date_to)
        limit = datetime.combine(date_to, time.max)
        employees = self._employees(company, employee_domain)
        return len(employees.filtered(lambda e: e.create_date <= limit))

    @api.model
    def get_hours_worked(self, company, date_from, date_to, employee_domain=None):
        """Horas hombre programadas del periodo según el horario de cada empleado."""
        start = datetime.combine(fields.Date.to_date(date_from), time.min)
        stop = datetime.combine(fields.Date.to_date(date_to), time.max)
        employees = self._employees(company, employee_domain)
        if not employees:
            return 0.0
        data = employees._get_work_days_data_batch(start, stop, compute_leaves=False)
        return sum(values['hours'] for values in data.values())

    @api.model
    def get_absences(self, company, date_from, date_to, categories=None, employee_domain=None):
        """Ausencias que se cruzan con el periodo (base de severidad y ausentismo).

        Debe devolver una lista de dicts con `employee_id`, `leave_id`,
        `category` (enfermedad común, accidente de trabajo, enfermedad
        laboral...) y `days` (días calendario dentro del periodo).

        El núcleo no lee ausencias: según el cliente vienen de Ausencias de
        Odoo o de la nómina propia (hr_payroll_co define su propio hr.leave,
        incompatible con hr_holidays). Cada puente las implementa.
        """
        return []
