# -*- coding: utf-8 -*-
"""Fase 3: relación cuenta → concepto y columna.

Las propuestas salen de la relación aprobada en años anteriores, de las reglas aprendidas y,
si está instalado el asistente, de la IA. Nada llega a las cuentas del concepto sin aprobación.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MagMediaAccountProposal(models.Model):
    _name = 'mag.media.account.proposal'
    _description = 'Propuesta de relación de cuenta para medios magnéticos'
    _order = 'tax_year desc, state, confidence_order, account_code, id'

    tax_year = fields.Integer('Año gravable', aggregator=None, required=True, index=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    account_id = fields.Many2one('account.account', 'Cuenta', required=True, ondelete='cascade', index=True)
    account_code = fields.Char('Código', compute='_compute_account_info', store=True)
    account_name = fields.Char('Nombre de la cuenta', compute='_compute_account_info', store=True)
    debit = fields.Float('Débitos del año')
    credit = fields.Float('Créditos del año')
    balance = fields.Float('Saldo del año')
    kind = fields.Selection([('map', 'Relacionar'), ('unmap', 'Quitar del concepto'), ('exclude', 'No se reporta')],
                            string='Propuesta',
                            required=True, default='map')
    format_id = fields.Many2one('mag.media', 'Formato', ondelete='cascade',
                                domain="[('tax_year', '=', tax_year)]")
    line_id = fields.Many2one('mag.media.lines', 'Concepto', ondelete='cascade',
                              domain="[('magnetic_id', '=', format_id)]")
    concept_col_id = fields.Many2one('mag.media.lines.concepts', 'Columna', ondelete='cascade',
                                     domain="[('line_id', '=', line_id)]")
    confidence = fields.Selection([('high', 'Alta'), ('medium', 'Media'), ('low', 'Baja')],
                                  string='Confianza', required=True, default='medium')
    confidence_order = fields.Integer(compute='_compute_confidence_order', store=True)
    justification = fields.Char('Justificación')
    source = fields.Selection([
        ('history', 'Relación aprobada en años anteriores'),
        ('rule', 'Regla aprendida'),
        ('ai', 'Asistente de IA'),
        ('manual', 'Manual'),
    ], string='Origen', required=True, default='manual')
    lesson_id = fields.Many2one('mag.media.lesson', 'Regla usada', ondelete='set null')
    state = fields.Selection([
        ('proposed', 'Propuesta'),
        ('approved', 'Aprobada'),
        ('rejected', 'Rechazada'),
    ], string='Estado', required=True, default='proposed', index=True)
    decided_by_id = fields.Many2one('res.users', 'Decidida por', readonly=True)
    decided_on = fields.Datetime('Decidida el', readonly=True)
    rejection_reason = fields.Char('Motivo del rechazo')

    @api.depends('account_id')
    def _compute_account_info(self):
        for proposal in self:
            proposal.account_code = proposal.account_id.code
            proposal.account_name = proposal.account_id.name

    @api.depends('account_code', 'concept_col_id', 'kind')
    def _compute_display_name(self):
        for proposal in self:
            if proposal.kind == 'exclude':
                target = _('No se reporta')
            elif proposal.kind == 'unmap':
                target = _('quitar de %s') % (proposal.concept_col_id.display_name or '')
            else:
                target = proposal.concept_col_id.display_name
            proposal.display_name = '%s → %s' % (proposal.account_code or '', target or '')

    @api.depends('confidence')
    def _compute_confidence_order(self):
        order = {'low': 0, 'medium': 1, 'high': 2}
        for proposal in self:
            proposal.confidence_order = order.get(proposal.confidence, 1)

    @api.onchange('concept_col_id')
    def _onchange_concept_col_id(self):
        if self.concept_col_id:
            self.line_id = self.concept_col_id.line_id
            self.format_id = self.concept_col_id.line_id.magnetic_id

    @api.constrains('kind', 'concept_col_id', 'format_id', 'tax_year')
    def _check_target(self):
        for proposal in self:
            if proposal.kind in ('map', 'unmap') and not proposal.concept_col_id:
                raise UserError(_('Indique el concepto y la columna de la cuenta %s.') % proposal.account_code)
            if proposal.format_id and proposal.format_id.tax_year != proposal.tax_year:
                raise UserError(_('El formato de la propuesta debe ser del año gravable %s.') % proposal.tax_year)

    # ── Decisiones ──────────────────────────────────────────────────────────

    def action_approve(self):
        proposals = self.filtered(lambda p: p.state == 'proposed')
        if len(proposals) > 1 and proposals.filtered(lambda p: p.confidence == 'low'):
            raise UserError(_('Hay propuestas de confianza baja en la selección. Revíselas y apruébelas una '
                              'por una: no se aprueban en bloque.'))
        now = fields.Datetime.now()
        for proposal in proposals:
            if proposal.kind == 'map':
                concept = proposal.concept_col_id
                concept.account_ids = [(4, proposal.account_id.id)]
                concept.line_id.magnetic_id.message_post(body=_(
                    'Cuenta %(account)s relacionada con el concepto %(concept)s columna %(col)s '
                    '(origen: %(source)s, confianza: %(conf)s). %(why)s',
                    account=proposal.account_id.display_name, concept=concept.line_id.code,
                    col=concept.sequence, source=dict(self._fields['source'].selection).get(proposal.source),
                    conf=dict(self._fields['confidence'].selection).get(proposal.confidence),
                    why=proposal.justification or ''))
            elif proposal.kind == 'unmap':
                concept = proposal.concept_col_id
                concept.account_ids = [(3, proposal.account_id.id)]
                concept.line_id.magnetic_id.message_post(body=_(
                    'Cuenta %(account)s retirada del concepto %(concept)s columna %(col)s '
                    '(origen: %(source)s). %(why)s',
                    account=proposal.account_id.display_name, concept=concept.line_id.code, col=concept.sequence,
                    source=dict(self._fields['source'].selection).get(proposal.source),
                    why=proposal.justification or ''))
            if proposal.lesson_id:
                proposal.lesson_id._mark_used()
            proposal.write({'state': 'approved', 'decided_by_id': self.env.user.id, 'decided_on': now})
        return True

    def action_reject(self):
        self.filtered(lambda p: p.state == 'proposed').write({
            'state': 'rejected', 'decided_by_id': self.env.user.id, 'decided_on': fields.Datetime.now()})
        return True

    def action_reset(self):
        """Devuelve a propuesta. Si estaba aprobada, quita la cuenta del concepto."""
        for proposal in self.filtered(lambda p: p.state != 'proposed'):
            if proposal.state == 'approved' and proposal.kind == 'map' and proposal.concept_col_id:
                proposal.concept_col_id.account_ids = [(3, proposal.account_id.id)]
            if proposal.state == 'approved' and proposal.kind == 'unmap' and proposal.concept_col_id:
                proposal.concept_col_id.account_ids = [(4, proposal.account_id.id)]
            proposal.write({'state': 'proposed', 'decided_by_id': False, 'decided_on': False})
        return True

    def action_correct(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Corregir la propuesta'),
            'res_model': 'mag.media.proposal.correct.wizard',
            'views': [[False, 'form']],
            'target': 'new',
            'context': {'default_proposal_id': self.id},
        }

    # ── Generación determinística ───────────────────────────────────────────

    @api.model
    def _year_formats(self, year):
        formats = self.env['mag.media'].search([('tax_year', '=', year)])
        if not formats:
            raise UserError(_('No hay configuración para el año gravable %s. Créela con "Crear año gravable".')
                            % year)
        return formats

    @api.model
    def _candidate_accounts(self, year, date_from=None, date_to=None):
        """Cuentas con movimiento en el año que no están relacionadas ni excluidas ni propuestas."""
        formats = self._year_formats(year)
        date_from = date_from or fields.Date.to_date('%s-01-01' % year)
        date_to = date_to or fields.Date.to_date('%s-12-31' % year)
        mapped = self.env['account.account']
        for report in formats:
            mapped |= report._mapped_accounts()
        excluded = self.search([('kind', '=', 'exclude'), ('state', '=', 'approved'),
                                ('tax_year', '<=', year), ('company_id', '=', self.env.company.id)]).account_id
        pending = self.search([('tax_year', '=', year), ('state', '=', 'proposed'),
                               ('company_id', '=', self.env.company.id)]).account_id
        rejected = self.search([('tax_year', '=', year), ('state', '=', 'rejected'),
                                ('company_id', '=', self.env.company.id)])
        groups = self.env['account.move.line']._read_group(
            [('parent_state', '=', 'posted'), ('company_id', '=', self.env.company.id),
             ('date', '>=', date_from), ('date', '<=', date_to)],
            ['account_id'], ['debit:sum', 'credit:sum', 'balance:sum'])
        result = []
        for account, debit, credit, balance in groups:
            if account in mapped or account in excluded or account in pending:
                continue
            if not round(debit, 2) and not round(credit, 2):
                continue
            result.append({'account': account, 'debit': debit, 'credit': credit, 'balance': balance,
                           'rejected': rejected.filtered(lambda p: p.account_id == account)})
        return result

    @api.model
    def _target_concept(self, year, format_code, concept_code, column_key):
        return self.env['mag.media.lines.concepts'].search([
            ('line_id.magnetic_id.tax_year', '=', year),
            ('line_id.magnetic_id.code', '=', format_code),
            ('line_id.code', '=', concept_code),
            ('sequence', '=', column_key),
        ], limit=1)

    @api.model
    def _propose_deterministic(self, year):
        """Propone desde la relación aprobada de años anteriores y desde las reglas aprendidas.
        Devuelve (propuestas creadas, candidatos que quedan para la IA)."""
        candidates = self._candidate_accounts(year)
        created = self.browse()
        remaining = []
        for cand in candidates:
            account = cand['account']
            base = {'tax_year': year, 'account_id': account.id, 'debit': cand['debit'],
                    'credit': cand['credit'], 'balance': cand['balance']}
            vals_list = []
            history = self.search([('account_id', '=', account.id), ('state', '=', 'approved'),
                                   ('tax_year', '<', year), ('company_id', '=', self.env.company.id)],
                                  order='tax_year desc')
            last_year = history[:1].tax_year
            for old in history.filtered(lambda p: p.tax_year == last_year and p.kind == 'map'):
                concept = self._target_concept(year, old.format_id.code, old.line_id.code, old.concept_col_id.sequence)
                if concept:
                    vals_list.append(dict(base, concept_col_id=concept.id, line_id=concept.line_id.id,
                                          format_id=concept.line_id.magnetic_id.id, confidence='high',
                                          source='history',
                                          justification=_('Aprobada en %s para el mismo concepto.') % last_year))
            if not vals_list:
                rule = self.env['mag.media.lesson']._rule_for_account(account.code)
                if rule:
                    concept = self._target_concept(year, rule.format_code, rule.concept_code, rule.column_key)
                    if concept:
                        vals_list.append(dict(base, concept_col_id=concept.id, line_id=concept.line_id.id,
                                              format_id=concept.line_id.magnetic_id.id, confidence='high',
                                              source='rule', lesson_id=rule.id,
                                              justification=(rule.name or '')[:200]))
            if vals_list:
                created |= self.create(vals_list)
            else:
                remaining.append(cand)
        return created, remaining

    @api.model
    def action_propose_from_history(self, year=None):
        year = year or self.env.context.get('default_tax_year') or fields.Date.today().year - 1
        created, remaining = self._propose_deterministic(year)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Relación de cuentas %s', year),
                'message': _('%(n)s propuestas desde años anteriores y reglas. %(r)s cuentas con movimiento '
                             'siguen sin relacionar.', n=len(created), r=len(remaining)),
                'type': 'info',
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class MagMediaProposalCorrectWizard(models.TransientModel):
    _name = 'mag.media.proposal.correct.wizard'
    _description = 'Corregir propuesta de relación de cuenta'

    proposal_id = fields.Many2one('mag.media.account.proposal', 'Propuesta', required=True)
    tax_year = fields.Integer(related='proposal_id.tax_year')
    kind = fields.Selection([('map', 'Relacionar'), ('exclude', 'No se reporta')], 'Decisión', default='map',
                            required=True)
    concept_col_id = fields.Many2one(
        'mag.media.lines.concepts', 'Concepto y columna correctos',
        domain="[('line_id.magnetic_id.tax_year', '=', tax_year)]")
    reason = fields.Char('Por qué', required=True,
                         help='Queda como lección para el asistente y el equipo.')
    learn_rule = fields.Boolean(
        'Aplicar a cuentas parecidas', default=True,
        help='Crea una regla aprendida por prefijo para que las cuentas que empiecen igual se propongan '
             'en este concepto.')
    account_prefix = fields.Char('Prefijo', default=lambda self: self._default_prefix())

    def _default_prefix(self):
        proposal = self.env['mag.media.account.proposal'].browse(self.env.context.get('default_proposal_id'))
        return (proposal.account_id.code or '')[:4]

    def action_apply(self):
        self.ensure_one()
        proposal = self.proposal_id
        if self.kind == 'map' and not self.concept_col_id:
            raise UserError(_('Elija el concepto y la columna correctos.'))
        if proposal.state == 'approved':
            proposal.action_reset()
        if proposal.state == 'proposed':
            proposal.write({'state': 'rejected', 'rejection_reason': self.reason,
                            'decided_by_id': self.env.user.id, 'decided_on': fields.Datetime.now()})
        concept = self.concept_col_id
        new = proposal.copy({
            'kind': self.kind,
            'concept_col_id': concept.id if self.kind == 'map' else False,
            'line_id': concept.line_id.id if self.kind == 'map' else False,
            'format_id': concept.line_id.magnetic_id.id if self.kind == 'map' else False,
            'confidence': 'high', 'source': 'manual', 'justification': self.reason, 'state': 'proposed',
        })
        new.action_approve()
        old_target = proposal.concept_col_id and '%s/%s/%s' % (
            proposal.format_id.code, proposal.line_id.code, proposal.concept_col_id.sequence) or _('no reportar')
        new_target = concept and '%s/%s/%s' % (
            concept.line_id.magnetic_id.code, concept.line_id.code, concept.sequence) or _('no reportar')
        lesson_vals = {
            'name': _('%(acc)s va a %(new)s, no a %(old)s', acc=proposal.account_code, new=new_target, old=old_target),
            'content': _('La cuenta %(acc)s (%(name)s) se relaciona con %(new)s y no con %(old)s. Motivo: %(why)s',
                         acc=proposal.account_code, name=proposal.account_name, new=new_target, old=old_target,
                         why=self.reason),
            'origin': 'proposal',
            'state': 'learned',
            'approved_by_id': self.env.user.id,
            'approved_on': fields.Datetime.now(),
            'tax_year': proposal.tax_year,
        }
        if self.learn_rule and self.kind == 'map' and self.account_prefix:
            lesson_vals.update({
                'kind': 'rule', 'account_prefix': self.account_prefix,
                'format_code': concept.line_id.magnetic_id.code, 'concept_code': concept.line_id.code,
                'column_key': concept.sequence,
            })
        else:
            lesson_vals.update({'kind': 'correction', 'account_prefix': proposal.account_code,
                                'format_code': concept.line_id.magnetic_id.code if concept else False})
        self.env['mag.media.lesson'].create(lesson_vals)
        return {'type': 'ir.actions.act_window_close'}


class MagMediaProposeWizard(models.TransientModel):
    _name = 'mag.media.propose.wizard'
    _description = 'Proponer relación de cuentas'

    tax_year = fields.Integer('Año gravable', aggregator=None, required=True, default=lambda self: fields.Date.today().year - 1)
    pending_count = fields.Integer('Cuentas con movimiento sin relacionar', compute='_compute_pending_count')

    @api.depends('tax_year')
    def _compute_pending_count(self):
        Proposal = self.env['mag.media.account.proposal']
        for wizard in self:
            try:
                wizard.pending_count = len(Proposal._candidate_accounts(wizard.tax_year))
            except UserError:
                wizard.pending_count = 0

    def _propose(self):
        """Paso determinístico. El asistente de IA extiende este método para proponer el resto."""
        created, remaining = self.env['mag.media.account.proposal']._propose_deterministic(self.tax_year)
        return created, remaining

    def action_propose(self):
        self.ensure_one()
        created, remaining = self._propose()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'l10n_co_magnetic_media.mag_media_account_proposal_action')
        action['domain'] = [('tax_year', '=', self.tax_year)]
        action['context'] = {'search_default_proposed': 1, 'default_tax_year': self.tax_year}
        if remaining:
            action['help'] = _('%s cuentas con movimiento siguen sin propuesta.') % len(remaining)
        return action
