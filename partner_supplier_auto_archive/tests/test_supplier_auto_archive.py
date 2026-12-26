# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestSupplierAutoArchive(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data['company']
        cls.company.write({
            'supplier_archive_enabled': True,
            'supplier_archive_period': 12,
            'supplier_archive_period_unit': 'months',
            'supplier_archive_include_refunds': True,
            'supplier_archive_exclude_balance': True,
            'supplier_archive_exclude_open_po': True,
            'supplier_archive_simulation': False,
        })
        cls.today = fields.Date.today()
        cls.engine = cls.env['supplier.archive.engine']
        cls._ensure_journal_sequences(cls.company)

    @classmethod
    def _ensure_journal_sequences(cls, company):
        """Compatibilidad con módulos que exigen una secuencia en el diario
        (p. ej. account_journal_sequence) para publicar asientos."""
        Journal = cls.env['account.journal']
        if 'sequence_id' not in Journal._fields:
            return
        for journal in Journal.search([('company_id', '=', company.id)]):
            vals = {}
            for fname in ('sequence_id', 'refund_sequence_id'):
                if fname in Journal._fields and not journal[fname]:
                    vals[fname] = cls.env['ir.sequence'].create({
                        'name': '%s %s' % (journal.code, fname),
                        'prefix': '%s%s/' % (journal.code, 'R' if fname == 'refund_sequence_id' else ''),
                        'padding': 5,
                        'company_id': company.id,
                    }).id
            if vals:
                journal.write(vals)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _supplier(self, name, years_old=2, with_child=False, **vals):
        partner = self.env['res.partner'].create({
            'name': name,
            'is_company': True,
            'supplier_rank': 1,
            **vals,
        })
        records = partner
        if with_child:
            records |= self.env['res.partner'].create({
                'name': '%s - Facturación' % name,
                'parent_id': partner.id,
                'type': 'invoice',
            })
        if years_old:
            self.env.cr.execute(
                "UPDATE res_partner SET create_date = now() - interval '%s years' WHERE id IN %%s" % int(years_old),
                (tuple(records.ids),))
            records.invalidate_recordset(['create_date'])
        return partner

    def _bill(self, partner, invoice_date, move_type='in_invoice', post=True):
        return self._create_invoice_one_line(
            move_type=move_type, partner_id=partner, invoice_date=invoice_date, post=post, price_unit=100)

    def _run(self, partners, simulation=False):
        return self.engine._run_for_company(
            self.company, simulation=simulation, trigger='manual', partner_ids=partners.ids)

    def _pay(self, move):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids).create({})._create_payments()

    # ------------------------------------------------------------------
    # Archivado
    # ------------------------------------------------------------------
    def test_archive_inactive_supplier_with_children(self):
        partner = self._supplier('Proveedor sin facturas', with_child=True)
        child = partner.child_ids
        log = self._run(partner)

        self.assertFalse(partner.active)
        self.assertFalse(child.active, 'Los contactos hijos se archivan junto con el padre')
        self.assertEqual(partner.supplier_auto_archived_date, self.today)
        self.assertEqual((log.evaluated_count, log.candidate_count, log.archived_count, log.archived_child_count),
                         (1, 1, 1, 1))
        self.assertEqual(log.line_ids.state, 'archived')
        self.assertIn('sin facturas de proveedor registradas (periodo: 12 meses)', partner.message_ids[0].body)
        self.assertIn('Archivado automáticamente', child.message_ids[0].body)

    def test_old_paid_bill_is_archived_with_date_message(self):
        partner = self._supplier('Proveedor antiguo')
        old_date = self.today - relativedelta(months=13)
        bill = self._bill(partner, old_date)
        self._pay(bill)
        log = self._run(partner)

        self.assertFalse(partner.active)
        self.assertEqual(log.line_ids.last_bill_id, bill)
        self.assertEqual(log.line_ids.last_bill_date, old_date)
        self.assertIn('sin facturas de proveedor desde %s (periodo: 12 meses)' % old_date.strftime('%d/%m/%Y'),
                      partner.message_ids[0].body)

    def test_bill_in_period_keeps_supplier(self):
        self.company.supplier_archive_exclude_balance = False
        partner = self._supplier('Proveedor activo')
        self._bill(partner, self.today - relativedelta(months=11))
        self._run(partner)
        self.assertTrue(partner.active)

    def test_draft_bill_does_not_count(self):
        self.company.supplier_archive_exclude_balance = False
        partner = self._supplier('Proveedor con borrador')
        self._bill(partner, self.today - relativedelta(months=1), post=False)
        self._run(partner)
        self.assertFalse(partner.active)

    def test_child_bill_counts_for_parent(self):
        self.company.supplier_archive_exclude_balance = False
        partner = self._supplier('Proveedor padre', with_child=True)
        self._bill(partner.child_ids, self.today - relativedelta(months=2))
        self._run(partner)
        self.assertTrue(partner.active)
        self.assertTrue(partner.child_ids.active)

    def test_refund_option(self):
        self.company.supplier_archive_exclude_balance = False
        partner = self._supplier('Proveedor con nota crédito')
        self._bill(partner, self.today - relativedelta(months=2), move_type='in_refund')

        self._run(partner)
        self.assertTrue(partner.active, 'Con la opción activa, la nota crédito cuenta como actividad')

        self.company.supplier_archive_include_refunds = False
        self._run(partner)
        self.assertFalse(partner.active, 'Sin la opción, la nota crédito no cuenta como actividad')

    def test_period_in_days(self):
        self.company.write({
            'supplier_archive_exclude_balance': False,
            'supplier_archive_period': 30,
            'supplier_archive_period_unit': 'days',
        })
        partner = self._supplier('Proveedor 45 días')
        self._bill(partner, self.today - relativedelta(days=45))
        log = self._run(partner)
        self.assertFalse(partner.active)
        self.assertEqual(log.period_label, '30 días')

    def test_simulation_does_not_archive(self):
        partner = self._supplier('Proveedor simulación', with_child=True)
        log = self._run(partner, simulation=True)
        self.assertTrue(partner.active)
        self.assertTrue(partner.child_ids.active)
        self.assertEqual(log.mode, 'simulation')
        self.assertEqual((log.candidate_count, log.archived_count), (1, 0))
        self.assertEqual(log.line_ids.state, 'candidate')

    def test_cron_respects_enabled_flag(self):
        partner = self._supplier('Proveedor cron')
        self.company.supplier_archive_enabled = False
        logs_before = self.env['supplier.archive.log'].search_count([('company_id', '=', self.company.id)])
        self.engine._cron_archive_inactive_suppliers()
        logs_after = self.env['supplier.archive.log'].search_count([('company_id', '=', self.company.id)])
        self.assertEqual(logs_before, logs_after)
        self.assertTrue(partner.active)

    # ------------------------------------------------------------------
    # Exclusiones
    # ------------------------------------------------------------------
    def test_exclude_customer_not_supplier(self):
        customer = self.env['res.partner'].create({'name': 'Solo cliente', 'customer_rank': 1})
        self.env.cr.execute("UPDATE res_partner SET create_date = now() - interval '2 years' WHERE id = %s",
                            (customer.id,))
        customer.invalidate_recordset(['create_date'])
        log = self._run(customer)
        self.assertTrue(customer.active)
        self.assertEqual(log.evaluated_count, 0)

    def test_exclude_recent_partner(self):
        partner = self._supplier('Proveedor nuevo', years_old=0)
        self._run(partner)
        self.assertTrue(partner.active)

    def test_exclude_manual_flag_and_until_date(self):
        flagged = self._supplier('Proveedor marcado', supplier_no_auto_archive=True)
        until = self._supplier('Proveedor con fecha', supplier_no_auto_archive_until=self.today + relativedelta(days=1))
        expired = self._supplier('Proveedor fecha vencida', supplier_no_auto_archive_until=self.today - relativedelta(days=1))
        self._run(flagged | until | expired)
        self.assertTrue(flagged.active)
        self.assertTrue(until.active)
        self.assertFalse(expired.active)

    def test_exclude_partner_with_user(self):
        partner = self._supplier('Proveedor con usuario portal', with_child=True)
        self.env['res.users'].create({
            'name': 'Portal proveedor',
            'login': 'portal_proveedor_archive',
            'partner_id': partner.child_ids.id,
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        self._run(partner)
        self.assertTrue(partner.active, 'Un usuario en un contacto hijo excluye al padre')

    def test_exclude_own_company(self):
        company_partner = self.company.partner_id
        company_partner.supplier_rank = 1
        self._run(company_partner)
        self.assertTrue(company_partner.active)

    def test_exclude_pending_balance(self):
        partner = self._supplier('Proveedor con saldo')
        self._bill(partner, self.today - relativedelta(months=14))
        self._run(partner)
        self.assertTrue(partner.active, 'Factura sin pagar = saldo pendiente')

        self.company.supplier_archive_exclude_balance = False
        self._run(partner)
        self.assertFalse(partner.active)

    def test_exclude_open_purchase_order(self):
        partner = self._supplier('Proveedor con OC')
        order = self.env['purchase.order'].create({
            'partner_id': partner.id,
            'company_id': self.company.id,
            'order_line': [(0, 0, {
                'product_id': self.product_a.id,
                'product_qty': 1,
                'price_unit': 10,
            })],
        })
        order.button_confirm()
        if order.state != 'purchase':
            # Flujos de aprobación instalados (p. ej. purchase_approval).
            order.write({'state': 'purchase'})
        self.assertEqual(order.state, 'purchase')
        self.assertNotEqual(order.invoice_status, 'invoiced')
        self._run(partner)
        self.assertTrue(partner.active)

        self.company.supplier_archive_exclude_open_po = False
        self._run(partner)
        self.assertFalse(partner.active)

    # ------------------------------------------------------------------
    # Reactivación y parámetros
    # ------------------------------------------------------------------
    def test_reactivation_sets_no_archive_until(self):
        partner = self._supplier('Proveedor reactivado')
        self._run(partner)
        self.assertFalse(partner.active)

        partner.action_unarchive()
        self.assertTrue(partner.active)
        self.assertEqual(partner.supplier_no_auto_archive_until, self.today + relativedelta(months=12))
        self.assertFalse(partner.supplier_auto_archived_date)

        self._run(partner)
        self.assertTrue(partner.active, 'No se vuelve a archivar durante el periodo')

    def test_period_minimum(self):
        with self.assertRaises(ValidationError):
            self.company.supplier_archive_period = 0
