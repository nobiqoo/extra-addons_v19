# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.fs_tools import clean_code, to_number
from .fs_excel import find_sheet, load_workbook, read_table

BALANCE_COLUMNS = {
    'code': ['codigo', 'codigo cuenta', 'cuenta', 'account code', 'code', 'account'],
    'name': ['nombre', 'nombre cuenta', 'nombre de la cuenta', 'descripcion', 'account name', 'name'],
    'balance': ['saldo final', 'balance amount', 'nuevo saldo', 'final balance', 'ending balance', 'saldo actual'],
    'debit': ['debito', 'debitos', 'debe', 'debit'],
    'credit': ['credito', 'creditos', 'haber', 'credit'],
}


class OdoneFsImportBalance(models.TransientModel):
    _name = 'odone.fs.import.balance'
    _description = "Cargar balance de prueba para EEFF"

    report_id = fields.Many2one('odone.fs.report', string="Juego de EEFF", required=True)
    period_id = fields.Many2one('odone.fs.report.period', string="Período", required=True,
                                domain="[('report_id', '=', report_id)]")
    file = fields.Binary(string="Archivo Excel", required=True)
    file_name = fields.Char(string="Nombre del archivo")
    sheet_name = fields.Char(string="Hoja", help="Vacío toma la primera hoja con encabezado reconocible.")
    detail_only = fields.Boolean(
        string="Solo cuentas de detalle", default=True,
        help="Descarta las cuentas mayores que son prefijo de otras del archivo, para no duplicar saldos.")

    @api.onchange('report_id')
    def _onchange_report_id(self):
        if self.report_id and not self.period_id:
            self.period_id = self.report_id._get_periods()[:1]

    def _read_rows(self):
        workbook = load_workbook(self.file)
        if self.sheet_name:
            sheet = find_sheet(workbook, [self.sheet_name])
            if not sheet:
                raise UserError(_("El archivo no tiene la hoja %(sheet)s. Hojas: %(sheets)s", sheet=self.sheet_name,
                                  sheets=', '.join(workbook.sheetnames)))
            sheets = [sheet]
        else:
            sheets = workbook.worksheets
        for sheet in sheets:
            rows, positions = read_table(sheet, BALANCE_COLUMNS, required=['code'])
            if rows is None:
                continue
            if 'balance' in positions or ('debit' in positions and 'credit' in positions):
                return sheet, rows, positions
        raise UserError(_("No se encontró el encabezado del balance: debe tener la columna Código o Cuenta y la "
                          "columna Saldo final / Balance amount, o Débito y Crédito."))

    def action_import(self):
        self.ensure_one()
        self.report_id._check_not_approved()
        sheet, rows, positions = self._read_rows()
        balances = {}
        for row in rows:
            code = clean_code(row.get('code'))
            if not code or not re.fullmatch(r'[0-9]+', code):
                continue
            if 'balance' in positions:
                amount = to_number(row.get('balance'))
            else:
                amount = to_number(row.get('debit')) - to_number(row.get('credit'))
            entry = balances.setdefault(code, {'name': str(row.get('name') or '').strip(), 'balance': 0.0})
            entry['balance'] += amount
        discarded = 0
        if self.detail_only:
            codes = sorted(balances)
            parents = {code for code, following in zip(codes, codes[1:]) if following.startswith(code)}
            discarded = len(parents)
            for code in parents:
                del balances[code]
        if not balances:
            raise UserError(_("La hoja %s no tiene cuentas con saldo.", sheet.title))
        self.period_id.trial_ids.unlink()
        self.env['odone.fs.report.trial'].create([
            {'period_id': self.period_id.id, 'account_code': code, 'account_name': entry['name'],
             'balance': entry['balance']}
            for code, entry in balances.items()
        ])
        self.period_id.trial_file_name = '%s · %s' % (self.file_name or 'Excel', sheet.title)
        self.report_id.state = 'draft'
        column = _("Saldo final") if 'balance' in positions else _("Débito − Crédito")
        self.report_id.message_post(body=_(
            "Balance cargado para %(period)s desde %(file)s (hoja %(sheet)s, columna %(column)s): %(count)s cuentas, "
            "%(discarded)s cuentas mayores descartadas.", period=self.period_id.name, file=self.file_name or 'Excel',
            sheet=sheet.title, column=column, count=len(balances), discarded=discarded))
        return {'type': 'ir.actions.act_window_close'}
