# -*- coding: utf-8 -*-
import re
import unicodedata

from odoo import api, fields, models


def _plain(text):
    text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper()
    return re.sub(r'\s+', ' ', text)


class AccountFiscalPosition(models.Model):
    _inherit = 'account.fiscal.position'

    rut_person_type = fields.Selection(
        [('all', 'Natural o jurídica'), ('person', 'Persona natural'), ('company', 'Persona jurídica')],
        'Perfil RUT: tipo de persona',
        help='Opcional. Vacío: el asistente de RUT puede asignar esta posición a personas naturales y '
             'jurídicas. Persona natural o jurídica: solo la asigna a ese tipo de persona.')

    def _rut_profile(self):
        """What the position is for, from its DIAN data or, when that is empty, from its name.

        Keys: simple, big (gran contribuyente), self_withholding (autorretenedor),
        vat (responsable de IVA: True/False/None) and filer (declarante: True/False/None).
        """
        self.ensure_one()
        codes = set(self.dian_obligation_type_ids.mapped('dian_code'))
        scheme = self.dian_tax_scheme_id.dian_code
        name = _plain(self.name)
        if scheme in ('01', 'ZA', '04'):
            vat = True
        elif scheme == 'ZZ':
            vat = False
        elif 'NO RESPONSABLE' in name:
            vat = False
        elif 'RESPONSABLE' in name or 'GRAN CONTRIBUYENTE' in name:
            vat = True
        else:
            vat = None
        return {
            'simple': 'O-47' in codes or 'SIMPLE' in name,
            'big': 'O-13' in codes or 'GRAN CONTRIBUYENTE' in name,
            'self_withholding': 'O-15' in codes or bool(re.search(r'AUTO ?R?RETENEDOR', name)),
            'vat': vat,
            'filer': False if 'NO DECLARANTE' in name else (True if 'DECLARANTE' in name else None),
        }

    @api.model
    def _rut_match(self, company, person_type, profile):
        """Existing positions of ``company`` for the profile of the RUT, best first; never creates one.

        The rules, in order: régimen simple; gran contribuyente and autorretenedor;
        gran contribuyente; responsable de IVA; no responsable de IVA (declarante or not, by
        responsibility 05). Autorretenedor alone does not change the position.
        """
        candidates = self.search([
            ('company_id', 'in', company.ids),
            '|', ('rut_person_type', '=', False), ('rut_person_type', 'in', ('all', person_type)),
        ])
        profiles = {position: position._rut_profile() for position in candidates}
        # Positions with nothing that says what they are for (only taxes in the name) do not take part
        profiles = {position: data for position, data in profiles.items()
                    if data['simple'] or data['big'] or data['vat'] is not None}

        def pick(test):
            return self.browse([position.id for position, data in profiles.items() if test(data)])

        if profile['simple']:
            steps = [lambda d: d['simple']]
        elif profile['big'] and profile['self_withholding']:
            steps = [lambda d: d['big'] and d['self_withholding'] and not d['simple'],
                     lambda d: d['big'] and not d['simple']]
        elif profile['big']:
            steps = [lambda d: d['big'] and not d['self_withholding'] and not d['simple'],
                     lambda d: d['big'] and not d['simple']]
        elif profile['vat']:
            steps = [lambda d: d['vat'] is True and not (d['big'] or d['simple'] or d['self_withholding'])]
        else:
            steps = [lambda d: d['vat'] is False and not (d['big'] or d['simple'])]
        for step in steps:
            positions = pick(step)
            if len(positions) > 1 and profile['vat'] is False:
                # Declarante de renta (responsibility 05) or not
                filer = positions.filtered(lambda p: profiles[p]['filer'] is profile['filer'])
                positions = filer or positions
            if len(positions) > 1:
                # A position marked for this person type wins over the general ones
                marked = positions.filtered(lambda p: p.rut_person_type == person_type)
                positions = marked or positions
            if positions:
                return positions
        return self.browse()
