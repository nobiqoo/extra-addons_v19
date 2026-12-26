# -*- coding: utf-8 -*-


def create_employee(env, vals_list):
    """Crea empleados con su contacto: hr_payroll_co exige partner_id y toma el nombre de él."""
    single = isinstance(vals_list, dict)
    vals_list = [dict(vals) for vals in ([vals_list] if single else vals_list)]
    for vals in vals_list:
        if not vals.get('partner_id'):
            vals['partner_id'] = env['res.partner'].create({'name': vals['name']}).id
    employees = env['hr.employee'].create(vals_list)
    return employees[0] if single else employees
