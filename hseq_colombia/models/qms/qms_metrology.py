# -*- coding: utf-8 -*-
"""Recursos de seguimiento y medición: metrología (7.1.5)."""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

BLOCKED_STATES = ('expired', 'out_of_tolerance', 'out_of_service', 'retired')


class QmsMetrologyEquipment(models.Model):
    _name = 'qms.metrology.equipment'
    _description = 'Equipo de medición'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'code, id'
    _check_company_auto = True

    name = fields.Char('Equipo', required=True, tracking=True)
    code = fields.Char('Código', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    equipment_type = fields.Char('Tipo de instrumento', help='Ej.: calibrador, balanza, termómetro, manómetro.')
    brand = fields.Char('Marca')
    model = fields.Char('Modelo')
    serial_number = fields.Char('Serie')
    process_id = fields.Many2one('qms.process', 'Proceso', check_company=True)
    location_id = fields.Many2one('stock.location', 'Ubicación', check_company=True)
    responsible_id = fields.Many2one('res.users', 'Responsable', tracking=True)
    magnitude = fields.Char('Magnitud', help='Ej.: longitud, masa, temperatura, presión.')
    unit = fields.Char('Unidad')
    range_min = fields.Float('Rango desde', digits=(16, 6))
    range_max = fields.Float('Rango hasta', digits=(16, 6))
    resolution = fields.Float('Resolución', digits=(16, 6))
    emp = fields.Float('Error máximo permitido (EMP)', digits=(16, 6), tracking=True,
                       help='Tolerancia: si el error medido en la calibración la supera, el equipo queda '
                            'fuera de tolerancia.')
    control_type = fields.Selection([('calibration', 'Calibración'), ('verification', 'Verificación'),
                                     ('both', 'Calibración y verificación')], 'Control metrológico',
                                    default='calibration', required=True)
    frequency_months = fields.Integer('Frecuencia (meses)', default=12, required=True)
    calibration_ids = fields.One2many('qms.metrology.calibration', 'equipment_id', 'Calibraciones y verificaciones')
    last_calibration_date = fields.Date('Última calibración', compute='_compute_calibration', store=True)
    next_calibration_date = fields.Date('Próxima calibración', compute='_compute_calibration', store=True,
                                        tracking=True)
    last_error = fields.Float('Último error medido', compute='_compute_calibration', store=True, digits=(16, 6))
    state = fields.Selection([
        ('active', 'Apto para uso'),
        ('expired', 'Calibración vencida'),
        ('out_of_tolerance', 'Fuera de tolerancia'),
        ('out_of_service', 'Fuera de servicio'),
        ('retired', 'Dado de baja'),
    ], 'Estado', default='active', required=True, tracking=True, copy=False)
    usable = fields.Boolean('Se puede usar', compute='_compute_usable', search='_search_usable')
    impact_required = fields.Boolean('Evaluación de impacto pendiente', copy=False, tracking=True)
    impact_assessment = fields.Html('Evaluación de impacto sobre mediciones previas', copy=False,
                                    help='Qué mediciones, lotes o productos se liberaron con el equipo desde la '
                                         'última calibración conforme, y qué se hizo con ellos (7.1.5.2).')
    impact_date_from = fields.Date('Mediciones afectadas desde', copy=False)
    release_ids = fields.Many2many('qms.product.release', string='Liberaciones con este equipo',
                                   compute='_compute_releases')
    action_ids = fields.One2many('safety.action', 'metrology_equipment_id', 'Acciones')

    _code_uniq = models.Constraint('unique(code, company_id)', 'El código del equipo ya existe.')

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '[%s] %s' % (rec.code, rec.name) if rec.code else rec.name

    @api.depends('calibration_ids.date', 'calibration_ids.next_date', 'calibration_ids.measured_error',
                 'frequency_months')
    def _compute_calibration(self):
        for rec in self:
            last = rec.calibration_ids.sorted(lambda c: (c.date, c.id))[-1:]
            rec.last_calibration_date = last.date
            rec.last_error = last.measured_error
            rec.next_calibration_date = last.next_date or (
                last.date and last.date + relativedelta(months=rec.frequency_months or 12))

    @api.depends('state')
    def _compute_usable(self):
        for rec in self:
            rec.usable = rec.state == 'active'

    def _search_usable(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación no soportada.'))
        return [('state', '=' if (operator == '=') == value else '!=', 'active')]

    def _compute_releases(self):
        Release = self.env['qms.product.release']
        for rec in self:
            rec.release_ids = Release.search([('equipment_ids', 'in', rec.id)], limit=200)

    def check_usable(self):
        """Lanza un error si alguno de los equipos no está apto (bloqueo de uso)."""
        blocked = self.filtered(lambda e: e.state != 'active')
        if blocked:
            raise ValidationError(_(
                'No se pueden usar estos equipos de medición hasta resolver su estado:\n- %s',
                '\n- '.join('%s: %s' % (e.display_name, dict(self._fields['state']._description_selection(
                    self.env))[e.state]) for e in blocked)))

    def _set_blocked(self, state, reason):
        for rec in self:
            if rec.state == state:
                continue
            last_ok = rec.calibration_ids.filtered(lambda c: c.result == 'conform').sorted('date')[-1:]
            rec.write({'state': state, 'impact_required': True, 'impact_date_from': last_ok.date or False})
            rec.message_post(body=reason)
            rec.activity_schedule(
                'mail.mail_activity_data_todo', summary=_('Evaluar impacto en mediciones previas'),
                note=_('El equipo %s quedó bloqueado. Revise las mediciones y liberaciones hechas con él '
                       'desde la última calibración conforme y registre la evaluación de impacto.',
                       rec.display_name),
                user_id=(rec.responsible_id or rec.company_id.qms_manager_id or self.env.user).id)

    def action_close_impact(self):
        for rec in self:
            if not rec.impact_assessment or rec.impact_assessment in ('<p><br></p>', '<p></p>'):
                raise UserError(_('Registre la evaluación de impacto de %s.', rec.display_name))
        self.write({'impact_required': False})
        self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_out_of_service(self):
        self._set_blocked('out_of_service', _('Equipo puesto fuera de servicio.'))

    def action_retire(self):
        self.write({'state': 'retired', 'active': False})

    def action_reactivate(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.impact_required:
                raise UserError(_('Cierre primero la evaluación de impacto de %s.', rec.display_name))
            if not rec.next_calibration_date or rec.next_calibration_date < today:
                raise UserError(_('Registre una calibración conforme y vigente de %s antes de habilitarlo.',
                                  rec.display_name))
            last = rec.calibration_ids.sorted(lambda c: (c.date, c.id))[-1:]
            if last.result != 'conform':
                raise UserError(_('La última calibración de %s no es conforme.', rec.display_name))
        self.write({'state': 'active'})

    @api.model
    def _cron_calibration(self):
        """Aviso 30 días antes y paso automático a Vencido al superar la fecha."""
        today = fields.Date.context_today(self)
        for rec in self.search([('state', '=', 'active'), ('next_calibration_date', '!=', False)]):
            if rec.next_calibration_date < today:
                rec._set_blocked('expired', _('Calibración vencida el %s: el equipo queda bloqueado.',
                                              rec.next_calibration_date))
                continue
            notice = rec.company_id.qms_calibration_notice_days or 30
            summary = _('Programar calibración de %s', rec.code)
            if (rec.next_calibration_date - today).days <= notice and not rec.activity_ids.filtered(
                    lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_calibration_date,
                                      summary=summary,
                                      user_id=(rec.responsible_id or rec.company_id.qms_manager_id
                                               or self.env.user).id)


class QmsMetrologyCalibration(models.Model):
    _name = 'qms.metrology.calibration'
    _description = 'Calibración o verificación'
    _order = 'date desc, id desc'

    equipment_id = fields.Many2one('qms.metrology.equipment', 'Equipo', required=True, ondelete='cascade',
                                   index=True)
    company_id = fields.Many2one(related='equipment_id.company_id', store=True)
    control_type = fields.Selection([('calibration', 'Calibración'), ('verification', 'Verificación interna')],
                                    'Tipo', required=True, default='calibration')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    next_date = fields.Date('Próxima fecha')
    laboratory_id = fields.Many2one('res.partner', 'Laboratorio')
    accredited = fields.Boolean('Laboratorio acreditado (ONAC)')
    certificate_number = fields.Char('N.º de certificado')
    certificate = fields.Binary('Certificado', attachment=True)
    certificate_name = fields.Char('Nombre del certificado')
    measured_error = fields.Float('Error encontrado', digits=(16, 6))
    uncertainty = fields.Float('Incertidumbre', digits=(16, 6))
    emp = fields.Float(related='equipment_id.emp', string='EMP')
    result = fields.Selection([('conform', 'Conforme'), ('nonconform', 'No conforme')], 'Resultado',
                              compute='_compute_result', store=True, readonly=False)
    notes = fields.Text('Observaciones')

    @api.depends('measured_error', 'equipment_id.emp')
    def _compute_result(self):
        for rec in self:
            emp = rec.equipment_id.emp
            rec.result = 'nonconform' if emp and abs(rec.measured_error) > emp else 'conform'

    @api.onchange('date', 'equipment_id')
    def _onchange_date(self):
        if self.date and self.equipment_id:
            self.next_date = self.date + relativedelta(months=self.equipment_id.frequency_months or 12)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            if not rec.next_date:
                rec.next_date = rec.date + relativedelta(months=rec.equipment_id.frequency_months or 12)
            if rec.control_type == 'calibration' and rec.laboratory_id and not rec.accredited:
                rec.equipment_id.message_post(body=_(
                    'Calibración del %s con un laboratorio no marcado como acreditado: conserve la evidencia '
                    'de la trazabilidad a patrones nacionales o internacionales.', rec.date))
            if rec.result == 'nonconform':
                rec.equipment_id._set_blocked('out_of_tolerance', _(
                    'Error de %(error)s mayor que el EMP (%(emp)s) en la calibración del %(date)s: el equipo '
                    'queda fuera de tolerancia.', error=rec.measured_error, emp=rec.equipment_id.emp, date=rec.date))
        return records
