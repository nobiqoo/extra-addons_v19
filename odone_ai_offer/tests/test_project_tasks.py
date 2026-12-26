import io
import json
from unittest.mock import patch

from PIL import Image

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_open


def _pdf():
    """En modo de pruebas Odoo no genera PDF reales: se usa uno mínimo para el Quote Builder."""
    buf = io.BytesIO()
    Image.new("RGB", (50, 50), (255, 255, 255)).save(buf, format="PDF")
    return buf.getvalue()


@tagged("post_install", "-at_install")
class TestProjectTasks(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        design = cls.env.ref("odone_ai_offer.design_odone_implementacion")
        with file_open("odone_ai_offer/data/bisonte_example.json") as f:
            content = json.load(f)
        content["fases"][0]["entregables"] = ["Acta de inicio", "Cronograma detallado"]
        content["inversion"][1]["fase"] = 2
        cls.content = content
        cls.partner = cls.env["res.partner"].create({"name": "Industrias Bisonte S.A.", "is_company": True})
        cls.offer = cls.env["odone.offer"].create({
            "name": "Bisonte", "partner_id": cls.partner.id, "design_id": design.id,
            "initial_content": json.dumps(content), "project_manager_id": cls.env.ref("base.user_admin").id,
        })
        cls.startClassPatcher(patch.object(type(cls.offer), "_render_pdf", lambda self: _pdf()))
        cls.offer.action_apply_to_sale_order()
        cls.offer.sale_order_id.action_confirm()
        cls.project = cls.offer.contract_id.project_id
        cls.tasks = cls.env["project.task"].search([("project_id", "=", cls.project.id)])

    def _task(self, ref):
        return self.tasks.filtered(lambda t: t.odone_offer_ref == "o%s:%s" % (self.offer.id, ref))

    def test_plan_from_offer(self):
        fases, lines = self.content["fases"], self.content["inversion"]
        self.assertEqual(len(self.project.milestone_ids), len(fases))
        self.assertEqual(len(self.tasks), len(fases) + 2 + len(lines))
        self.assertEqual(self.project.type_ids.mapped("name")[0], "Por hacer")
        phase = self._task("fase:1")
        self.assertEqual(phase.milestone_id.name, fases[0]["nombre"])
        self.assertEqual(self._task("fase:1:ent:2").parent_id, phase)
        self.assertFalse(phase.sale_line_id, "las fases no cargan horas a una línea de venta")
        self.assertFalse(phase.allocated_hours)
        crm = self._task("mod:2")
        self.assertEqual(crm.name, "CRM y Ventas")
        self.assertEqual(crm.milestone_id, self._task("fase:2").milestone_id, "fase indicada en la oferta")
        self.assertTrue(crm.sale_line_id.name.startswith("CRM y Ventas"))
        self.assertEqual(crm.allocated_hours, round(22000000 / 166000))
        consult = self.tasks.filtered(lambda t: t.name == "Implementación y Consultoría")
        self.assertFalse(consult.milestone_id, "la gerencia de proyecto es transversal")

    def test_no_duplicates_and_postventa(self):
        order = self.offer.sale_order_id
        self.offer._create_tasks(self.project, order, order.date_order.date())
        self.assertEqual(self.env["project.task"].search_count([("project_id", "=", self.project.id)]), len(self.tasks))
        post = self.env["odone.offer"].create({
            "name": "Posventa", "partner_id": self.partner.id, "contract_id": self.offer.contract_id.id,
            "initial_content": json.dumps({"inversion": [{"concepto": "Reporte de ventas", "valor": 3320000,
                                                          "tipo": "desarrollo"}]}),
        })
        post.action_apply_to_sale_order()
        post.sale_order_id.action_confirm()
        new = self.env["project.task"].search([("project_id", "=", self.project.id), ("odone_offer_id", "=", post.id)])
        self.assertEqual(new.mapped("name"), ["Reporte de ventas"])
        self.assertEqual(new.allocated_hours, 20)

    def test_native_sale_flow(self):
        """Desde la oferta sigue la venta normal de Odoo: nada se factura solo; se factura con «Crear factura»."""
        order = self.offer.sale_order_id
        self.assertEqual(self.offer.state, "sold")
        self.assertEqual(order.state, "sale")
        self.assertFalse(order.invoice_ids, "no se crean facturas automáticas")
        self.assertEqual(order.invoice_status, "to invoice")
        term = order.payment_term_id
        self.assertEqual(term.name, "Anticipo 30% + 11 cuotas mensuales")
        self.assertAlmostEqual(sum(term.line_ids.mapped("value_amount")), 100.0, places=4)
        subs = self.offer.contract_id.order_ids.filtered("is_subscription")
        self.assertEqual(subs.mapped("odone_contract_role"), ["soporte"], "solo la suscripción de soporte")
        self.assertEqual(subs.state, "draft", "se confirma al salir en vivo")
        # anticipo del 30 % y factura final con el asistente nativo de Odoo
        Wizard = self.env["sale.advance.payment.inv"].with_context(active_model="sale.order", active_ids=order.ids)
        Wizard.create({"advance_payment_method": "percentage", "amount": 30}).create_invoices()
        down = order.invoice_ids
        self.assertAlmostEqual(down.amount_untaxed, order.amount_untaxed * 0.3, delta=1)
        down.action_post()
        Wizard.create({"advance_payment_method": "delivered"}).create_invoices()
        final = order.invoice_ids - down
        self.assertAlmostEqual(final.amount_untaxed + down.amount_untaxed, order.amount_untaxed, delta=1)
        with self.assertRaises(Exception):
            self.offer.action_apply_to_sale_order()
