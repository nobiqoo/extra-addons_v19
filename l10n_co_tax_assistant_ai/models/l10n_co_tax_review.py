# -*- coding: utf-8 -*-
"""
Review of the tax concept of every line of the period (moment 2): deterministic checks first
(rates, minimum bases, withholdings to self-withholders or SIMPLE taxpayers, sales without tax),
then the AI for the lines without a learned rule. Findings go to the annex of observations; the
accountant accepts or discards each one and the decision becomes a learned rule, so the same line
is not sent to the AI again. The return is always computed with the books: the observations only
show how much each line would change if they are accepted.
"""
import hashlib
import json
import logging
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from .l10n_co_tax_ai import TokenLimitReached
from .l10n_co_tax_form import evaluate_formula

_logger = logging.getLogger(__name__)

SEVERITIES = [('critical', 'Crítica'), ('warning', 'Advertencia'), ('info', 'Informativa')]
ISSUE_TYPES = [
    ('wrong_concept', 'Concepto que no corresponde'),
    ('wrong_rate', 'Tarifa que no corresponde'),
    ('missing_withholding', 'Retención omitida'),
    ('undue_withholding', 'Retención que no corresponde'),
    ('below_minimum_base', 'Retención por debajo de la base mínima'),
    ('undue_vat_deductible', 'IVA descontable improcedente'),
    ('wrong_vat_rate', 'Tarifa de IVA que no corresponde'),
    ('missing_tax', 'Venta sin impuesto'),
    ('wrong_city', 'Ciudad del ICA'),
    ('prorate_class', 'Clasificación para prorrateo'),
    ('poor_description', 'Descripción insuficiente'),
    ('transcription', 'Diferencia con el formulario presentado'),
    ('other', 'Otro'),
]
ACTIONS = [
    ('fix_before_filing', 'Corregir antes de presentar'),
    ('supplier_note', 'Nota débito o crédito del proveedor'),
    ('next_period', 'Ajuste en el periodo siguiente'),
    ('return_correction', 'Corrección de la declaración'),
    ('none', 'Ninguna'),
]
# Kinds of tax reviewed by each return
FORM_KINDS = {
    'f350': ('withholding', 'self_withholding', 'vat_withholding', 'stamp'),
    'f300': ('vat_generated', 'vat_deductible', 'vat_base', 'vat_withholding_received'),
    'fun_ica': ('ica_withholding_received',),
    'ica_bogota': ('ica_withholding_received',),
    'reteica_bogota': ('ica_withholding',),
    'reteica_municipal': ('ica_withholding',),
}
AI_BATCH = 25


class L10nCoTaxRule(models.Model):
    _name = 'l10n_co.tax.rule'
    _description = 'Regla aprendida del asistente de impuestos'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('Regla', compute='_compute_name', store=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company, index=True)
    state = fields.Selection(
        [('learned', 'Aprendida'), ('rejected', 'Rechazada')], 'Estado', required=True, default='learned',
        help='Aprendida: lo causado debe cambiar al concepto correcto. Rechazada: el contador confirmó que lo causado '
             'está bien y la observación no aplica.')
    origin = fields.Selection(
        [('accepted', 'Observación aceptada'), ('discarded', 'Observación descartada'), ('manual', 'Creada a mano')],
        'Origen', required=True, default='manual')
    scope = fields.Selection(
        [('partner_product', 'Tercero y producto'), ('partner_account', 'Tercero y cuenta'), ('partner', 'Tercero'),
         ('product', 'Producto')], 'Alcance', required=True, default='partner_account')
    partner_id = fields.Many2one('res.partner', 'Tercero', index=True)
    product_id = fields.Many2one('product.product', 'Producto')
    account_id = fields.Many2one('account.account', 'Cuenta', check_company=True)
    tax_kind = fields.Char('Impuesto')
    issue_type = fields.Selection(ISSUE_TYPES, 'Tipo de observación')
    concept_from_id = fields.Many2one('l10n_co.tax.concept', 'Concepto causado')
    concept_to_id = fields.Many2one('l10n_co.tax.concept', 'Concepto correcto')
    explanation = fields.Text('Explicación')
    user_id = fields.Many2one('res.users', 'Usuario', default=lambda self: self.env.user)
    observation_id = fields.Many2one('l10n_co.tax.return.observation', 'Observación de origen', ondelete='set null')

    @api.depends('partner_id', 'product_id', 'account_id', 'concept_from_id', 'concept_to_id', 'state')
    def _compute_name(self):
        for rule in self:
            subject = ' · '.join(filter(None, [rule.partner_id.name, rule.product_id.display_name, rule.account_id.code]))
            if rule.state == 'rejected':
                rule.name = _('%(subject)s: %(concept)s está bien', subject=subject or '-', concept=rule.concept_from_id.name or '-')
            else:
                rule.name = _('%(subject)s: %(from)s → %(to)s', subject=subject or '-',
                              **{'from': rule.concept_from_id.name or _('sin concepto'), 'to': rule.concept_to_id.name or '-'})

    def _applies_to(self, aml):
        self.ensure_one()
        partner = aml.partner_id.commercial_partner_id
        if self.partner_id and self.partner_id != partner:
            return False
        if self.scope == 'partner_product' and self.product_id != aml.product_id:
            return False
        if self.scope == 'partner_account' and self.account_id != aml.account_id:
            return False
        if self.scope == 'product' and self.product_id != aml.product_id:
            return False
        return True

    @api.model
    def _find(self, aml, concepts, tax_kinds):
        """Learned or rejected rule for ``aml``: the most specific one, among the rules of its taxes' kinds."""
        partner = aml.partner_id.commercial_partner_id
        rules = self.search([
            ('company_id', '=', aml.company_id.id), ('tax_kind', 'in', list(tax_kinds)),
            '|', ('partner_id', '=', partner.id), ('partner_id', '=', False),
        ])
        rules = rules.filtered(lambda rule: rule._applies_to(aml)
                               and (not rule.concept_from_id or rule.concept_from_id in concepts
                                    or (not concepts and rule.issue_type == 'missing_withholding')))
        order = {'partner_product': 0, 'partner_account': 1, 'product': 2, 'partner': 3}
        return rules.sorted(lambda rule: (order[rule.scope], -rule.id))[:1]


