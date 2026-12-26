# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hr_pila_account_map import PILA_SUBSYSTEM, PILA_SUBSYSTEM_ORDER

PILA_PAYMENT_STATE = [
    ('draft', 'Borrador'),
    ('consolidated', 'Consolidado'),
    ('approved', 'Aprobado'),
    ('paid', 'Pagado'),
    ('cancel', 'Anulado'),
]

# Conceptos de nómina con que se descuenta al empleado cada subsistema
DEDUCTION_CODES = {
    'salud': ('DED_EPS',),
    'pension': ('DED_PENS', 'DED_PENS_PUBLIC', 'DED_PENS_ACCAI'),
    'fsp': ('FOND_SOL', 'FOND_SUB'),
}


class HrPilaPayment(models.Model):
    _name = 'hr.pila.payment'
    _description = 'Consolidación y pago de PILA'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char(string='Número', readonly=True, copy=False, default='/')
    company_id = fields.Many2one(
        comodel_name='res.company', string='Compañía', required=True,
        default=lambda self: self.env.company, tracking=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    state = fields.Selection(
        selection=PILA_PAYMENT_STATE, string='Estado', default='draft',
        required=True, readonly=True, copy=False, tracking=True)
    contribution_form_ids = fields.Many2many(
        comodel_name='hr.contribution.form', string='Planillas',
        relation='hr_pila_payment_contribution_form_rel',
        column1='payment_id', column2='form_id', check_company=True,
        domain="[('state', '=', 'paid'), ('company_id', '=', company_id)]")
    operator_partner_id = fields.Many2one(
        comodel_name='res.partner', string='Operador', tracking=True,
        check_company=True)
    journal_id = fields.Many2one(
        comodel_name='account.journal', string='Diario de banco',
        domain="[('type', 'in', ('bank', 'cash')), ('company_id', '=', company_id)]",
        check_company=True, tracking=True)
    payment_date = fields.Date(
        string='Fecha de pago', default=fields.Date.context_today, tracking=True)
    due_date = fields.Date(
        string='Vencimiento', compute='_compute_due_date', store=True)
    payment_reference = fields.Char(
        string='Número del operador', tracking=True,
        help='Número de la planilla o del pago en el operador.')
    late_interest = fields.Monetary(string='Intereses de mora', tracking=True)

    line_ids = fields.One2many(
        comodel_name='hr.pila.payment.line', inverse_name='payment_id',
        string='Entidades')
    employee_line_ids = fields.One2many(
        comodel_name='hr.pila.payment.employee.line', inverse_name='payment_id',
        string='Diferencias por empleado')

    total_form = fields.Monetary(
        string='Total planilla', compute='_compute_totals', store=True)
    total_liability = fields.Monetary(
        string='Total contable', compute='_compute_totals', store=True)
    total_difference = fields.Monetary(
        string='Diferencia', compute='_compute_totals', store=True)
    amount_to_pay = fields.Monetary(
        string='Valor a pagar', compute='_compute_totals', store=True)

    voucher_id = fields.Many2one(
        comodel_name='account.voucher', string='Comprobante de egreso',
        readonly=True, copy=False)
    move_id = fields.Many2one(
        related='voucher_id.move_id', string='Asiento contable')

    consolidated_by = fields.Many2one(
        comodel_name='res.users', string='Consolidado por', readonly=True, copy=False)
    consolidated_date = fields.Datetime(
        string='Fecha de consolidación', readonly=True, copy=False)
    approved_by = fields.Many2one(
        comodel_name='res.users', string='Aprobado por', readonly=True,
        copy=False, tracking=True)
    second_approved_by = fields.Many2one(
        comodel_name='res.users', string='Segundo aprobador', readonly=True,
        copy=False, tracking=True)
    approved_date = fields.Datetime(
        string='Fecha de aprobación', readonly=True, copy=False)
    paid_by = fields.Many2one(
        comodel_name='res.users', string='Pagado por', readonly=True,
        copy=False, tracking=True)
    paid_date = fields.Datetime(string='Fecha de pago efectiva', readonly=True, copy=False)
    cancelled_by = fields.Many2one(
        comodel_name='res.users', string='Anulado por', readonly=True,
        copy=False, tracking=True)

    consolidation_log = fields.Text(string='Observaciones', readonly=True, copy=False)
    late_payment_warning = fields.Boolean(compute='_compute_late_payment_warning')
    pending_line_count = fields.Integer(compute='_compute_pending_counts')
    pending_employee_count = fields.Integer(compute='_compute_pending_counts')

    # ------------------------------------------------------------------
    # CRUD
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'hr.pila.payment') or '/'
        records = super().create(vals_list)
        records._link_forms()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'contribution_form_ids' in vals:
            self._link_forms()
        return res

    def unlink(self):
        if any(rec.state not in ('draft', 'cancel') for rec in self):
            raise UserError('Solo se pueden eliminar pagos de PILA en borrador o anulados.')
        self._release_forms()
        return super().unlink()

    def _link_forms(self):
        """ Marca las planillas con este pago (PPG-02) """
        for record in self.filtered(lambda r: r.state != 'cancel'):
            others = record.contribution_form_ids.filtered(
                lambda f: f.pila_payment_id and f.pila_payment_id != record
                and f.pila_payment_id.state != 'cancel')
            if others:
                raise ValidationError(
                    'PPG-02: Las planillas %s ya tienen el pago %s.' % (
                        ', '.join(others.mapped('name')),
                        ', '.join(others.mapped('pila_payment_id.name'))))
            record.contribution_form_ids.write({'pila_payment_id': record.id})
            self.env['hr.contribution.form'].search([
                ('pila_payment_id', '=', record.id),
                ('id', 'not in', record.contribution_form_ids.ids),
            ]).write({'pila_payment_id': False})

    def _release_forms(self):
        self.env['hr.contribution.form'].search([
            ('pila_payment_id', 'in', self.ids)]).write({'pila_payment_id': False})

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends('contribution_form_ids.pila_due_date')
    def _compute_due_date(self):
        for record in self:
            dates = record.contribution_form_ids.filtered('pila_due_date').mapped('pila_due_date')
            record.due_date = min(dates) if dates else False

    @api.depends('line_ids.form_amount', 'line_ids.liability_amount', 'late_interest')
    def _compute_totals(self):
        for record in self:
            total_form = sum(record.line_ids.mapped('form_amount'))
            total_liability = sum(record.line_ids.mapped('liability_amount'))
            record.total_form = total_form
            record.total_liability = total_liability
            record.total_difference = total_form - total_liability
            record.amount_to_pay = total_form + record.late_interest

    @api.depends('payment_date', 'due_date', 'late_interest')
    def _compute_late_payment_warning(self):
        # PPG-10
        for record in self:
            record.late_payment_warning = bool(
                record.payment_date and record.due_date
                and record.payment_date > record.due_date
                and not record.late_interest)

    @api.depends('line_ids.treatment', 'employee_line_ids.state', 'employee_line_ids.treatment')
    def _compute_pending_counts(self):
        for record in self:
            record.pending_line_count = len(record.line_ids.filtered(
                lambda l: l.treatment == 'pending'))
            record.pending_employee_count = len(record.employee_line_ids.filtered(
                lambda l: l.state == 'proposed' or l.treatment == 'pending'))

    # ------------------------------------------------------------------
    # Consolidación
    # ------------------------------------------------------------------
    def action_consolidate(self):
        self._check_group('hr_payroll_co.group_pila_payment_consolidator')
        for record in self:
            if record.state not in ('draft', 'consolidated'):
                raise UserError('Solo se puede consolidar un pago en borrador o consolidado.')
            record._check_consolidate()
            record._consolidate()
            record.write({
                'state': 'consolidated',
                'consolidated_by': self.env.uid,
                'consolidated_date': fields.Datetime.now(),
                'approved_by': False,
                'second_approved_by': False,
                'approved_date': False,
            })
        return True

    def _check_consolidate(self):
        self.ensure_one()
        forms = self.contribution_form_ids
        if not forms:
            raise UserError('Seleccione al menos una planilla.')
        not_closed = forms.filtered(lambda f: f.state != 'paid')
        if not_closed:
            raise UserError('PPG-01: Las planillas %s no están cerradas (causadas).'
                            % ', '.join(not_closed.mapped('name')))
        if forms.company_id != self.company_id:
            raise UserError('Las planillas deben ser de la compañía del pago.')
        others = forms.filtered(
            lambda f: f.pila_payment_id and f.pila_payment_id != self
            and f.pila_payment_id.state != 'cancel')
        if others:
            raise UserError('PPG-02: Las planillas %s ya tienen un pago activo.'
                            % ', '.join(others.mapped('name')))
        if not self.operator_partner_id:
            raise UserError('Indique el operador PILA.')
        acc_map = self.env['hr.pila.account.map']._get_map(self.company_id)
        not_reconcile = self.env['account.account'].browse()
        for accounts in acc_map.values():
            not_reconcile |= accounts.filtered(lambda a: not a.reconcile)
        if not_reconcile:
            raise UserError('PPG-08: Las cuentas %s no son conciliables.'
                            % ', '.join(not_reconcile.mapped('display_name')))

    def _get_pila_concepts(self):
        concepts = {}
        self.env['hr.contribution.form'].get_contributions_concepts(
            concepts, ['AP_PENS', 'AP_EPS', 'AP_ARL', 'AP_CCF', 'AP_SENA', 'AP_ICBF'])
        for code in ('AP_PENS_PUBLIC', 'AP_PENS_ACCAI', 'FOND_SOL'):
            concept = self.env['hr.concept'].search([('code', '=', code)], limit=1)
            if concept:
                concepts[code] = concept
        return concepts

    def _get_period_payslips(self):
        """ Nóminas causadas de los periodos de las planillas. Si alguna planilla
        es de un grupo de contratos, solo las nóminas de sus contratos. """
        self.ensure_one()
        forms = self.contribution_form_ids
        domain_periods = []
        for period in forms.period_id:
            domain_periods.append([
                ('period_id.end', '>=', period.start),
                ('period_id.start', '<=', period.end)])
        if not domain_periods:
            return self.env['hr.payslip']
        domain = [('state', '=', 'paid'), ('company_id', '=', self.company_id.id)]
        domain += ['|'] * (len(domain_periods) - 1)
        for dp in domain_periods:
            domain += ['&'] + dp
        if any(forms.mapped('contract_group_id')):
            domain.append(('contract_id', 'in', forms.contracts_ids.ids
                           + forms.contribution_line_ids.contract_id.ids))
        return self.env['hr.payslip'].search(domain)

    def _get_pila_rates(self):
        icp = self.env['ir.config_parameter'].sudo()
        return {
            'eps_employee': float(icp.get_param('hr_payroll_co.eps_rate_employee') or 0) / 100,
            'pen_employee': float(icp.get_param('hr_payroll_co.pen_rate_employee') or 0) / 100,
            'pen_employer': float(icp.get_param('hr_payroll_co.pen_rate_employer') or 0) / 100,
        }

    def _consolidate(self):
        """ Arma las líneas por entidad × subsistema y las diferencias por empleado """
        self.ensure_one()
        self.line_ids.unlink()
        company = self.company_id
        currency = company.currency_id
        forms = self.contribution_form_ids
        acc_map = self.env['hr.pila.account.map']._get_map(company)
        fsp_separate = bool(acc_map.get('fsp'))
        concepts = self._get_pila_concepts()
        log = []

        def partner_of(code, contract):
            concept = concepts.get(code)
            return concept.get_partner_id(contract) if concept else False

        def pension_key(subsystem):
            return 'fsp' if subsystem == 'fsp' and fsp_separate else (
                'pension' if subsystem == 'fsp' else subsystem)

        # 1. Total de la planilla por entidad y subsistema, y aportes del empleado
        form_amounts = defaultdict(float)
        roles = defaultdict(set)
        contract_data = {}
        rates = self._get_pila_rates()
        pen_full_rate = rates['pen_employee'] + rates['pen_employer']
        no_partner = set()
        for line in forms.contribution_line_ids:
            contract = line.contract_id
            data = contract_data.setdefault(contract, {
                'share': defaultdict(float), 'total': defaultdict(float), 'partner': {}})
            afp = partner_of('AP_PENS', contract)
            fsp_partner = partner_of('FOND_SOL', contract) or afp
            entities = {
                'salud': partner_of('AP_EPS', contract),
                'pension': afp,
                'fsp': fsp_partner,
                'arl': partner_of('AP_ARL', contract),
                'ccf': partner_of('AP_CCF', contract),
                'sena': partner_of('AP_SENA', contract),
                'icbf': partner_of('AP_ICBF', contract),
            }
            data['partner'].update(entities)
            amounts = defaultdict(float)
            pension_amount = line.pens_total + line.ap_vol_company
            if line.pens_public or line.pens_accai:
                public = partner_of('AP_PENS_PUBLIC', contract)
                accai = partner_of('AP_PENS_ACCAI', contract) or afp
                if not public or not accai:
                    no_partner.add('%s (Pensión pública/ACCAI)' % contract.name)
                if public:
                    form_amounts[('pension', public)] += line.pens_public
                    roles[public].add('pension')
                if accai:
                    form_amounts[('pension', accai)] += pension_amount - line.pens_public
                    roles[accai].add('pension')
            else:
                amounts['pension'] += pension_amount
            amounts['fsp'] += line.fsol + line.fsub
            amounts['salud'] += line.eps_cot
            amounts['arl'] += line.arl_cot
            amounts['ccf'] += line.ccf_cot
            amounts['sena'] += line.sena_cot
            amounts['icbf'] += line.icbf_cot
            for subsystem, partner in entities.items():
                key = pension_key(subsystem)
                if not partner:
                    if amounts.get(subsystem):
                        no_partner.add('%s (%s)' % (contract.name, dict(PILA_SUBSYSTEM)[subsystem]))
                    continue
                roles[partner].add(key)
                if amounts.get(subsystem):
                    form_amounts[(key, partner)] += amounts[subsystem]
            # Aporte a cargo del empleado en la planilla
            if line.eps_rate:
                data['share']['salud'] += line.eps_ibc * rates['eps_employee']
            if line.pens_rate and line.pens_rate >= pen_full_rate - 0.0001:
                data['share']['pension'] += line.pens_ibc * rates['pen_employee']
            data['share']['fsp'] += line.fsol + line.fsub
            # Totales como los cruza la causación de la PILA (to_paid)
            data['total']['salud'] += line.eps_cot
            data['total']['pension'] += (line.pens_total + line.fsol + line.fsub
                                         - line.ap_vol_contributor - line.ap_vol_company)
        if no_partner:
            log.append('Contratos sin entidad: %s.' % ', '.join(sorted(no_partner)))

        # PPG-03: subsistemas cobrados sin cuentas configuradas
        missing = {key for (key, partner), amount in form_amounts.items()
                   if amount and not acc_map.get(key)}
        if missing:
            labels = dict(PILA_SUBSYSTEM)
            raise UserError('PPG-03: Configure las cuentas de pasivo de: %s.'
                            % ', '.join(labels[m] for m in sorted(missing)))

        # 2. Pasivos abiertos
        payslips = self._get_period_payslips()
        payslip_moves = payslips.move_id
        form_moves = forms.move_id
        all_accounts = self.env['account.account'].browse()
        for accounts in acc_map.values():
            all_accounts |= accounts
        domain = [
            ('company_id', '=', company.id),
            ('account_id', 'in', all_accounts.ids),
            ('partner_id', 'in', list(roles)),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('amount_residual', '!=', 0),
        ]
        if company.pila_include_prior_balances:
            last_end = max(forms.period_id.mapped('end'))
            domain += ['|', ('move_id', 'in', (payslip_moves | form_moves).ids),
                       ('date', '<=', last_end)]
        else:
            domain.append(('move_id', 'in', (payslip_moves | form_moves).ids))
        move_lines = self.env['account.move.line'].search(domain)

        # PPG-07: pasivos tomados por otra consolidación activa
        taken = self.env['hr.pila.payment.line'].search([
            ('payment_id', '!=', self.id),
            ('payment_id.state', 'in', ('draft', 'consolidated', 'approved')),
            ('move_line_ids', 'in', move_lines.ids),
        ]).move_line_ids
        if taken & move_lines:
            log.append('PPG-07: %s apuntes ya están en otra consolidación y se excluyeron: %s.' % (
                len(taken & move_lines), ', '.join((taken & move_lines).move_id.mapped('name'))))
            move_lines -= taken

        account_subsystems = defaultdict(set)
        for subsystem, accounts in acc_map.items():
            for account in accounts:
                account_subsystems[account.id].add(subsystem)

        liabilities = defaultdict(lambda: {
            'employee_amount': 0.0, 'company_amount': 0.0, 'prior_amount': 0.0,
            'move_line_ids': self.env['account.move.line']})
        payslip_contracts = self.env['hr.contract']
        payslip_by_move = {p.move_id.id: p for p in payslips if p.move_id}
        for aml in move_lines:
            candidates = account_subsystems[aml.account_id.id] & roles[aml.partner_id.id]
            if not candidates:
                continue
            subsystem = min(candidates, key=PILA_SUBSYSTEM_ORDER.index)
            if len(candidates) > 1:
                log.append('El apunte %s (%s) aplica a varios subsistemas; se tomó %s.' % (
                    aml.move_id.name, aml.partner_id.name, dict(PILA_SUBSYSTEM)[subsystem]))
            key = (subsystem, aml.partner_id.id)
            amount = -aml.amount_residual
            if aml.move_id in form_moves:
                liabilities[key]['company_amount'] += amount
            elif aml.move_id in payslip_moves:
                liabilities[key]['employee_amount'] += amount
                payslip_contracts |= payslip_by_move[aml.move_id.id].contract_id
            else:
                liabilities[key]['prior_amount'] += amount
            liabilities[key]['move_line_ids'] |= aml

        # 3. Líneas por entidad × subsistema
        Line = self.env['hr.pila.payment.line']
        lines_by_key = {}
        for key in sorted(set(form_amounts) | set(liabilities),
                          key=lambda k: (PILA_SUBSYSTEM_ORDER.index(k[0]), k[1] or 0)):
            subsystem, partner_id = key
            liability = liabilities.get(key, {})
            vals = {
                'payment_id': self.id,
                'subsystem': subsystem,
                'partner_id': partner_id,
                'form_amount': currency.round(form_amounts.get(key, 0.0)),
                'employee_amount': currency.round(liability.get('employee_amount', 0.0)),
                'company_amount': currency.round(liability.get('company_amount', 0.0)),
                'prior_amount': currency.round(liability.get('prior_amount', 0.0)),
                'move_line_ids': [(6, 0, liability['move_line_ids'].ids)] if liability else [],
            }
            lines_by_key[key] = Line.create(vals)
            if form_amounts.get(key) and not liability:
                # PPG-04
                log.append('PPG-04: %s (%s) está en la planilla y no tiene pasivo contable.' % (
                    lines_by_key[key].partner_id.name, dict(PILA_SUBSYSTEM)[subsystem]))

        # 4. Diferencias por empleado (salud, pensión y FSP)
        self._consolidate_employees(
            contract_data, payslips, payslip_contracts, lines_by_key, pension_key,
            partner_of, log)

        # 5. Tratamiento automático de las diferencias por entidad
        tolerance = company.pila_rounding_tolerance
        for line in self.line_ids.with_context(pila_consolidating=True):
            residual = line.residual_difference
            if currency.is_zero(residual):
                line.treatment = 'none'
            elif abs(residual) <= tolerance:
                line.treatment = 'rounding'
            else:
                line.treatment = 'pending'
        self.consolidation_log = '\n'.join(log) or False

    def _consolidate_employees(self, contract_data, payslips, payslip_contracts,
                               lines_by_key, pension_key, partner_of, log):
        self.ensure_one()
        currency = self.company_id.currency_id
        min_amount = self.company_id.pila_employee_min_amount
        Line = self.env['hr.pila.payment.line']
        EmployeeLine = self.env['hr.pila.payment.employee.line']
        all_codes = sum(DEDUCTION_CODES.values(), ())

        deductions = defaultdict(lambda: defaultdict(float))
        for payslip_line in payslips.payslip_line_ids.filtered(
                lambda l: l.concept_id.code in all_codes):
            contract = payslip_line.payslip_id.contract_id
            for subsystem, codes in DEDUCTION_CODES.items():
                if payslip_line.concept_id.code in codes:
                    deductions[contract][subsystem] += payslip_line.total

        contracts = set(contract_data) | set(payslip_contracts)
        for contract in sorted(contracts, key=lambda c: c.id):
            data = contract_data.get(contract) or {
                'share': defaultdict(float), 'total': defaultdict(float), 'partner': {
                    'salud': partner_of('AP_EPS', contract),
                    'pension': partner_of('AP_PENS', contract),
                    'fsp': partner_of('FOND_SOL', contract) or partner_of('AP_PENS', contract),
                }}
            deducted = deductions.get(contract, {})
            # Lo que la causación de la PILA no alcanzó a cubrir con gasto empresa:
            # si se descontó más que el total de la planilla, el exceso queda en el pasivo.
            excess = {
                'salud': max(0.0, deducted.get('salud', 0.0) - data['total']['salud']),
                'pension': max(0.0, deducted.get('pension', 0.0) + deducted.get('fsp', 0.0)
                               - data['total']['pension']),
                'fsp': 0.0,
            }
            employee = contract.employee_id
            for subsystem in ('salud', 'pension', 'fsp'):
                share = currency.round(data['share'][subsystem])
                paid = currency.round(deducted.get(subsystem, 0.0))
                difference = currency.round(share - paid)
                liability_effect = -currency.round(excess[subsystem])
                if currency.is_zero(difference) and currency.is_zero(liability_effect):
                    continue
                partner_id = data['partner'].get(subsystem)
                key = (pension_key(subsystem), partner_id)
                payment_line = lines_by_key.get(key)
                if not payment_line:
                    if not partner_id:
                        log.append('%s: sin entidad de %s, no se calculó su diferencia.' % (
                            contract.name, dict(PILA_SUBSYSTEM)[subsystem]))
                        continue
                    payment_line = Line.create({
                        'payment_id': self.id, 'subsystem': key[0], 'partner_id': partner_id})
                    lines_by_key[key] = payment_line
                active = contract.state == 'open' and employee.active
                if abs(difference) < min_amount:
                    treatment, state = 'expense', 'approved'
                elif not active:
                    treatment, state = 'settlement', 'proposed'
                elif difference > 0:
                    treatment, state = 'charge', 'proposed'
                else:
                    treatment, state = 'refund', 'proposed'
                EmployeeLine.create({
                    'payment_line_id': payment_line.id,
                    'employee_id': employee.id,
                    'contract_id': contract.id,
                    'subsystem': subsystem,
                    'form_employee_amount': share,
                    'payslip_amount': paid,
                    'difference': difference,
                    'liability_effect': liability_effect,
                    'employee_active': active,
                    'treatment': treatment,
                    'state': state,
                })

    def action_reset_to_draft(self):
        self._check_group('hr_payroll_co.group_pila_payment_consolidator')
        for record in self:
            if record.state not in ('consolidated', 'approved'):
                raise UserError('Solo un pago consolidado o aprobado vuelve a borrador.')
            record.line_ids.unlink()
            record.write({
                'state': 'draft', 'approved_by': False, 'second_approved_by': False,
                'approved_date': False, 'consolidation_log': False})
        return True

    # ------------------------------------------------------------------
    # Aprobación
    # ------------------------------------------------------------------
    def action_approve(self):
        self._check_group('hr_payroll_co.group_pila_payment_approver')
        for record in self:
            if record.state != 'consolidated':
                raise UserError('Solo se aprueba un pago consolidado.')
            record._check_approve()
            user = self.env.user
            limit = user.pila_approval_limit
            if record.approved_by and record.approved_by != user:
                # Segundo aprobador por monto
                if limit and record.amount_to_pay > limit:
                    raise UserError('El valor a pagar supera su monto máximo de aprobación.')
                record.write({
                    'second_approved_by': user.id, 'state': 'approved',
                    'approved_date': fields.Datetime.now()})
            elif record.approved_by == user:
                raise UserError('Ya aprobó este pago; falta un segundo aprobador.')
            elif limit and record.amount_to_pay > limit:
                record.approved_by = user
                record.message_post(body='Aprobado por %s. El valor supera su monto máximo de '
                                         'aprobación: se requiere un segundo aprobador.' % user.name)
            else:
                record.write({
                    'approved_by': user.id, 'state': 'approved',
                    'approved_date': fields.Datetime.now()})
        return True

    def _check_approve(self):
        self.ensure_one()
        # PPG-11
        if (self.consolidated_by == self.env.user
                and not self.company_id.pila_allow_self_approval):
            raise UserError('PPG-11: Quien consolidó no puede aprobar su propia consolidación.')
        currency = self.currency_id
        errors = []
        for line in self.line_ids:
            label = '%s - %s' % (line.partner_id.name or '', dict(PILA_SUBSYSTEM)[line.subsystem])
            # PPG-05
            if line.treatment == 'pending':
                errors.append('PPG-05: %s: diferencia de %s sin tratamiento.' % (
                    label, line.residual_difference))
            elif line.treatment in ('expense', 'keep_open') and not line.within_tolerance \
                    and not line.justification:
                errors.append('PPG-05: %s: falta la justificación.' % label)
            elif line.treatment == 'keep_open' and line.residual_difference > 0:
                errors.append('%s: "Dejar saldo abierto" solo aplica cuando el pasivo '
                              'supera la planilla.' % label)
            # PPG-12
            effect = sum(line.employee_line_ids.mapped('liability_effect'))
            if not currency.is_zero(effect - line.employee_difference):
                errors.append('PPG-12: %s: la suma de diferencias por empleado no cuadra '
                              'con la diferencia del aporte del empleado.' % label)
        if errors:
            raise UserError('\n'.join(errors))

    # ------------------------------------------------------------------
    # Pago
    # ------------------------------------------------------------------
    def action_pay(self):
        self._check_group('hr_payroll_co.group_pila_payment_payer')
        for record in self:
            if record.state != 'approved':
                raise UserError('Solo se paga un pago aprobado.')
            record._check_pay()
            voucher = record._create_voucher()
            record.write({
                'voucher_id': voucher.id,
                'state': 'paid',
                'paid_by': self.env.uid,
                'paid_date': fields.Datetime.now(),
            })
            record._link_employee_move_lines()
            record._create_employee_novelties()
        return True

    def _check_pay(self):
        self.ensure_one()
        company = self.company_id
        errors = []
        if not self.journal_id:
            errors.append('Indique el diario de banco.')
        if not self.payment_date:
            errors.append('Indique la fecha de pago.')
        elif self.journal_id:
            # PPG-09
            lock_date = company._get_user_fiscal_lock_date(self.journal_id)
            if lock_date and self.payment_date <= lock_date:
                errors.append('PPG-09: La fecha de pago está en un periodo contable bloqueado '
                              '(hasta %s).' % lock_date)
        # PPG-13
        pending = self.employee_line_ids.filtered(
            lambda l: l.state == 'proposed' or l.treatment == 'pending')
        if pending:
            errors.append('PPG-13: Faltan por aprobar diferencias de: %s.' % ', '.join(
                pending.mapped('employee_id.name')))
        # PPG-14
        no_partner = self.employee_line_ids.filtered(
            lambda l: l.treatment in ('charge', 'refund', 'settlement') and not l.employee_partner_id)
        if no_partner:
            errors.append('PPG-14: Empleados sin tercero contable: %s.' % ', '.join(
                no_partner.mapped('employee_id.name')))
        needs = {
            'pila_rounding_expense_account_id': any(
                l.treatment == 'rounding' and l.residual_difference > 0 for l in self.line_ids),
            'pila_rounding_income_account_id': any(
                l.treatment == 'rounding' and l.residual_difference < 0 for l in self.line_ids),
            'pila_higher_value_account_id': any(
                l.treatment == 'expense' for l in self.line_ids) or bool(self.employee_line_ids),
            'pila_late_interest_account_id': bool(self.late_interest),
            'pila_employee_receivable_account_id': any(
                l.treatment in ('charge', 'settlement') and l.difference > 0
                for l in self.employee_line_ids),
            'pila_employee_payable_account_id': any(
                l.treatment in ('refund', 'settlement') and l.difference < 0
                for l in self.employee_line_ids),
        }
        for field_name, needed in needs.items():
            if needed and not company[field_name]:
                errors.append('Configure "%s" en los ajustes de pago de PILA.'
                              % company._fields[field_name].string)
        # Los pasivos deben seguir abiertos por el mismo saldo
        for line in self.line_ids:
            amount = -sum(line.move_line_ids.mapped('amount_residual'))
            if not self.currency_id.is_zero(amount - line.liability_amount):
                errors.append('El pasivo de %s cambió desde la consolidación; vuelva a '
                              'consolidar.' % line.partner_id.name)
        if errors:
            raise UserError('\n'.join(errors))

    def _prepare_voucher_vals(self):
        self.ensure_one()
        company = self.company_id
        currency = self.currency_id
        passive, active, reconcile = [], [], []

        def reconcile_line(amount, account, partner, comment):
            amount = currency.round(amount)
            if currency.is_zero(amount):
                return
            reconcile.append((0, 0, {
                'account_id': account.id,
                'partner_id': partner.id,
                'amount': amount,
                'currency_id': currency.id,
                'comment': comment,
                'name': comment,
            }))

        for line in self.line_ids:
            label = '%s %s' % (dict(PILA_SUBSYSTEM)[line.subsystem], line.partner_id.name or '')
            keep_open = -line.residual_difference if line.treatment == 'keep_open' else 0.0
            for aml in line.move_line_ids.sorted(lambda a: a.amount_residual):
                residual = currency.round(abs(aml.amount_residual))
                vals = {
                    'move_line_id': aml.id,
                    'account_id': aml.account_id.id,
                    'partner_id': aml.partner_id.id,
                    'currency_id': currency.id,
                    'name': aml.name,
                    'amount_original': abs(aml.balance),
                    'amount_unreconciled': residual,
                }
                if aml.amount_residual < 0:
                    amount = residual
                    if keep_open > 0:
                        reduce = min(keep_open, residual)
                        amount = currency.round(residual - reduce)
                        keep_open -= reduce
                    if currency.is_zero(amount):
                        continue
                    vals.update(amount=amount, reconcile=amount == residual, line_type='credit')
                    passive.append((0, 0, vals))
                else:
                    vals.update(amount=residual, reconcile=True, line_type='debit')
                    active.append((0, 0, vals))
            residual = line.residual_difference
            if line.treatment == 'rounding':
                account = (company.pila_rounding_expense_account_id if residual > 0
                           else company.pila_rounding_income_account_id)
                reconcile_line(residual, account, self.operator_partner_id,
                               'Ajuste al peso PILA - %s' % label)
            elif line.treatment == 'expense':
                reconcile_line(residual, company.pila_higher_value_account_id,
                               self.operator_partner_id, 'Mayor valor aportes PILA - %s' % label)
            # Diferencias por empleado
            expense_part = 0.0
            for emp in line.employee_line_ids:
                employee_part = emp.difference if emp.treatment in (
                    'charge', 'refund', 'settlement') else 0.0
                if employee_part:
                    account = (company.pila_employee_receivable_account_id if employee_part > 0
                               else company.pila_employee_payable_account_id)
                    reconcile_line(employee_part, account, emp.employee_partner_id,
                                   emp._voucher_comment())
                expense_part += emp.liability_effect - employee_part
            reconcile_line(expense_part, company.pila_higher_value_account_id,
                           self.operator_partner_id, 'Ajuste aportes empleados PILA - %s' % label)
        if self.late_interest:
            reconcile_line(self.late_interest, company.pila_late_interest_account_id,
                           self.operator_partner_id, 'Intereses de mora PILA')
        return {
            'partner_id': self.operator_partner_id.id,
            'partner_type': 'supplier',
            'journal_id': self.journal_id.id,
            'company_id': company.id,
            'currency_id': currency.id,
            'date': self.payment_date,
            'voucher_date': self.payment_date,
            'voucher_reference': self.payment_reference or self.name,
            'amount': self.amount_to_pay,
            'writeoff_option': 'with_writeoff',
            'writeoff_comment': 'Ajustes PILA',
            'user_id': self.env.uid,
            'pila_payment_id': self.id,
            'line_passive_ids': passive,
            'line_active_ids': active,
            'line_reconcile_ids': reconcile,
        }

    def _create_voucher(self):
        self.ensure_one()
        currency = self.currency_id
        # El pagador no necesita permisos de contabilidad: se valida el grupo antes
        voucher = self.env['account.voucher'].sudo().with_company(self.company_id).create(
            self._prepare_voucher_vals())
        voucher.invalidate_recordset()
        # PPG-06: el egreso es exactamente la planilla más la mora
        if not currency.is_zero(voucher.amount - (self.total_form + self.late_interest)):
            raise UserError('PPG-06: El total del egreso no es igual al total de la planilla '
                            'más los intereses de mora.')
        gap = currency.round(voucher.writeoff_amount - voucher.amount_reconcile)
        if gap:
            raise UserError('PPG-06: El egreso queda descuadrado en %s; vuelva a consolidar.' % gap)
        voucher.action_post()
        return voucher

    def _link_employee_move_lines(self):
        self.ensure_one()
        move_lines = self.voucher_id.move_id.line_ids
        for emp in self.employee_line_ids.filtered(
                lambda l: l.treatment in ('charge', 'refund', 'settlement')):
            emp.voucher_move_line_id = move_lines.filtered(
                lambda m: m.name == emp._voucher_comment()
                and m.partner_id == emp.employee_partner_id)[:1]

    def _create_employee_novelties(self):
        self.ensure_one()
        for emp in self.employee_line_ids.filtered(
                lambda l: l.treatment in ('charge', 'refund') and l.employee_active):
            emp._create_novelty()

    # ------------------------------------------------------------------
    # Anulación
    # ------------------------------------------------------------------
    def action_cancel(self):
        self._check_group('hr_payroll_co.group_pila_payment_payer')
        for record in self:
            record._check_cancel()
            if record.voucher_id and record.voucher_id.state != 'cancel':
                record.voucher_id.sudo().with_context(pila_payment_cancel=True).action_cancel()
            record._do_cancel()
        return True

    def _check_cancel(self):
        self.ensure_one()
        if self.state == 'cancel':
            raise UserError('El pago ya está anulado.')
        applied = self.employee_line_ids.filtered(lambda l: l.state == 'applied')
        if applied:
            raise UserError(
                'No se puede anular: las novedades de %s ya se aplicaron en nómina. '
                'Revíselas (reversión de la nómina o novedad contraria) antes de anular.'
                % ', '.join(applied.mapped('employee_id.name')))

    def _do_cancel(self):
        self.ensure_one()
        novelties = self.employee_line_ids.input_id.filtered(lambda n: n.state != 'paid')
        novelties.to_cancel()
        self.employee_line_ids.write({'state': 'cancel'})
        self._release_forms()
        self.write({'state': 'cancel', 'cancelled_by': self.env.uid})
        self.message_post(body='Pago de PILA anulado: los pasivos quedan abiertos de nuevo.')

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _check_group(self, group_xmlid):
        if not self.env.su and not self.env.user.has_group(group_xmlid):
            group = self.env.ref(group_xmlid)
            raise UserError('No tiene permiso para esta acción (%s).' % group.name)

    def action_view_voucher(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.voucher',
            'res_id': self.voucher_id.id,
            'view_mode': 'form',
        }

    def action_view_forms(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Planillas',
            'res_model': 'hr.contribution.form',
            'domain': [('id', 'in', self.contribution_form_ids.ids)],
            'view_mode': 'list,form',
        }
