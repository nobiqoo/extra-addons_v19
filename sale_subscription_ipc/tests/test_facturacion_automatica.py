# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged
from odoo.addons.sale_subscription.tests.common_sale_subscription import TestSubscriptionCommon


@tagged('post_install', '-at_install')
class TestFacturacionAutomatica(TestSubscriptionCommon):

    def test_no_repite_contratos_con_borrador(self):
        """Con más contratos bloqueados que el lote, la tarea termina en vez de relanzarse sin fin."""
        contratos = self.env['sale.order']
        for _i in range(3):
            contratos |= self.subscription.copy()
        contratos.action_confirm()
        for contrato in contratos:
            contrato._create_invoices()     # queda en borrador: bloquea el contrato
        contratos.next_invoice_date = fields.Date.today()
        relanzos = []
        SaleOrder = type(self.env['sale.order'])
        with patch.object(SaleOrder, '_subscription_launch_cron_parallel',
                          lambda self, batch_size: relanzos.append(1)):
            for _i in range(10):
                antes = len(relanzos)
                self.env['sale.order']._create_recurring_invoice(batch_size=1)
                if len(relanzos) == antes:
                    break
        self.assertLess(len(relanzos), 10, "La tarea se relanza sin parar")
        # Al terminar se limpia la marca: mañana se vuelven a revisar
        self.assertFalse(any(contratos.mapped('is_invoice_cron')))
