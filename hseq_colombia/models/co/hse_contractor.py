# -*- coding: utf-8 -*-
"""Gestión de contratistas y proveedores en SST.

Decreto 1072 de 2015, art. 2.2.4.6.28 (contratación): el empleador verifica,
antes del inicio del contrato y durante su ejecución, la afiliación y el pago
de aportes al Sistema de Seguridad Social Integral (ARL, EPS, pensión), la
inducción en SST, la entrega de EPP y los requisitos para tareas de alto
riesgo. Estándares 2.9.1 (adquisiciones) y 2.10.1 (evaluación y selección de
proveedores y contratistas) de la Res. 0312 de 2019.

Los documentos se registran por contratista (empresa) y por cada trabajador
del contratista. La ficha queda *bloqueante*: el control de ingreso, los
permisos de trabajo y, con el módulo puente de contabilidad, las facturas y
pagos, no proceden si falta un documento vigente y verificado.
"""
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from odoo.addons.hseq_colombia.models.base.permit_to_work import WORK_TYPES

from .hse_work_center import RISK_CLASS

VALIDITY_KINDS = [
    ('none', 'No vence'),
    ('months', 'Vence a los N meses de expedido'),
    ('period', 'Periodo mensual (planilla PILA)'),
    ('manual', 'Fecha de vencimiento manual'),
]


class HseContractorDocumentType(models.Model):
    _name = 'hse.contractor.document.type'
    _description = 'Documento exigido a contratistas'
    _order = 'sequence, name'

    name = fields.Char('Documento', required=True)
    code = fields.Char('Código')
    sequence = fields.Integer('Secuencia', default=10)
    active = fields.Boolean('Activo', default=True)
    applies_to = fields.Selection([
        ('company', 'Al contratista (empresa o persona)'),
        ('worker', 'A cada trabajador del contratista'),
    ], string='Se exige', required=True, default='worker')
    validity_kind = fields.Selection(VALIDITY_KINDS, 'Vigencia', required=True, default='manual')
    validity_months = fields.Integer('Meses de vigencia')
    grace_months = fields.Integer(
        'Meses de gracia del periodo', default=1,
        help='Para la planilla PILA: el pago de un periodo se acepta hasta el final de los meses de gracia '
             'siguientes (por defecto, el mes siguiente, que es cuando se liquida).')
    blocks_access = fields.Boolean('Bloquea el ingreso y los permisos', default=True)
    blocks_payment = fields.Boolean('Bloquea facturas y pagos',
                                    help='Requiere el módulo puente con Contabilidad.')
    permit_work_type = fields.Selection(WORK_TYPES, 'Solo para permisos de',
                                        help='Si se diligencia, solo se exige para ejecutar ese tipo de trabajo.')
    legal_reference = fields.Char('Referencia normativa')
    guidance = fields.Text('Qué verificar')


