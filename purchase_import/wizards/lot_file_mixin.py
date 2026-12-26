# -*- coding: utf-8 -*-

import base64
import csv
import os
import re

from odoo import _, api, models
from odoo.exceptions import UserError

FILE_EXTENSIONS = (".xlsx", ".xls", ".csv", ".ods")
NUMBER_REGEX = re.compile(r"^[+-]?(\d+([.,]\d+)*([.,]\d*)?|[.,]\d+)$")


class PurchaseImportLotFile(models.AbstractModel):
    """Lectura del archivo (Excel, CSV) o de las filas pegadas en los cargues de lotes."""

    _name = "purchase.import.lot.file"
    _description = "Lectura de archivos de lotes"

    def _read_rows(self):
        """Filas (número, celdas) del archivo o del texto pegado desde Excel."""
        if self.import_file:
            name = self.import_file_name or ""
            extension = os.path.splitext(name.lower())[1]
            if extension not in FILE_EXTENSIONS:
                raise UserError(_("Formato no soportado. Use uno de: %s.", ", ".join(FILE_EXTENSIONS)))
            content = base64.b64decode(self.import_file)
            options = {"quoting": '"'}
            if extension == ".csv":
                options["separator"] = self._guess_separator(content)
            importer = self.env["base_import.import"].new({"res_model": self._name, "file": content, "file_name": name})
            try:
                __, file_rows = importer._read_file(options)
            except UserError:
                raise
            except Exception as error:  # noqa: BLE001
                raise UserError(_("No se pudo leer el archivo: %s", error)) from error
            return [(number, [str(cell) for cell in row]) for number, row in enumerate(file_rows, start=1)]
        rows = []
        for number, line in enumerate((self.lot_text or "").split("\n"), start=1):
            cells = line.replace("\r", "").replace(";", "\t").split("\t")
            if any(cell.strip() for cell in cells):
                rows.append((number, cells))
        return rows

    @api.model
    def _guess_separator(self, content):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("latin-1")
        sample = next((line for line in text.splitlines() if line.strip()), "")
        for separator in (";", "\t", ","):
            if separator in sample:
                return separator
        try:
            return csv.Sniffer().sniff(sample).delimiter
        except csv.Error:
            return ";"

    @api.model
    def _parse_quantity(self, value):
        """Número con separadores colombianos o internacionales (1.234,5 / 1,234.5 / 50)."""
        value = (value or "").replace("\xa0", "").replace(" ", "")
        if not NUMBER_REGEX.match(value):
            return None
        dots, commas = value.count("."), value.count(",")
        if dots and commas:
            decimal_sep = "," if value.rfind(",") > value.rfind(".") else "."
            thousand_sep = "." if decimal_sep == "," else ","
            if value.count(decimal_sep) > 1:
                return None
            value = value.replace(thousand_sep, "").replace(decimal_sep, ".")
        elif commas:
            value = value.replace(",", ".") if commas == 1 else value.replace(",", "")
        elif dots > 1:
            value = value.replace(".", "")
        try:
            return float(value)
        except ValueError:
            return None
