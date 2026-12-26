"""Contrato Od.One: agrupa lo que se vende y se factura a un cliente por un proyecto.

Al confirmar la cotización de una oferta con IA se crea el contrato con:
  * la venta de implementación (con su proyecto, hitos y tareas); se factura con el flujo normal de Odoo,
  * la cotización de la suscripción de soporte (models/subscription.py), que se confirma al salir en vivo,
  * los contactos del cliente con su rol y el gerente de proyecto,
  * las ventas posventa que se liguen después.
El contrato muestra qué hay que facturar: cuotas y soporte próximos, y lo pendiente de cada venta.
"""
import logging
import re
import unicodedata

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from ..lib import pricing

_logger = logging.getLogger(__name__)

CONTACT_ROLES = [("decisor", "Decisor / sponsor"), ("lider", "Líder del proyecto"),
                 ("facturacion", "Facturación"), ("tecnico", "Técnico / TI"), ("usuario", "Usuario clave"),
                 ("otro", "Otro")]
ORDER_ROLES = [("implementacion", "Implementación"), ("cuotas", "Cuotas de implementación"),
               ("soporte", "Soporte mensual"), ("postventa", "Posventa")]
SUPPORT_START = [("estimate", "Estimada: duración del proyecto + 1 mes (borrador, la confirma el gerente)"),
                 ("date", "Fecha fija"), ("manual", "Sin fecha: borrador hasta la salida en vivo")]


