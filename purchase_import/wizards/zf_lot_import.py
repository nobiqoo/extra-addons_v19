# -*- coding: utf-8 -*-

import base64
import io
from collections import defaultdict

import xlsxwriter

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

HEADERS = ("Traslado", "Orden de compra", "Referencia", "Producto", "Lote / Serie", "Cantidad",
           "Comentario de trazabilidad", "DIM")


class ImportZfTransferLotImport(models.TransientModel):
    """HU-13: importar números de serie o lote de un traslado parcial (archivo o filas pegadas)."""

    _name = "import.zf.transfer.lot.import"
    _inherit = ["purchase.import.lot.file"]
    _description = "Importar números de serie o lote del traslado parcial"

    transfer_id = fields.Many2one(comodel_name="import.zf.transfer", required=True, ondelete="cascade")
    import_file = fields.Binary(string="Archivo")
    import_file_name = fields.Char(string="Nombre del archivo")
    lot_text = fields.Text(
        string="O pegue las filas",
        help="Columnas copiadas de la plantilla: Traslado, Orden de compra, Referencia, Producto, "
        "Lote / Serie, Cantidad, Comentario de trazabilidad, DIM.",
    )
    keep_lines = fields.Boolean(
        string="Conservar líneas actuales",
        help="Agrega los lotes a los ya cargados en vez de reemplazar los de los productos del archivo.",
    )
    adjust_quantity = fields.Boolean(
        string="Ajustar la cantidad del traslado a lo cargado",
        default=True,
        help="Si los lotes de un producto suman menos que la cantidad del traslado, la cantidad del "
        "traslado se reduce a lo cargado y la diferencia sigue en Zona Franca.",
    )
    line_ids = fields.One2many(
        comodel_name="import.zf.transfer.lot.import.line", inverse_name="wizard_id", string="Vista previa",
    )
    summary_ids = fields.One2many(
        comodel_name="import.zf.transfer.lot.import.summary", inverse_name="wizard_id", string="Control por producto",
    )
    valid_count = fields.Integer(readonly=True)
    error_count = fields.Integer(readonly=True)
    less_count = fields.Integer(readonly=True)
    more_count = fields.Integer(readonly=True)
    previewed = fields.Boolean(readonly=True)
    template_file = fields.Binary(readonly=True)
    template_file_name = fields.Char(readonly=True)

    @api.onchange("import_file", "lot_text", "keep_lines")
    def _onchange_import_data(self):
        self.update({
            "previewed": False, "line_ids": [Command.clear()], "summary_ids": [Command.clear()],
            "valid_count": 0, "error_count": 0, "less_count": 0, "more_count": 0,
        })

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "name": _("Importar números de serie o lote – %s", self.transfer_id.name),
        }

    def _lot_lines(self):
        return self.transfer_id.line_ids.filtered(lambda l: l.product_id.tracking != "none")

    def action_download_template(self):
        self.ensure_one()
        lines = self._lot_lines()
        if not lines:
            raise UserError(_("Ningún producto del traslado maneja lotes o números de serie."))
        transfer = self.transfer_id
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet(_("Lotes"))
        header = workbook.add_format({"bold": True, "bg_color": "#714B67", "font_color": "#FFFFFF"})
        text = workbook.add_format({"num_format": "@"})
        for col, title in enumerate(HEADERS):
            sheet.write(0, col, title, header)
        row = 0
        for line in lines:
            # Si la importación ya tiene lotes cargados, la plantilla los trae: se dejan los que van.
            lot_rows = transfer._available_receipt_rows(line) or [{}]
            for lot_row in lot_rows:
                row += 1
                sheet.write_string(row, 0, transfer.name, text)
                sheet.write_string(row, 1, line.purchase_id.name or "", text)
                sheet.write_string(row, 2, line.product_id.default_code or "", text)
                sheet.write_string(row, 3, _("%(product)s (trasladar %(qty)s %(uom)s)", product=line.product_id.name,
                                             qty=line.quantity, uom=line.product_uom_id.name))
                sheet.write_string(row, 4, lot_row.get("lot_name", ""), text)
                if lot_row:
                    sheet.write_number(row, 5, lot_row["quantity"])
                sheet.write_string(row, 6, lot_row.get("comment", ""))
                sheet.write_string(row, 7, lot_row.get("dim") or transfer.declaration_number or "", text)
        for col, width in enumerate((18, 14, 14, 45, 22, 12, 40, 18)):
            sheet.set_column(col, col, width, text if col in (0, 1, 2, 4, 7) else None)
        sheet.freeze_panes(1, 0)
        workbook.close()
        self.write({
            "template_file": base64.b64encode(output.getvalue()),
            "template_file_name": "lotes_%s.xlsx" % transfer.name.replace("/", "_"),
        })
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/template_file/{self.template_file_name}?download=true",
            "target": "download",
        }

    def action_preview(self):
        self.ensure_one()
        self._run_import(apply=False)
        return self._reopen()

    def action_import(self):
        self.ensure_one()
        result = self._run_import(apply=False)
        if not result["valid"]:
            raise UserError(_("No hay filas válidas para cargar."))
        if self.more_count:
            raise UserError(_(
                "Los lotes de algún producto suman más que la cantidad del traslado. Corrija el archivo: "
                "no se puede aplicar el cargue."
            ))
        self._apply_rows(result["valid"], result["summary"])
        message = _("%s lotes cargados.", len(result["valid"]))
        if self.error_count:
            message = _("%(valid)s lotes cargados, %(errors)s filas rechazadas.",
                        valid=len(result["valid"]), errors=self.error_count)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": message,
                "type": "warning" if self.error_count or self.less_count else "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    # ------------------------------------------------------------------ lectura y validación

    def _run_import(self, apply):
        if self.transfer_id.state not in ("draft", "nationalized"):
            raise UserError(_("Los lotes y series se cargan con el traslado en borrador o nacionalizado."))
        if not self.import_file and not (self.lot_text or "").strip():
            raise UserError(_("Suba un archivo o pegue las filas de los lotes."))
        rows = self._read_rows()
        if rows and self._is_header(rows[0][1]):
            rows = rows[1:]
        result = self._validate_rows(rows)
        self._write_preview(result)
        return result

    def _is_header(self, cells):
        first = (cells[0] if cells else "").strip().lower()
        quantity = cells[5].strip() if len(cells) > 5 else ""
        return any(k in first for k in ("traslado", "transfer")) and \
            self._parse_quantity(quantity) is None

    def _find_line(self, order, code):
        lines = self.transfer_id.line_ids
        code = code.strip().upper()
        matches = lines.filtered(lambda l: (l.product_id.default_code or "").strip().upper() == code)
        if order:
            matches = matches.filtered(lambda l: (l.purchase_id.name or "").strip().upper() == order.strip().upper())
        return matches if len(matches) == 1 else matches[:0]

    def _validate_rows(self, rows):
        transfer = self.transfer_id
        valid, errors = [], []
        seen = defaultdict(set)
        for row_number, cells in rows:
            cells = [str(c) for c in cells] + [""] * max(0, 8 - len(cells))
            vals = {
                "row": row_number, "transfer": cells[0].strip(), "order": cells[1].strip(),
                "code": cells[2].strip(), "lot_name": cells[4].strip(), "quantity_text": cells[5].strip(),
                "comment": cells[6].strip(), "dim": cells[7].strip(),
            }

            def reject(reason, vals=vals):
                errors.append(dict(vals, reason=reason))

            if vals["transfer"] and vals["transfer"].upper() != transfer.name.upper():
                reject(_("La fila es del traslado %s, no de este.", vals["transfer"]))
                continue
            if not vals["code"]:
                reject(_("Falta la referencia del producto."))
                continue
            line = self._find_line(vals["order"], vals["code"])
            if not line:
                reject(_("El producto %(code)s%(order)s no está en el traslado.", code=vals["code"],
                         order=(" / %s" % vals["order"]) if vals["order"] else ""))
                continue
            vals["line"] = line
            product = line.product_id
            uom = line.product_uom_id
            if product.tracking == "none":
                reject(_("El producto no maneja lotes ni números de serie."))
                continue
            if not vals["lot_name"]:
                reject(_("Falta el lote o número de serie."))
                continue
            qty_text = vals["quantity_text"] or ("1" if product.tracking == "serial" else "")
            quantity = self._parse_quantity(qty_text)
            if quantity is None:
                reject(_("La cantidad no es un número válido."))
                continue
            if uom.compare(quantity, 0) <= 0:
                reject(_("La cantidad debe ser mayor que cero."))
                continue
            if abs(uom.round(quantity) - quantity) > 1e-9:
                reject(_("La cantidad tiene más decimales de los que permite la unidad de medida."))
                continue
            if product.tracking == "serial" and uom.compare(quantity, 1) != 0:
                reject(_("La cantidad de un número de serie debe ser 1."))
                continue
            if vals["lot_name"] in seen[product]:
                reject(_("Lote repetido para el mismo producto en el archivo."))
                continue
            seen[product].add(vals["lot_name"])
            vals["quantity"] = quantity
            valid.append(vals)

        valid = self._check_existing_lots(valid, errors)
        summary = self._summary(valid)
        return {"valid": valid, "errors": errors, "summary": summary}

    def _check_existing_lots(self, valid, errors):
        """Un lote no se repite en el traslado, en otro traslado abierto ni con existencias en bodega."""
        transfer = self.transfer_id
        kept = transfer.lot_ids if self.keep_lines else transfer.lot_ids.filtered(
            lambda l: l.line_id not in {v["line"] for v in valid})
        others = self.env["import.zf.transfer.lot"].search([
            ("transfer_id", "!=", transfer.id),
            ("transfer_id.state", "in", ("draft", "nationalized")),
            ("product_id", "in", [v["line"].product_id.id for v in valid]),
            ("lot_name", "in", [v["lot_name"] for v in valid]),
        ])
        Quant = self.env["stock.quant"]
        accepted = []
        for vals in valid:
            product = vals["line"].product_id
            reason = False
            if kept.filtered(lambda l, vals=vals: l.product_id == product and l.lot_name == vals["lot_name"]):
                reason = _("El lote ya está cargado en este traslado.")
            elif others.filtered(lambda l, vals=vals: l.product_id == product and l.lot_name == vals["lot_name"]):
                other = others.filtered(lambda l, vals=vals: l.product_id == product and l.lot_name == vals["lot_name"])
                reason = _("El lote ya está en el traslado %s.", other[:1].transfer_id.name)
            else:
                quants = Quant.search([
                    ("product_id", "=", product.id),
                    ("lot_id.name", "=", vals["lot_name"]),
                    ("location_id.usage", "=", "internal"),
                    ("quantity", ">", 0),
                ], limit=1)
                if quants:
                    reason = _("El lote ya existe con existencias en %s.", quants.location_id.display_name)
            if reason:
                errors.append(dict(vals, reason=reason))
            else:
                accepted.append(vals)
        return accepted

    def _summary(self, valid):
        """Suma por producto frente a la cantidad del traslado."""
        transfer = self.transfer_id
        new_by_line = defaultdict(list)
        for vals in valid:
            new_by_line[vals["line"]].append(vals)
        summary = []
        for line in self._lot_lines():
            new_rows = new_by_line.get(line, [])
            if new_rows and not self.keep_lines:
                current = 0.0
                current_count = 0
            else:
                current = line.qty_lots
                current_count = line.roll_count
            loaded = current + sum(v["quantity"] for v in new_rows)
            compare = float_compare(loaded, line.quantity, precision_rounding=line.product_uom_id.rounding or 0.01)
            summary.append({
                "line": line,
                "qty_loaded": loaded,
                "roll_count": current_count + len(new_rows),
                "status": "ok" if compare == 0 else ("less" if compare < 0 else "more"),
            })
        return summary

    def _write_preview(self, result):
        commands = [Command.clear()]
        for vals in result["valid"]:
            commands.append(Command.create({
                "row": vals["row"], "purchase_name": vals["line"].purchase_id.name,
                "code": vals["code"], "product_id": vals["line"].product_id.id, "lot_name": vals["lot_name"],
                "quantity": vals["quantity_text"], "comment": vals["comment"],
                "dim": vals["dim"] or self.transfer_id.declaration_number, "status": "valid",
            }))
        for vals in sorted(result["errors"], key=lambda e: e["row"]):
            commands.append(Command.create({
                "row": vals["row"], "purchase_name": vals.get("order"), "code": vals.get("code"),
                "product_id": vals["line"].product_id.id if vals.get("line") else False,
                "lot_name": vals.get("lot_name"), "quantity": vals.get("quantity_text"),
                "comment": vals.get("comment"), "dim": vals.get("dim"), "status": "error",
                "reason": vals["reason"],
            }))
        summary = [Command.clear()] + [Command.create({
            "transfer_line_id": s["line"].id,
            "qty_transfer": s["line"].quantity,
            "qty_loaded": s["qty_loaded"],
            "roll_count": s["roll_count"],
            "status": s["status"],
        }) for s in result["summary"]]
        self.write({
            "line_ids": commands,
            "summary_ids": summary,
            "valid_count": len(result["valid"]),
            "error_count": len(result["errors"]),
            "less_count": len([s for s in result["summary"] if s["status"] == "less"]),
            "more_count": len([s for s in result["summary"] if s["status"] == "more"]),
            "previewed": True,
        })

    def _apply_rows(self, valid, summary):
        Lot = self.env["import.zf.transfer.lot"]
        lines = {vals["line"] for vals in valid}
        if not self.keep_lines:
            self.transfer_id.lot_ids.filtered(lambda l: l.line_id in lines).unlink()
        Lot.create([{
            "line_id": vals["line"].id,
            "lot_name": vals["lot_name"],
            "quantity": vals["quantity"],
            "comment": vals["comment"] or False,
            "dim": vals["dim"] or self.transfer_id.declaration_number or False,
        } for vals in valid])
        if self.adjust_quantity:
            for item in summary:
                if item["status"] == "less":
                    item["line"].quantity = item["qty_loaded"]
        self.transfer_id.message_post(body=_(
            "Lotes y series cargados: %(rolls)s filas (%(mode)s).",
            rolls=len(valid), mode=_("conservando los actuales") if self.keep_lines else _("reemplazando los del archivo"),
        ))


