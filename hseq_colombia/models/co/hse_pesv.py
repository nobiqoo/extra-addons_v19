# -*- coding: utf-8 -*-
"""Plan Estratégico de Seguridad Vial (PESV).

Ley 1503 de 2011, art. 12 (modificado por la Ley 2050 de 2020): obligado quien
tenga más de 10 vehículos o contrate o administre personal de conductores
(desde 2). Res. 40595 de 2022 del Ministerio de Transporte: metodología de 24
pasos en niveles básico (18 pasos), estándar (22) y avanzado (24) según la
misionalidad y el tamaño. Paso 16: inspección preoperacional diaria; paso
17: mantenimiento preventivo; paso 19: retención de registros (5 años,
preoperacionales 1 año).
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

VEHICLE_TYPES = [
    ('car', 'Automóvil / campero'), ('pickup', 'Camioneta'), ('truck', 'Camión / tractocamión'),
    ('bus', 'Bus / buseta / microbús'), ('van', 'Furgón / van'), ('motorcycle', 'Motocicleta'),
    ('machinery', 'Maquinaria autopropulsada'), ('bicycle', 'Bicicleta'), ('scooter', 'Patineta / VMP'),
    ('other', 'Otro'),
]
NON_MOTORIZED = ('bicycle', 'scooter')
LICENSE_CATEGORIES = [(c, c) for c in ('A1', 'A2', 'B1', 'B2', 'B3', 'C1', 'C2', 'C3')]
PESV_LEVELS = [('basic', 'Básico'), ('standard', 'Estándar'), ('advanced', 'Avanzado')]


def pesv_level(misionality, vehicles, drivers):
    """Nivel del PESV según la tabla de la Res. 40595 de 2022 (False si no está obligado)."""
    if vehicles <= 10 and drivers < 2:
        return False
    size = max(vehicles, drivers)
    if misionality == 'transport':
        return 'basic' if size < 20 else 'standard' if size <= 50 else 'advanced'
    return 'basic' if size < 50 else 'standard' if size <= 100 else 'advanced'


class HseVehicle(models.Model):
    _name = 'hse.vehicle'
    _description = 'Vehículo (PESV)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Placa o identificación', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    vehicle_type = fields.Selection(VEHICLE_TYPES, 'Tipo', required=True, default='car')
    ownership = fields.Selection([('own', 'Propio'), ('leased', 'Arrendado / renting'),
                                  ('contractor', 'De contratista'), ('employee', 'Del trabajador al servicio de '
                                                                                 'la empresa')],
                                 'Propiedad', required=True, default='own')
    brand = fields.Char('Marca')
    model_name = fields.Char('Línea')
    model_year = fields.Integer('Modelo (año)')
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True)
    driver_ids = fields.Many2many('hr.employee', string='Conductores autorizados')
    odometer = fields.Float('Kilometraje actual', tracking=True)
    soat_number = fields.Char('Póliza SOAT')
    soat_expiry = fields.Date('Vence el SOAT', tracking=True)
    rtm_exempt_until = fields.Date('Exento de revisión técnico-mecánica hasta',
                                   help='Vehículos nuevos según el Código Nacional de Tránsito.')
    rtm_expiry = fields.Date('Vence la revisión técnico-mecánica', tracking=True)
    insurance_expiry = fields.Date('Vence la póliza de responsabilidad civil')
    out_of_service = fields.Boolean('Fuera de servicio', tracking=True)
    out_of_service_reason = fields.Char('Motivo')
    preop_template_ids = fields.Many2many('hse.vehicle.preop.item', string='Ítems del preoperacional',
                                          help='Vacío: se usan los ítems del tipo de vehículo.')
    preoperational_ids = fields.One2many('hse.vehicle.preoperational', 'vehicle_id', 'Preoperacionales')
    maintenance_ids = fields.One2many('hse.vehicle.maintenance', 'vehicle_id', 'Mantenimientos')
    last_preop_date = fields.Datetime('Último preoperacional', compute='_compute_last')
    next_maintenance_date = fields.Date('Próximo mantenimiento', compute='_compute_last')
    doc_status = fields.Selection([('ok', 'Al día'), ('expiring', 'Vence en 30 días'), ('expired', 'Vencido')],
                                  'Documentos', compute='_compute_doc_status', search='_search_doc_status')
    can_operate = fields.Boolean('Puede operar', compute='_compute_doc_status')

    _name_uniq = models.Constraint('unique(company_id, name)', 'La placa ya está registrada.')

    def _expiries(self):
        self.ensure_one()
        if self.vehicle_type in NON_MOTORIZED:
            return []
        dates = [self.soat_expiry]
        today = fields.Date.context_today(self)
        if not (self.rtm_exempt_until and self.rtm_exempt_until >= today):
            dates.append(self.rtm_expiry)
        return dates

    @api.depends('soat_expiry', 'rtm_expiry', 'rtm_exempt_until', 'out_of_service', 'vehicle_type')
    def _compute_doc_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            dates = rec._expiries()
            if any(not d or d < today for d in dates):
                rec.doc_status = 'expired'
            elif any(d <= today + timedelta(days=30) for d in dates):
                rec.doc_status = 'expiring'
            else:
                rec.doc_status = 'ok'
            rec.can_operate = rec.doc_status != 'expired' and not rec.out_of_service

    def _search_doc_status(self, operator, value):
        if operator != '=':
            raise UserError(_('Operación no soportada.'))
        ids = self.search([]).filtered(lambda v: v.doc_status == value).ids
        return [('id', 'in', ids)]

    def _compute_last(self):
        for rec in self:
            preop = rec.preoperational_ids.sorted('date', reverse=True)[:1]
            rec.last_preop_date = preop.date if preop else False
            pending = rec.maintenance_ids.filtered(lambda m: m.state == 'planned' and m.planned_date)
            rec.next_maintenance_date = min(pending.mapped('planned_date')) if pending else False

    def _preop_items(self):
        self.ensure_one()
        return self.preop_template_ids or self.env['hse.vehicle.preop.item'].search([
            '|', ('vehicle_types', '=', False), ('vehicle_types', 'ilike', self.vehicle_type)])

    @api.model
    def _cron_documents(self):
        today = fields.Date.context_today(self)
        for vehicle in self.search([]):
            if vehicle.doc_status == 'ok' or vehicle.activity_ids:
                continue
            user = vehicle.company_id.hse_responsible_id.user_id or vehicle.create_uid
            vehicle.activity_schedule('mail.mail_activity_data_todo', date_deadline=today,
                                      summary=_('SOAT o revisión técnico-mecánica vencida o por vencer'),
                                      user_id=user.id)


class HseVehiclePreopItem(models.Model):
    _name = 'hse.vehicle.preop.item'
    _description = 'Ítem de inspección preoperacional'
    _order = 'sequence, id'

    name = fields.Char('Ítem', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    group = fields.Char('Grupo', help='Por ejemplo: luces, frenos, llantas, documentos, equipo de carretera.')
    critical = fields.Boolean('Crítico', help='Si no cumple, el vehículo no puede operar.')
    vehicle_types = fields.Char('Tipos de vehículo', help='Códigos separados por coma (car,pickup,truck…). '
                                                          'Vacío: todos.')
    active = fields.Boolean('Activo', default=True)


class HseVehiclePreoperational(models.Model):
    _name = 'hse.vehicle.preoperational'
    _description = 'Inspección preoperacional'
    _inherit = ['mail.thread']
    _order = 'date desc, id desc'

    vehicle_id = fields.Many2one('hse.vehicle', 'Vehículo', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='vehicle_id.company_id', store=True, string='Compañía')
    driver_id = fields.Many2one('hr.employee', 'Conductor', required=True)
    date = fields.Datetime('Fecha y hora', required=True, default=fields.Datetime.now)
    odometer = fields.Float('Kilometraje')
    line_ids = fields.One2many('hse.vehicle.preoperational.line', 'preop_id', 'Ítems')
    fit = fields.Boolean('Apto para operar', compute='_compute_fit', store=True)
    failed_items = fields.Char('Ítems que no cumplen', compute='_compute_fit', store=True)
    signature = fields.Binary('Firma del conductor', attachment=True)
    latitude = fields.Float('Latitud', digits=(10, 7))
    longitude = fields.Float('Longitud', digits=(10, 7))
    notes = fields.Text('Observaciones')

    @api.depends('line_ids.result', 'line_ids.critical')
    def _compute_fit(self):
        for rec in self:
            failed = rec.line_ids.filtered(lambda l: l.result == 'fail')
            rec.fit = not failed.filtered('critical')
            rec.failed_items = ', '.join(failed.mapped('name')) or False

    @api.onchange('vehicle_id')
    def _onchange_vehicle(self):
        if self.vehicle_id and not self.line_ids:
            self.line_ids = [(0, 0, {'item_id': i.id, 'name': i.name, 'critical': i.critical})
                             for i in self.vehicle_id._preop_items()]

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            if not rec.line_ids:
                rec.line_ids = [(0, 0, {'item_id': i.id, 'name': i.name, 'critical': i.critical})
                                for i in rec.vehicle_id._preop_items()]
            if rec.odometer and rec.odometer > rec.vehicle_id.odometer:
                rec.vehicle_id.odometer = rec.odometer
            rec._after_inspection()
        return records

    def _after_inspection(self):
        """Ítem crítico que no cumple: vehículo fuera de servicio y mantenimiento correctivo."""
        for rec in self.filtered(lambda r: r.line_ids and not r.fit):
            rec.vehicle_id.write({'out_of_service': True,
                                  'out_of_service_reason': _('Preoperacional: %s', rec.failed_items)})
            self.env['hse.vehicle.maintenance'].create({
                'vehicle_id': rec.vehicle_id.id, 'maintenance_type': 'corrective',
                'planned_date': fields.Date.context_today(rec),
                'description': _('Falla en preoperacional: %s', rec.failed_items),
            })
        drivers_issue = self.filtered(lambda r: r.driver_id and not r.driver_id.sudo()._hse_driver_ok(
            fields.Date.context_today(r)))
        for rec in drivers_issue:
            rec.message_post(body=_('Atención: el conductor no tiene la licencia de conducción vigente.'))


class HseVehiclePreoperationalLine(models.Model):
    _name = 'hse.vehicle.preoperational.line'
    _description = 'Ítem del preoperacional'
    _order = 'id'

    preop_id = fields.Many2one('hse.vehicle.preoperational', required=True, ondelete='cascade',
                               string='Preoperacional')
    item_id = fields.Many2one('hse.vehicle.preop.item', 'Ítem tipo')
    name = fields.Char('Ítem', required=True)
    critical = fields.Boolean('Crítico')
    result = fields.Selection([('ok', 'Cumple'), ('fail', 'No cumple'), ('na', 'No aplica')], 'Resultado',
                              default='ok')
    observation = fields.Char('Observación')
    photo = fields.Image('Foto', max_width=1280, max_height=1280)


class HseVehicleMaintenance(models.Model):
    _name = 'hse.vehicle.maintenance'
    _description = 'Mantenimiento de vehículo'
    _inherit = ['mail.thread']
    _order = 'planned_date desc, id desc'

    vehicle_id = fields.Many2one('hse.vehicle', 'Vehículo', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='vehicle_id.company_id', store=True, string='Compañía')
    maintenance_type = fields.Selection([('preventive', 'Preventivo'), ('corrective', 'Correctivo')], 'Tipo',
                                        required=True, default='preventive')
    planned_date = fields.Date('Fecha programada')
    done_date = fields.Date('Fecha de ejecución')
    odometer = fields.Float('Kilometraje')
    provider_id = fields.Many2one('res.partner', 'Taller')
    description = fields.Text('Trabajos', required=True)
    cost = fields.Float('Costo')
    next_months = fields.Integer('Próximo preventivo en (meses)')
    next_km = fields.Float('Próximo preventivo en (km)')
    state = fields.Selection([('planned', 'Programado'), ('done', 'Realizado'), ('cancelled', 'Cancelado')],
                             default='planned', required=True, tracking=True, string='Estado')

    def action_done(self):
        for rec in self:
            rec.write({'state': 'done', 'done_date': rec.done_date or fields.Date.context_today(rec)})
            if rec.maintenance_type == 'corrective' and rec.vehicle_id.out_of_service:
                rec.vehicle_id.write({'out_of_service': False, 'out_of_service_reason': False})
            if rec.maintenance_type == 'preventive' and rec.next_months:
                self.create({'vehicle_id': rec.vehicle_id.id, 'maintenance_type': 'preventive',
                             'planned_date': rec.done_date + relativedelta(months=rec.next_months),
                             'description': rec.description, 'next_months': rec.next_months,
                             'next_km': rec.next_km})


class HseDriverTicket(models.Model):
    _name = 'hse.driver.ticket'
    _description = 'Comparendo de conductor'
    _order = 'date desc'

    employee_id = fields.Many2one('hr.employee', 'Conductor', required=True, ondelete='cascade')
    vehicle_id = fields.Many2one('hse.vehicle', 'Vehículo')
    date = fields.Date('Fecha', required=True)
    number = fields.Char('N.º de comparendo')
    infraction = fields.Char('Infracción (código)')
    description = fields.Char('Descripción')
    paid = fields.Boolean('Pagado')
    in_service = fields.Boolean('Durante labores', default=True)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    hse_is_driver = fields.Boolean('Conduce para la empresa', groups='hr.group_hr_user')
    hse_license_number = fields.Char('Licencia de conducción', groups='hr.group_hr_user')
    hse_license_category = fields.Selection(LICENSE_CATEGORIES, 'Categoría', groups='hr.group_hr_user')
    hse_license_expiry = fields.Date('Vence la licencia', groups='hr.group_hr_user')
    hse_runt_check_date = fields.Date('Consulta en RUNT / SIMIT', groups='hr.group_hr_user')
    hse_ticket_ids = fields.One2many('hse.driver.ticket', 'employee_id', 'Comparendos', groups='hr.group_hr_user')

    def _hse_driver_ok(self, day):
        self.ensure_one()
        return bool(self.hse_license_expiry and self.hse_license_expiry >= day)


class HseAlcoholTest(models.Model):
    """Prueba de alcohol o sustancias psicoactivas (programa de cero tolerancia, paso 8 del PESV)."""
    _name = 'hse.alcohol.test'
    _description = 'Prueba de alcohol y sustancias psicoactivas'
    _inherit = ['mail.thread']
    _order = 'date desc'

    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    date = fields.Datetime('Fecha y hora', required=True, default=fields.Datetime.now)
    test_type = fields.Selection([('alcohol', 'Alcohol'), ('drugs', 'Sustancias psicoactivas')], 'Prueba',
                                 required=True, default='alcohol')
    reason = fields.Selection([('random', 'Aleatoria'), ('pre_task', 'Antes de la tarea o del viaje'),
                               ('post_incident', 'Posterior a un incidente'), ('suspicion', 'Sospecha')],
                              'Motivo', default='random')
    device = fields.Char('Equipo (serie)')
    value = fields.Float('Resultado (mg/L o valor del equipo)', digits=(6, 3))
    result = fields.Selection([('negative', 'Negativo'), ('positive', 'Positivo')], 'Resultado', required=True,
                              tracking=True)
    consent = fields.Boolean('El trabajador autorizó la prueba')
    signature = fields.Binary('Firma del trabajador', attachment=True)
    performed_by = fields.Many2one('res.users', 'Realizada por', default=lambda self: self.env.user)
    actions_taken = fields.Text('Medidas tomadas')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records.filtered(lambda r: r.result == 'positive'):
            user = rec.company_id.hse_responsible_id.user_id or rec.performed_by
            rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=fields.Date.context_today(rec),
                                  summary=_('Prueba positiva: aplicar el procedimiento'), user_id=user.id)
        return records


class HseDrivingLog(models.Model):
    """Registro de jornada de conducción (programa de prevención de la fatiga)."""
    _name = 'hse.driving.log'
    _description = 'Jornada de conducción'
    _order = 'start desc'

    employee_id = fields.Many2one('hr.employee', 'Conductor', required=True, index=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    vehicle_id = fields.Many2one('hse.vehicle', 'Vehículo')
    start = fields.Datetime('Inicio', required=True)
    end = fields.Datetime('Fin', required=True)
    hours = fields.Float('Horas', compute='_compute_hours', store=True)
    km = fields.Float('Kilómetros')
    route = fields.Char('Ruta')
    exceeds = fields.Boolean('Supera el máximo diario', compute='_compute_hours', store=True)

    @api.depends('start', 'end', 'employee_id')
    def _compute_hours(self):
        for rec in self:
            rec.hours = (rec.end - rec.start).total_seconds() / 3600 if rec.start and rec.end else 0.0
            limit = rec.employee_id.company_id.hse_max_driving_hours or 0
            rec.exceeds = bool(limit and rec.hours > limit)

    @api.constrains('start', 'end')
    def _check_dates(self):
        for rec in self:
            if rec.end <= rec.start:
                raise UserError(_('El fin de la jornada debe ser posterior al inicio.'))


class HsePesvStep(models.Model):
    _name = 'hse.pesv.step'
    _description = 'Paso del PESV (Res. 40595 de 2022)'
    _order = 'sequence'

    sequence = fields.Integer('Paso', required=True)
    name = fields.Char('Nombre', required=True)
    phase = fields.Selection([('plan', 'Planificación'), ('do', 'Implementación y ejecución'),
                              ('check', 'Seguimiento'), ('act', 'Mejora continua')], 'Fase', required=True)
    applies_basic = fields.Boolean('Aplica en básico')
    applies_standard = fields.Boolean('Aplica en estándar')
    applies_advanced = fields.Boolean('Aplica en avanzado', default=True)
    guidance = fields.Text('Qué exige')

    def applies_to(self, level):
        self.ensure_one()
        return {'basic': self.applies_basic, 'standard': self.applies_standard,
                'advanced': self.applies_advanced}.get(level, False)


class HsePesvPlan(models.Model):
    _name = 'hse.pesv.plan'
    _description = 'Plan Estratégico de Seguridad Vial'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    misionality = fields.Selection([('transport', 'Prestación del servicio de transporte terrestre automotor'),
                                    ('other', 'Actividad diferente al transporte')], 'Misionalidad',
                                   required=True, default='other')
    vehicle_count = fields.Integer('Vehículos', compute='_compute_counts', store=True, readonly=False)
    driver_count = fields.Integer('Conductores', compute='_compute_counts', store=True, readonly=False)
    obliged = fields.Boolean('Obligado a tener PESV', compute='_compute_level', store=True)
    level = fields.Selection(PESV_LEVELS, 'Nivel', compute='_compute_level', store=True, readonly=False,
                             tracking=True)
    leader_id = fields.Many2one('hr.employee', 'Líder del PESV (paso 1)')
    committee_member_ids = fields.Many2many('hr.employee', 'hse_pesv_committee_rel', 'plan_id', 'employee_id',
                                            'Comité de seguridad vial (paso 2)')
    line_ids = fields.One2many('hse.pesv.plan.line', 'plan_id', 'Pasos')
    score = fields.Float('Avance (%)', compute='_compute_score', store=True, digits=(5, 1))
    action_ids = fields.One2many('safety.action', 'hse_pesv_plan_id', 'Plan de acción')
    state = fields.Selection([('draft', 'En curso'), ('done', 'Cerrado')], default='draft', required=True,
                             tracking=True, string='Estado')

    _year_uniq = models.Constraint('unique(company_id, year)', 'Ya existe el PESV de ese año.')

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('PESV %s', rec.year)

    @api.depends('company_id')
    def _compute_counts(self):
        for rec in self:
            rec.vehicle_count = self.env['hse.vehicle'].search_count([('company_id', '=', rec.company_id.id)])
            rec.driver_count = self.env['hr.employee'].sudo().search_count([
                ('company_id', '=', rec.company_id.id), ('hse_is_driver', '=', True)])

    @api.depends('misionality', 'vehicle_count', 'driver_count')
    def _compute_level(self):
        for rec in self:
            level = pesv_level(rec.misionality, rec.vehicle_count, rec.driver_count)
            rec.obliged = bool(level)
            rec.level = level or rec.level or 'basic'

    @api.depends('line_ids.result')
    def _compute_score(self):
        for rec in self:
            lines = rec.line_ids.filtered(lambda l: l.result != 'not_applicable')
            rec.score = len(lines.filtered(lambda l: l.result == 'compliant')) * 100.0 / len(lines) if lines else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._load_steps()
        return records

    def write(self, vals):
        res = super().write(vals)
        if {'level', 'misionality', 'vehicle_count', 'driver_count'} & set(vals):
            self._apply_level()
        return res

    def _load_steps(self):
        steps = self.env['hse.pesv.step'].search([])
        for rec in self:
            existing = rec.line_ids.mapped('step_id')
            rec.line_ids = [(0, 0, {'step_id': s.id}) for s in steps - existing]
            rec._apply_level()

    def _apply_level(self):
        for rec in self:
            for line in rec.line_ids:
                if not line.step_id.applies_to(rec.level):
                    line.write({'result': 'not_applicable', 'excluded_by_level': True})
                elif line.excluded_by_level:
                    line.write({'result': False, 'excluded_by_level': False})

    def action_generate_actions(self):
        Action = self.env['safety.action']
        for rec in self:
            for line in rec.line_ids.filtered(lambda l: l.result == 'non_compliant' and not l.action_id):
                line.action_id = Action.create({
                    'name': _('PESV paso %s: %s', line.step_id.sequence, line.step_id.name),
                    'action_type': 'corrective', 'hse_pesv_plan_id': rec.id, 'company_id': rec.company_id.id,
                    'notes': line.observations,
                })

    def action_done(self):
        for rec in self:
            if rec.line_ids.filtered(lambda l: not l.result):
                raise UserError(_('Hay pasos sin evaluar.'))
        self.write({'state': 'done'})


class HsePesvPlanLine(models.Model):
    _name = 'hse.pesv.plan.line'
    _description = 'Paso evaluado del PESV'
    _order = 'sequence'

    plan_id = fields.Many2one('hse.pesv.plan', required=True, ondelete='cascade', string='PESV')
    step_id = fields.Many2one('hse.pesv.step', 'Paso', required=True)
    sequence = fields.Integer(related='step_id.sequence', store=True, string='N.º')
    phase = fields.Selection(related='step_id.phase', store=True)
    result = fields.Selection([('compliant', 'Cumple'), ('partial', 'Cumple parcialmente'),
                               ('non_compliant', 'No cumple'), ('not_applicable', 'No aplica')], 'Resultado')
    excluded_by_level = fields.Boolean('No exigido por nivel', readonly=True)
    observations = fields.Text('Evidencias / observaciones')
    attachment_ids = fields.Many2many('ir.attachment', string='Soportes')
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True)
