"""Suscripción de soporte del contrato Od.One (módulo Suscripciones de Odoo Enterprise).

La implementación se vende y se factura con el flujo normal de Odoo desde su orden de venta. Al confirmarla se deja
lista, como cotización de suscripción nativa, la del soporte post Go-Live (líneas de soporte de la oferta y su
recurrencia), ligada al contrato y al proyecto. El gerente de proyecto recibe una actividad para confirmarla al salir
en vivo; desde ahí Suscripciones factura cada periodo con su flujo normal.
"""
from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import fields, models
from odoo.fields import Command



class OdoneOfferSubscription(models.Model):
    _inherit = "odone.offer"

    def _default_plan(self):
        Plan = self.env["sale.subscription.plan"]
        return Plan.search([("billing_period_unit", "=", "month"), ("billing_period_value", "=", 1)], limit=1) \
            or Plan.search([], limit=1)

    subscription_plan_id = fields.Many2one("sale.subscription.plan", "Recurrencia del soporte",
                                           default=lambda s: s._default_plan())

    # ------------------------------------------------------------------ creación
    def _billing_contact(self, order):
        contact = self.contact_ids.filtered(lambda c: c.role == "facturacion")[:1].partner_id
        return contact or order.partner_invoice_id

    def _subscription_vals(self, contract, order, plan, start, role, lines, end=False):
        vals = {
            "partner_id": order.partner_id.id, "partner_invoice_id": self._billing_contact(order).id,
            "partner_shipping_id": order.partner_shipping_id.id, "user_id": order.user_id.id,
            "company_id": order.company_id.id, "plan_id": plan.id, "origin": order.name,
            "odone_contract_id": contract.id, "odone_contract_role": role, "order_line": lines,
        }
        if start:
            vals["start_date"] = start
        if end:
            vals["end_date"] = end
        if "project_id" in order._fields and contract.project_id:
            vals["project_id"] = contract.project_id.id
        return vals

    def _on_order_confirmed(self, order):
        contract = super()._on_order_confirmed(order)
        if order.odone_contract_role == "implementacion":
            self._create_support_subscription(contract, order)
        return contract

    def _create_support_subscription(self, contract, order):
        version = self.current_version_id
        calc = version._calc()
        if not calc["support"]:
            return False
        plan = self.subscription_plan_id or self._default_plan()
        start = self._support_start(order.date_order.date() if order.date_order else None)
        product = self.env.ref("odone_ai_offer.product_soporte_recurrente")
        lines = [Command.create({
            "product_id": product.id, "name": "%s%s" % (s.get("concepto") or product.name,
                                                         ("\n" + s["descripcion"]) if s.get("descripcion") else ""),
            "product_uom_qty": 1, "price_unit": s["value"]}) for s in calc["support"]]
        sub = self.env["sale.order"].create(self._subscription_vals(contract, order, plan, start, "soporte", lines))
        # flujo nativo: queda como cotización de suscripción; se confirma al salir en vivo y Suscripciones factura
        user = self.project_manager_id or self.user_id or self.env.user
        due = (start - relativedelta(days=7)) if start else self._estimated_support_start(
            order.date_order.date() if order.date_order else None) - relativedelta(months=1)
        sub.activity_schedule(
            "mail.mail_activity_data_todo", date_deadline=max(due, fields.Date.context_today(self)),
            summary="Confirmar la suscripción de soporte (salida en vivo)",
            note="El soporte de %s se factura desde el segundo mes de salida en vivo. Revise la fecha de inicio "
                 "y confirme la suscripción." % order.partner_id.commercial_partner_id.name,
            user_id=user.id)
        msg = "🔁 Cotización de la suscripción de soporte %s lista (%s + IVA por periodo, inicio %s). Se confirma " \
              "al salir en vivo y desde ahí Suscripciones factura cada periodo." % (
                  sub.name, calc["support_sub_fmt"], start or "por definir")
        self._log_chat("assistant", msg)
        contract.message_post(body=Markup("%s") % msg)
        return sub


class OdoneContractSubscription(models.Model):
    _inherit = "odone.contract"

    def _order_amounts(self, order):
        if order.is_subscription:
            invoiced = sum(m.amount_untaxed_signed for m in order.invoice_ids.filtered(lambda m: m.state == "posted"))
            return 0.0, invoiced  # el soporte es recurrente: no suma al valor contratado de la implementación
        return super()._order_amounts(order)

    def _billing_lines(self):
        rows = super()._billing_lines()
        for sub in self.order_ids.filtered(lambda o: o.is_subscription and o.state != "cancel"):
            label = dict(sub._fields["odone_contract_role"].selection).get(sub.odone_contract_role, "Suscripción")
            plan = sub.plan_id.display_name or ""
            if sub.state in ("draft", "sent"):
                rows.append({"fecha": sub.start_date or False, "venta": sub.name,
                             "concepto": "%s (%s) — en borrador, inicia %s" % (
                                 label, plan, sub.start_date or "al salir en vivo"),
                             "valor": sub.amount_untaxed, "estado": "Por confirmar"})
                continue
            posted = len(sub.invoice_ids.filtered(lambda m: m.state == "posted"))
            nxt = sub.next_invoice_date
            if sub.end_date and nxt and nxt > sub.end_date:
                continue
            extra = " — %s facturas emitidas" % posted if posted else ""
            rows.append({"fecha": nxt or False, "venta": sub.name, "concepto": "%s (%s)%s" % (label, plan, extra),
                         "valor": sub.amount_untaxed, "estado": "Próxima factura"})
        return rows