class OdoneOfferContact(models.Model):
    _name = "odone.offer.contact"
    _description = "Contacto del cliente en la oferta / contrato"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    offer_id = fields.Many2one("odone.offer", ondelete="cascade", index=True)
    contract_id = fields.Many2one("odone.contract", ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", "Contacto", required=True)
    role = fields.Selection(CONTACT_ROLES, "Rol", required=True, default="lider")
    email = fields.Char(related="partner_id.email")
    phone = fields.Char(related="partner_id.phone")


class OdoneContract(models.Model):
    _name = "odone.contract"
    _description = "Contrato Od.One"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char("Contrato", required=True, copy=False, default="Nuevo", tracking=True)
    partner_id = fields.Many2one("res.partner", "Cliente", required=True, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda s: s.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    offer_id = fields.Many2one("odone.offer", "Oferta de origen", tracking=True)
    project_id = fields.Many2one("project.project", "Proyecto", tracking=True)
    user_id = fields.Many2one("res.users", "Comercial", default=lambda s: s.env.user, tracking=True)
    project_manager_id = fields.Many2one("res.users", "Gerente de proyecto", tracking=True)
    contact_ids = fields.One2many("odone.offer.contact", "contract_id", "Contactos del cliente")
    order_ids = fields.One2many("sale.order", "odone_contract_id", "Ventas del contrato")
    state = fields.Selection([("active", "Vigente"), ("closed", "Terminado")], default="active", tracking=True)
    date_start = fields.Date("Inicio", default=fields.Date.context_today, tracking=True)
    support_start_mode = fields.Selection(SUPPORT_START, "Inicio del soporte", default="estimate")
    support_start_date = fields.Date("Inicio del soporte (fecha)", tracking=True)
    amount_contracted = fields.Monetary("Valor contratado (sin IVA)", compute="_compute_amounts")
    amount_invoiced = fields.Monetary("Facturado (sin IVA)", compute="_compute_amounts")
    amount_pending = fields.Monetary("Pendiente por facturar (sin IVA)", compute="_compute_amounts")
    billing_html = fields.Html("Qué hay que facturar", compute="_compute_billing_html", sanitize=False)
    order_count = fields.Integer(compute="_compute_amounts")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Nuevo") == "Nuevo":
                vals["name"] = self.env["ir.sequence"].next_by_code("odone.contract") or "Nuevo"
        return super().create(vals_list)

    # ------------------------------------------------------------------ montos y plan de facturación
    def _order_amounts(self, order):
        """(contratado, facturado) sin IVA de una venta del contrato. Las suscripciones se ajustan en models/subscription.py."""
        invoices = order.invoice_ids.filtered(lambda m: m.state == "posted")
        invoiced = sum(m.amount_untaxed_signed for m in invoices)
        if order.state == "cancel":
            return 0.0, invoiced
        return order.amount_untaxed, invoiced

    @api.depends("order_ids.state", "order_ids.amount_untaxed", "order_ids.invoice_ids.state")
    def _compute_amounts(self):
        for rec in self:
            contracted = invoiced = 0.0
            for order in rec.order_ids:
                c, i = rec._order_amounts(order)
                contracted += c
                invoiced += i
            rec.amount_contracted = contracted
            rec.amount_invoiced = invoiced
            rec.amount_pending = max(contracted - invoiced, 0.0)
            rec.order_count = len(rec.order_ids)

    def _billing_lines(self):
        """Filas del plan de facturación: [{fecha, venta, concepto, valor, estado}]. El puente agrega suscripciones."""
        self.ensure_one()
        rows = []
        for order in self.order_ids.filtered(lambda o: o.state != "cancel"):
            if getattr(order, "is_subscription", False):
                continue
            draft_inv = order.invoice_ids.filtered(lambda m: m.state == "draft")
            for inv in draft_inv:
                rows.append({"fecha": inv.invoice_date or fields.Date.context_today(self), "venta": order.name,
                             "concepto": "Factura en borrador %s" % (inv.name or ""), "valor": inv.amount_untaxed,
                             "estado": "Por validar"})
            billed = sum(m.amount_untaxed_signed for m in order.invoice_ids.filtered(lambda m: m.state != "cancel"))
            remaining = order.amount_untaxed - billed
            if order.state == "sale" and remaining > 1 and self._show_order_balance(order):
                role = dict(ORDER_ROLES).get(order.odone_contract_role, "")
                rows.append({"fecha": False, "venta": order.name,
                             "concepto": "%s: saldo por facturar" % role, "valor": remaining,
                             "estado": "Pendiente"})
            elif order.state in ("draft", "sent"):
                rows.append({"fecha": False, "venta": order.name,
                             "concepto": "%s en cotización" % dict(ORDER_ROLES).get(order.odone_contract_role, ""),
                             "valor": order.amount_untaxed, "estado": "Sin confirmar"})
        return rows

    def _show_order_balance(self, order):
        """models/subscription.py oculta el saldo de la implementación cuando lo cubren las cuotas."""
        return True

    @api.depends("order_ids.state", "order_ids.invoice_ids.state")
    def _compute_billing_html(self):
        for rec in self:
            rows = rec._billing_lines()
            rows.sort(key=lambda r: (r["fecha"] or fields.Date.to_date("2999-12-31"), r["venta"]))
            if not rows:
                rec.billing_html = Markup("<p class='text-muted'>No hay nada pendiente por facturar.</p>")
                continue
            body = "".join(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td class='text-end'>%s</td><td>%s</td></tr>" % (
                    escape(fields.Date.to_string(r["fecha"]) if r["fecha"] else "—"), escape(r["venta"]),
                    escape(r["concepto"]), escape(pricing.money(r["valor"])), escape(r["estado"]))
                for r in rows)
            rec.billing_html = Markup(
                "<table class='table table-sm o_odone_billing'><thead><tr><th>Fecha</th><th>Venta</th>"
                "<th>Concepto</th><th class='text-end'>Valor</th><th>Estado</th></tr></thead><tbody>%s</tbody></table>"
                % body)

    # ------------------------------------------------------------------ acciones
    def action_view_orders(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "sale.order", "name": "Ventas del contrato",
                "view_mode": "list,form", "domain": [("odone_contract_id", "=", self.id)],
                "context": {"default_odone_contract_id": self.id, "default_partner_id": self.partner_id.id,
                            "default_odone_contract_role": "postventa"}}

    def action_new_postventa(self):
        """Nueva cotización posventa ligada al contrato."""
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "sale.order", "view_mode": "form",
                "views": [(False, "form")], "target": "current",
                "context": {"default_odone_contract_id": self.id, "default_partner_id": self.partner_id.id,
                            "default_odone_contract_role": "postventa",
                            "default_user_id": self.user_id.id or self.env.user.id}}

    def action_new_postventa_offer(self):
        """Nueva oferta con IA (estudio) ligada al contrato como posventa."""
        self.ensure_one()
        offer = self.env["odone.offer"].create({
            "name": "Posventa %s — %s" % (self.name, self.partner_id.name), "partner_id": self.partner_id.id,
            "contract_id": self.id, "user_id": self.user_id.id or self.env.user.id,
            "design_id": self.offer_id.design_id.id or False, "followup_enabled": False,
        })
        return offer.action_open_studio()

    def action_open_project(self):
        self.ensure_one()
        if not self.project_id:
            raise UserError("El contrato no tiene proyecto.")
        return {"type": "ir.actions.act_window", "res_model": "project.project", "res_id": self.project_id.id,
                "view_mode": "form", "views": [(False, "form")]}

    def action_close(self):
        self.write({"state": "closed"})

    def action_reopen(self):
        self.write({"state": "active"})


