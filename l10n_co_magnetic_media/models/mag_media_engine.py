# -*- coding: utf-8 -*-
"""Motor por especificación y validaciones previas a la exportación.

Los valores salen de código y SQL auditables: la IA nunca calcula montos.
"""

from collections import defaultdict

from odoo import _, models
from odoo.exceptions import UserError

from ..tools import engine as mm_engine

CREDIT_NATURE_PREFIXES = ('liability', 'equity', 'income')

PARTNER_FIELDS = {
    'vat': 'vat',
    'dv': 'l10n_co_verification_code',
    'lastname1': 'lastname1',
    'lastname2': 'lastname2',
    'name1': 'name1',
    'name2': 'name2',
    'name': 'name',
    'address': 'street',
    'email': 'email',
    'phone': 'phone',
}


class MagneticMedia(models.Model):
    _inherit = 'mag.media'

    # ── Datos base ──────────────────────────────────────────────────────────

    def _account_nature_sign(self, accounts):
        """+1 naturaleza débito (activo, costo, gasto), -1 naturaleza crédito."""
        return {a.id: (-1 if (a.account_type or '').startswith(CREDIT_NATURE_PREFIXES) else 1)
                for a in accounts}

    def _spec_aggregates(self, date_from, date_to, city=None):
        """Valores por concepto, letra, tercero y cuenta, con el signo de la naturaleza de la cuenta.

        Una cuenta relacionada directamente y por etiqueta cuenta una sola vez (UNION, no UNION ALL).
        """
        self.ensure_one()
        if any(self.line_ids.concept_ids.mapped('by_concept')):
            raise UserError(_('El formato %s usa conceptos de nómina: genérelo con la consulta SQL.')
                            % self.display_name)
        self.env.flush_all()  # la consulta es SQL directo: primero los cambios pendientes del ORM
        params = {
            'report_id': self.id,
            'company_id': self.env.company.id,
            'date_from': date_from,
            'date_to': date_to,
            'cumulative': self.balance_mode == 'cumulative',
            'city_id': city.id if city else None,
        }
        self.env.cr.execute("""
            WITH acc AS (
                SELECT rel.mag_media_lines_concepts_id AS concept_id, rel.account_account_id AS account_id
                  FROM account_account_mag_media_lines_concepts_rel rel
                UNION
                SELECT t.concept_ids AS concept_id, aaat.account_account_id AS account_id
                  FROM mag_media_lines_concepts_account_account_tag t
                  JOIN account_account_account_tag aaat ON aaat.account_account_tag_id = t.tag_ids
            )
            SELECT mml.code AS concept, mmlc.sequence AS key, mmlc.type AS type,
                   aml.partner_id, aml.account_id,
                   SUM(aml.debit) AS debit, SUM(aml.credit) AS credit,
                   SUM(COALESCE(aml.tax_base_amount, 0)) AS base
              FROM mag_media_lines mml
              JOIN mag_media_lines_concepts mmlc ON mmlc.line_id = mml.id
              JOIN acc ON acc.concept_id = mmlc.id
              JOIN account_move_line aml ON aml.account_id = acc.account_id
             WHERE mml.magnetic_id = %(report_id)s
               AND aml.parent_state = 'posted'
               AND aml.company_id = %(company_id)s
               AND aml.date <= %(date_to)s
               AND (%(cumulative)s OR aml.date >= %(date_from)s)
               AND (%(city_id)s IS NULL OR aml.partner_id IN (
                        SELECT id FROM res_partner WHERE city_id = %(city_id)s))
               AND (NOT EXISTS (SELECT 1 FROM mag_media_lines_concepts_journal_rel j
                                 WHERE j.concept_id = mmlc.id)
                    OR aml.journal_id IN (SELECT j.journal_id FROM mag_media_lines_concepts_journal_rel j
                                           WHERE j.concept_id = mmlc.id))
             GROUP BY mml.code, mmlc.sequence, mmlc.type, aml.partner_id, aml.account_id
        """, params)
        rows = self.env.cr.dictfetchall()
        accounts = self.env['account.account'].browse({r['account_id'] for r in rows})
        signs = self._account_nature_sign(accounts)
        labels = {a.id: '%s %s' % (a.code, a.name) for a in accounts}
        result = []
        for r in rows:
            if r['type'] == 'd':
                amount = r['debit']
            elif r['type'] == 'c':
                amount = r['credit']
            elif r['type'] == 'bi':
                amount = r['base']
            else:
                amount = (r['debit'] - r['credit']) * signs.get(r['account_id'], 1)
            result.append({'concept': r['concept'], 'key': r['key'], 'partner_id': r['partner_id'],
                           'account_id': r['account_id'], 'amount': amount or 0.0})
        return result, labels

    def _partner_values(self, partners):
        """Datos del tercero para las columnas. Solo lee los campos que existan en la base."""
        fields_map = self.env['res.partner']._fields
        result = {}
        for partner in partners.with_context(active_test=False):
            vals = {key: (partner[fname] or None) if fname in fields_map else None
                    for key, fname in PARTNER_FIELDS.items()}
            id_type = partner.l10n_latam_identification_type_id if \
                'l10n_latam_identification_type_id' in fields_map else False
            vals['doc_type'] = id_type and 'dian_code' in id_type._fields and id_type.dian_code or None
            vals['state_code'] = partner.state_id and 'dian_code' in partner.state_id._fields \
                and partner.state_id.dian_code or None
            city = partner.city_id if 'city_id' in fields_map else False
            vals['city_code_dane'] = city and 'dian_code' in city._fields and city.dian_code or None
            vals['country_code'] = partner.country_id.medios_code or None
            result[partner.id] = vals
        return result

    def _spec_columns(self):
        self.ensure_one()
        if not self.column_ids:
            raise UserError(_('El formato %s no tiene columnas. Use "Detectar columnas" o créelas en la '
                              'pestaña Columnas.') % self.display_name)
        missing = self.column_ids.filtered(lambda c: not c.source or (c.source == 'amount' and not c.amount_key))
        if missing:
            raise UserError(_('Defina el origen (y la letra, si es un valor) de estas columnas: %s. '
                              'El botón "Sugerir origen" las completa.') % ', '.join(missing.mapped('name')))
        return [{'name': c.name, 'source': c.source, 'amount_key': c.amount_key,
                 'constant_value': c.constant_value, 'value_map': c.value_map, 'role': c.role,
                 'threshold_base': c.threshold_base, 'rounding': c.rounding or 'unit'}
                for c in self.column_ids]

    def _generate_spec(self, date_from, date_to, city=None):
        self.ensure_one()
        columns = self._spec_columns()
        aggregates, labels = self._spec_aggregates(date_from, date_to, city=city)
        partners = self.env['res.partner'].browse({a['partner_id'] for a in aggregates if a['partner_id']})
        partner_data = self._partner_values(partners)
        company_partner = self.env.company.partner_id
        minor = self._partner_values(company_partner).get(company_partner.id, {})
        rows, alerts = mm_engine.build_rows(aggregates, columns, partner_data, {
            'threshold': self.smaller_amount,
            'negative_policy': self.negative_policy,
            'year': self.tax_year or date_to.year,
            'minor_partner': minor,
            'accounts': labels,
        })
        alerts += mm_engine.withholding_without_payment(rows, columns)
        return rows, alerts

    # ── Validaciones (Fase 4) ───────────────────────────────────────────────

    def _mapped_accounts(self):
        self.ensure_one()
        concepts = self.line_ids.concept_ids
        accounts = concepts.account_ids
        if concepts.tag_ids:
            accounts |= self.env['account.account'].search([('tag_ids', 'in', concepts.tag_ids.ids)])
        return accounts

    def _validate_period(self, date_from, date_to, rows=None, city=None):
        """Hallazgos antes de exportar y cuadre con la balanza por grupo de cuentas."""
        self.ensure_one()
        issues, balance = [], []

        def issue(kind, severity, message, account='', value=''):
            issues.append({'tipo': kind, 'severidad': severity, 'cuenta': account, 'valor': value,
                           'problema': message})

        if not self.line_ids:
            issue('configuración', 'error', _('El formato no tiene conceptos.'))
            return {'issues': issues, 'balance': balance}
        if self.pending_source:
            issue('configuración', 'error', _('El formato viene de la norma y falta definir el origen de los datos.'))
        empty = self.line_ids.concept_ids.filtered(
            lambda c: not c.account_ids and not c.tag_ids and not c.by_concept)
        if empty and len(empty) == len(self.line_ids.concept_ids):
            issue('configuración', 'error', _('Ningún concepto tiene cuentas ni etiquetas relacionadas.'))

        by_concept = any(self.line_ids.concept_ids.mapped('by_concept'))
        if by_concept:
            return {'issues': issues, 'balance': balance}

        aggregates, labels = self._spec_aggregates(date_from, date_to, city=city)

        # Signo contrario a la naturaleza, por cuenta y concepto
        by_account = defaultdict(float)
        for agg in aggregates:
            by_account[(agg['account_id'], agg['concept'], agg['key'])] += agg['amount']
        for (account_id, concept, key), amount in sorted(by_account.items(), key=lambda x: x[1]):
            if amount < 0:
                issue('signo', 'warning', _('Concepto %(concept)s columna %(key)s: saldo con signo contrario a la '
                                            'naturaleza de la cuenta (%(policy)s).',
                                            concept=concept, key=key,
                                            policy=dict(mm_engine.NEGATIVE_POLICIES).get(self.negative_policy)),
                      labels.get(account_id, ''), round(amount, 2))

        # Una cuenta en varios conceptos o columnas del mismo formato: se reporta dos veces
        placements = defaultdict(set)
        for concept in self.line_ids.concept_ids:
            for account in concept.account_ids:
                placements[account].add('%s/%s' % (concept.line_id.code, concept.sequence))
        for account, places in placements.items():
            if len(places) > 1:
                issue('duplicada', 'warning', _('La cuenta está en varios conceptos o columnas: %s. '
                                                'Revise que no se reporte dos veces.') % ', '.join(sorted(places)),
                      '%s %s' % (account.code, account.name))

        # Movimientos sin tercero
        no_partner = sum(a['amount'] for a in aggregates if not a['partner_id'])
        if round(no_partner, 2):
            issue('tercero', 'warning', _('Hay movimientos sin tercero en cuentas relacionadas: van a cuantías '
                                          'menores o se pierden según el motor.'), '', round(no_partner, 2))

        # Retenciones sin pago (en las filas ya armadas)
        if rows and self.column_ids:
            cols = [{'name': c.name, 'source': c.source, 'role': c.role} for c in self.column_ids]
            for alert in mm_engine.withholding_without_payment(rows, cols):
                issue('retención', 'warning', alert['problema'] + _(' (fila %s)') % alert['fila'], '', alert['valor'])

        # Cuadre con la balanza por grupo de cuentas
        balance = self._balance_check(date_from, date_to, aggregates, issue)
        return {'issues': issues, 'balance': balance}

    def _balance_check(self, date_from, date_to, aggregates, issue):
        mapped = self._mapped_accounts()
        prefixes = [p.strip() for p in (self.balance_prefixes or '').split(',') if p.strip()]
        if not prefixes:
            prefixes = sorted({(a.code or '')[:4] for a in mapped if a.code})
        if not prefixes:
            return []
        domain = [('parent_state', '=', 'posted'), ('company_id', '=', self.env.company.id),
                  ('date', '<=', date_to)]
        if self.balance_mode != 'cumulative':
            domain.append(('date', '>=', date_from))
        all_accounts = self.env['account.account'].search([])
        accounts = all_accounts.filtered(lambda a: a.code and a.code.startswith(tuple(prefixes)))
        if not accounts:
            return []
        groups = self.env['account.move.line']._read_group(
            domain + [('account_id', 'in', accounts.ids)], ['account_id'], ['debit:sum', 'credit:sum'])
        signs = self._account_nature_sign(accounts)
        reported = defaultdict(float)
        for agg in aggregates:
            reported[agg['account_id']] += agg['amount']
        rows = defaultdict(lambda: {'balanza': 0.0, 'reportado': 0.0, 'sin': [], 'nombre': ''})
        for account, debit, credit in groups:
            movement = (debit - credit) * signs.get(account.id, 1)
            if not round(movement, 2) and not round(debit + credit, 2):
                continue
            group = (account.code or '')[:4]
            row = rows[group]
            row['balanza'] += movement
            row['reportado'] += reported.get(account.id, 0.0)
            if not row['nombre'] or len(account.code) == 4:
                row['nombre'] = account.name
            if account not in mapped:
                row['sin'].append(account.code)
                issue('sin relacionar', 'warning',
                      _('Cuenta con movimiento en un grupo que se cuadra con este formato y que no está en '
                        'ningún concepto.'), '%s %s' % (account.code, account.name), round(movement, 2))
        result = []
        for group in sorted(rows):
            row = rows[group]
            diff = round(row['balanza'] - row['reportado'], 2)
            result.append({'grupo': group, 'nombre': row['nombre'], 'balanza': round(row['balanza'], 2),
                           'reportado': round(row['reportado'], 2), 'diferencia': diff,
                           'cuentas sin relacionar': ', '.join(row['sin'])})
        return result

    def _compare_engines(self, date_from, date_to, city=None):
        """Diferencias entre el motor SQL y el motor por especificación, por concepto y tercero."""
        self.ensure_one()
        sql_rows = self._generate_sql(date_from, date_to, city=city)
        spec_rows, __ = self._generate_spec(date_from, date_to, city=city)
        amount_names = {c.name for c in self.column_ids if c.source == 'amount'}
        concept_col = next((c.name for c in self.column_ids if c.source == 'concept'), None)
        id_col = next((c.name for c in self.column_ids if c.source == 'vat'), None)

        def totals(rows):
            result = defaultdict(float)
            for row in rows:
                key = (str(row.get(concept_col) or '') if concept_col else '',
                       str(row.get(id_col) or '') if id_col else '')
                result[key] += sum(float(row.get(n) or 0.0) for n in amount_names if n in row)
            return result

        left, right = totals(sql_rows), totals(spec_rows)
        out = []
        for key in sorted(set(left) | set(right)):
            diff = round(left.get(key, 0.0) - right.get(key, 0.0), 2)
            if diff:
                detail = _('Solo en SQL') if key not in right else _('Solo en especificación') \
                    if key not in left else _('Valores distintos')
                out.append({'concepto': key[0], 'identificacion': key[1], 'sql': round(left.get(key, 0.0), 2),
                            'especificacion': round(right.get(key, 0.0), 2), 'diferencia': diff,
                            'detalle': detail})
        return out