class HseContractorDocument(models.Model):
    _name = 'hse.contractor.document'
    _description = 'Documento de contratista'
    _inherit = ['mail.thread']
    _order = 'type_id, expiry_date desc, id desc'
    _check_company_auto = True

    partner_id = fields.Many2one('res.partner', 'Contratista', required=True, index=True, ondelete='cascade',
                                 domain=[('hse_is_contractor', '=', True)])
    contractor_worker_id = fields.Many2one('hse.contractor.worker', 'Trabajador del contratista', index=True,
                                           ondelete='cascade')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    type_id = fields.Many2one('hse.contractor.document.type', 'Documento', required=True, tracking=True)
    applies_to = fields.Selection(related='type_id.applies_to')
    validity_kind = fields.Selection(related='type_id.validity_kind')
    number = fields.Char('Número / radicado')
    issuer_id = fields.Many2one('res.partner', 'Entidad que expide')
    issue_date = fields.Date('Fecha de expedición', required=True, default=fields.Date.context_today)
    period = fields.Date('Periodo cotizado', help='Primer día del mes al que corresponde la planilla PILA.')
    expiry_date = fields.Date('Vence', compute='_compute_expiry_date', store=True, readonly=False, tracking=True)
    attachment = fields.Binary('Soporte', attachment=True)
    attachment_name = fields.Char('Nombre del soporte')
    verified = fields.Boolean('Verificado', tracking=True, copy=False,
                              help='SST revisó el soporte contra la fuente (planilla, certificado, consulta en línea).')
    verified_by = fields.Many2one('res.users', 'Verificado por', readonly=True, copy=False)
    verified_on = fields.Date('Verificado el', readonly=True, copy=False)
    notes = fields.Text('Observaciones')
    status = fields.Selection([
        ('pending', 'Sin verificar'), ('valid', 'Vigente'), ('expiring', 'Vence en 15 días'), ('expired', 'Vencido'),
    ], string='Estado', compute='_compute_status')

    @api.depends('issue_date', 'period', 'type_id.validity_kind', 'type_id.validity_months', 'type_id.grace_months')
    def _compute_expiry_date(self):
        for rec in self:
            kind = rec.type_id.validity_kind
            if kind == 'months' and rec.issue_date and rec.type_id.validity_months:
                rec.expiry_date = rec.issue_date + relativedelta(months=rec.type_id.validity_months)
            elif kind == 'period' and rec.period:
                start = rec.period.replace(day=1)
                rec.expiry_date = start + relativedelta(months=1 + (rec.type_id.grace_months or 0)) - timedelta(days=1)
            elif kind == 'none':
                rec.expiry_date = False
            elif not rec.expiry_date:
                rec.expiry_date = False

    def _compute_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.verified:
                rec.status = 'pending'
            elif rec.expiry_date and rec.expiry_date < today:
                rec.status = 'expired'
            elif rec.expiry_date and rec.expiry_date <= today + timedelta(days=15):
                rec.status = 'expiring'
            else:
                rec.status = 'valid'

    @api.onchange('contractor_worker_id')
    def _onchange_contractor_worker(self):
        if self.contractor_worker_id:
            self.partner_id = self.contractor_worker_id.partner_id

    @api.constrains('type_id', 'contractor_worker_id', 'period')
    def _check_target(self):
        for rec in self:
            if rec.type_id.applies_to == 'worker' and not rec.contractor_worker_id:
                raise UserError(_('"%s" se exige por trabajador: indique el trabajador del contratista.',
                                  rec.type_id.name))
            if rec.type_id.applies_to == 'company' and rec.contractor_worker_id:
                raise UserError(_('"%s" se exige al contratista, no a un trabajador.', rec.type_id.name))
            if rec.type_id.validity_kind == 'period' and not rec.period:
                raise UserError(_('Indique el periodo cotizado de "%s".', rec.type_id.name))

    def is_valid_on(self, day):
        self.ensure_one()
        if not self.verified or not self.issue_date or self.issue_date > day:
            return False
        if self.type_id.validity_kind == 'period':
            # La planilla de un periodo cubre ese mes y los de gracia; no cubre meses anteriores.
            return bool(self.period and self.period.replace(day=1) <= day and self.expiry_date >= day)
        return not self.expiry_date or self.expiry_date >= day

    def action_verify(self):
        for rec in self:
            if not rec.attachment:
                raise UserError(_('Adjunte el soporte de "%s" antes de verificarlo.', rec.type_id.name))
        self.write({'verified': True, 'verified_by': self.env.user.id,
                    'verified_on': fields.Date.context_today(self)})

    def action_unverify(self):
        self.write({'verified': False, 'verified_by': False, 'verified_on': False})


def _missing_documents(env, documents, types, day):
    """Nombres de los tipos sin un documento vigente y verificado en ``day``."""
    missing = []
    for dtype in types:
        docs = documents.filtered(lambda d: d.type_id == dtype)
        if not any(d.is_valid_on(day) for d in docs):
            missing.append(dtype.name)
    return missing