class ImportZfTransferLotImportLine(models.TransientModel):
    _name = "import.zf.transfer.lot.import.line"
    _description = "Vista previa del cargue de lotes"
    _order = "status desc, row"

    wizard_id = fields.Many2one(comodel_name="import.zf.transfer.lot.import", required=True, ondelete="cascade")
    row = fields.Integer(string="Fila")
    purchase_name = fields.Char(string="Orden de compra")
    code = fields.Char(string="Referencia")
    product_id = fields.Many2one(comodel_name="product.product", string="Producto")
    lot_name = fields.Char(string="Lote / Serie")
    quantity = fields.Char(string="Cantidad")
    comment = fields.Char(string="Comentario")
    dim = fields.Char(string="DIM")
    status = fields.Selection(selection=[("valid", "Correcto"), ("error", "Rechazado")], string="Estado")
    reason = fields.Char(string="Motivo")


class ImportZfTransferLotImportSummary(models.TransientModel):
    _name = "import.zf.transfer.lot.import.summary"
    _description = "Control por producto del cargue de lotes"

    wizard_id = fields.Many2one(comodel_name="import.zf.transfer.lot.import", required=True, ondelete="cascade")
    transfer_line_id = fields.Many2one(comodel_name="import.zf.transfer.line", string="Producto del traslado")
    product_id = fields.Many2one(related="transfer_line_id.product_id", string="Producto")
    purchase_id = fields.Many2one(related="transfer_line_id.purchase_id", string="Orden de compra")
    product_uom_id = fields.Many2one(related="transfer_line_id.product_uom_id", string="UdM")
    qty_transfer = fields.Float(string="Cantidad del traslado", digits="Product Unit")
    qty_loaded = fields.Float(string="Suma de lotes", digits="Product Unit")
    roll_count = fields.Integer(string="Lotes")
    status = fields.Selection(
        selection=[("ok", "Cuadra con el traslado"), ("less", "Menos que el traslado"),
                   ("more", "Más que el traslado")],
        string="Estado",
    )
