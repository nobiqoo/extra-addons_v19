# -*- coding: utf-8 -*-

import base64
import io
import unicodedata
from collections import defaultdict

import xlsxwriter

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, formatLang, html2plaintext

HEADERS = ("Orden de compra", "Referencia", "Producto", "Lote / Serie", "Cantidad",
           "Comentario de trazabilidad", "DIM", "Recepción", "Pendiente por recibir")
HEADER_KEYWORDS = ("orden", "order", "compra", "purchase")


def _normalize(value):
    value = unicodedata.normalize("NFKD", value or "")
    return "".join(c for c in value if not unicodedata.combining(c)).strip().lower()


class PurchaseImportLotImport(models.TransientModel):
    """Cargue masivo de lotes o números de serie de todas las órdenes de una importación.

    Cada lote va a la recepción pendiente de su orden de compra. Mismo formato de plantilla
    que el cargue de Inventario: Orden de compra, Referencia, Producto, Lote/Serie, Cantidad,
    Comentario de trazabilidad, DIM y Recepción (opcional).
    """

    _name = "purchase.import.lot.import"
    _inherit = ["purchase.import.lot.file"]
    _description = "Importar números de serie o lote de la importación"

    import_id = fields.Many2one(comodel_name="purchase.import", required=True, ondelete="cascade")
    import_file = fields.Binary(string="Archivo")
    import_file_name = fields.Char(string="Nombre del archivo")
    lot_text = fields.Text(
        string="O pegue las filas",
        help="Columnas copiadas de la plantilla: Orden de compra, Referencia, Producto, Lote / Serie, "
        "Cantidad, Comentario de trazabilidad, DIM, Recepción.",
    )
    keep_lines = fields.Boolean(
        string="Conservar líneas actuales",
        help="Agrega los lotes a los ya cargados en vez de reemplazar los de los productos del archivo.",
    )
    line_ids = fields.One2many(
        comodel_name="purchase.import.lot.import.line", inverse_name="wizard_id", string="Vista previa",
    )
    valid_count = fields.Integer(readonly=True)
    error_count = fields.Integer(readonly=True)
    warning_count = fields.Integer(readonly=True)
    previewed = fields.Boolean(readonly=True)
    template_file = fields.Binary(readonly=True)
    template_file_name = fields.Char(readonly=True)

    @api.onchange("import_file", "lot_text", "keep_lines")
    def _onchange_import_data(self):
        self.update({"previewed": False, "line_ids": [Command.clear()], "valid_count": 0,
                     "error_count": 0, "warning_count": 0})

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "name": _("Importar números de serie o lote – %s", self.import_id.name),
            "context": {"dialog_size": "extra-large"},
        }

    def _source_moves(self):
        """Movimientos de la pestaña Productos o, si no se han cargado, las entradas de sus órdenes."""
        self.ensure_one()
        return self.import_id.moves_ids or self.import_id._transit_incoming_moves()

    def _open_moves(self):
        """Entradas pendientes de productos con lote o serie de las órdenes de la importación."""
        return self._source_moves().filtered(
            lambda m: m.display_import_lot and m.purchase_line_id
        ).sorted("id")

    def _moves_by_key(self):
        moves_by_key = defaultdict(lambda: self.env["stock.move"])
        for move in self._open_moves():
            moves_by_key[move.purchase_line_id.order_id, move.product_id] |= move
        return moves_by_key

    # ------------------------------------------------------------------ plantilla

    def action_download_template(self):
        self.ensure_one()
        moves_by_key = self._moves_by_key()
        if not moves_by_key:
            raise UserError(_("La importación no tiene recepciones pendientes de productos con lote o serie."))
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet(_("Lotes"))
        header = workbook.add_format({"bold": True, "bg_color": "#714B67", "font_color": "#FFFFFF"})
        text = workbook.add_format({"num_format": "@"})
        for col, title in enumerate(HEADERS):
            sheet.write(0, col, title, header)
        keys = sorted(moves_by_key, key=lambda k: (k[0].name or "", k[1].default_code or "", k[1].id))
        for row, (order, product) in enumerate(keys, start=1):
            moves = moves_by_key[order, product]
            uom = moves[0].product_uom
            pending = sum(m.product_uom._compute_quantity(m.product_uom_qty, uom, round=False) for m in moves)
            sheet.write_string(row, 0, order.name or "", text)
            sheet.write_string(row, 1, product.default_code or "", text)
            sheet.write_string(row, 2, product.name or "")
            sheet.write_string(row, 6, next((dim for dim in moves.mapped("x_dim_number") if dim), ""), text)
            sheet.write_string(row, 8, "%s %s" % (formatLang(self.env, pending, dp="Product Unit"), uom.name))
        for col, width in enumerate((16, 14, 40, 22, 12, 40, 18, 18, 22)):
            sheet.set_column(col, col, width, text if col in (0, 1, 3, 6, 7) else None)
        sheet.freeze_panes(1, 0)
        workbook.close()
        self.write({
            "template_file": base64.b64encode(output.getvalue()),
            "template_file_name": "lotes_%s.xlsx" % self.import_id.name.replace("/", "_"),
        })
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/template_file/{self.template_file_name}?download=true",
            "target": "download",
        }

    # ------------------------------------------------------------------ cargue

    def action_preview(self):
        self.ensure_one()
        self._run_import(apply=False)
        return self._reopen()

    def action_import(self):
        self.ensure_one()
        result = self._run_import(apply=True)
        if not result["valid"]:
            raise UserError(_("No hay filas válidas para cargar."))
        message = _("%s lotes cargados.", len(result["valid"]))
        if self.error_count:
            message = _("%(valid)s lotes cargados, %(errors)s filas rechazadas.",
                        valid=len(result["valid"]), errors=self.error_count)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": message,
                "type": "warning" if self.error_count else "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _run_import(self, apply):
        if not self.import_file and not (self.lot_text or "").strip():
            raise UserError(_("Suba un archivo o pegue las filas de los lotes."))
        rows = self._read_rows()
        if rows and self._is_header(rows[0][1]):
            rows = rows[1:]
        result = self._validate_rows(rows)
        if apply and result["valid"]:
            self._apply_rows(result["valid"])
        self._write_preview(result)
        return result

    def _is_header(self, cells):
        first = _normalize(cells[0] if cells else "")
        quantity = cells[4].strip() if len(cells) > 4 else ""
        return any(k in first for k in HEADER_KEYWORDS) and self._parse_quantity(quantity) is None

    def _resolve_moves(self, vals, moves_by_key):
        """Movimientos de la fila según la orden, la referencia y, si viene, la recepción."""
        code = vals["code"].upper()
        candidates = {key: moves for key, moves in moves_by_key.items()
                      if (key[1].default_code or "").strip().upper() == code}
        if not candidates:
            if any((m.product_id.default_code or "").strip().upper() == code
                   for m in self._source_moves()):
                return False, _("El producto no tiene recepción pendiente con lote o serie en esta importación.")
            return False, _("La referencia no está en la importación.")
        if vals["order"]:
            candidates = {k: m for k, m in candidates.items() if (k[0].name or "").upper() == vals["order"].upper()}
            if not candidates:
                return False, _("El producto %(code)s no está en la orden %(order)s de la importación.",
                                code=vals["code"], order=vals["order"])
        if vals["picking"]:
            candidates = {k: m.filtered(lambda mv: (mv.picking_id.name or "").upper() == vals["picking"].upper())
                          for k, m in candidates.items()}
            candidates = {k: m for k, m in candidates.items() if m}
            if not candidates:
                return False, _("La recepción %s no está pendiente para ese producto.", vals["picking"])
        if len(candidates) > 1:
            return False, _("Indique la orden de compra: el producto está en varias órdenes (%s).",
                            ", ".join(sorted(k[0].name for k in candidates)))
        key, moves = next(iter(candidates.items()))
        vals["order"] = key[0].name
        return moves, False

    def _validate_rows(self, rows):
        moves_by_key = self._moves_by_key()
        valid, errors = [], []
        seen = defaultdict(set)
        for row_number, cells in rows:
            cells = [str(c) for c in cells] + [""] * max(0, 9 - len(cells))
            vals = {
                "row": row_number, "order": cells[0].strip(), "code": cells[1].strip(),
                "lot_name": cells[3].strip(), "quantity_text": cells[4].strip(), "comment": cells[5].strip(),
                "dim": cells[6].strip(), "picking": cells[7].strip(),
            }

            def reject(reason, vals=vals):
                errors.append(dict(vals, reason=reason))

            if not vals["code"]:
                reject(_("Falta la referencia del producto."))
                continue
            moves, reason = self._resolve_moves(vals, moves_by_key)
            if reason:
                reject(reason)
                continue
            product = moves[0].product_id
            uom = product.uom_id
            vals.update(moves=moves, product=product)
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
        valid = self._allocate(valid)
        return {"valid": valid, "errors": errors}

    def _check_existing_lots(self, valid, errors):
        """No se repite un lote ya cargado (al conservar líneas) ni uno con existencias en bodega."""
        accepted = []
        Quant = self.env["stock.quant"]
        for vals in valid:
            product = vals["product"]
            current = vals["moves"].move_line_ids.mapped(lambda l: l.lot_name or l.lot_id.name)
            reason = False
            if self.keep_lines and vals["lot_name"] in current:
                reason = _("El lote ya está cargado en la recepción.")
            else:
                quant = Quant.search([
                    ("product_id", "=", product.id), ("lot_id.name", "=", vals["lot_name"]),
                    ("location_id.usage", "=", "internal"), ("quantity", ">", 0),
                ], limit=1)
                if quant:
                    reason = _("El lote ya existe con existencias en %s.", quant.location_id.display_name)
            if reason:
                errors.append(dict(vals, reason=reason))
            else:
                accepted.append(vals)
        return accepted

    def _allocate(self, valid):
        """Reparte los lotes entre los movimientos de la orden y avisa lo que supera lo pendiente."""
        by_moves = defaultdict(list)
        for vals in valid:
            by_moves[vals["moves"]].append(vals)
        result = []
        for moves, rows in by_moves.items():
            product = moves[0].product_id
            uom = product.uom_id
            free = {}
            for move in moves:
                used = sum(l.product_uom_id._compute_quantity(l.quantity, uom) for l in move.move_line_ids
                           if l.lot_id or l.lot_name) if self.keep_lines else 0.0
                free[move] = move.product_uom._compute_quantity(move.product_uom_qty, uom) - used
            total = sum(m.product_uom._compute_quantity(m.product_uom_qty, uom) for m in moves)
            running = total - sum(free.values())
            for vals in rows:
                target = next((m for m in moves if float_compare(
                    vals["quantity"], free[m], precision_rounding=uom.rounding) <= 0), moves[-1])
                free[target] -= vals["quantity"]
                running += vals["quantity"]
                if float_compare(running, total, precision_rounding=uom.rounding) > 0:
                    vals["warning"] = _("Supera lo pendiente por recibir (%(total)s %(uom)s).",
                                        total=formatLang(self.env, total, dp="Product Unit"), uom=uom.name)
                result.append(dict(vals, move=target))
        return sorted(result, key=lambda v: v["row"])

    def _apply_rows(self, valid):
        Lot = self.env["stock.lot"]
        by_move = defaultdict(list)
        for vals in valid:
            by_move[vals["move"]].append(vals)
        touched = self.env["stock.move"].concat(*{vals["moves"] for vals in valid})
        lines = touched.move_line_ids
        if self.keep_lines:
            lines = lines.filtered(lambda l: not l.lot_id and not l.lot_name)
        lines.unlink()
        vals_list = []
        for move, rows in by_move.items():
            product = move.product_id
            company = move.company_id
            for vals in rows:
                qty = product.uom_id._compute_quantity(vals["quantity"], move.product_uom)
                lot = Lot.search([
                    ("product_id", "=", product.id), ("name", "=", vals["lot_name"]),
                    "|", ("company_id", "=", company.id), ("company_id", "=", False),
                ], limit=1)
                if not lot:
                    lot = Lot.create({"name": vals["lot_name"], "product_id": product.id, "company_id": company.id})
                if vals["comment"] and not html2plaintext(lot.note or "").strip():
                    lot.note = vals["comment"]
                vals_list.append({
                    "move_id": move.id,
                    "picking_id": move.picking_id.id,
                    "product_id": product.id,
                    "company_id": company.id,
                    "location_id": move.location_id.id,
                    "location_dest_id": move.location_dest_id._get_putaway_strategy(product, qty).id,
                    "product_uom_id": move.product_uom.id,
                    "quantity": qty,
                    "lot_id": lot.id,
                    # En recepciones la vista muestra lot_name, no lot_id.
                    "lot_name": lot.name,
                })
        self.env["stock.move.line"].create(vals_list)
        # El DIM queda en los movimientos de cada orden y producto: gana el último de sus filas.
        dims = {}
        for vals in valid:
            if vals["dim"]:
                dims[vals["moves"]] = vals["dim"]
        for moves, dim in dims.items():
            moves.x_dim_number = dim

    def _write_preview(self, result):
        commands = [Command.clear()]
        for vals in result["valid"]:
            commands.append(Command.create({
                "row": vals["row"], "purchase_name": vals["order"], "code": vals["code"],
                "product_id": vals["product"].id, "lot_name": vals["lot_name"], "quantity": vals["quantity_text"],
                "comment": vals["comment"], "dim": vals["dim"], "picking": vals["move"].picking_id.name,
                "status": "valid", "reason": vals.get("warning", False),
            }))
        for vals in sorted(result["errors"], key=lambda e: e["row"]):
            commands.append(Command.create({
                "row": vals["row"], "purchase_name": vals.get("order"), "code": vals.get("code"),
                "product_id": vals["product"].id if vals.get("product") else False,
                "lot_name": vals.get("lot_name"), "quantity": vals.get("quantity_text"),
                "comment": vals.get("comment"), "dim": vals.get("dim"), "picking": vals.get("picking"),
                "status": "error", "reason": vals["reason"],
            }))
        self.write({
            "line_ids": commands,
            "valid_count": len(result["valid"]),
            "error_count": len(result["errors"]),
            "warning_count": len([v for v in result["valid"] if v.get("warning")]),
            "previewed": True,
        })


class PurchaseImportLotImportLine(models.TransientModel):
    _name = "purchase.import.lot.import.line"
    _description = "Vista previa del cargue de lotes de la importación"
    _order = "status desc, row"

    wizard_id = fields.Many2one(comodel_name="purchase.import.lot.import", required=True, ondelete="cascade")
    row = fields.Integer(string="Fila")
    purchase_name = fields.Char(string="Orden de compra")
    code = fields.Char(string="Referencia")
    product_id = fields.Many2one(comodel_name="product.product", string="Producto")
    lot_name = fields.Char(string="Lote / Serie")
    quantity = fields.Char(string="Cantidad")
    comment = fields.Char(string="Comentario")
    dim = fields.Char(string="DIM")
    picking = fields.Char(string="Recepción")
    status = fields.Selection(selection=[("valid", "Correcto"), ("error", "Rechazado")], string="Estado")
    reason = fields.Char(string="Motivo")
