# -*- coding: utf-8 -*-

from odoo import models
from odoo.fields import Domain


class AccountReport(models.Model):
    _inherit = 'account.report'

    def _get_options_domain(self, options, date_scope):
        domain = super()._get_options_domain(options, date_scope)
        # La opción solo la crea el handler de Estados de cuentas; aquí se
        # aplica para que también respeten el filtro la auditoría y el
        # despliegue de líneas.
        if options.get('salesman_cw_ids'):
            salesman_ids = [int(salesman) for salesman in options['salesman_cw_ids']]
            domain &= Domain('move_id.salesman_cw_id', 'in', salesman_ids)
        return domain
