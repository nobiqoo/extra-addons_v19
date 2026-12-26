# -*- coding: utf-8 -*-
"""
Learning a municipality from its tax statute: the statute agent reads the documents (statute,
amending agreements, calendar) and proposes the ICA and ReteICA settings with the article and page
of every value. Nothing is applied until the accountant approves; the approval creates a new
version of the municipality from its validity date and keeps the previous one.
"""
import base64
import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError

PROPOSAL_FIELDS = [
    ('ica_periodicity', 'Periodicidad del ICA'),
    ('ica_bimonthly_uvt', 'ICA bimestral desde (UVT de impuesto del año anterior)'),
    ('ads_rate', 'Avisos y tableros (% del ICA)'),
    ('bomberil_rate', 'Sobretasa bomberil (%)'),
    ('bomberil_base', 'Base de la sobretasa bomberil'),
    ('bomberil_min_income_uvt', 'Sobretasa bomberil desde ingresos netos (UVT)'),
    ('advance_rate', 'Anticipo (% del impuesto)'),
    ('discount_rate', 'Descuento por pronto pago (%)'),
    ('discount_note', 'Condición del descuento'),
    ('reteica_periodicity', 'Periodicidad de ReteICA'),
    ('reteica_base_goods_uvt', 'Base mínima ReteICA compras (UVT)'),
    ('reteica_base_services_uvt', 'Base mínima ReteICA servicios (UVT)'),
]
SELECTION_VALUES = {
    'ica_periodicity': ('monthly', 'bimonthly', 'four_monthly', 'annual'),
    'reteica_periodicity': ('monthly', 'bimonthly', 'four_monthly', 'annual'),
    'bomberil_base': ('ica', 'ica_ads'),
}


class L10nCoTaxMunicipality(models.Model):
    _inherit = 'l10n_co.tax.municipality'

    statute_attachment_ids = fields.Many2many(
        'ir.attachment', 'l10n_co_tax_municipality_statute_rel', 'municipality_id', 'attachment_id',
        'Estatuto y acuerdos', help='Documentos que soportan esta versión; el agente los consulta para responder preguntas.')
    learning_notes = fields.Text(
        'Correcciones del contador', help='Correcciones hechas a las propuestas del agente: se le dan como criterio la '
                                         'próxima vez que lea un acuerdo de este municipio.')

    def action_learn_statute(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'l10n_co.tax.statute.learn.wizard', 'view_mode': 'form',
                'target': 'new', 'name': _('Aprender del estatuto'),
                'context': {'default_city_id': self.city_id.id, 'default_municipality_id': self.id}}

    def action_ask_statute(self):
        self.ensure_one()
        if not self.statute_attachment_ids:
            raise UserError(_('Cargue primero el estatuto con "Aprender del estatuto".'))
        return {'type': 'ir.actions.act_window', 'res_model': 'l10n_co.tax.statute.question.wizard', 'view_mode': 'form',
                'target': 'new', 'name': _('Preguntar al estatuto'), 'context': {'default_municipality_id': self.id}}