class L10nCoTaxLineCheck(models.Model):
    _name = 'l10n_co.tax.line.check'
    _description = 'Línea revisada por el agente'
    _order = 'id desc'

    move_line_id = fields.Many2one('account.move.line', 'Apunte', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='move_line_id.company_id', store=True)
    tax_kinds = fields.Char('Impuestos revisados', required=True)
    signature = fields.Char('Huella', required=True, help='Cambia si cambia la línea: entonces se vuelve a revisar.')
    result = fields.Selection([('ok', 'Sin observación'), ('observed', 'Con observación')], required=True)

    _line_uniq = models.Constraint('UNIQUE(move_line_id, tax_kinds)', 'La línea ya tiene revisión para esos impuestos.')


class L10nCoTaxReturnObservation(models.Model):
    _name = 'l10n_co.tax.return.observation'
    _description = 'Observación del anexo'
    _inherit = ['mail.thread']
    _order = 'severity_order, difference_abs desc, id'
    _check_company_auto = True

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='return_id.company_id', store=True)
    move_line_id = fields.Many2one('account.move.line', 'Apunte', ondelete='set null', index='btree_not_null')
    move_id = fields.Many2one('account.move', 'Documento', ondelete='set null', index='btree_not_null')
    partner_id = fields.Many2one('res.partner', 'Tercero')
    product_id = fields.Many2one('product.product', 'Producto')
    account_id = fields.Many2one('account.account', 'Cuenta')
    description = fields.Char('Descripción de la línea')
    base_amount = fields.Float('Base', digits=(16, 0), aggregator=None)
    issue_type = fields.Selection(ISSUE_TYPES, 'Tipo', required=True, default='other')
    concept_caused_id = fields.Many2one('l10n_co.tax.concept', 'Concepto causado')
    concept_suggested_id = fields.Many2one('l10n_co.tax.concept', 'Concepto sugerido')
    difference = fields.Float(
        'Diferencia', digits=(16, 0),
        help='Cuánto cambia el impuesto a declarar si se acepta: positivo, se declara más; negativo, menos.')
    difference_abs = fields.Float(compute='_compute_difference_abs', store=True)
    severity = fields.Selection(SEVERITIES, 'Severidad', required=True, default='warning', tracking=True)
    severity_order = fields.Integer(compute='_compute_severity_order', store=True)
    confidence = fields.Float('Confianza', digits=(16, 2), aggregator='avg')
    low_confidence = fields.Boolean('Baja confianza')
    explanation = fields.Text('Explicación')
    suggested_action = fields.Selection(ACTIONS, 'Acción sugerida', default='fix_before_filing')
    effect = fields.Text('Efecto por renglón', help='Renglón: cambio en pesos (JSON).')
    origin = fields.Selection(
        [('check', 'Control del asistente'), ('ai', 'Agente IA'), ('rule', 'Regla aprendida'), ('filing', 'Formulario presentado')],
        'Origen', required=True, default='check')
    state = fields.Selection(
        [('open', 'Abierta'), ('accepted', 'Aceptada'), ('discarded', 'Descartada')], 'Decisión',
        required=True, default='open', tracking=True)
    decision_reason = fields.Text('Motivo de la decisión', tracking=True)
    decided_by = fields.Many2one('res.users', 'Decidió', readonly=True)
    decided_at = fields.Datetime('Fecha de la decisión', readonly=True)
    rule_id = fields.Many2one('l10n_co.tax.rule', 'Regla', readonly=True)

    @api.depends('difference')
    def _compute_difference_abs(self):
        for observation in self:
            observation.difference_abs = abs(observation.difference)

    @api.depends('severity')
    def _compute_severity_order(self):
        order = {'critical': 0, 'warning': 1, 'info': 2}
        for observation in self:
            observation.severity_order = order.get(observation.severity, 3)

    @api.depends('issue_type', 'move_id', 'description')
    def _compute_display_name(self):
        types = dict(ISSUE_TYPES)
        for observation in self:
            observation.display_name = '%s · %s' % (types.get(observation.issue_type, ''), observation.move_id.name or observation.description or '')

    def _decide(self, decision, reason):
        if not (reason or '').strip() and decision == 'discarded':
            raise UserError(_('Escriba el motivo para descartar la observación.'))
        for observation in self:
            if observation.origin != 'filing' and observation.return_id.state not in ('draft', 'review'):
                raise UserError(_('La declaración %s ya está aprobada: la observación no se puede cambiar.', observation.return_id.name))
            if observation.origin == 'filing':
                observation.write({'state': decision, 'decision_reason': reason, 'decided_by': self.env.user.id,
                                   'decided_at': fields.Datetime.now()})
                continue
            rule = observation._learn(decision, reason)
            observation.write({'state': decision, 'decision_reason': reason, 'decided_by': self.env.user.id,
                               'decided_at': fields.Datetime.now(), 'rule_id': rule.id})
        self.return_id._compute_corrected_amounts()

    def _learn(self, decision, reason):
        """The decision becomes a rule: the next identical line does not go to the AI (CA-06)."""
        self.ensure_one()
        aml = self.move_line_id
        if not aml or not self.partner_id:
            return self.env['l10n_co.tax.rule']
        scope = 'partner_product' if aml.product_id else 'partner_account'
        kind = (self.concept_suggested_id or self.concept_caused_id).tax_kind or ''
        return self.env['l10n_co.tax.rule'].create({
            'company_id': self.company_id.id, 'state': 'learned' if decision == 'accepted' else 'rejected',
            'origin': decision, 'scope': scope, 'partner_id': self.partner_id.commercial_partner_id.id,
            'product_id': aml.product_id.id, 'account_id': aml.account_id.id, 'tax_kind': kind,
            'issue_type': self.issue_type, 'concept_from_id': self.concept_caused_id.id,
            'concept_to_id': self.concept_suggested_id.id, 'observation_id': self.id,
            'explanation': '%s\n%s' % (self.explanation or '', reason or ''),
        })

    def action_accept(self):
        return self._open_decision('accepted')

    def action_discard(self):
        return self._open_decision('discarded')

    def _open_decision(self, decision):
        return {
            'type': 'ir.actions.act_window', 'res_model': 'l10n_co.tax.observation.decision.wizard', 'view_mode': 'form',
            'target': 'new', 'name': _('Aceptar observación') if decision == 'accepted' else _('Descartar observación'),
            'context': {'default_observation_ids': self.ids, 'default_decision': decision},
        }

    def action_open_document(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.move_id.id, 'view_mode': 'form'}


