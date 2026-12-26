# -*- coding: utf-8 -*-

from collections import defaultdict

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare

COST_TYPES = ("insurance", "freight", "tariff", "expense")


class PurchaseImportTransitService(models.AbstractModel):
    """Única puerta de la lógica contable del tránsito: reconocer, liberar y reversar.

    Si una versión futura de Odoo cambia el modelo de valoración, el ajuste se hace aquí.
    """

    _name = "purchase.import.transit.service"
    _description = "Servicio contable de mercancía en tránsito"

    # -------------------------------------------------------------------------
    # Utilidades
    # -------------------------------------------------------------------------

    @api.model
    def _policy_label(self, policy):
        return dict(self.env["purchase.import.type"]._fields["transit_policy"].selection)[policy]

    @api.model
    def _records(self, items):
        """Registros individuales de una lista de recordsets de distintos modelos."""
        if isinstance(items, models.BaseModel):
            items = [items]
        return [record for recordset in items for record in recordset]

    @api.model
    def _log(self, records, rule, policy, origins):
        """Deja en el historial la política, la regla aplicada y los documentos de origen."""
        body = Markup("<p><b>%s</b></p><ul><li>%s: %s</li><li>%s: %s</li></ul>") % (
            _("Mercancía en tránsito"),
            _("Política"), self._policy_label(policy),
            _("Regla"), rule,
        )
        origins = self._records(origins)
        if origins:
            body += Markup("<p>%s %s</p>") % (
                _("Documentos de origen:"),
                Markup(", ").join(o._get_html_link() for o in origins),
            )
        for record in self._records(records):
            if hasattr(record, "message_post"):
                record.message_post(body=body)

    @api.model
    def _warn(self, records, message):
        for record in self._records(records):
            if hasattr(record, "message_post"):
                record.message_post(
                    body=Markup("<p><b>%s</b> %s</p>") % (_("Tránsito:"), message),
                )

    @api.model
    def _create_entry(self, journal, date, ref, partner, line_vals, import_rec):
        move = self.env["account.move"].sudo().create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": date,
            "ref": ref,
            "partner_id": partner.id,
            "transit_import_id": import_rec.id,
            "line_ids": [Command.create(vals) for vals in line_vals],
        })
        try:
            move._post(soft=False)
        except UserError as error:
            raise UserError(_(
                "No se pudo contabilizar el asiento de mercancía en tránsito %(ref)s: %(error)s",
                ref=ref, error=error.args[0],
            )) from error
        return move

    @api.model
    def _qty_to_product_uom(self, qty, uom, product):
        return uom._compute_quantity(qty, product.uom_id) if uom else qty

    # -------------------------------------------------------------------------
    # HU-02 Reconocer la mercancía al publicar la factura
    # -------------------------------------------------------------------------

    @api.model
    def _get_goods_import(self, invoice_line):
        purchase_line = invoice_line.purchase_line_id
        candidates = self.env["purchase.import"]._transit_search_for_purchase_lines(purchase_line)
        candidates = candidates.filtered(lambda i: i._transit_owns_purchase_line(purchase_line))
        preferred = candidates & invoice_line.move_id.imports_ids
        open_imports = candidates.filtered(lambda i: i.state in ("draft", "confirm", "partial"))
        return (preferred or open_imports or candidates)[:1]

    @api.model
    def _previous_invoiced_qty(self, purchase_line, invoice):
        qty = 0.0
        for line in purchase_line.invoice_lines:
            move = line.move_id
            if move == invoice or move.state != "posted":
                continue
            line_qty = self._qty_to_product_uom(line.quantity, line.product_uom_id, line.product_id)
            qty += -line_qty if move.move_type == "in_refund" else line_qty
        return qty

    def recognize_invoices(self, invoices):
        for invoice in invoices.filtered(lambda m: m.move_type == "in_invoice"):
            invoice = invoice.with_company(invoice.company_id)
            self._recognize_goods(invoice)
            self._recognize_costs(invoice)
            self._zf_sync(invoice)

    @api.model
    def _zf_sync(self, moves):
        """La cantidad en Zona Franca toma por defecto lo facturado por el proveedor (HU-08)."""
        lines = self.env["purchase.import.transit.line"].search([("invoice_id", "in", moves.ids)])
        lines |= self.env["purchase.import.transit.release"].search([("refund_id", "in", moves.ids)]).transit_line_id
        lines.import_id._zf_sync_products()

    def _recognize_goods(self, invoice):
        TransitLine = self.env["purchase.import.transit.line"]
        rounding = self.env["decimal.precision"].precision_get("Product Unit")
        currency = invoice.company_currency_id
        consumed = defaultdict(float)  # Cantidad ya evaluada de la misma línea de OC en esta factura
        by_import = defaultdict(list)
        matched = defaultdict(lambda: self.env["purchase.import.transit.release"])

        for line in invoice.invoice_line_ids:
            product = line.product_id
            purchase_line = line.purchase_line_id
            if not purchase_line or not product.is_storable or product.valuation != "real_time":
                continue
            import_rec = self._get_goods_import(line)
            if not import_rec:
                continue
            import_type = import_rec.type_id
            policy = import_type.transit_policy

            # Política 3: la factura debe haber afectado la cuenta de valoración.
            accounts = product.product_tmpl_id.get_product_accounts(
                fiscal_pos=invoice.fiscal_position_id
            )
            if line.account_id != accounts["stock_valuation"]:
                self._warn(invoice, _(
                    "La línea %(line)s se registró en %(account)s y no en la cuenta de "
                    "valoración %(valuation)s; no se reconoce en tránsito.",
                    line=line.name or product.display_name,
                    account=line.account_id.display_name,
                    valuation=accounts["stock_valuation"].display_name or "-",
                ))
                continue

            invoiced_qty = self._qty_to_product_uom(line.quantity, line.product_uom_id, product)
            if float_compare(invoiced_qty, 0.0, precision_digits=rounding) <= 0:
                continue
            received = self._qty_to_product_uom(
                purchase_line.qty_received, purchase_line.product_uom_id, product
            )
            previous = self._previous_invoiced_qty(purchase_line, invoice) + consumed[purchase_line]
            consumed[purchase_line] += invoiced_qty
            received_not_invoiced = max(0.0, received - previous)
            if float_compare(received_not_invoiced, 0.0, precision_digits=rounding) > 0:
                matched[import_rec] |= self._match_received(
                    invoice, line, min(received_not_invoiced, invoiced_qty), invoice.date,
                )
            transit_qty = invoiced_qty - max(0.0, received - previous)
            transit_qty = min(transit_qty, invoiced_qty)
            if float_compare(transit_qty, 0.0, precision_digits=rounding) <= 0:
                continue

            balance = line.balance
            price_unit = balance / invoiced_qty
            if float_compare(transit_qty, invoiced_qty, precision_digits=rounding) == 0:
                amount = balance
            else:
                amount = currency.round(price_unit * transit_qty)
            if currency.is_zero(amount):
                continue

            by_import[import_rec].append({
                "import_id": import_rec.id,
                "import_type_id": import_type.id,
                "company_id": invoice.company_id.id,
                "line_type": "goods",
                "purchase_id": purchase_line.order_id.id,
                "purchase_line_id": purchase_line.id,
                "invoice_id": invoice.id,
                "invoice_line_id": line.id,
                "invoice_date": invoice.invoice_date or invoice.date,
                "date": invoice.date,
                "partner_id": invoice.commercial_partner_id.id,
                "product_id": product.id,
                "product_uom_id": product.uom_id.id,
                "quantity": transit_qty,
                "price_unit": price_unit,
                "amount": amount,
                "policy": policy,
                "transit_account_id": import_type.transit_account_id.id,
                "valuation_account_id": line.account_id.id,
                "journal_id": import_type.transit_journal_id.id,
            })

        for import_rec, releases in matched.items():
            rule = _("La factura cubre mercancía recibida antes: se cancela el tránsito de lo recibido")
            auto = releases.filtered(lambda r: r.transit_line_id.policy == "auto")
            if auto:
                move = self._post_release_entry(
                    import_rec, auto, invoice.date,
                    "TRN/%s/%s/REC" % (import_rec.name, invoice.name), reverse=True,
                )
                self._log(move, rule, "auto", [invoice, import_rec, auto.transit_line_id.picking_id])
            self._log([invoice, import_rec], rule, releases[:1].transit_line_id.policy, invoice)

        for import_rec, vals_list in by_import.items():
            transit_lines = TransitLine.create(vals_list)
            auto_lines = transit_lines.filtered(lambda l: l.policy == "auto")
            rule = _("HU-02: factura publicada, cantidad facturada no recibida a tránsito")
            if auto_lines:
                line_vals = []
                for tl in auto_lines:
                    label = " · ".join([
                        import_rec.name, tl.purchase_id.name, tl.product_id.display_name,
                        "%s %s" % (tl.quantity, tl.product_uom_id.name),
                    ])
                    line_vals += [{
                        "name": label,
                        "account_id": tl.transit_account_id.id,
                        "partner_id": tl.partner_id.id,
                        "product_id": tl.product_id.id,
                        "quantity": tl.quantity,
                        "debit": tl.amount,
                        "credit": 0.0,
                        "transit_line_id": tl.id,
                    }, {
                        "name": "%s – %s" % (tl.product_id.display_name, tl.purchase_id.name),
                        "account_id": tl.valuation_account_id.id,
                        "partner_id": tl.partner_id.id,
                        "product_id": tl.product_id.id,
                        "quantity": tl.quantity,
                        "debit": 0.0,
                        "credit": tl.amount,
                    }]
                move = self._create_entry(
                    auto_lines.journal_id[:1],
                    invoice.date,
                    "TRN/%s/%s" % (import_rec.name, invoice.name),
                    invoice.commercial_partner_id,
                    line_vals,
                    import_rec,
                )
                for tl in auto_lines:
                    tl.write({
                        "move_id": move.id,
                        "move_line_id": move.line_ids.filtered(
                            lambda aml, tl=tl: aml.transit_line_id == tl
                        )[:1].id,
                    })
                self._log(move, rule, "auto", [invoice, import_rec, auto_lines.purchase_id])
                self._log([invoice, import_rec], _("Asiento de tránsito %s", move.name), "auto", move)
            control_lines = transit_lines - auto_lines
            if control_lines:
                self._log([invoice, import_rec], rule, "control", invoice)

    # -------------------------------------------------------------------------
    # HU-07 Gastos de importación en tránsito
    # -------------------------------------------------------------------------

    @api.model
    def _is_transit_cost_line(self, line):
        if not line.is_landed_costs_line:
            return False
        if line.product_id.import_type == "tax":
            # HU-07.2: el IVA solo es costo si el tipo de importación lo marca como no descontable.
            imports = line.move_id.imports_ids or line.move_id.reversed_entry_id.imports_ids
            return bool(imports) and not imports[:1]._import_vat_deductible()
        return line.product_id.import_type in COST_TYPES

    def _cost_line_targets(self, invoice, line, imports):
        """Importaciones que toman el gasto: el específico va a la de su traslado; el común se reparte
        entre las importaciones de la factura según sus unidades."""
        currency = invoice.company_currency_id
        transfer = line.import_zf_transfer_id if line.import_cost_scope == "specific" else False
        if transfer and transfer.import_id in imports:
            return {transfer.import_id: line.balance}
        targets = {}
        allocated = 0.0
        ordered = list(imports)
        covers_all = set(ordered) == set(invoice.imports_ids)
        for index, import_rec in enumerate(ordered):
            if covers_all and index == len(ordered) - 1:
                amount = currency.round(line.balance - allocated)
            else:
                amount = currency.round(line.balance * import_rec._import_cost_share(invoice))
            allocated += amount
            if not currency.is_zero(amount):
                targets[import_rec] = amount
        return targets

    def _recognize_costs(self, invoice):
        imports = invoice.imports_ids.filtered(
            lambda i: i.transit_control and i.state != "cancel"
        )
        if not imports:
            return
        currency = invoice.company_currency_id
        vals_by_import = defaultdict(list)
        for line in invoice.invoice_line_ids.filtered(self._is_transit_cost_line):
            if currency.is_zero(line.balance) or line.balance < 0:
                continue
            for import_rec, amount in self._cost_line_targets(invoice, line, imports).items():
                import_type = import_rec.type_id
                expected_account = import_type._transit_cost_account(line.product_id)
                if expected_account and line.account_id != expected_account:
                    self._warn([invoice, import_rec], _(
                        "El gasto %(line)s se registró en %(account)s y no en la cuenta de gastos "
                        "en tránsito %(expected)s; no se controla en tránsito.",
                        line=line.name or line.product_id.display_name,
                        account=line.account_id.display_name,
                        expected=expected_account.display_name,
                    ))
                    continue
                free_zone = import_rec.arrival_mode == "free_zone"
                vals_by_import[import_rec].append({
                    "import_id": import_rec.id,
                    "import_type_id": import_type.id,
                    "company_id": invoice.company_id.id,
                    "line_type": "cost",
                    "cost_type": line.product_id.import_type,
                    "cost_scope": (line.import_cost_scope or "common") if free_zone else "common",
                    "zf_transfer_id": (
                        line.import_zf_transfer_id.id
                        if free_zone and line.import_cost_scope == "specific" else False
                    ),
                    "invoice_id": invoice.id,
                    "invoice_line_id": line.id,
                    "invoice_date": invoice.invoice_date or invoice.date,
                    "date": invoice.date,
                    "partner_id": invoice.commercial_partner_id.id,
                    "product_id": line.product_id.id,
                    "product_uom_id": line.product_id.uom_id.id,
                    "quantity": 0.0,
                    "price_unit": amount,
                    "amount": amount,
                    "policy": import_type.transit_policy,
                    "transit_account_id": line.account_id.id,
                    "journal_id": import_type.transit_journal_id.id,
                    "move_line_id": line.id,
                })
        today = fields.Date.context_today(self)
        for import_rec, vals_list in vals_by_import.items():
            cost_lines = self.env["purchase.import.transit.line"].create(vals_list)
            rule = _("HU-07: gasto de importación facturado antes de la llegada, pendiente de liberar por recepción")
            if len(invoice.imports_ids) > 1:
                rule = _("%(rule)s. Factura compartida: le corresponden %(amount)s según las unidades de cada "
                         "importación", rule=rule,
                         amount=currency.format(sum(cost_lines.mapped("amount"))))
            self._log([invoice, import_rec], rule, import_rec.type_id.transit_policy, invoice)
            if import_rec.arrival_mode == "free_zone":
                self._zf_release_late_costs(import_rec, cost_lines, today)
                continue
            # Gastos comunes: si ya hay recepciones, se aplica de inmediato la porción de lo recibido.
            done_moves = import_rec._transit_incoming_moves().filtered(lambda m: m.state == "done")
            if done_moves:
                self._release_costs(import_rec, done_moves.picking_id, done_moves, cost_lines, today)

    def release_closed_import(self, import_rec):
        """Importación directa que se cierra: lo que ya no se va a recibir no puede dejar gastos en
        tránsito, el saldo se carga a lo recibido."""
        done_moves = import_rec._transit_incoming_moves().filtered(lambda m: m.state == "done")
        self._release_costs(
            import_rec, done_moves.picking_id, done_moves, import_rec.transit_cost_line_ids,
            fields.Date.context_today(self),
        )

    def _release_costs(self, import_rec, pickings, moves, cost_lines, date):
        """Importación directa: un costo en destino nativo con la porción de los gastos pendientes
        que le toca a lo recibido. La última recepción toma el saldo."""
        currency = import_rec.company_id.currency_id
        cost_lines = cost_lines.filtered(
            lambda l: l.state in ("transit", "partial") and not currency.is_zero(l.amount_pending)
        )
        if not cost_lines or not pickings:
            return
        valuable = moves.filtered(lambda m: m.product_id.cost_method in ("fifo", "average"))
        if not valuable:
            self._warn([import_rec, pickings], _(
                "No hay productos con costo promedio o FIFO en %s; los gastos siguen pendientes.",
                ", ".join(pickings.mapped("name")),
            ))
            return
        ratios = {}
        portions = {}
        for cl in cost_lines:
            tariff = cl.cost_type == "tariff"
            if tariff not in ratios:
                ratios[tariff] = import_rec._transit_receipt_ratio(valuable, tariff=tariff)
            portion = min(cl.amount_pending, currency.round(cl.amount_pending * ratios[tariff]))
            if not currency.is_zero(portion):
                portions[cl] = portion
        if not portions:
            return
        percent = sum(portions.values()) / sum(cost_lines.mapped("amount_pending")) * 100
        landed = self._create_landed_cost(import_rec, pickings, portions, date)
        self.env["purchase.import.transit.release"].create([{
            "transit_line_id": cl.id,
            "release_type": "cost",
            "picking_id": pickings[:1].id,
            "landed_cost_id": landed.id,
            "date": date,
            "amount": portion,
            "move_id": landed.account_move_id.id,
        } for cl, portion in portions.items()])
        rule = _(
            "HU-07: importación directa, se libera el %(pct)s %% de los gastos pendientes según lo recibido",
            pct=round(percent, 2),
        )
        self._log([landed, import_rec], rule, cost_lines[:1].policy, [pickings, cost_lines.invoice_id])

    def _create_landed_cost(self, import_rec, pickings, portions, date):
        """Costo en destino nativo con las porciones de gastos; se valida con la política automática."""
        has_tariff_base = bool(import_rec._transit_tariff_weights())
        cost_split = {}
        for cl in portions:
            if cl.cost_type == "tariff" and has_tariff_base:
                cost_split[cl] = "by_tariff"
            elif cl.cost_type == "tax":
                cost_split[cl] = "by_current_cost_price"  # IVA no descontable: por valor
            else:
                cost_split[cl] = import_rec.cost_type
        if any(cl.cost_type == "tariff" for cl in portions) and not has_tariff_base:
            self._warn(import_rec, _(
                "Ningún producto tiene arancel para %s: el arancel se reparte con el método de "
                "costo de la importación.", import_rec.country_id.name or "-",
            ))
        landed = self.env["stock.landed.cost"].with_company(import_rec.company_id).create({
            "date": date,
            "target_model": "picking",
            "picking_ids": [Command.set(pickings.ids)],
            "import_ids": [Command.link(import_rec.id)],
            "import_is": True,
            "cost_lines": [Command.create({
                "product_id": cl.product_id.id,
                "name": "%s · %s · %s" % (import_rec.name, cl.product_id.display_name, cl.invoice_id.name),
                "account_id": cl.transit_account_id.id,
                "price_unit": portion,
                "split_method": cost_split[cl],
                "partner_id": cl.partner_id.id,
                "transit_line_id": cl.id,
            }) for cl, portion in portions.items()],
        })
        if next(iter(portions)).policy == "auto":
            landed.with_context(skip_tariff_check=True).button_validate()
            self._book_sold_portion(landed, import_rec)
        return landed

    # -------------------------------------------------------------------------
    # Zona Franca: traslados parciales (HU-08, HU-10, HU-11)
    # -------------------------------------------------------------------------

    def release_transfer(self, transfer):
        """Ingreso a bodega: comunes en su porción y el 100 % de los específicos del traslado."""
        import_rec = transfer.import_id
        currency = import_rec.company_id.currency_id
        date = transfer.date_done or fields.Date.context_today(self)
        pending = import_rec.transit_cost_line_ids.filtered(
            lambda l: l.state in ("transit", "partial") and not currency.is_zero(l.amount_pending)
        )
        specific = pending.filtered(lambda l: l.cost_scope == "specific" and l.zf_transfer_id == transfer)
        common = pending.filtered(lambda l: l.cost_scope != "specific")
        portions = {cl: cl.amount_pending for cl in specific}
        ratios = {}
        for cl in common:
            ratio = ratios.setdefault(cl.cost_type == "tariff", import_rec._zf_common_ratio(
                transfer, tariff=cl.cost_type == "tariff"))
            portion = cl.amount_pending if ratio >= 1.0 else min(
                cl.amount_pending, currency.round(cl.amount_pending * ratio))
            if not currency.is_zero(portion):
                portions[cl] = portion
        if not portions:
            return
        ratio = ratios.get(False, ratios.get(True, 0.0))
        rule = _(
            "HU-11: ingreso a bodega de %(transfer)s: específicos al 100 %%; comunes %(pct)s %% del "
            "saldo según la cantidad que seguía en Zona Franca",
            transfer=transfer.name, pct=round(ratio * 100, 2),
        )
        self._zf_landed_cost(transfer, portions, date, rule)

    def _zf_landed_cost(self, transfer, portions, date, rule):
        """Un costo en destino por factura e imputación: gastos de importación y de traslado por separado."""
        import_rec = transfer.import_id
        pickings = transfer.picking_ids.filtered(lambda p: p.state == "done")
        moves = pickings.move_ids.filtered(lambda m: m.state == "done")
        if not moves.filtered(lambda m: m.product_id.cost_method in ("fifo", "average")):
            self._warn([import_rec, transfer], _(
                "No hay productos con costo promedio o FIFO en %s; los gastos siguen pendientes.",
                transfer.name,
            ))
            return
        groups = defaultdict(dict)
        for cost_line, portion in portions.items():
            groups[cost_line.invoice_id, cost_line.cost_scope][cost_line] = portion
        for (invoice, _scope), group in groups.items():
            landed = self._create_landed_cost(import_rec, pickings, group, date)
            self.env["purchase.import.transit.release"].create([{
                "transit_line_id": cl.id,
                "release_type": "cost",
                "picking_id": pickings[:1].id,
                "landed_cost_id": landed.id,
                "zf_transfer_id": transfer.id,
                "date": date,
                "amount": portion,
                "move_id": landed.account_move_id.id,
            } for cl, portion in group.items()])
            lines = self.env["purchase.import.transit.line"].concat(*group)
            self._log([landed, import_rec, transfer], rule, lines[:1].policy, [pickings, invoice])

    def _zf_release_late_costs(self, import_rec, cost_lines, date):
        """Factura que llega con traslados ya en bodega (HU-11).

        La específica se aplica de inmediato a su traslado; la común, a los traslados ya
        ingresados en su proporción, y el resto queda pendiente para los siguientes.
        """
        currency = import_rec.company_id.currency_id
        specific = cost_lines.filtered(lambda l: l.cost_scope == "specific")
        for transfer in specific.zf_transfer_id.filtered(lambda t: t.state == "done"):
            lines = specific.filtered(lambda l: l.zf_transfer_id == transfer)
            self._zf_landed_cost(transfer, {cl: cl.amount_pending for cl in lines}, date, _(
                "HU-11: gasto específico facturado después del ingreso de %s, se aplica al 100 %%",
                transfer.name,
            ))
        common = cost_lines - specific
        done = import_rec.zf_transfer_ids.filtered(lambda t: t.state == "done").sorted(lambda t: (t.date_done, t.id))
        if not common or not done:
            return
        portions_by_transfer = defaultdict(dict)
        for tariff in (False, True):
            lines = common.filtered(lambda l, tariff=tariff: (l.cost_type == "tariff") == tariff)
            if not lines:
                continue
            total = {z.purchase_line_id: z.qty_zf for z in import_rec.zf_product_ids}
            base = import_rec._zf_measure(total, tariff) or import_rec._zf_measure(total)
            use_tariff = tariff and bool(import_rec._zf_measure(total, tariff))
            remaining = dict(total)
            pending = {cl: cl.amount_pending for cl in lines}
            for transfer in done:
                qty = transfer._qty_by_purchase_line()
                for pol, q in qty.items():
                    remaining[pol] = remaining.get(pol, 0.0) - q
                nothing_left = all(
                    float_compare(left, 0.0, precision_rounding=pol.product_id.uom_id.rounding or 0.01) <= 0
                    for pol, left in remaining.items()
                )
                ratio = 1.0 if nothing_left or not base else import_rec._zf_measure(qty, use_tariff) / base
                for cl in lines:
                    portion = pending[cl] if nothing_left else min(pending[cl], currency.round(cl.amount * ratio))
                    if not currency.is_zero(portion):
                        portions_by_transfer[transfer][cl] = portions_by_transfer[transfer].get(cl, 0.0) + portion
                        pending[cl] -= portion
        for transfer, portions in portions_by_transfer.items():
            self._zf_landed_cost(transfer, portions, date, _(
                "HU-11: gasto común facturado con traslados en bodega, se aplica la porción de %s",
                transfer.name,
            ))

    def _book_sold_portion(self, landed, import_rec):
        """Odoo 19 solo capitaliza el costo en destino sobre lo que sigue en existencia.

        La porción de unidades ya consumidas se lleva al gasto del producto para que
        la cuenta de gastos en tránsito quede saldada.
        """
        currency = landed.company_id.currency_id
        diffs = defaultdict(float)
        for adj in landed.valuation_adjustment_lines.filtered("move_id"):
            if not adj.quantity:
                continue
            booked = adj.additional_landed_cost * (adj.move_id.remaining_qty / adj.quantity)
            if adj.move_id.product_id.valuation != "real_time":
                booked = 0.0
            diff = adj.additional_landed_cost - booked
            if currency.is_zero(diff):
                continue
            expense = adj.product_id.product_tmpl_id.get_product_accounts()["expense"]
            diffs[(expense, adj.cost_line_id.account_id, adj.product_id)] += diff
        line_vals = []
        for (expense, credit_account, product), amount in diffs.items():
            amount = currency.round(amount)
            if currency.is_zero(amount):
                continue
            line_vals += [{
                "name": _("%s – costo en destino de unidades ya consumidas", product.display_name),
                "account_id": expense.id,
                "product_id": product.id,
                "debit": amount, "credit": 0.0,
            }, {
                "name": _("%s – costo en destino de unidades ya consumidas", product.display_name),
                "account_id": credit_account.id,
                "product_id": product.id,
                "debit": 0.0, "credit": amount,
            }]
        if line_vals:
            journal = import_rec.type_id.transit_journal_id
            move = self._create_entry(
                journal, landed.date, "TRN/%s/%s" % (import_rec.name, landed.name),
                self.env["res.partner"], line_vals, import_rec,
            )
            self._log(move, _("HU-07: costo en destino aplicado tarde sobre unidades ya consumidas"),
                      "auto", landed)

    # -------------------------------------------------------------------------
    # HU-04 Liberar con las recepciones
    # -------------------------------------------------------------------------

    def release_receipts(self, moves):
        self._release_returns(moves.filtered(
            lambda m: m.state == "done"
            and m.purchase_line_id
            and m.product_id.is_storable
            and m.location_dest_id.usage == "supplier"
            and m.location_id.usage != "supplier"
        ))
        moves = moves.filtered(
            lambda m: m.state == "done"
            and m.purchase_line_id
            and m.product_id.is_storable
            and m.location_id.usage == "supplier"
            and m.location_dest_id.usage != "supplier"
        )
        if not moves:
            return
        for picking in moves.picking_id:
            picking_moves = moves.filtered(lambda m: m.picking_id == picking)
            self._release_goods(picking, picking_moves)
        # Los gastos van después y juntos: varias recepciones validadas a la vez se reparten entre sí.
        self._release_receipt_costs(moves)

    def _release_returns(self, moves):
        """Devolución al proveedor de mercancía recibida y aún no facturada."""
        Release = self.env["purchase.import.transit.release"]
        rounding = self.env["decimal.precision"].precision_get("Product Unit")
        for picking in moves.picking_id:
            date = fields.Date.context_today(self, picking.date_done or fields.Datetime.now())
            by_import = defaultdict(lambda: Release)
            for move in moves.filtered(lambda m: m.picking_id == picking):
                qty = self._qty_to_product_uom(move.quantity, move.product_uom, move.product_id)
                received = self.env["purchase.import.transit.line"].search([
                    ("purchase_line_id", "=", move.purchase_line_id.id),
                    ("line_type", "=", "received"),
                    ("state", "in", ("transit", "partial")),
                ], order="invoice_date desc, id desc")
                for tl in received:
                    if float_compare(qty, 0.0, precision_digits=rounding) <= 0:
                        break
                    take = min(qty, tl.qty_pending)
                    if float_compare(take, tl.qty_pending, precision_digits=rounding) == 0:
                        amount = tl.amount_pending
                    else:
                        amount = tl.company_currency_id.round(take * tl.price_unit)
                    by_import[tl.import_id] |= Release.create({
                        "transit_line_id": tl.id,
                        "release_type": "return",
                        "picking_id": picking.id,
                        "stock_move_id": move.id,
                        "date": date,
                        "quantity": take,
                        "amount": amount,
                    })
                    qty -= take
            for import_rec, releases in by_import.items():
                rule = _("Devolución al proveedor de mercancía recibida sin factura")
                auto = releases.filtered(lambda r: r.transit_line_id.policy == "auto")
                if auto:
                    move = self._post_release_entry(
                        import_rec, auto, date, "TRN/%s/%s" % (import_rec.name, picking.name), reverse=True,
                    )
                    self._log(move, rule, "auto", [picking, import_rec])

    def _release_goods(self, picking, moves):
        TransitLine = self.env["purchase.import.transit.line"]
        Release = self.env["purchase.import.transit.release"]
        rounding = self.env["decimal.precision"].precision_get("Product Unit")
        date = fields.Date.context_today(self, picking.date_done or fields.Datetime.now())
        releases_by_import = defaultdict(lambda: Release)
        received_by_import = defaultdict(lambda: TransitLine)

        for move in moves:
            lines = TransitLine.search([
                ("purchase_line_id", "=", move.purchase_line_id.id),
                ("line_type", "=", "goods"),
                ("state", "in", ("transit", "partial")),
            ], order="invoice_date, id")
            qty = self._qty_to_product_uom(move.quantity, move.product_uom, move.product_id)
            # Política 4: si Odoo creó un asiento de valoración en la recepción no se libera.
            if move.account_move_id and lines.filtered(lambda l: l.policy == "auto"):
                self._warn([picking, lines.import_id], _(
                    "La recepción %(picking)s generó el asiento de valoración nativo %(move)s; "
                    "no se libera el tránsito de %(product)s para no duplicar el inventario.",
                    picking=picking.name, move=move.account_move_id.name,
                    product=move.product_id.display_name,
                ))
                lines = lines.filtered(lambda l: l.policy != "auto")
            for tl in lines:
                if float_compare(qty, 0.0, precision_digits=rounding) <= 0:
                    break
                take = min(qty, tl.qty_pending)
                if float_compare(take, 0.0, precision_digits=rounding) <= 0:
                    continue
                if float_compare(take, tl.qty_pending, precision_digits=rounding) == 0:
                    amount = tl.amount_pending
                else:
                    amount = tl.company_currency_id.round(take * tl.price_unit)
                release = Release.create({
                    "transit_line_id": tl.id,
                    "release_type": "receipt",
                    "picking_id": picking.id,
                    "stock_move_id": move.id,
                    "zf_transfer_id": self.env.context.get("zf_transfer_ingress", False),
                    "date": date,
                    "quantity": take,
                    "amount": amount,
                })
                releases_by_import[tl.import_id] |= release
                qty -= take
            if float_compare(qty, 0.0, precision_digits=rounding) > 0:
                received = self._create_received_line(picking, move, qty, date)
                if received:
                    received_by_import[received.import_id] |= received

        for import_rec, received in received_by_import.items():
            self._post_received_entry(import_rec, picking, received, date)

        for import_rec, releases in releases_by_import.items():
            auto = releases.filtered(lambda r: r.transit_line_id.policy == "auto")
            rule = _("HU-04: recepción validada, se libera lo recibido al valor unitario histórico (FIFO)")
            if auto:
                move = self._post_release_entry(
                    import_rec, auto, date, "TRN/%s/%s" % (import_rec.name, picking.name),
                )
                self._log(move, rule, "auto", [picking, import_rec, auto.transit_line_id.invoice_id])
            if releases - auto:
                self._log(import_rec, rule, "control", picking)

    def _create_received_line(self, picking, move, qty, date):
        """Mercancía recibida antes de su factura: se registra para llevarla a tránsito."""
        purchase_line = move.purchase_line_id
        imports = self.env["purchase.import"]._transit_search_for_purchase_lines(purchase_line)
        imports = imports.filtered(lambda i: i._transit_owns_purchase_line(purchase_line))
        import_rec = (imports.filtered(lambda i: i.state in ("draft", "confirm", "partial")) or imports)[:1]
        if not import_rec:
            return self.env["purchase.import.transit.line"]
        if move.account_move_id:
            # Odoo ya valoró la recepción: no se duplica el inventario.
            return self.env["purchase.import.transit.line"]
        product = move.product_id
        currency = import_rec.company_id.currency_id
        move_qty = self._qty_to_product_uom(move.quantity, move.product_uom, product)
        if move.value and move_qty:
            price_unit = move.value / move_qty
        else:
            price = purchase_line.price_unit_product_uom * (1 - (purchase_line.discount or 0.0) / 100.0)
            price_unit = purchase_line.currency_id._convert(
                price, currency, import_rec.company_id, date,
            )
        amount = currency.round(price_unit * qty)
        if currency.is_zero(amount):
            return self.env["purchase.import.transit.line"]
        import_type = import_rec.type_id
        accounts = product.product_tmpl_id.get_product_accounts()
        return self.env["purchase.import.transit.line"].create({
            "import_id": import_rec.id,
            "import_type_id": import_type.id,
            "company_id": import_rec.company_id.id,
            "line_type": "received",
            "purchase_id": purchase_line.order_id.id,
            "purchase_line_id": purchase_line.id,
            "picking_id": picking.id,
            "stock_move_id": move.id,
            "invoice_date": date,
            "date": date,
            "partner_id": purchase_line.order_id.partner_id.commercial_partner_id.id,
            "product_id": product.id,
            "product_uom_id": product.uom_id.id,
            "quantity": qty,
            "price_unit": price_unit,
            "amount": amount,
            "policy": import_type.transit_policy,
            "transit_account_id": import_type.transit_account_id.id,
            "valuation_account_id": accounts["stock_valuation"].id,
            "journal_id": import_type.transit_journal_id.id,
        })

    def _post_received_entry(self, import_rec, picking, received, date):
        """Db cuenta de valoración / Cr tránsito por lo recibido sin factura."""
        rule = _("Mercancía recibida antes de su factura: se lleva a inventario contra tránsito "
                 "hasta que llegue la factura")
        auto = received.filtered(lambda l: l.policy == "auto")
        if auto:
            line_vals = []
            for tl in auto:
                line_vals += [{
                    "name": "%s – %s · %s × %s" % (
                        tl.product_id.display_name, tl.purchase_id.name, tl.quantity,
                        tl.company_currency_id.format(tl.price_unit),
                    ),
                    "account_id": tl.valuation_account_id.id,
                    "partner_id": tl.partner_id.id,
                    "product_id": tl.product_id.id,
                    "quantity": tl.quantity,
                    "debit": tl.amount,
                    "credit": 0.0,
                }, {
                    "name": " · ".join([import_rec.name, tl.purchase_id.name, tl.product_id.display_name,
                                        _("recibido sin factura")]),
                    "account_id": tl.transit_account_id.id,
                    "partner_id": tl.partner_id.id,
                    "product_id": tl.product_id.id,
                    "quantity": tl.quantity,
                    "debit": 0.0,
                    "credit": tl.amount,
                    "transit_line_id": tl.id,
                }]
            move = self._create_entry(
                auto.journal_id[:1], date, "TRN/%s/%s" % (import_rec.name, picking.name),
                auto.partner_id[:1], line_vals, import_rec,
            )
            for tl in auto:
                tl.write({
                    "move_id": move.id,
                    "move_line_id": move.line_ids.filtered(lambda aml, tl=tl: aml.transit_line_id == tl)[:1].id,
                })
            self._log(move, rule, "auto", [picking, import_rec])
        if received - auto:
            self._log(import_rec, rule, "control", picking)

    def _match_received(self, invoice, line, qty, date):
        """La factura cubre mercancía ya recibida: se consumen sus líneas «Recibido sin factura»."""
        Release = self.env["purchase.import.transit.release"]
        rounding = self.env["decimal.precision"].precision_get("Product Unit")
        received = self.env["purchase.import.transit.line"].search([
            ("purchase_line_id", "=", line.purchase_line_id.id),
            ("line_type", "=", "received"),
            ("state", "in", ("transit", "partial")),
        ], order="invoice_date, id")
        releases = Release
        for tl in received:
            if float_compare(qty, 0.0, precision_digits=rounding) <= 0:
                break
            take = min(qty, tl.qty_pending)
            if float_compare(take, tl.qty_pending, precision_digits=rounding) == 0:
                amount = tl.amount_pending
            else:
                amount = tl.company_currency_id.round(take * tl.price_unit)
            releases |= Release.create({
                "transit_line_id": tl.id,
                "release_type": "invoice",
                "invoice_id": invoice.id,
                "date": date,
                "quantity": take,
                "amount": amount,
            })
            qty -= take
        return releases

    def _post_release_entry(self, import_rec, releases, date, ref, reverse=False):
        """Db cuenta de valoración (por línea de OC) / Cr tránsito (por línea de tránsito) y concilia.

        Con ``reverse`` se invierte: Db tránsito / Cr valoración (mercancía recibida antes
        de su factura que se cruza con la factura o se devuelve).
        """
        debit_by_key = defaultdict(float)
        line_vals = []
        for rel in releases:
            tl = rel.transit_line_id
            key = (tl.valuation_account_id, tl.purchase_line_id, tl.product_id, tl.partner_id)
            debit_by_key[key] += rel.amount
            line_vals.append({
                "name": " · ".join([import_rec.name, tl.purchase_id.name or "", tl.product_id.display_name]),
                "account_id": tl.transit_account_id.id,
                "partner_id": tl.partner_id.id,
                "product_id": tl.product_id.id,
                "quantity": rel.quantity,
                "debit": 0.0,
                "credit": rel.amount,
                "transit_line_id": tl.id,
            })
        debit_vals = []
        for (account, purchase_line, product, partner), amount in debit_by_key.items():
            qty = sum(releases.filtered(
                lambda r: r.transit_line_id.purchase_line_id == purchase_line
                and r.transit_line_id.product_id == product
            ).mapped("quantity"))
            price = amount / qty if qty else amount
            debit_vals.append({
                "name": "%s – %s · %s × %s" % (
                    product.display_name, purchase_line.order_id.name or "", qty,
                    import_rec.company_id.currency_id.format(price),
                ),
                "account_id": account.id,
                "partner_id": partner.id,
                "product_id": product.id,
                "quantity": qty,
                "debit": amount,
                "credit": 0.0,
            })
        all_vals = debit_vals + line_vals
        if reverse:
            for vals in all_vals:
                vals["debit"], vals["credit"] = vals["credit"], vals["debit"]
        lines = releases.transit_line_id
        move = self._create_entry(
            lines.journal_id[:1], date, ref, lines.partner_id[:1], all_vals, import_rec,
        )
        releases.write({"move_id": move.id})
        for tl in lines:
            counterpart = move.line_ids.filtered(lambda aml, tl=tl: aml.transit_line_id == tl)
            if tl.move_line_id and tl.move_line_id.account_id.reconcile:
                (counterpart | tl.move_line_id).filtered(lambda aml: not aml.reconciled).reconcile()
        return move

    def _release_receipt_costs(self, moves):
        imports = self.env["purchase.import"]._transit_search_for_purchase_lines(
            moves.purchase_line_id
        )
        date = fields.Date.context_today(self, moves.picking_id[:1].date_done or fields.Datetime.now())
        for import_rec in imports:
            if import_rec.arrival_mode == "free_zone":
                continue  # En Zona Franca los gastos se liberan con el ingreso del traslado.
            import_moves = moves.filtered(lambda m: import_rec._transit_owns_purchase_line(m.purchase_line_id))
            cost_lines = import_rec.transit_cost_line_ids
            if import_moves and cost_lines:
                self._release_costs(import_rec, import_moves.picking_id, import_moves, cost_lines, date)

    # -------------------------------------------------------------------------
    # HU-05 Anulaciones y notas crédito
    # -------------------------------------------------------------------------

    @api.model
    def _void_entry(self, move):
        """Anula un asiento de tránsito: queda Cancelado, sin asiento de reversión.

        Si no se puede cancelar (periodo bloqueado o diario con bloqueo de asientos), se reversa.
        """
        try:
            with self.env.cr.savepoint():
                move.button_draft()
                move.button_cancel()
            return self.env["account.move"]
        except (UserError, ValidationError):
            return move._reverse_moves(
                [{"date": move.date, "ref": _("Reversión de %s", move.ref)}], cancel=True,
            )

    def cancel_invoices(self, invoices):
        """Factura a borrador o cancelada: se anula el tránsito si no tiene liberaciones."""
        TransitLine = self.env["purchase.import.transit.line"]
        for invoice in invoices:
            matched = self.env["purchase.import.transit.release"].search([
                ("invoice_id", "=", invoice.id), ("release_type", "=", "invoice"),
            ])
            for move in matched.move_id.filtered(lambda m: m.state == "posted"):
                self._void_entry(move)
            if matched:
                matched.unlink()
                self._warn(invoice, _("La mercancía recibida antes de esta factura vuelve a quedar sin factura."))
            lines = TransitLine.search([("invoice_id", "=", invoice.id), ("state", "!=", "cancel")])
            if not lines:
                continue
            if lines.release_ids:
                raise UserError(_(
                    "La factura %(invoice)s tiene mercancía o gastos en tránsito ya liberados "
                    "(%(docs)s). No se puede pasar a borrador ni cancelar: registre una nota crédito.",
                    invoice=invoice.name,
                    docs=", ".join(lines.release_ids.mapped(
                        lambda r: r.picking_id.name or r.refund_id.name or r.landed_cost_id.name or ""
                    )),
                ))
            today = fields.Date.context_today(self)
            for move in lines.move_id.filtered(lambda m: m.state == "posted"):
                reverse = self._void_entry(move)
                self._log(reverse or move, _("HU-05: factura %s pasada a borrador o cancelada", invoice.name),
                          "auto", [invoice, move])
            lines.write({"cancelled": True, "cancel_date": today})
            lines.import_id._zf_sync_products()
            self._log([invoice, lines.import_id], _("HU-05: líneas de tránsito anuladas"),
                      lines[:1].policy, invoice)

    def apply_refunds(self, refunds):
        """Nota crédito: reversa el tránsito por lo acreditado, primero sobre lo pendiente."""
        TransitLine = self.env["purchase.import.transit.line"]
        Release = self.env["purchase.import.transit.release"]
        rounding = self.env["decimal.precision"].precision_get("Product Unit")
        for refund in refunds.filtered(lambda m: m.move_type == "in_refund"):
            refund = refund.with_company(refund.company_id)
            releases_by_import = defaultdict(lambda: Release)
            for line in refund.invoice_line_ids:
                currency = refund.company_currency_id
                if line.purchase_line_id and line.product_id.is_storable:
                    domain = [
                        ("purchase_line_id", "=", line.purchase_line_id.id),
                        ("line_type", "=", "goods"),
                    ]
                    remaining = self._qty_to_product_uom(line.quantity, line.product_uom_id, line.product_id)
                elif self._is_transit_cost_line(line):
                    domain = [
                        ("product_id", "=", line.product_id.id),
                        ("line_type", "=", "cost"),
                        ("import_id", "in", refund.imports_ids.ids
                            or refund.reversed_entry_id.imports_ids.ids),
                    ]
                    remaining = abs(line.balance)
                else:
                    continue
                lines = TransitLine.search(domain + [("state", "in", ("transit", "partial"))],
                                           order="invoice_date, id")
                # Primero las líneas de la factura que se acredita.
                origin = refund.reversed_entry_id
                lines = lines.filtered(lambda l: l.invoice_id == origin) | lines.filtered(
                    lambda l: l.invoice_id != origin)
                for tl in lines:
                    if tl.line_type == "goods":
                        if float_compare(remaining, 0.0, precision_digits=rounding) <= 0:
                            break
                        take = min(remaining, tl.qty_pending)
                        if float_compare(take, tl.qty_pending, precision_digits=rounding) == 0:
                            amount = tl.amount_pending
                        else:
                            amount = currency.round(take * tl.price_unit)
                        vals = {"quantity": take, "amount": amount}
                    else:
                        if currency.is_zero(remaining) or remaining < 0:
                            break
                        take = min(remaining, tl.amount_pending)
                        vals = {"quantity": 0.0, "amount": take}
                    releases_by_import[tl.import_id] |= Release.create(dict(
                        vals,
                        transit_line_id=tl.id,
                        release_type="refund",
                        refund_id=refund.id,
                        date=refund.date,
                    ))
                    remaining -= take
            self._zf_sync(refund)
            for import_rec, releases in releases_by_import.items():
                rule = _("HU-05: nota crédito, se reversa el tránsito pendiente por lo acreditado")
                # Los gastos ya se reversan en la nota crédito nativa (Cr 146510); solo la
                # mercancía necesita reclasificar 1435 contra 1465.
                auto = releases.filtered(
                    lambda r: r.transit_line_id.policy == "auto" and r.line_type == "goods"
                )
                if auto:
                    move = self._post_release_entry(
                        import_rec, auto, refund.date, "TRN/%s/%s" % (import_rec.name, refund.name),
                    )
                    self._log(move, rule, "auto", [refund, import_rec])
                self._log([refund, import_rec], rule, releases[:1].transit_line_id.policy, refund)

    def cancel_refunds(self, refunds):
        Release = self.env["purchase.import.transit.release"]
        for refund in refunds:
            releases = Release.search([("refund_id", "=", refund.id)])
            if not releases:
                continue
            for move in releases.move_id.filtered(lambda m: m.state == "posted"):
                self._void_entry(move)
            releases.unlink()
            self._warn(refund, _("Se reconstituyó el tránsito acreditado por esta nota crédito."))
