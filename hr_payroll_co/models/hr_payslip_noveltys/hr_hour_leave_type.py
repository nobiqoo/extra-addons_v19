# -*- coding: utf-8 -*-
from odoo import models, fields


class HrHourLeaveType(models.Model):
    _name = 'hr.hour.leave.type'
    _inherit = 'model.basic.payslip.novelty.type'
    _description = 'Categoría de ausencia por horas'
    _order = 'name'

    subtract_from_basic = fields.Boolean(
        string='Restar del sueldo básico',
        help='El valor de la ausencia se resta del sueldo básico del periodo y se muestra como un '
             'concepto aparte. Úselo en permisos remunerados: sin esta opción, el empleado recibiría '
             'el sueldo básico completo más el valor de la ausencia.')