class OdoneOfferContract(models.Model):
    _inherit = "odone.offer"

    contract_id = fields.Many2one("odone.contract", "Contrato", copy=False,
                                  help="Para una oferta posventa: el contrato existente al que se liga. "
                                       "Si está vacío, al confirmar la cotización se crea un contrato nuevo.")
    project_manager_id = fields.Many2one("res.users", "Gerente de proyecto")
    contact_ids = fields.One2many("odone.offer.contact", "offer_id", "Contactos del cliente")
    support_start_mode = fields.Selection(SUPPORT_START, "Inicio del soporte", default="estimate")
    support_start_date = fields.Date("Fecha de inicio del soporte")

    def _estimated_support_start(self, from_date=None):
        self.ensure_one()
        months = self.current_version_id.get_content()["meta"].get("duracion_meses") or 0
        start = (from_date or fields.Date.context_today(self)) + relativedelta(months=int(months) + 1, day=1)
        return start

    def _support_start(self, from_date=None):
        """Fecha de inicio del soporte según la opción elegida (False = sin fecha)."""
        self.ensure_one()
        if self.support_start_mode == "date":
            return self.support_start_date or self._estimated_support_start(from_date)
        if self.support_start_mode == "estimate":
            return self._estimated_support_start(from_date)
        return False

    # ------------------------------------------------------------------ confirmación de la cotización
    def _on_order_confirmed(self, order):
        """Se llama cuando se confirma la cotización de la oferta."""
        self.ensure_one()
        if self.contract_id:
            # posventa: la venta se liga al contrato existente y sus tareas van al proyecto del contrato
            order.write({"odone_contract_id": self.contract_id.id, "odone_contract_role": "postventa"})
            self.state = "sold"
            if self.contract_id.project_id:
                start = order.date_order.date() if order.date_order else fields.Date.context_today(self)
                tasks = self._create_tasks(self.contract_id.project_id, order, start)
                if tasks:
                    self._log_chat("assistant", "🗂️ %s tareas de la posventa en el proyecto «%s»." % (
                        len(tasks), self.contract_id.project_id.name))
            self.contract_id.message_post(body=Markup("Posventa confirmada: <b>%s</b> (%s sin IVA).") % (
                order.name, pricing.money(order.amount_untaxed)))
            self._log_chat("assistant", "La cotización %s quedó ligada como posventa al contrato %s." % (
                order.name, self.contract_id.name))
            return self.contract_id
        self._cancel_followups("La cotización %s se confirmó." % order.name)
        self.state = "sold"
        contract = self._create_contract(order)
        self._create_project(contract, order)
        # La facturación sigue el flujo normal de Odoo desde la orden de venta (Crear factura: regular o anticipo)
        self._log_chat("assistant", "🧾 La venta %s queda lista para facturar con el flujo normal de Odoo "
                                    "(botón «Crear factura»: factura regular o anticipo)%s." % (
                                        order.name, (", con el plazo de pago «%s»" % order.payment_term_id.name)
                                        if order.payment_term_id else ""))
        return contract

    def _create_contract(self, order):
        self.ensure_one()
        contract = self.env["odone.contract"].create({
            "partner_id": order.partner_id.commercial_partner_id.id, "offer_id": self.id,
            "user_id": self.user_id.id or self.env.user.id,
            "project_manager_id": self.project_manager_id.id or False,
            "support_start_mode": self.support_start_mode, "support_start_date": self._support_start(),
            "company_id": order.company_id.id,
        })
        contract.contact_ids = [Command.create({"partner_id": c.partner_id.id, "role": c.role, "sequence": c.sequence})
                                for c in self.contact_ids]
        order.write({"odone_contract_id": contract.id, "odone_contract_role": "implementacion"})
        self.contract_id = contract
        partners = self.contact_ids.partner_id
        if partners:
            contract.message_subscribe(partner_ids=partners.ids)
        self._log_chat("assistant", "📄 Contrato %s creado al confirmar %s." % (contract.name, order.name))
        return contract

    def _create_project(self, contract, order):
        """Proyecto ligado a la venta, con un hito por fase de la oferta."""
        self.ensure_one()
        project = order.project_id or order.project_ids[:1]
        content = self.current_version_id.get_content()
        if not project:
            line = order.order_line.filtered(lambda l: l.odone_offer_generated and not l.display_type)[:1]
            project = self.env["project.project"].create({
                "name": "%s — %s" % (content["meta"].get("subtitulo") or "Implementación Odoo",
                                     order.partner_id.commercial_partner_id.name),
                "partner_id": order.partner_id.commercial_partner_id.id,
                "user_id": self.project_manager_id.id or False,
                "allow_milestones": True, "allow_billable": True,
                "sale_line_id": line.id or False,
                "company_id": order.company_id.id,
            })
        else:
            vals = {"allow_milestones": True}
            if self.project_manager_id:
                vals["user_id"] = self.project_manager_id.id
            project.write(vals)
        if "project_id" in order._fields and not order.project_id:
            order.project_id = project
        start = order.date_order.date() if order.date_order else fields.Date.context_today(self)
        milestones = []
        for i, fase in enumerate(content.get("fases") or [], 1):
            deadline = start + relativedelta(months=int(fase.get("mes_fin") or i))
            milestones.append({"name": fase.get("nombre") or "Fase %s" % i, "project_id": project.id,
                               "deadline": deadline, "sequence": i})
        if milestones and not project.milestone_ids:
            self.env["project.milestone"].create(milestones)
        partners = self.contact_ids.partner_id
        if partners:
            project.message_subscribe(partner_ids=partners.ids)
        contract.project_id = project
        tasks = self._create_tasks(project, order, start)
        self._log_chat("assistant", "🗂️ Proyecto «%s» con %s hitos (fases de la oferta) y %s tareas: una por fase con "
                                    "sus entregables y una por módulo o servicio." % (
                                        project.name, len(project.milestone_ids), len(tasks)))
        return project

    # ------------------------------------------------------------------ plan de trabajo
    TASK_STAGES = ("Por hacer", "En curso", "En validación del cliente", "Terminada")

    @staticmethod
    def _words(text):
        txt = unicodedata.normalize("NFD", (text or "").lower())
        txt = "".join(ch for ch in txt if unicodedata.category(ch) != "Mn")
        return {w for w in re.findall(r"[a-z0-9]+", txt) if len(w) > 3 and w not in (
            "fase", "desarrollo", "implementacion", "modulo", "integracion", "para", "con", "y", "del")}

    def _phase_index(self, item, fases):
        """Fase (índice desde 0) en la que va un módulo de la inversión: la que indica la oferta en "fase"
        (número o nombre) o, si no, la que más se parece por nombre. None = transversal (gerencia, capacitación…)."""
        val = item.get("fase")
        if isinstance(val, (int, float)) and 1 <= int(val) <= len(fases):
            return int(val) - 1
        if isinstance(val, str) and val.strip():
            if val.strip().isdigit() and 1 <= int(val) <= len(fases):
                return int(val) - 1
            for i, f in enumerate(fases):
                if val.strip().lower() in (f.get("nombre") or "").lower():
                    return i
        if item.get("tipo") == "consultoria":
            return None  # gerencia de proyecto: atraviesa todas las fases
        # por el nombre del módulo y, si no alcanza, por su descripción; pesa más coincidir con el nombre de la fase
        for text in (item.get("concepto"), item.get("descripcion")):
            words = self._words(text)
            best, score = None, 0
            for i, f in enumerate(fases):
                common = 2 * len(words & self._words(f.get("nombre"))) + len(words & self._words(f.get("descripcion")))
                if common > score:
                    best, score = i, common
            if best is not None:
                return best
        return None

    def _create_tasks(self, project, order, start):
        """Plan de trabajo desde la oferta: una tarea por fase (con su hito y fechas) y una subtarea por entregable,
        y una tarea por módulo o servicio de la inversión ligada a su línea de venta y a su fase.
        Cada tarea lleva una referencia a la oferta: si se vuelve a ejecutar no se duplica nada."""
        self.ensure_one()
        Task = self.env["project.task"].with_context(mail_create_nolog=True, mail_notrack=True)
        version = self.current_version_id
        content = version.get_content()
        calc = version._calc(content)
        fases = content.get("fases") or []
        prefix = "o%s:" % self.id
        existing = set(Task.search([("project_id", "=", project.id), ("odone_offer_ref", "=like", prefix + "%")])
                       .mapped("odone_offer_ref"))
        if not project.type_ids:
            project.type_ids = [Command.create({"name": name, "sequence": i, "fold": i == len(self.TASK_STAGES) - 1})
                                for i, name in enumerate(self.TASK_STAGES)]
        users = [Command.set((self.project_manager_id or self.user_id).ids)]
        has_begin = "planned_date_begin" in Task._fields
        milestones = project.milestone_ids.sorted("sequence")
        created = Task.browse()

        def dates(fase):
            begin = start + relativedelta(months=int(fase.get("mes_inicio") or 1) - 1)
            end = start + relativedelta(months=int(fase.get("mes_fin") or 1))
            return begin, end

        def new(ref, vals, begin=None):
            nonlocal created
            if prefix + ref in existing:
                return Task.search([("project_id", "=", project.id), ("odone_offer_ref", "=", prefix + ref)], limit=1)
            vals.update({"project_id": project.id, "odone_offer_ref": prefix + ref, "odone_offer_id": self.id,
                         "partner_id": order.partner_id.id, "user_ids": users})
            if not ref.startswith("mod:"):
                # fases y entregables organizan el trabajo: las horas y la facturación van en las tareas de módulo
                vals.update(allocated_hours=0)
                if "sale_line_id" in Task._fields:
                    vals["sale_line_id"] = False
            if begin and has_begin and vals.get("date_deadline"):
                vals["planned_date_begin"] = fields.Datetime.to_datetime(begin)
            task = Task.create(vals)
            current = {"allocated_hours": task.allocated_hours,
                       "sale_line_id": task.sale_line_id.id if "sale_line_id" in Task._fields else False}
            fixed = {k: vals[k] for k in ("allocated_hours", "sale_line_id") if k in vals and current[k] != (vals[k] or 0)
                     and not (k == "sale_line_id" and not vals[k] and not current[k])}
            if fixed:
                task.write(fixed)  # valores que Odoo recalcula al crear (horas por fechas, línea del proyecto)
            created |= task
            return task

        phase_tasks = []
        for i, fase in enumerate(fases):
            begin, end = dates(fase)
            milestone = milestones[i] if i < len(milestones) else self.env["project.milestone"]
            task = new("fase:%d" % (i + 1), {
                "name": fase.get("nombre") or "Fase %d" % (i + 1), "sequence": i * 100,
                "description": Markup("<p>%s</p>") % (fase.get("descripcion") or ""),
                "milestone_id": milestone.id or False, "date_deadline": fields.Datetime.to_datetime(end),
            }, begin)
            phase_tasks.append((task, milestone, begin, end))
            for k, entregable in enumerate(fase.get("entregables") or []):
                new("fase:%d:ent:%d" % (i + 1, k + 1), {
                    "name": entregable, "parent_id": task.id, "sequence": i * 100 + k + 1,
                    "milestone_id": milestone.id or False, "date_deadline": fields.Datetime.to_datetime(end),
                }, begin)

        lines = order.order_line.filtered(lambda l: l.odone_offer_generated and not l.display_type
                                          and l.product_uom_qty).sorted("sequence")
        rate = version._rates()[1] or 1
        for n, item in enumerate(calc["lines"]):
            concept = item.get("concepto") or "Servicio %d" % (n + 1)
            line = lines[n] if n < len(lines) and (lines[n].name or "").startswith(concept) else \
                lines.filtered(lambda l, c=concept: (l.name or "").startswith(c))[:1]
            idx = self._phase_index(item, fases)
            vals = {"name": concept, "sequence": 10000 + n,
                    "description": Markup("<p>%s</p>") % (item.get("descripcion") or ""),
                    "allocated_hours": float(item.get("horas") or 0) or round((item.get("value") or 0) / rate)}
            if line and "sale_line_id" in Task._fields:
                vals["sale_line_id"] = line.id
            begin = None
            if idx is None and phase_tasks:
                # transversal (gerencia de proyecto, capacitación general): todo el proyecto
                begin, end = phase_tasks[0][2], max(p[3] for p in phase_tasks)
                vals.update(date_deadline=fields.Datetime.to_datetime(end))
            if idx is not None and idx < len(phase_tasks):
                _task, milestone, begin, end = phase_tasks[idx]
                vals.update(milestone_id=milestone.id or False, date_deadline=fields.Datetime.to_datetime(end),
                            sequence=idx * 100 + 50 + n)
            new("mod:%d" % (n + 1), vals, begin)
        return created


class ProjectTask(models.Model):
    _inherit = "project.task"

    odone_offer_id = fields.Many2one("odone.offer", "Oferta con IA", copy=False, index=True)
    odone_offer_ref = fields.Char("Referencia en la oferta", copy=False, index=True,
                                  help="Fase, entregable o módulo de la oferta del que salió la tarea.")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    odone_contract_id = fields.Many2one("odone.contract", "Contrato Od.One", copy=False, index=True, tracking=True)
    odone_contract_role = fields.Selection(ORDER_ROLES, "Tipo en el contrato", copy=False)

    def action_confirm(self):
        res = super().action_confirm()
        for order in self:
            offer = order.odone_offer_id
            if offer and offer.sale_order_id == order and not order.odone_contract_role:
                try:
                    with self.env.cr.savepoint():
                        offer._on_order_confirmed(order)
                except UserError:
                    raise
                except Exception as e:  # noqa: BLE001 - no bloquear la confirmación por el contrato
                    _logger.exception("Contrato de la oferta %s", offer.id)
                    order.message_post(body="No se pudo crear el contrato automáticamente: %s" % e)
            elif order.odone_contract_id and not order.odone_contract_role:
                order.odone_contract_role = "postventa"
        return res