def _valid_until(documents, types, day):
    """Fecha hasta la que todos los tipos siguen cubiertos (para validar sin conexión)."""
    limits = []
    for dtype in types:
        docs = documents.filtered(lambda d: d.type_id == dtype and d.is_valid_on(day))
        ends = [d.expiry_date for d in docs]
        if not docs:
            return False
        limits.append(date.max if any(e is False for e in ends) else max(ends))
    return min(limits) if limits else date.max


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hse_is_contractor = fields.Boolean('Es contratista (SST)')
    hse_contractor_document_ids = fields.One2many(
        'hse.contractor.document', 'partner_id', 'Documentos SST del contratista',
        domain=[('contractor_worker_id', '=', False)])
    hse_contractor_worker_ids = fields.One2many('hse.contractor.worker', 'partner_id', 'Trabajadores del contratista')
    hse_contractor_worker_count = fields.Integer('N.º de trabajadores', compute='_compute_hse_contractor')
    hse_contractor_risk_class = fields.Selection(RISK_CLASS, 'Clase de riesgo de la actividad contratada')
    hse_sgsst_score = fields.Float('Calificación de su SG-SST (%)', digits=(5, 2),
                                   help='Resultado de la autoevaluación de estándares mínimos del contratista '
                                        '(Res. 0312 de 2019) o de la evaluación que haga la empresa.')
    hse_sgsst_eval_date = fields.Date('Fecha de evaluación del SG-SST')
    hse_contractor_evaluation = fields.Selection([
        ('approved', 'Aprobado'), ('conditional', 'Aprobado con plan de mejora'), ('rejected', 'No aprobado'),
    ], string='Evaluación de selección (estándar 2.10.1)')
    hse_sst_contact = fields.Char('Responsable de SST del contratista')
    hse_contractor_state = fields.Selection([('enabled', 'Habilitado'), ('blocked', 'Bloqueado')],
                                            string='Estado SST', compute='_compute_hse_contractor',
                                            search='_search_hse_contractor_state')
    hse_contractor_issues = fields.Text('Pendientes SST', compute='_compute_hse_contractor')
    hse_payment_blocked = fields.Boolean('Pagos bloqueados por SST', compute='_compute_hse_contractor')

    def _hse_contractor_company_issues(self, day=None, payment=False, company=None):
        """Pendientes del contratista como empresa (sin sus trabajadores).

        Los documentos solo cuentan en la compañía donde se cargaron: una PILA de la compañía A
        no desbloquea al contratista en la compañía B.
        """
        self.ensure_one()
        day = day or fields.Date.context_today(self)
        company = company or self.env.company
        partner = self.commercial_partner_id
        domain = [('applies_to', '=', 'company'), ('permit_work_type', '=', False)]
        domain.append(('blocks_payment', '=', True) if payment else ('blocks_access', '=', True))
        types = self.env['hse.contractor.document.type'].sudo().search(domain)
        docs = self.env['hse.contractor.document'].sudo().search([
            ('partner_id', '=', partner.id), ('contractor_worker_id', '=', False),
            ('company_id', '=', company.id)])
        issues = [self.env._('Falta o venció: %s', name) for name in _missing_documents(self.env, docs, types, day)]
        if not payment and partner.hse_contractor_evaluation == 'rejected':
            issues.append(_('El contratista no aprobó la evaluación de selección en SST'))
        return issues

    @api.depends('hse_contractor_worker_ids', 'hse_contractor_document_ids.verified',
                 'hse_contractor_document_ids.expiry_date', 'hse_contractor_evaluation')
    def _compute_hse_contractor(self):
        for rec in self:
            rec.hse_contractor_worker_count = len(rec.hse_contractor_worker_ids)
            if not rec.hse_is_contractor or not rec.id:
                rec.hse_contractor_state = False
                rec.hse_contractor_issues = False
                rec.hse_payment_blocked = False
                continue
            issues = rec._hse_contractor_company_issues()
            pay_issues = rec._hse_contractor_company_issues(payment=True)
            rec.hse_contractor_state = 'blocked' if issues else 'enabled'
            rec.hse_contractor_issues = '\n'.join(issues) or False
            rec.hse_payment_blocked = bool(pay_issues)

    def _search_hse_contractor_state(self, operator, value):
        if operator not in ('=', '!=') or value not in ('enabled', 'blocked'):
            raise UserError(_('Operación no soportada.'))
        contractors = self.search([('hse_is_contractor', '=', True)])
        blocked = contractors.filtered(lambda p: p._hse_contractor_company_issues())
        wanted = blocked if (value == 'blocked') == (operator == '=') else contractors - blocked
        return [('id', 'in', wanted.ids)]

    def action_hse_contractor_workers(self):
        self.ensure_one()
        return {
            'name': _('Trabajadores de %s', self.display_name),
            'type': 'ir.actions.act_window',
            'res_model': 'hse.contractor.worker',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }


class HseContractorWorker(models.Model):
    _name = 'hse.contractor.worker'
    _description = 'Trabajador de contratista'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'partner_id, name'
    _check_company_auto = True

    name = fields.Char('Nombre completo', required=True, tracking=True)
    identification = fields.Char('N.º de documento', required=True, index=True)
    partner_id = fields.Many2one('res.partner', 'Contratista', required=True, index=True, ondelete='cascade',
                                 domain=[('hse_is_contractor', '=', True)], tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    job_title = fields.Char('Oficio o labor')
    phone = fields.Char('Teléfono')
    emergency_contact = fields.Char('Contacto de emergencia')
    arl_id = fields.Many2one('res.partner', 'ARL', domain=[('hse_is_arl', '=', True)])
    eps_name = fields.Char('EPS')
    pension_fund = fields.Char('Fondo de pensiones')
    risk_class = fields.Selection(RISK_CLASS, 'Clase de riesgo de su afiliación a la ARL', tracking=True)
    arl_start_date = fields.Date('Cobertura de la ARL desde',
                                 help='La afiliación debe estar vigente desde el día anterior al inicio de labores.')
    induction_date = fields.Date('Inducción en SST', tracking=True)
    induction_by = fields.Many2one('res.users', 'Inducción dada por')
    ppe_delivered = fields.Boolean('EPP entregados y verificados', tracking=True)
    ppe_notes = fields.Text('EPP entregados')
    work_center_ids = fields.Many2many('hse.work.center', string='Centros de trabajo autorizados',
                                       check_company=True)
    contract_end = fields.Date('Fin de labores previsto')
    document_ids = fields.One2many('hse.contractor.document', 'contractor_worker_id', 'Documentos')
    access_ids = fields.One2many('hse.contractor.access', 'contractor_worker_id', 'Ingresos')
    state = fields.Selection([('enabled', 'Habilitado'), ('blocked', 'Bloqueado')], string='Estado',
                             compute='_compute_state')
    issues = fields.Text('Pendientes', compute='_compute_state')
    valid_until = fields.Date('Habilitado hasta', compute='_compute_state',
                              help='Primera fecha en que vence un documento exigido.')

    _identification_uniq = models.Constraint('unique(partner_id, identification, company_id)', 'El trabajador ya está registrado para este contratista.')

    @api.depends('name', 'identification')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (%s)' % (rec.name, rec.identification) if rec.identification else rec.name

    def _required_types(self, work_type=False):
        Type = self.env['hse.contractor.document.type'].sudo()
        domain = [('applies_to', '=', 'worker'), ('blocks_access', '=', True)]
        types = Type.search(domain)
        return types.filtered(lambda t: not t.permit_work_type or t.permit_work_type == work_type)

    def _hse_issues(self, day=None, work_type=False, required_risk=False, work_center=False, include_company=True):
        """Lista de impedimentos para que el trabajador ingrese o ejecute una tarea."""
        self.ensure_one()
        day = day or fields.Date.context_today(self)
        issues = []
        if not self.active:
            issues.append(_('Trabajador inactivo'))
        if include_company:
            issues += self.partner_id._hse_contractor_company_issues(day, company=self.company_id)
        docs = self.sudo().document_ids
        issues += [self.env._('Falta o venció: %s', n) for n in _missing_documents(self.env, docs, self._required_types(work_type), day)]
        if not self.arl_id or not self.risk_class:
            issues.append(_('Sin afiliación a la ARL registrada'))
        elif self.arl_start_date and self.arl_start_date >= day:
            issues.append(_('La cobertura de la ARL no está vigente el %s', day))
        if required_risk and self.risk_class and int(self.risk_class) < int(required_risk):
            issues.append(_('Afiliado a la ARL en riesgo %(has)s; la labor exige riesgo %(need)s',
                            has=dict(RISK_CLASS)[self.risk_class], need=dict(RISK_CLASS)[required_risk]))
        if not self.induction_date or self.induction_date > day:
            issues.append(_('Sin inducción en SST'))
        if not self.ppe_delivered:
            issues.append(_('Sin verificación de entrega de EPP'))
        if work_center and self.work_center_ids and work_center not in self.work_center_ids:
            issues.append(_('No está autorizado en %s', work_center.name))
        if self.contract_end and self.contract_end < day:
            issues.append(_('Terminó labores el %s', self.contract_end))
        return issues

    @api.depends('document_ids.verified', 'document_ids.expiry_date', 'induction_date', 'ppe_delivered',
                 'arl_id', 'risk_class', 'active', 'partner_id.hse_contractor_evaluation')
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.id:
                rec.state = rec.issues = rec.valid_until = False
                continue
            issues = rec._hse_issues(today)
            rec.state = 'blocked' if issues else 'enabled'
            rec.issues = '\n'.join(issues) or False
            if issues:
                rec.valid_until = False
            else:
                partner_types = self.env['hse.contractor.document.type'].sudo().search([
                    ('applies_to', '=', 'company'), ('blocks_access', '=', True), ('permit_work_type', '=', False)])
                partner_docs = self.env['hse.contractor.document'].sudo().search([
                    ('partner_id', '=', rec.partner_id.commercial_partner_id.id), ('contractor_worker_id', '=', False)])
                limits = [_valid_until(rec.sudo().document_ids, rec._required_types(), today),
                          _valid_until(partner_docs, partner_types, today)]
                if rec.contract_end:
                    limits.append(rec.contract_end)
                until = min(d for d in limits if d)
                rec.valid_until = False if until == date.max else until

    def action_register_access(self):
        self.ensure_one()
        access = self.env['hse.contractor.access'].create({'contractor_worker_id': self.id})
        return {'type': 'ir.actions.act_window', 'res_model': 'hse.contractor.access', 'res_id': access.id,
                'view_mode': 'form', 'target': 'new'}

    @api.model
    def _cron_contractor_expiry(self):
        """Aviso al responsable del SG-SST de documentos que vencen en 15 días."""
        limit = fields.Date.context_today(self) + timedelta(days=15)
        docs = self.env['hse.contractor.document'].search([
            ('verified', '=', True), ('expiry_date', '!=', False),
            ('expiry_date', '>=', fields.Date.context_today(self)), ('expiry_date', '<=', limit)])
        for doc in docs:
            target = doc.contractor_worker_id or doc.partner_id
            user = doc.company_id.hse_responsible_id.user_id or self.env.user
            summary = _('Vence %(doc)s de %(who)s', doc=doc.type_id.name, who=target.display_name)
            if not target.activity_ids.filtered(lambda a: a.summary == summary):
                target.activity_schedule('mail.mail_activity_data_todo', date_deadline=doc.expiry_date,
                                         summary=summary, user_id=user.id)


class HseContractorAccess(models.Model):
    """Control de ingreso de trabajadores de contratistas (portería o frente de obra)."""
    _name = 'hse.contractor.access'
    _description = 'Ingreso de trabajador de contratista'
    _order = 'date_in desc, id desc'
    _check_company_auto = True

    contractor_worker_id = fields.Many2one('hse.contractor.worker', 'Trabajador', required=True, index=True,
                                           ondelete='cascade')
    partner_id = fields.Many2one(related='contractor_worker_id.partner_id', store=True, string='Contratista')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True)
    date_in = fields.Datetime('Ingreso', required=True, default=fields.Datetime.now)
    date_out = fields.Datetime('Salida')
    result = fields.Selection([('allowed', 'Autorizado'), ('denied', 'Negado')], string='Resultado',
                              readonly=True)
    reasons = fields.Text('Motivos', readonly=True)
    device_result = fields.Selection([('allowed', 'Autorizado'), ('denied', 'Negado')],
                                     string='Resultado en el dispositivo', readonly=True,
                                     help='Resultado que mostró la app móvil sin conexión con los datos que tenía.')
    mismatch = fields.Boolean('Difiere del dispositivo', compute='_compute_mismatch', store=True)
    registered_by = fields.Many2one('res.users', 'Registrado por', default=lambda self: self.env.user, readonly=True)
    notes = fields.Char('Observaciones')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.pop('result', None)  # el resultado lo decide siempre el servidor
        records = super().create(vals_list)
        for rec in records:
            day = fields.Date.context_today(rec, rec.date_in)
            required = rec.work_center_id.risk_class or rec.contractor_worker_id.partner_id.hse_contractor_risk_class
            issues = rec.contractor_worker_id._hse_issues(day, required_risk=required,
                                                          work_center=rec.work_center_id)
            rec.write({'result': 'denied' if issues else 'allowed', 'reasons': '\n'.join(issues) or False})
        return records

    @api.depends('result', 'device_result')
    def _compute_mismatch(self):
        for rec in self:
            rec.mismatch = bool(rec.device_result and rec.result and rec.device_result != rec.result)

    def action_exit(self):
        self.filtered(lambda r: not r.date_out).write({'date_out': fields.Datetime.now()})