class L10nCoTaxReturn(models.Model):
    _inherit = 'l10n_co.tax.return'

    observation_ids = fields.One2many('l10n_co.tax.return.observation', 'return_id', 'Observaciones', copy=False)
    observation_open_critical_count = fields.Integer('Críticas abiertas', compute='_compute_observation_counts', store=True)
    observation_open_count = fields.Integer('Observaciones abiertas', compute='_compute_observation_counts', store=True)
    ai_review_state = fields.Selection(
        [('none', 'Sin revisión de IA'), ('partial', 'Revisión de IA parcial'), ('done', 'Revisada por la IA')],
        'Revisión de IA', default='none', copy=False, readonly=True)
    ai_review_note = fields.Text('Nota de la revisión', copy=False, readonly=True)
    ai_reviewed_at = fields.Datetime('Revisada el', copy=False, readonly=True)
    ai_lines_sent = fields.Integer('Líneas enviadas a la IA', copy=False, readonly=True)
    ai_lines_skipped = fields.Integer('Líneas resueltas sin IA', copy=False, readonly=True)
    ai_run_count = fields.Integer('Llamadas a la IA', compute='_compute_ai_run_count')
    corrections_total = fields.Float('Cambio si se aceptan las correcciones', compute='_compute_corrections_total', digits=(16, 0))

    @api.depends('observation_ids.state', 'observation_ids.severity')
    def _compute_observation_counts(self):
        for tax_return in self:
            open_obs = tax_return.observation_ids.filtered(lambda o: o.state == 'open')
            tax_return.observation_open_count = len(open_obs)
            tax_return.observation_open_critical_count = len(open_obs.filtered(lambda o: o.severity == 'critical'))

    def _compute_ai_run_count(self):
        counts = dict(self.env['l10n_co.tax.ai.run'].sudo()._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)], ['res_id'], ['__count']))
        for tax_return in self:
            tax_return.ai_run_count = counts.get(tax_return.id, 0)

    @api.depends('line_ids.amount_corrected', 'line_ids.amount')
    def _compute_corrections_total(self):
        for tax_return in self:
            code = tax_return.form_id.payment_line_code
            line = tax_return.line_ids.filtered(lambda l: l.code == code)[:1]
            tax_return.corrections_total = line.amount_corrected - line.amount

    def _get_approval_blockers(self):
        reasons = super()._get_approval_blockers()
        if self.observation_open_critical_count:
            reasons.append(_('%s observación(es) crítica(s) abierta(s): acéptelas o descártelas con motivo.',
                             self.observation_open_critical_count))
        return reasons

    def action_open_ai_runs(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_tax_assistant_ai.action_l10n_co_tax_ai_run')
        action['domain'] = [('res_model', '=', self._name), ('res_id', '=', self.id)]
        return action

    def action_open_observations(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_tax_assistant_ai.action_l10n_co_tax_observation')
        action['domain'] = [('return_id', '=', self.id)]
        action['context'] = {'search_default_open': 1}
        return action

    # ── Generar con el agente ────────────────────────────────────────────

    def action_generate_with_agent(self):
        """Compute the return, run the controls and the AI review of the lines (CA-01, CA-04)."""
        self._check_state('draft', 'review')
        for tax_return in self:
            tax_return._compute_return()
            tax_return._review_lines(use_ai=True)
        return True

    def _compute_one(self, keep_manual):
        res = super()._compute_one(keep_manual)
        # The deterministic checks are cheap: they run on every computation; the AI only on demand
        self._review_lines(use_ai=False)
        return res

    def _review_kinds(self):
        return FORM_KINDS.get(self.form_type, ())

    def _review_candidates(self):
        """Journal items reviewed for this return: document lines with taxes of its kinds, and for withholding
        returns every expense line of vendor documents (a missing withholding has no tax)."""
        kinds = self._review_kinds()
        AML = self.env['account.move.line']
        base = self._base_domain()
        with_taxes = AML.search(base & Domain('tax_ids.l10n_co_tax_concept_id.tax_kind', 'in', list(kinds))
                                & Domain('tax_line_id', '=', False))
        candidates = with_taxes
        if self.form_type == 'f350':
            candidates |= AML.search(base & Domain('move_id.move_type', 'in', ('in_invoice', 'in_refund'))
                                     & Domain('display_type', '=', 'product') & Domain('account_id.account_type', 'in', (
                                         'expense', 'expense_direct_cost', 'asset_non_current', 'asset_fixed', 'asset_current')))
        if self.form_type == 'f300':
            candidates |= AML.search(base & Domain('move_id.move_type', 'in', ('out_invoice', 'out_refund'))
                                     & Domain('display_type', '=', 'product'))
        return candidates.filtered(lambda aml: aml.display_type in ('product', False) and not aml.tax_line_id)

    def _review_lines(self, use_ai):
        self.ensure_one()
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        # Open observations are rebuilt; decided ones are kept (with their decision and rule)
        self.observation_ids.filtered(lambda o: o.state == 'open' and o.origin != 'filing').unlink()
        decided = {(o.move_line_id.id, o.issue_type) for o in self.observation_ids}
        candidates = self._review_candidates()
        kinds = self._review_kinds()
        to_ai = self.env['account.move.line']
        skipped = 0
        for aml in candidates:
            concepts = aml.tax_ids.l10n_co_tax_concept_id.filtered(lambda c: (c.tax_kind or c.parent_id.tax_kind) in kinds)
            found = self._deterministic_findings(aml, concepts)
            rule = self.env['l10n_co.tax.rule']._find(aml, concepts, kinds)
            if rule.state == 'learned' and rule.concept_from_id in concepts and rule.concept_to_id:
                found.append(self._finding(aml, rule.issue_type or 'wrong_concept', 'critical', rule.concept_from_id,
                                           rule.concept_to_id, 1.0, _('Regla aprendida: %s', rule.name), 'rule'))
            for values in found:
                if (aml.id, values['issue_type']) not in decided:
                    self.env['l10n_co.tax.return.observation'].create(values)
            if rule or self._line_check_ok(aml, kinds):
                skipped += 1
                continue
            to_ai |= aml
        values = {'ai_lines_skipped': skipped}
        if use_ai:
            values.update(self._ai_review(to_ai, config, kinds, decided))
        self.with_context(l10n_co_tax_force_write=True).write(values)
        self._compute_corrected_amounts()

    # ── Controles determinísticos ────────────────────────────────────────

    def _finding(self, aml, issue_type, severity, concept_caused, concept_suggested, confidence, explanation, origin,
                 difference=None, action='fix_before_filing'):
        observation = {
            'return_id': self.id, 'move_line_id': aml.id, 'move_id': aml.move_id.id,
            'partner_id': aml.partner_id.commercial_partner_id.id, 'product_id': aml.product_id.id,
            'account_id': aml.account_id.id, 'description': (aml.name or '')[:250], 'base_amount': abs(aml.balance),
            'issue_type': issue_type, 'severity': severity, 'confidence': confidence, 'explanation': explanation,
            'origin': origin, 'concept_caused_id': concept_caused.id if concept_caused else False,
            'concept_suggested_id': concept_suggested.id if concept_suggested else False, 'suggested_action': action,
        }
        effect = self._observation_effect(aml, issue_type, concept_caused, concept_suggested, difference)
        observation['effect'] = json.dumps(effect)
        observation['difference'] = difference if difference is not None else self._effect_tax_difference(effect)
        return observation

    def _partner_obligations(self, partner):
        partner = partner.commercial_partner_id
        if 'dian_obligation_type_ids' not in partner._fields:
            return set()
        return set(partner._get_fiscal_values().mapped('dian_code'))

    def _deterministic_findings(self, aml, concepts):
        findings = []
        date = aml.date
        partner = aml.partner_id.commercial_partner_id
        obligations = self._partner_obligations(partner)
        base = abs(aml.balance)
        for tax in aml.tax_ids.filtered(lambda t: t.l10n_co_tax_concept_id in concepts):
            concept = tax.l10n_co_tax_concept_id
            kind = concept.tax_kind or concept.parent_id.tax_kind
            if kind != 'withholding' or aml.move_id.move_type not in ('in_invoice', 'in_refund', 'entry'):
                continue
            if 'O-15' in obligations:
                findings.append(self._finding(
                    aml, 'undue_withholding', 'critical', concept, self.env['l10n_co.tax.concept'], 1.0,
                    _('%s es autorretenedor (O-15): no se le practica retención en la fuente a título de renta.', partner.name),
                    'check', difference=-base * abs(tax.amount) / 100, action='supplier_note'))
                continue
            if 'O-47' in obligations:
                findings.append(self._finding(
                    aml, 'undue_withholding', 'critical', concept, self.env['l10n_co.tax.concept'], 1.0,
                    _('%s pertenece al régimen simple (O-47): no se le practica retención en la fuente (art. 911 E.T.).',
                      partner.name), 'check', difference=-base * abs(tax.amount) / 100, action='supplier_note'))
                continue
            rate = concept._get_rate(date, partner)
            if not rate:
                continue
            # The rate of the concept or of any of its specific concepts (e.g. freight at 1 % under services)
            allowed = set()
            for candidate in self.env['l10n_co.tax.concept'].search([('id', 'child_of', concept.id)]):
                candidate_rate = candidate._get_rate(date, partner)
                allowed |= {round(value, 4) for value in (candidate_rate.rate, candidate_rate.rate_non_declarant) if value}
            if rate.rate and round(abs(tax.amount), 4) not in allowed:
                findings.append(self._finding(
                    aml, 'wrong_rate', 'critical', concept, concept, 1.0,
                    _('La tarifa aplicada (%(applied)s %%) no es la vigente para %(concept)s: %(rate)s %% (%(norm)s).',
                      applied=abs(tax.amount), concept=concept.name, rate=rate.rate, norm=rate.norm or '-'),
                    'check', difference=base * (rate.rate - abs(tax.amount)) / 100))
            minimum = rate._get_base_min(date)
            document_base = sum(abs(line.balance) for line in aml.move_id.invoice_line_ids if tax in line.tax_ids)
            if minimum and document_base < minimum:
                findings.append(self._finding(
                    aml, 'below_minimum_base', 'warning', concept, self.env['l10n_co.tax.concept'], 1.0,
                    _('La base del documento (%(base)s) es menor que la base mínima de %(concept)s (%(min)s, %(uvt)s UVT): '
                      'la retención podría no proceder. Verifique si hay otros pagos al mismo tercero en el mes.',
                      base=self._format_amount(document_base), concept=concept.name, min=self._format_amount(minimum),
                      uvt=rate.base_min_uvt), 'check', difference=-base * abs(tax.amount) / 100, action='supplier_note'))
        if self.form_type == 'f300' and aml.move_id.move_type in ('out_invoice', 'out_refund') and not aml.tax_ids:
            findings.append(self._finding(
                aml, 'missing_tax', 'critical', self.env['l10n_co.tax.concept'], self.env['l10n_co.tax.concept'], 1.0,
                _('Venta sin impuesto: cada venta debe llevar su impuesto aunque sea de 0 %% (gravada, exenta, excluida o '
                  'no gravada) para ir al renglón que le corresponde del F300.'), 'check', difference=0.0))
        return findings

    # ── Revisión con IA ──────────────────────────────────────────────────

    def _line_signature(self, aml):
        parts = [aml.name or '', str(aml.product_id.id), str(aml.account_id.id), str(sorted(aml.tax_ids.ids)),
                 str(aml.partner_id.id), '%.2f' % aml.balance, str(aml.city_id.id if 'city_id' in aml._fields else '')]
        return hashlib.sha1('|'.join(parts).encode()).hexdigest()

    def _line_check_ok(self, aml, kinds):
        check = self.env['l10n_co.tax.line.check'].search(
            [('move_line_id', '=', aml.id), ('tax_kinds', '=', ','.join(kinds))], limit=1)
        return check and check.result == 'ok' and check.signature == self._line_signature(aml)

    def _save_line_check(self, aml, kinds, result):
        Check = self.env['l10n_co.tax.line.check']
        values = {'move_line_id': aml.id, 'tax_kinds': ','.join(kinds), 'signature': self._line_signature(aml), 'result': result}
        check = Check.search([('move_line_id', '=', aml.id), ('tax_kinds', '=', values['tax_kinds'])], limit=1)
        if check:
            check.write(values)
        else:
            Check.create(values)

    def _serialize_line(self, aml, config, pseudonyms):
        partner = aml.partner_id.commercial_partner_id
        if config.pseudonymize_vat:
            partner_ref = pseudonyms.setdefault(partner.id, 'T%03d' % (len(pseudonyms) + 1))
        else:
            partner_ref = partner.vat or str(partner.id)
        return {
            'line_id': aml.id,
            'document_type': aml.move_id.move_type,
            'date': str(aml.date),
            'description': aml.name or '',
            'product': aml.product_id.display_name or '',
            'product_category': aml.product_id.categ_id.complete_name or '',
            'account': '%s %s' % (aml.account_id.code, aml.account_id.name),
            'analytic': list((aml.analytic_distribution or {}).keys()),
            'city': (aml.city_id or aml.move_id.city_id).name if 'city_id' in aml._fields else '',
            'amount': abs(aml.balance),
            'partner': {
                'ref': partner_ref, 'name': partner.name if not config.pseudonymize_vat else partner_ref,
                'is_company': bool(partner.is_company),
                'ciiu': ('%s %s' % (partner.classification_id.code, partner.classification_id.name))
                if 'classification_id' in partner._fields and partner.classification_id else '',
                'obligations': sorted(self._partner_obligations(partner)),
                'vat_regime': partner.dian_fiscal_regimen if 'dian_fiscal_regimen' in partner._fields else '',
                'city': partner.city_id.name if 'city_id' in partner._fields else partner.city or '',
                'country': partner.country_id.code or '',
            },
            'taxes': [{'name': tax.name, 'rate': tax.amount, 'concept': tax.l10n_co_tax_concept_id.code or ''}
                      for tax in aml.tax_ids],
        }

    def _concept_table(self, kinds):
        concepts = self.env['l10n_co.tax.concept'].search([('tax_kind', 'in', list(kinds))])
        table = []
        for concept in concepts:
            rate = concept._get_rate(self.date_to)
            table.append({
                'code': concept.code, 'name': concept.name, 'kind': concept.tax_kind,
                'form_concept': concept.parent_id.code or '', 'keywords': concept.keywords or '',
                'examples': concept.examples or '', 'rate': rate.rate if rate else None,
                'rate_non_declarant': rate.rate_non_declarant if rate else None,
                'min_base_uvt': rate.base_min_uvt if rate else None, 'norm': concept.norm or '',
            })
        return table

    def _ai_schema(self):
        return {
            'type': 'object',
            'properties': {
                'observations': {'type': 'array', 'items': {
                    'type': 'object',
                    'properties': {
                        'line_id': {'type': 'integer'},
                        'issue_type': {'type': 'string', 'enum': [key for key, _label in ISSUE_TYPES]},
                        'concept_caused': {'type': 'string'},
                        'concept_suggested': {'type': 'string'},
                        'severity': {'type': 'string', 'enum': ['critical', 'warning', 'info']},
                        'confidence': {'type': 'number'},
                        'explanation': {'type': 'string'},
                        'suggested_action': {'type': 'string', 'enum': [key for key, _label in ACTIONS]},
                    },
                    'required': ['line_id', 'issue_type', 'concept_suggested', 'severity', 'confidence', 'explanation',
                                 'suggested_action', 'concept_caused'],
                    'additionalProperties': False,
                }},
                'reviewed_line_ids': {'type': 'array', 'items': {'type': 'integer'}},
            },
            'required': ['observations', 'reviewed_line_ids'],
            'additionalProperties': False,
        }

    def _ai_review(self, lines, config, kinds, decided):
        """Send the lines without a rule to the review agent, in batches; stop at the token limits (CA-04)."""
        result = {'ai_lines_sent': 0, 'ai_reviewed_at': fields.Datetime.now()}
        if not lines:
            return dict(result, ai_review_state='done', ai_review_note=_('Todas las líneas se resolvieron con reglas o ya estaban revisadas.'))
        if not config:
            return dict(result, ai_review_state='none', ai_review_note=_('Falta la configuración del asistente.'))
        Concept = self.env['l10n_co.tax.concept']
        Run = self.env['l10n_co.tax.ai.run'].sudo()
        table = self._concept_table(kinds)
        pseudonyms = {}
        context_message = _('Declaración: %(form)s del periodo %(period)s. Compañía declarante: persona %(type)s, CIIU %(ciiu)s, '
                            'ciudad %(city)s. Tabla de conceptos vigente (JSON):\n%(table)s',
                            form=dict(self._fields['form_type'].selection)[self.form_type], period=self.period_name,
                            type=_('jurídica') if self.company_id.partner_id.is_company else _('natural'),
                            ciiu=self.company_id.partner_id.classification_id.display_name
                            if 'classification_id' in self.company_id.partner_id._fields else '',
                            city=self.company_id.partner_id.city_id.name if 'city_id' in self.company_id.partner_id._fields else '',
                            table=json.dumps(table, ensure_ascii=False))
        sent, partial_reason = 0, ''
        batches = [lines[i:i + AI_BATCH] for i in range(0, len(lines), AI_BATCH)]
        for batch in batches:
            used = sum(Run.search([('res_model', '=', self._name), ('res_id', '=', self.id)]).mapped('total_tokens'))
            if config.token_limit_return and used >= config.token_limit_return:
                partial_reason = _('se alcanzó el límite de tokens de la declaración (%s)', config.token_limit_return)
                break
            payload = [self._serialize_line(aml, config, pseudonyms) for aml in batch]
            prompt = _('Revise el concepto tributario de cada línea. Devuelva una observación solo para las líneas cuyo '
                       'concepto, tarifa o tratamiento no corresponde, y en reviewed_line_ids todas las líneas revisadas. '
                       'Use los códigos de la tabla de conceptos.\nLíneas (JSON):\n%s', json.dumps(payload, ensure_ascii=False))
            try:
                answer = config._ai_request('review', prompt, schema=self._ai_schema(), record=self,
                                            context_message=context_message)
            except TokenLimitReached:
                partial_reason = _('se alcanzó el límite de tokens del mes')
                break
            except Exception as error:  # noqa: BLE001 - the return is computed anyway; the review stays partial
                _logger.warning('Tax assistant review failed for %s: %s', self.name, error)
                partial_reason = str(error)
                break
            sent += len(batch)
            observed = set()
            for item in answer.get('observations', []):
                aml = batch.filtered(lambda line: line.id == item.get('line_id'))
                if not aml or (aml.id, item.get('issue_type')) in decided:
                    continue
                caused = Concept.search([('code', '=', item.get('concept_caused'))], limit=1) or \
                    aml.tax_ids.l10n_co_tax_concept_id.filtered(lambda c: (c.tax_kind or c.parent_id.tax_kind) in kinds)[:1]
                suggested = Concept.search([('code', '=', item.get('concept_suggested'))], limit=1)
                severity = item.get('severity') or 'warning'
                confidence = float(item.get('confidence') or 0)
                explanation = item.get('explanation') or ''
                low = confidence < (config.confidence_threshold or 0)
                if low and severity == 'critical':
                    severity = 'warning'
                    explanation = _('Baja confianza (%(conf).0f %%). %(text)s', conf=confidence * 100, text=explanation)
                values = self._finding(aml, item.get('issue_type') or 'other', severity, caused, suggested, confidence,
                                       explanation, 'ai', action=item.get('suggested_action') or 'fix_before_filing')
                values['low_confidence'] = low
                self.env['l10n_co.tax.return.observation'].create(values)
                observed.add(aml.id)
            for aml in batch:
                self._save_line_check(aml, kinds, 'observed' if aml.id in observed else 'ok')
        result['ai_lines_sent'] = sent
        if partial_reason:
            note = _('Revisión de IA parcial: %(reason)s. %(sent)s de %(total)s líneas revisadas; la declaración se calculó '
                     'completa con la contabilidad.', reason=partial_reason, sent=sent, total=len(lines))
            self.message_post(body=note)
            return dict(result, ai_review_state='partial', ai_review_note=note)
        return dict(result, ai_review_state='done',
                    ai_review_note=_('%(sent)s línea(s) revisadas por la IA.', sent=sent))

    # ── Efecto de las observaciones en los renglones ─────────────────────

    def _lines_for_concept(self, concept, method, aml):
        """Form lines of this return that sum ``concept`` with ``method`` for the partner type of ``aml``."""
        if not concept:
            return self.env['l10n_co.tax.form.line']
        partner = aml.partner_id.commercial_partner_id
        partner_type = 'company' if partner.is_company or not partner else 'person'
        refund = aml.move_id.move_type in ('out_refund', 'in_refund')
        result = self.env['l10n_co.tax.form.line']
        for form_line in self.form_id.line_ids.filtered(lambda l: l.compute_method == method):
            family = self.env['l10n_co.tax.concept'].search([('id', 'child_of', form_line.concept_ids.ids)])
            if concept not in family:
                continue
            if form_line.partner_type not in ('all', partner_type) and concept.tax_kind != 'self_withholding':
                continue
            if (form_line.move_scope == 'invoices' and refund) or (form_line.move_scope == 'refunds' and not refund):
                continue
            result |= form_line
        return result

    def _observation_effect(self, aml, issue_type, caused, suggested, difference):
        """{line code: change in pesos} if the observation is accepted."""
        effect = defaultdict(float)
        base = abs(aml.balance)
        tax_now = 0.0
        if caused:
            tax_lines = aml.move_id.line_ids.filtered(lambda l: l.tax_line_id.l10n_co_tax_concept_id == caused)
            share = base / (sum(abs(l.balance) for l in aml.move_id.invoice_line_ids
                                if caused in l.tax_ids.l10n_co_tax_concept_id) or base or 1)
            tax_now = abs(sum(tax_lines.mapped('balance'))) * share
        if issue_type in ('wrong_concept', 'wrong_vat_rate') and caused and suggested and caused != suggested:
            rate = suggested._get_rate(aml.date, aml.partner_id)
            tax_new = base * (rate.rate if rate else 0) / 100
            for line in self._lines_for_concept(caused, 'concept_base', aml):
                effect[line.code] -= base
            for line in self._lines_for_concept(caused, 'concept_tax', aml):
                effect[line.code] -= tax_now
            for line in self._lines_for_concept(suggested, 'concept_base', aml):
                effect[line.code] += base
            for line in self._lines_for_concept(suggested, 'concept_tax', aml):
                effect[line.code] += tax_new
        elif issue_type == 'missing_withholding' and suggested:
            rate = suggested._get_rate(aml.date, aml.partner_id)
            for line in self._lines_for_concept(suggested, 'concept_base', aml):
                effect[line.code] += base
            for line in self._lines_for_concept(suggested, 'concept_tax', aml):
                effect[line.code] += difference if difference is not None else base * (rate.rate if rate else 0) / 100
        elif issue_type in ('undue_withholding', 'below_minimum_base', 'undue_vat_deductible') and caused:
            for line in self._lines_for_concept(caused, 'concept_base', aml):
                effect[line.code] -= base
            for line in self._lines_for_concept(caused, 'concept_tax', aml):
                effect[line.code] -= tax_now
        elif issue_type == 'wrong_rate' and caused and difference:
            for line in self._lines_for_concept(caused, 'concept_tax', aml):
                effect[line.code] += difference
        return {code: round(value, 2) for code, value in effect.items() if value}

    def _effect_tax_difference(self, effect):
        if not effect:
            return 0.0
        codes = set(self.form_id.line_ids.filtered(lambda l: l.compute_method == 'concept_tax').mapped('code'))
        return sum(value for code, value in effect.items() if code in codes)

    def _compute_corrected_amounts(self):
        """Value of every line if the open and accepted observations are applied (CA-05)."""
        for tax_return in self:
            deltas = defaultdict(float)
            for observation in tax_return.observation_ids.filtered(lambda o: o.state in ('open', 'accepted')):
                for code, value in json.loads(observation.effect or '{}').items():
                    deltas[code] += value
            values, corrected = {}, {}
            lines_by_form_line = {line.form_line_id.id: line for line in tax_return.line_ids if line.form_line_id}
            for form_line in tax_return.form_id.line_ids._get_computation_order():
                line = lines_by_form_line.get(form_line.id)
                if not line:
                    continue
                if form_line.compute_method == 'formula':
                    amount = evaluate_formula(form_line.formula, values) * int(form_line.sign)
                else:
                    amount = line.amount_unrounded + deltas.get(form_line.code, 0.0) * int(form_line.sign)
                values[form_line.code] = form_line._round(amount)
                corrected[line.id] = values[form_line.code]
            for line in tax_return.line_ids:
                if line.id in corrected and line.amount_corrected != corrected[line.id]:
                    line.with_context(l10n_co_tax_computing=True).amount_corrected = corrected[line.id]


class AccountMove(models.Model):
    _inherit = 'account.move'

    l10n_co_tax_observation_count = fields.Integer(
        'Observaciones tributarias abiertas', compute='_compute_l10n_co_tax_observation_count')

    def _compute_l10n_co_tax_observation_count(self):
        counts = dict(self.env['l10n_co.tax.return.observation'].sudo()._read_group(
            [('move_id', 'in', self.ids), ('state', '=', 'open')], ['move_id'], ['__count']))
        for move in self:
            move.l10n_co_tax_observation_count = counts.get(move, 0)

    def action_open_l10n_co_tax_observations(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_tax_assistant_ai.action_l10n_co_tax_observation')
        action['domain'] = [('move_id', '=', self.id)]
        return action