class L10nCoTaxStatuteProposal(models.Model):
    _name = 'l10n_co.tax.statute.proposal'
    _description = 'Propuesta de configuración desde el estatuto'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Propuesta', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    city_id = fields.Many2one('res.city', 'Municipio', required=True)
    municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Versión vigente', help='La que se compara con la propuesta.')
    new_municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Versión creada', readonly=True)
    date_from = fields.Date('Vigente desde', required=True)
    norm = fields.Char('Norma')
    state = fields.Selection([('draft', 'Por revisar'), ('approved', 'Aprobada'), ('cancelled', 'Descartada')],
                             'Estado', default='draft', required=True, tracking=True)
    attachment_ids = fields.Many2many('ir.attachment', 'l10n_co_tax_statute_proposal_attachment_rel', 'proposal_id',
                                      'attachment_id', 'Documentos')
    summary = fields.Text('Resumen del agente')
    open_questions = fields.Text('Preguntas abiertas', help='Lo que los documentos no aclaran: queda sin valor.')
    line_ids = fields.One2many('l10n_co.tax.statute.proposal.line', 'proposal_id', 'Valores propuestos')
    activity_ids = fields.One2many('l10n_co.tax.statute.proposal.activity', 'proposal_id', 'Tarifas por actividad')
    approved_by = fields.Many2one('res.users', 'Aprobada por', readonly=True)

    @api.depends('city_id', 'date_from')
    def _compute_name(self):
        for proposal in self:
            proposal.name = _('%(city)s desde %(date)s', city=proposal.city_id.name or '', date=proposal.date_from or '')

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_approve(self):
        """Create the new version of the municipality with the accepted values (and close the previous one)."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_('La propuesta ya fue aprobada o descartada.'))
        Municipality = self.env['l10n_co.tax.municipality']
        current = self.municipality_id
        values = {}
        if current:
            values = current.copy_data({'date_from': self.date_from, 'date_to': False, 'activity_ids': []})[0]
        values.update({'city_id': self.city_id.id, 'date_from': self.date_from, 'date_to': False,
                       'company_id': current.company_id.id if current else self.company_id.id,
                       'norm': self.norm or (current.norm if current else False)})
        corrections = []
        for line in self.line_ids.filtered('apply'):
            values[line.field_name] = line._typed_value()
            if line.value_ai != line.value:
                corrections.append(_('%(field)s: el agente propuso %(ai)s y el contador dejó %(value)s.',
                                     field=line.field_label, ai=line.value_ai or '-', value=line.value or '-'))
        activities = []
        kept = set()
        for activity in self.activity_ids.filtered(lambda a: a.apply and a.classification_id):
            activities.append((0, 0, {'classification_id': activity.classification_id.id, 'local_code': activity.local_code,
                                      'rate_per_mil': activity.rate_per_mil,
                                      'norm': ', '.join(filter(None, [activity.article, activity.page and _('pág. %s', activity.page)]))}))
            kept.add(activity.classification_id.id)
            if activity.rate_ai != activity.rate_per_mil:
                corrections.append(_('CIIU %(ciiu)s: el agente propuso %(ai)s por mil y el contador dejó %(value)s.',
                                     ciiu=activity.ciiu_code, ai=activity.rate_ai, value=activity.rate_per_mil))
        for activity in current.activity_ids if current else []:
            if activity.classification_id.id not in kept:
                activities.append((0, 0, activity.copy_data({'municipality_id': False})[0]))
        values['activity_ids'] = activities
        values['statute_attachment_ids'] = [(6, 0, (self.attachment_ids | (current.statute_attachment_ids if current else
                                                                              self.env['ir.attachment'])).ids)]
        if corrections:
            values['learning_notes'] = '\n'.join(filter(None, [current.learning_notes if current else '', *corrections]))
        if current and current.company_id.id == values['company_id'] and current.date_from < self.date_from:
            current.date_to = fields.Date.subtract(self.date_from, days=1)
        new = Municipality.create(values)
        self.write({'state': 'approved', 'new_municipality_id': new.id, 'approved_by': self.env.user.id})
        new.message_post(body=_('Versión creada desde el estatuto, aprobada por %s.', self.env.user.name))
        return {'type': 'ir.actions.act_window', 'res_model': Municipality._name, 'res_id': new.id, 'view_mode': 'form'}


class L10nCoTaxStatuteProposalLine(models.Model):
    _name = 'l10n_co.tax.statute.proposal.line'
    _description = 'Valor propuesto desde el estatuto'
    _order = 'proposal_id, id'

    proposal_id = fields.Many2one('l10n_co.tax.statute.proposal', required=True, ondelete='cascade', index=True)
    field_name = fields.Selection(PROPOSAL_FIELDS, 'Campo', required=True)
    field_label = fields.Char(compute='_compute_field_label')
    current_value = fields.Char('Valor vigente')
    value_ai = fields.Char('Propuesto por el agente', readonly=True)
    value = fields.Char('Valor a aplicar')
    article = fields.Char('Artículo')
    page = fields.Char('Página')
    confidence = fields.Float('Confianza', digits=(16, 2))
    apply = fields.Boolean('Aplicar', default=True)

    @api.depends('field_name')
    def _compute_field_label(self):
        labels = dict(PROPOSAL_FIELDS)
        for line in self:
            line.field_label = labels.get(line.field_name, '')

    def _typed_value(self):
        self.ensure_one()
        if self.field_name in SELECTION_VALUES:
            if self.value not in SELECTION_VALUES[self.field_name]:
                raise UserError(_('%(field)s: "%(value)s" no es válido (%(options)s).', field=self.field_label,
                                  value=self.value, options=', '.join(SELECTION_VALUES[self.field_name])))
            return self.value
        if self.field_name == 'discount_note':
            return self.value
        try:
            return float(str(self.value).replace(',', '.'))
        except ValueError as error:
            raise UserError(_('%(field)s: "%(value)s" no es un número.', field=self.field_label, value=self.value)) from error


class L10nCoTaxStatuteProposalActivity(models.Model):
    _name = 'l10n_co.tax.statute.proposal.activity'
    _description = 'Tarifa propuesta desde el estatuto'
    _order = 'proposal_id, ciiu_code'

    proposal_id = fields.Many2one('l10n_co.tax.statute.proposal', required=True, ondelete='cascade', index=True)
    ciiu_code = fields.Char('CIIU', required=True)
    classification_id = fields.Many2one('res.partner.classification', 'Actividad')
    description = fields.Char('Descripción en el estatuto')
    local_code = fields.Char('Código municipal')
    current_rate = fields.Float('Tarifa vigente (por mil)', digits=(16, 3))
    rate_ai = fields.Float('Propuesta del agente (por mil)', digits=(16, 3), readonly=True)
    rate_per_mil = fields.Float('Tarifa a aplicar (por mil)', digits=(16, 3))
    article = fields.Char('Artículo')
    page = fields.Char('Página')
    confidence = fields.Float('Confianza', digits=(16, 2))
    apply = fields.Boolean('Aplicar', default=True)


class L10nCoTaxStatuteLearnWizard(models.TransientModel):
    _name = 'l10n_co.tax.statute.learn.wizard'
    _description = 'Aprender un municipio desde su estatuto'

    city_id = fields.Many2one('res.city', 'Municipio', required=True)
    municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Versión vigente')
    date_from = fields.Date('Vigente desde', required=True, default=fields.Date.context_today)
    norm = fields.Char('Norma', help='Ej.: Acuerdo 1084 de 2026.')
    attachment_ids = fields.Many2many('ir.attachment', 'l10n_co_tax_statute_learn_attachment_rel', 'wizard_id',
                                      'attachment_id', 'Estatuto, acuerdos y calendario (PDF)')
    text = fields.Text('O pegue el texto', help='Si no tiene el PDF, pegue aquí los artículos pertinentes.')

    def _schema(self):
        value = {'type': 'object', 'properties': {
            'field': {'type': 'string', 'enum': [key for key, _label in PROPOSAL_FIELDS]},
            'value': {'type': 'string'}, 'article': {'type': 'string'}, 'page': {'type': 'string'},
            'confidence': {'type': 'number'}},
            'required': ['field', 'value', 'article', 'page', 'confidence'], 'additionalProperties': False}
        activity = {'type': 'object', 'properties': {
            'ciiu': {'type': 'string'}, 'description': {'type': 'string'}, 'local_code': {'type': 'string'},
            'rate_per_mil': {'type': 'number'}, 'article': {'type': 'string'}, 'page': {'type': 'string'},
            'confidence': {'type': 'number'}},
            'required': ['ciiu', 'description', 'local_code', 'rate_per_mil', 'article', 'page', 'confidence'],
            'additionalProperties': False}
        return {'type': 'object', 'properties': {
            'summary': {'type': 'string'}, 'values': {'type': 'array', 'items': value},
            'activities': {'type': 'array', 'items': activity},
            'open_questions': {'type': 'array', 'items': {'type': 'string'}}},
            'required': ['summary', 'values', 'activities', 'open_questions'], 'additionalProperties': False}

    def action_learn(self):
        self.ensure_one()
        if not self.attachment_ids and not (self.text or '').strip():
            raise UserError(_('Adjunte el estatuto en PDF o pegue el texto.'))
        config = self.env['l10n_co.tax.config']._get_config(self.env.company, raise_if_missing=True)
        files = []
        for attachment in self.attachment_ids:
            if attachment.mimetype != 'application/pdf':
                raise UserError(_('%s no es un PDF.', attachment.name))
            files.append({'mimetype': 'application/pdf', 'value': attachment.datas.decode(), 'file_ref': attachment.name})
        if self.text:
            files.append({'mimetype': 'text/plain', 'value': self.text, 'file_ref': _('texto pegado')})
        current = self.municipality_id
        current_values = {key: current[key] for key, _label in PROPOSAL_FIELDS} if current else {}
        prompt = _('Proponga la configuración de ICA y ReteICA de %(city)s según los documentos adjuntos, vigente desde '
                   '%(date)s. Para cada valor indique el artículo y la página, y su confianza entre 0 y 1. Las tarifas por '
                   'actividad, por mil y con el código CIIU. Lo que no se pueda concluir va en open_questions, sin valor. '
                   'Valores vigentes en Odoo (para proponer solo lo que cambia si es una modificación): %(current)s',
                   city=self.city_id.name, date=self.date_from, current=json.dumps(current_values, default=str))
        context_message = current.learning_notes and _('Correcciones anteriores del contador para este municipio:\n%s',
                                                       current.learning_notes) or ''
        answer = config._ai_request('statute', prompt, files=files, schema=self._schema(), context_message=context_message)
        attachments = self.attachment_ids
        if self.text:
            attachments |= self.env['ir.attachment'].create({
                'name': _('Texto del estatuto de %s.txt', self.city_id.name), 'raw': self.text.encode(), 'mimetype': 'text/plain'})
        proposal = self.env['l10n_co.tax.statute.proposal'].create({
            'city_id': self.city_id.id, 'municipality_id': current.id, 'date_from': self.date_from, 'norm': self.norm,
            'attachment_ids': [(6, 0, attachments.ids)], 'summary': answer.get('summary'),
            'open_questions': '\n'.join('• ' + question for question in answer.get('open_questions', [])),
        })
        threshold = config.confidence_threshold
        lines = []
        for item in answer.get('values', []):
            if item.get('field') not in dict(PROPOSAL_FIELDS):
                continue
            current_value = current[item['field']] if current else ''
            lines.append((0, 0, {
                'field_name': item['field'], 'current_value': str(current_value if current_value is not False else ''),
                'value_ai': item.get('value'), 'value': item.get('value'), 'article': item.get('article'),
                'page': item.get('page'), 'confidence': item.get('confidence') or 0,
                'apply': (item.get('confidence') or 0) >= threshold}))
        Classification = self.env['res.partner.classification']
        activities = []
        for item in answer.get('activities', []):
            code = ''.join(ch for ch in str(item.get('ciiu', '')) if ch.isdigit())
            classification = Classification.search([('code', '=', code)], limit=1)
            current_rate = current.activity_ids.filtered(lambda a: a.classification_id == classification).rate_per_mil \
                if current and classification else 0.0
            activities.append((0, 0, {
                'ciiu_code': code, 'classification_id': classification.id, 'description': item.get('description'),
                'local_code': item.get('local_code'), 'current_rate': current_rate, 'rate_ai': item.get('rate_per_mil') or 0,
                'rate_per_mil': item.get('rate_per_mil') or 0, 'article': item.get('article'), 'page': item.get('page'),
                'confidence': item.get('confidence') or 0,
                'apply': bool(classification) and (item.get('confidence') or 0) >= threshold}))
        proposal.write({'line_ids': lines, 'activity_ids': activities})
        return {'type': 'ir.actions.act_window', 'res_model': proposal._name, 'res_id': proposal.id, 'view_mode': 'form'}


class L10nCoTaxStatuteQuestionWizard(models.TransientModel):
    _name = 'l10n_co.tax.statute.question.wizard'
    _description = 'Preguntar al estatuto del municipio'

    municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Municipio', required=True)
    question = fields.Text('Pregunta', required=True, help='Ej.: ¿Está exenta del ICA la venta de libros?')
    answer = fields.Text('Respuesta', readonly=True)

    def action_ask(self):
        self.ensure_one()
        config = self.env['l10n_co.tax.config']._get_config(self.env.company, raise_if_missing=True)
        files = []
        for attachment in self.municipality_id.statute_attachment_ids:
            if attachment.mimetype == 'application/pdf':
                files.append({'mimetype': 'application/pdf', 'value': attachment.datas.decode(), 'file_ref': attachment.name})
            elif attachment.mimetype == 'text/plain':
                files.append({'mimetype': 'text/plain', 'value': base64.b64decode(attachment.datas).decode(), 'file_ref': attachment.name})
        prompt = _('Responda la pregunta sobre el ICA o la ReteICA de %(city)s con base solo en los documentos adjuntos, citando '
                   'el artículo. Si los documentos no lo aclaran, dígalo.\nPregunta: %(question)s',
                   city=self.municipality_id.city_id.name, question=self.question)
        self.answer = config._ai_request('statute', prompt, files=files, record=self.municipality_id)
        self.municipality_id.message_post(body=_('Pregunta: %(question)s\nRespuesta del agente: %(answer)s',
                                                 question=self.question, answer=self.answer))
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}
