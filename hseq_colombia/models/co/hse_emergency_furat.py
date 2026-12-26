# -*- coding: utf-8 -*-
"""Equipos de emergencia y catálogos FURAT.

Equipos: Res. 0312 de 2019, estándar 5.1.1 (plan de prevención, preparación y
respuesta ante emergencias con recursos inspeccionados) y 5.1.2 (brigada);
Res. 2400 de 1979 (extintores); NTC 2885 (mantenimiento y recarga de
extintores portátiles, prueba hidrostática).

FURAT / FUREL: Res. 156 de 2005, formato con las variables de tipo de lesión,
parte del cuerpo afectada, agente y mecanismo o forma del accidente, y sitio
de ocurrencia.
"""
import base64
import csv
import io
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

EQUIPMENT_TYPES = [
    ('extinguisher', 'Extintor'), ('first_aid_kit', 'Botiquín'), ('stretcher', 'Camilla'),
    ('fire_cabinet', 'Gabinete contra incendio'), ('hydrant', 'Hidrante'), ('alarm', 'Alarma / pulsador'),
    ('aed', 'Desfibrilador (DEA)'), ('eyewash', 'Lavaojos / ducha de emergencia'), ('spill_kit', 'Kit de derrames'),
    ('emergency_light', 'Luz de emergencia'), ('other', 'Otro'),
]


class HseEmergencyEquipment(models.Model):
    _name = 'hse.emergency.equipment'
    _description = 'Equipo de emergencia'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'equipment_type, code'
    _check_company_auto = True

    code = fields.Char('Código (QR)', required=True, copy=False, tracking=True)
    name = fields.Char('Descripción', compute='_compute_name', store=True, readonly=False)
    equipment_type = fields.Selection(EQUIPMENT_TYPES, 'Tipo', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True)
    exact_location = fields.Char('Ubicación exacta')
    brand = fields.Char('Marca')
    serial = fields.Char('Serie')
    out_of_service = fields.Boolean('Fuera de servicio', tracking=True)
    # Extintores
    agent = fields.Selection([('abc', 'Polvo químico seco ABC'), ('co2', 'CO₂'), ('water', 'Agua a presión'),
                              ('clean', 'Agente limpio (solkaflam u otro)'), ('k', 'Tipo K'), ('foam', 'Espuma'),
                              ('other', 'Otro')], 'Agente extintor')
    capacity = fields.Char('Capacidad', help='Por ejemplo, 20 lb o 10 kg.')
    last_recharge_date = fields.Date('Última recarga / mantenimiento', tracking=True)
    recharge_months = fields.Integer('Recarga cada (meses)', default=12)
    next_recharge_date = fields.Date('Próxima recarga', compute='_compute_next_dates', store=True)
    last_hydrostatic_date = fields.Date('Última prueba hidrostática')
    hydrostatic_years = fields.Integer('Prueba hidrostática cada (años)', default=5)
    next_hydrostatic_date = fields.Date('Próxima prueba hidrostática', compute='_compute_next_dates', store=True)
    provider_id = fields.Many2one('res.partner', 'Proveedor del mantenimiento')
    # Revisión periódica
    check_months = fields.Integer('Inspección cada (meses)', default=1)
    check_ids = fields.One2many('hse.emergency.equipment.check', 'equipment_id', 'Inspecciones')
    last_check_date = fields.Date('Última inspección', compute='_compute_next_dates', store=True)
    next_check_date = fields.Date('Próxima inspección', compute='_compute_next_dates', store=True)
    item_ids = fields.One2many('hse.emergency.equipment.item', 'equipment_id', 'Contenido')
    status = fields.Selection([('ok', 'Al día'), ('due', 'Vence en 30 días'), ('overdue', 'Vencido'),
                               ('out', 'Fuera de servicio')], 'Estado', compute='_compute_status')

    _code_uniq = models.Constraint('unique(company_id, code)', 'El código del equipo ya existe.')

    @api.depends('equipment_type', 'code', 'capacity', 'agent')
    def _compute_name(self):
        types = dict(EQUIPMENT_TYPES)
        for rec in self:
            if not rec.name:
                rec.name = ' '.join(filter(None, [types.get(rec.equipment_type), rec.capacity, rec.code]))

    @api.depends('last_recharge_date', 'recharge_months', 'last_hydrostatic_date', 'hydrostatic_years',
                 'check_ids.date', 'check_months', 'equipment_type')
    def _compute_next_dates(self):
        for rec in self:
            is_ext = rec.equipment_type == 'extinguisher'
            rec.next_recharge_date = (rec.last_recharge_date + relativedelta(months=rec.recharge_months)
                                      if is_ext and rec.last_recharge_date and rec.recharge_months else False)
            rec.next_hydrostatic_date = (rec.last_hydrostatic_date + relativedelta(years=rec.hydrostatic_years)
                                         if is_ext and rec.last_hydrostatic_date and rec.hydrostatic_years else False)
            last = max(rec.check_ids.mapped('date')) if rec.check_ids else False
            rec.last_check_date = last
            rec.next_check_date = last + relativedelta(months=rec.check_months) if last and rec.check_months else False

    def _due_dates(self):
        self.ensure_one()
        dates = [self.next_recharge_date, self.next_hydrostatic_date, self.next_check_date]
        dates += [i.expiry_date for i in self.item_ids if i.expiry_date]
        return [d for d in dates if d]

    @api.depends('out_of_service', 'next_recharge_date', 'next_hydrostatic_date', 'next_check_date',
                 'item_ids.expiry_date', 'item_ids.quantity', 'item_ids.min_quantity')
    def _compute_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            dates = rec._due_dates()
            if rec.out_of_service:
                rec.status = 'out'
            elif any(d < today for d in dates) or rec.item_ids.filtered(lambda i: i.quantity < i.min_quantity):
                rec.status = 'overdue'
            elif any(d <= today + timedelta(days=30) for d in dates):
                rec.status = 'due'
            else:
                rec.status = 'ok'

    @api.model
    def _cron_equipment(self):
        today = fields.Date.context_today(self)
        for rec in self.search([]):
            if rec.status in ('due', 'overdue') and not rec.activity_ids:
                user = rec.company_id.hse_responsible_id.user_id or rec.create_uid
                rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=min(rec._due_dates() or [today]),
                                      summary=_('Recarga, prueba, inspección o reposición pendiente'),
                                      user_id=user.id)


