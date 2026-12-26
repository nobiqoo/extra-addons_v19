# -*- coding: utf-8 -*-
"""
Check of the official PDF filed against the approved draft (CA-07): the filing agent reads the
form number, NIT, period and the value of every line of the PDF; the comparison is plain code.
"""
import json

from odoo import _, fields, models
from odoo.exceptions import UserError



class L10nCoTaxReturn(models.Model):
    _inherit = 'l10n_co.tax.return'

    filing_check_state = fields.Selection(
        [('none', 'Sin comparar'), ('ok', 'Coincide con el borrador'), ('diff', 'Con diferencias'), ('error', 'No se pudo leer')],
        'Comparación con el PDF oficial', default='none', copy=False, readonly=True)
    filing_check_note = fields.Text('Resultado de la comparación', copy=False, readonly=True)

    def _filing_schema(self):
        return {
            'type': 'object',
            'properties': {
                'form_number': {'type': 'string'},
                'nit': {'type': 'string'},
                'year': {'type': 'string'},
                'period': {'type': 'string'},
                'lines': {'type': 'array', 'items': {
                    'type': 'object',
                    'properties': {'code': {'type': 'string'}, 'value': {'type': 'number'}, 'legible': {'type': 'boolean'}},
                    'required': ['code', 'value', 'legible'], 'additionalProperties': False}},
                'notes': {'type': 'string'},
            },
            'required': ['form_number', 'nit', 'year', 'period', 'lines', 'notes'],
            'additionalProperties': False,
        }

    def action_compare_filed_pdf(self):
        self.ensure_one()
        if self.state != 'filed' or not self.official_pdf:
            raise UserError(_('La comparación se hace con la declaración presentada y su PDF oficial.'))
        self._compare_filed_pdf()
        return True

    def _compare_filed_pdf(self):
        """Read the official PDF with the filing agent and compare it line by line with the approved draft."""
        self.ensure_one()
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        if not config or not config.filing_agent_id:
            return False
        expected = {line.code: line.amount for line in self.line_ids
                    if not line.display_type and not line.is_auxiliary and line.code and line.code[:1].isdigit()}
        prompt = _('Lea el formulario oficial adjunto (%(form)s) y devuelva el número de formulario, el NIT, el año, el periodo y '
                   'el valor de cada renglón numérico. Estos son los renglones del borrador aprobado, para que sepa cuáles '
                   'buscar (no copie estos valores: transcriba lo que dice el PDF): %(codes)s',
                   form=self.form_id.display_name, codes=', '.join(sorted(expected, key=lambda c: (len(c), c))))
        files = [{'mimetype': 'application/pdf', 'value': self.official_pdf.decode() if isinstance(self.official_pdf, bytes)
                  else self.official_pdf, 'file_ref': '<formulario_oficial>'}]
        try:
            answer = config._ai_request('filing', prompt, files=files, schema=self._filing_schema(), record=self)
        except Exception as error:  # noqa: BLE001 - reading the PDF never blocks the filing; the failure is posted
            self.with_context(l10n_co_tax_force_write=True).write({
                'filing_check_state': 'error', 'filing_check_note': _('No se pudo comparar: %s', error)})
            self.message_post(body=_('No se pudo comparar el formulario oficial con el borrador: %s', error))
            return False
        Observation = self.env['l10n_co.tax.return.observation']
        Observation.search([('return_id', '=', self.id), ('origin', '=', 'filing')]).unlink()
        read = {}
        for item in answer.get('lines', []):
            code = str(item.get('code', '')).strip().lstrip('0') or '0'
            read[code] = (float(item.get('value') or 0), item.get('legible', True))
        differences = []
        for code, amount in expected.items():
            value, legible = read.get(code, (0.0, True))
            if not legible:
                differences.append((code, amount, None, _('El renglón %s no se lee con claridad en el PDF.', code)))
            elif round(value) != round(amount):
                differences.append((code, amount, value, _(
                    'Renglón %(code)s: el borrador aprobado dice %(draft)s y el formulario presentado %(filed)s.',
                    code=code, draft=self._format_amount(amount), filed=self._format_amount(value))))
        nit, _dv = self._get_company_nit()
        header_issues = []
        if answer.get('nit') and ''.join(ch for ch in answer['nit'] if ch.isdigit())[:len(nit)] != nit:
            header_issues.append(_('El NIT del formulario (%(read)s) no es el de la compañía (%(nit)s).', read=answer['nit'], nit=nit))
        if self.official_number and answer.get('form_number') and \
                ''.join(ch for ch in answer['form_number'] if ch.isdigit()) != ''.join(ch for ch in self.official_number if ch.isdigit()):
            header_issues.append(_('El número de formulario del PDF (%(read)s) no coincide con el registrado (%(number)s).',
                                   read=answer['form_number'], number=self.official_number))
        if answer.get('period') and answer['period'].lstrip('0') != str(self.period):
            header_issues.append(_('El periodo del PDF (%(read)s) no es el de la declaración (%(period)s).',
                                   read=answer['period'], period=self.period))
        for code, draft, filed, text in differences:
            Observation.create({
                'return_id': self.id, 'issue_type': 'transcription', 'severity': 'critical' if filed is not None else 'warning',
                'origin': 'filing', 'description': _('Renglón %s', code), 'explanation': text,
                'difference': (filed - draft) if filed is not None else 0.0, 'confidence': 1.0, 'suggested_action': 'return_correction',
                'effect': json.dumps({}),
            })
        for text in header_issues:
            Observation.create({'return_id': self.id, 'issue_type': 'transcription', 'severity': 'critical', 'origin': 'filing',
                                'description': _('Encabezado'), 'explanation': text, 'confidence': 1.0,
                                'suggested_action': 'return_correction', 'effect': json.dumps({})})
        if differences or header_issues:
            note = _('El formulario presentado tiene %s diferencia(s) con el borrador aprobado. Revise las observaciones.',
                     len(differences) + len(header_issues))
            state = 'diff'
        else:
            note = _('El formulario presentado coincide con el borrador aprobado en los %s renglones.', len(expected))
            state = 'ok'
        self.with_context(l10n_co_tax_force_write=True).write({'filing_check_state': state, 'filing_check_note': note})
        self.message_post(body=note)
        return True