class HseEmergencyEquipmentItem(models.Model):
    _name = 'hse.emergency.equipment.item'
    _description = 'Insumo de botiquín o kit'
    _order = 'expiry_date'

    equipment_id = fields.Many2one('hse.emergency.equipment', required=True, ondelete='cascade', string='Equipo')
    name = fields.Char('Insumo', required=True)
    quantity = fields.Float('Cantidad')
    min_quantity = fields.Float('Cantidad mínima')
    lot = fields.Char('Lote')
    expiry_date = fields.Date('Vence')


class HseEmergencyEquipmentCheck(models.Model):
    _name = 'hse.emergency.equipment.check'
    _description = 'Inspección de equipo de emergencia'
    _order = 'date desc, id desc'

    equipment_id = fields.Many2one('hse.emergency.equipment', 'Equipo', required=True, index=True,
                                   ondelete='cascade')
    company_id = fields.Many2one(related='equipment_id.company_id', store=True, string='Compañía')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    inspector_id = fields.Many2one('res.users', 'Inspector', default=lambda self: self.env.user)
    accessible = fields.Boolean('Accesible y despejado', default=True)
    signage = fields.Boolean('Señalizado', default=True)
    physical_ok = fields.Boolean('Buen estado físico', default=True)
    pressure_ok = fields.Boolean('Presión / carga correcta', default=True)
    seal_ok = fields.Boolean('Sello y pasador', default=True)
    supplies_ok = fields.Boolean('Insumos completos y vigentes', default=True)
    result = fields.Selection([('ok', 'Conforme'), ('fail', 'No conforme')], 'Resultado',
                              compute='_compute_result', store=True)
    notes = fields.Text('Observaciones')
    photo = fields.Image('Foto', max_width=1280, max_height=1280)
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True)

    @api.depends('accessible', 'signage', 'physical_ok', 'pressure_ok', 'seal_ok', 'supplies_ok')
    def _compute_result(self):
        for rec in self:
            ok = all([rec.accessible, rec.signage, rec.physical_ok, rec.pressure_ok, rec.seal_ok, rec.supplies_ok])
            rec.result = 'ok' if ok else 'fail'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records.filtered(lambda r: r.result == 'fail'):
            rec.action_id = self.env['safety.action'].create({
                'name': _('Corregir equipo de emergencia %s', rec.equipment_id.code),
                'action_type': 'corrective', 'priority': '2', 'company_id': rec.company_id.id,
                'notes': rec.notes,
            })
        return records


FURAT_TYPES = [
    ('injury', 'Tipo de lesión'), ('body_part', 'Parte del cuerpo afectada'), ('agent', 'Agente del accidente'),
    ('mechanism', 'Mecanismo o forma del accidente'), ('site', 'Sitio de ocurrencia'),
]


class HseFuratCatalog(models.Model):
    _name = 'hse.furat.catalog'
    _description = 'Catálogo FURAT (Res. 156 de 2005)'
    _order = 'catalog_type, sequence, code'

    catalog_type = fields.Selection(FURAT_TYPES, 'Catálogo', required=True)
    code = fields.Char('Código', required=True)
    name = fields.Char('Descripción', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    active = fields.Boolean('Activo', default=True)

    _code_uniq = models.Constraint('unique(catalog_type, code)', 'El código ya existe en el catálogo.')

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s. %s' % (rec.code, rec.name)


class SafetyIncident(models.Model):
    _inherit = 'safety.incident'

    hse_injury_type_ids = fields.Many2many('hse.furat.catalog', 'safety_incident_furat_injury_rel', 'incident_id',
                                           'catalog_id', 'Tipo de lesión (FURAT)',
                                           domain=[('catalog_type', '=', 'injury')])
    hse_body_part_ids = fields.Many2many('hse.furat.catalog', 'safety_incident_furat_body_rel', 'incident_id',
                                        'catalog_id', 'Parte del cuerpo (FURAT)',
                                        domain=[('catalog_type', '=', 'body_part')])
    hse_agent_id = fields.Many2one('hse.furat.catalog', 'Agente (FURAT)', domain=[('catalog_type', '=', 'agent')])
    hse_mechanism_id = fields.Many2one('hse.furat.catalog', 'Mecanismo o forma (FURAT)',
                                       domain=[('catalog_type', '=', 'mechanism')])
    hse_site_id = fields.Many2one('hse.furat.catalog', 'Sitio de ocurrencia (FURAT)',
                                  domain=[('catalog_type', '=', 'site')])
    hse_workday = fields.Selection([('normal', 'Jornada normal'), ('extra', 'Trabajo extra')], 'Jornada')
    hse_inside_company = fields.Selection([('inside', 'Dentro de la empresa'), ('outside', 'Fuera de la empresa')],
                                          'Lugar')
    hse_zone = fields.Selection([('urban', 'Urbana'), ('rural', 'Rural')], 'Zona')
    hse_vehicle_id = fields.Many2one('hse.vehicle', 'Vehículo involucrado (siniestro vial)')
    hse_change_id = fields.Many2one('hse.change.request', 'Gestión del cambio relacionada')

    def _check_can_close(self):
        super()._check_can_close()
        for rec in self.filtered(lambda r: r.hse_event_class == 'work_accident'):
            missing = []
            if not rec.hse_injury_type_ids:
                missing.append(_('tipo de lesión'))
            if not rec.hse_body_part_ids:
                missing.append(_('parte del cuerpo'))
            if not rec.hse_agent_id:
                missing.append(_('agente'))
            if not rec.hse_mechanism_id:
                missing.append(_('mecanismo'))
            if missing:
                raise UserError(_('Complete los catálogos FURAT de %s: %s.', rec.display_name, ', '.join(missing)))


class HseFuratExport(models.TransientModel):
    """Archivo plano de AT/EL con las variables del FURAT.

    Cada ARL publica su propia estructura de cargue masivo; esta exportación
    trae las variables de la Res. 156 con sus códigos y el orden de columnas
    se ajusta con la ARL antes del primer cargue.
    """
    _name = 'hse.furat.export'
    _description = 'Exportar AT/EL (variables FURAT)'

    date_from = fields.Date('Desde', required=True,
                            default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date('Hasta', required=True, default=fields.Date.context_today)
    arl_id = fields.Many2one('res.partner', 'ARL', domain=[('hse_is_arl', '=', True)])
    separator = fields.Selection([(';', 'Punto y coma'), (',', 'Coma'), ('|', 'Barra vertical')], 'Separador',
                                 default=';', required=True)
    file = fields.Binary('Archivo', readonly=True)
    file_name = fields.Char('Nombre', readonly=True)

    HEADER = ['radicado_furat', 'referencia', 'fecha_evento', 'hora_evento', 'clasificacion', 'gravedad',
              'documento_trabajador', 'trabajador', 'centro_trabajo', 'codigo_centro_arl', 'tipo_accidente',
              'jornada', 'labor_habitual', 'lugar', 'zona', 'sitio_codigo', 'sitio', 'tipo_lesion_codigos',
              'tipo_lesion', 'parte_cuerpo_codigos', 'parte_cuerpo', 'agente_codigo', 'agente',
              'mecanismo_codigo', 'mecanismo', 'dias_incapacidad', 'dias_cargados', 'fecha_reporte_arl']

    def _rows(self):
        domain = [('hse_event_class', 'in', ('work_accident', 'occupational_disease')),
                  ('date', '>=', fields.Datetime.to_datetime(self.date_from)),
                  ('date', '<', fields.Datetime.to_datetime(self.date_to + timedelta(days=1))),
                  ('state', '!=', 'cancelled')]
        if self.arl_id:
            domain.append(('hse_arl_id', '=', self.arl_id.id))
        incidents = self.env['safety.incident'].search(domain, order='date')
        labels = {f: dict(self.env['safety.incident']._fields[f]._description_selection(self.env))
                  for f in ('hse_event_class', 'hse_at_severity', 'hse_at_type', 'hse_workday', 'hse_inside_company',
                            'hse_zone')}
        for inc in incidents:
            emp = inc.hse_employee_id.sudo()
            local = fields.Datetime.context_timestamp(inc, inc.date)
            yield [
                inc.hse_furat_number or '', inc.reference or '', local.strftime('%Y-%m-%d'), local.strftime('%H:%M'),
                labels['hse_event_class'].get(inc.hse_event_class, ''),
                labels['hse_at_severity'].get(inc.hse_at_severity, ''),
                emp.identification_id or '', emp.name or '', inc.hse_work_center_id.name or '',
                inc.hse_work_center_id.code or '', labels['hse_at_type'].get(inc.hse_at_type, ''),
                labels['hse_workday'].get(inc.hse_workday, ''), 'SI' if inc.hse_in_usual_work else 'NO',
                labels['hse_inside_company'].get(inc.hse_inside_company, ''), labels['hse_zone'].get(inc.hse_zone, ''),
                inc.hse_site_id.code or '', inc.hse_site_id.name or '',
                ','.join(inc.hse_injury_type_ids.mapped('code')), ', '.join(inc.hse_injury_type_ids.mapped('name')),
                ','.join(inc.hse_body_part_ids.mapped('code')), ', '.join(inc.hse_body_part_ids.mapped('name')),
                inc.hse_agent_id.code or '', inc.hse_agent_id.name or '',
                inc.hse_mechanism_id.code or '', inc.hse_mechanism_id.name or '',
                int(inc.hse_incapacity_days), int(inc.hse_charged_days),
                inc.hse_arl_report_date and inc.hse_arl_report_date.isoformat() or '',
            ]

    def action_export(self):
        self.ensure_one()
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=self.separator)
        writer.writerow(self.HEADER)
        count = 0
        for row in self._rows():
            writer.writerow(row)
            count += 1
        if not count:
            raise UserError(_('No hay AT ni EL en el periodo.'))
        self.write({'file': base64.b64encode(buf.getvalue().encode('utf-8-sig')),
                    'file_name': 'furat_%s_%s.csv' % (self.date_from, self.date_to)})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'target': 'new'}
