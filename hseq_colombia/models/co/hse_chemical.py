# -*- coding: utf-8 -*-
"""Sustancias químicas (SGA) e higiene industrial.

Decreto 1496 de 2018 (adopta el Sistema Globalmente Armonizado, revisión 6)
y Res. 773 de 2021 (acciones para aplicar el SGA en los lugares de trabajo:
inventario de productos químicos, fichas de datos de seguridad en español
con 16 secciones, etiquetado y comunicación de peligros). Ley 55 de 1993
(Convenio 170 de la OIT).

Higiene industrial: Res. 0312 de 2019, estándar 4.1.4 (mediciones
ambientales de los peligros prioritarios, realizadas con equipos calibrados y
por personal con licencia en SST), Res. 2400 de 1979 y Res. 1792 de 1990
(valores límite de ruido).
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class HseGhsPictogram(models.Model):
    _name = 'hse.ghs.pictogram'
    _description = 'Pictograma del SGA'
    _order = 'code'

    code = fields.Char('Código', required=True)
    name = fields.Char('Peligro', required=True)
    symbol = fields.Char('Símbolo')
    image = fields.Binary('Imagen (SVG)', attachment=True)

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s %s' % (rec.code, rec.name)


class HseChemicalStorageClass(models.Model):
    _name = 'hse.chemical.storage.class'
    _description = 'Grupo de almacenamiento de sustancias'
    _order = 'sequence, id'

    name = fields.Char('Grupo', required=True)
    code = fields.Char('Código', required=True)
    sequence = fields.Integer('Secuencia', default=10)


class HseChemicalCompatibilityRule(models.Model):
    _name = 'hse.chemical.compatibility.rule'
    _description = 'Regla de compatibilidad para almacenamiento'
    _order = 'class_a_id, class_b_id'

    class_a_id = fields.Many2one('hse.chemical.storage.class', 'Grupo A', required=True, ondelete='cascade')
    class_b_id = fields.Many2one('hse.chemical.storage.class', 'Grupo B', required=True, ondelete='cascade')
    result = fields.Selection([('compatible', 'Compatible'), ('caution', 'Con restricciones'),
                               ('incompatible', 'Incompatible: almacenar separados')], 'Resultado', required=True)
    note = fields.Char('Condición')

    @api.model
    def _lookup(self, class_a, class_b):
        if not class_a or not class_b:
            return self.browse()
        return self.search(['|', '&', ('class_a_id', '=', class_a.id), ('class_b_id', '=', class_b.id),
                            '&', ('class_a_id', '=', class_b.id), ('class_b_id', '=', class_a.id)], limit=1)


class HseChemicalProduct(models.Model):
    _name = 'hse.chemical.product'
    _description = 'Producto químico'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Producto', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    supplier_id = fields.Many2one('res.partner', 'Proveedor / fabricante')
    use = fields.Char('Uso en la empresa')
    physical_state = fields.Selection([('solid', 'Sólido'), ('liquid', 'Líquido'), ('gas', 'Gas'),
                                       ('aerosol', 'Aerosol')], 'Estado físico')
    un_number = fields.Char('Número ONU')
    component_ids = fields.One2many('hse.chemical.component', 'product_id', 'Componentes peligrosos')
    pictogram_ids = fields.Many2many('hse.ghs.pictogram', string='Pictogramas SGA')
    signal_word = fields.Selection([('danger', 'Peligro'), ('warning', 'Atención'), ('none', 'Sin palabra')],
                                   'Palabra de advertencia')
    hazard_statements = fields.Text('Indicaciones de peligro (H)')
    precautionary_statements = fields.Text('Consejos de prudencia (P)')
    storage_class_id = fields.Many2one('hse.chemical.storage.class', 'Grupo de almacenamiento')
    sds = fields.Binary('Ficha de datos de seguridad (FDS)', attachment=True)
    sds_name = fields.Char('Nombre de la FDS')
    sds_spanish = fields.Boolean('FDS en español')
    sds_16_sections = fields.Boolean('FDS con las 16 secciones del SGA')
    sds_date = fields.Date('Fecha de revisión de la FDS')
    sds_status = fields.Selection([('missing', 'Sin FDS válida'), ('outdated', 'FDS desactualizada'),
                                   ('ok', 'FDS al día')], 'Estado de la FDS', compute='_compute_sds_status',
                                  search='_search_sds_status')
    label_ok = fields.Boolean('Etiquetado SGA verificado')
    ppe_ids = fields.Many2many('safety.ppe', string='EPP requeridos')
    first_aid = fields.Text('Primeros auxilios')
    spill_response = fields.Text('Atención de derrames')
    stock_ids = fields.One2many('hse.chemical.stock', 'product_id', 'Ubicaciones y cantidades')
    hazard_line_ids = fields.Many2many('hse.hazard.matrix.line', string='Peligros de la matriz')
    hygiene_study_ids = fields.Many2many('hse.hygiene.study', string='Mediciones de higiene')

    def _sds_ok(self):
        self.ensure_one()
        if not (self.sds and self.sds_spanish and self.sds_16_sections and self.sds_date):
            return 'missing'
        years = self.company_id.hse_sds_review_years or 5
        if self.sds_date + relativedelta(years=years) < fields.Date.context_today(self):
            return 'outdated'
        return 'ok'

    @api.depends('sds', 'sds_spanish', 'sds_16_sections', 'sds_date')
    def _compute_sds_status(self):
        for rec in self:
            rec.sds_status = rec._sds_ok()

    def _search_sds_status(self, operator, value):
        if operator != '=':
            raise UserError(_('Operación no soportada.'))
        return [('id', 'in', self.search([]).filtered(lambda p: p._sds_ok() == value).ids)]

    @api.model
    def _cron_sds_review(self):
        for product in self.search([]):
            if product.sds_status == 'ok' or product.activity_ids:
                continue
            user = product.company_id.hse_responsible_id.user_id or product.create_uid
            product.activity_schedule('mail.mail_activity_data_todo', date_deadline=fields.Date.context_today(product),
                                      summary=_('Solicitar FDS vigente en español (16 secciones)'), user_id=user.id)


class HseChemicalComponent(models.Model):
    _name = 'hse.chemical.component'
    _description = 'Componente de producto químico'

    product_id = fields.Many2one('hse.chemical.product', required=True, ondelete='cascade', string='Producto')
    name = fields.Char('Sustancia', required=True)
    cas = fields.Char('N.º CAS')
    concentration = fields.Char('Concentración')


class HseChemicalStock(models.Model):
    _name = 'hse.chemical.stock'
    _description = 'Almacenamiento de producto químico'
    _order = 'location_id, product_id'

    product_id = fields.Many2one('hse.chemical.product', 'Producto', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='product_id.company_id', store=True, string='Compañía')
    location_id = fields.Many2one('safety.location', 'Ubicación', required=True)
    quantity = fields.Float('Cantidad')
    uom = fields.Char('Unidad', default='L')
    max_quantity = fields.Float('Cantidad máxima permitida')
    compatibility_warning = fields.Text('Incompatibilidades en la ubicación', compute='_compute_compatibility')

    def _compute_compatibility(self):
        Rule = self.env['hse.chemical.compatibility.rule']
        for rec in self:
            neighbors = self.search([('location_id', '=', rec.location_id.id), ('id', '!=', rec.id or 0)])
            issues = []
            for other in neighbors:
                rule = Rule._lookup(rec.product_id.storage_class_id, other.product_id.storage_class_id)
                if rule and rule.result != 'compatible':
                    issues.append('%s: %s%s' % (other.product_id.name, dict(rule._fields['result'].selection)[
                        rule.result], (' (%s)' % rule.note) if rule.note else ''))
            rec.compatibility_warning = '\n'.join(issues) or False


AGENTS = [
    ('noise', 'Ruido'), ('lighting', 'Iluminación'), ('particulate', 'Material particulado'),
    ('gases', 'Gases y vapores'), ('heat', 'Estrés térmico por calor'), ('cold', 'Frío'),
    ('vibration', 'Vibraciones'), ('ionizing', 'Radiación ionizante'), ('non_ionizing', 'Radiación no ionizante'),
    ('biological', 'Agentes biológicos'), ('other', 'Otro'),
]


class HseHygieneLimit(models.Model):
    _name = 'hse.hygiene.limit'
    _description = 'Valor límite permisible'
    _order = 'agent, name'

    name = fields.Char('Criterio', required=True)
    agent = fields.Selection(AGENTS, 'Agente', required=True)
    limit_value = fields.Float('Valor límite', required=True, digits=(12, 4))
    action_value = fields.Float('Nivel de acción', digits=(12, 4),
                                help='Valor desde el que se activan acciones preventivas o el SVE.')
    unit = fields.Char('Unidad', required=True)
    kind = fields.Selection([('max', 'Máximo permitido'), ('min', 'Mínimo requerido')], 'Tipo', required=True,
                            default='max')
    reference = fields.Char('Referencia')


class HseHygieneStudy(models.Model):
    _name = 'hse.hygiene.study'
    _description = 'Evaluación de higiene industrial'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', check_company=True)
    agent = fields.Selection(AGENTS, 'Agente evaluado', required=True, tracking=True)
    date = fields.Date('Fecha de la medición', required=True, default=fields.Date.context_today)
    provider_id = fields.Many2one('res.partner', 'Empresa que mide')
    professional = fields.Char('Profesional', required=True)
    professional_license = fields.Char('Licencia en SST', required=True)
    equipment = fields.Char('Equipo utilizado')
    calibration_date = fields.Date('Fecha de calibración del equipo')
    methodology = fields.Text('Metodología / norma técnica')
    report = fields.Binary('Informe', attachment=True)
    report_name = fields.Char('Nombre del informe')
    line_ids = fields.One2many('hse.hygiene.measurement', 'study_id', 'Mediciones', copy=True)
    exceed_count = fields.Integer('Puntos fuera del límite', compute='_compute_counts', store=True)
    action_count = fields.Integer('Puntos sobre el nivel de acción', compute='_compute_counts', store=True)
    hazard_line_ids = fields.Many2many('hse.hazard.matrix.line', string='Peligros de la matriz relacionados')
    action_ids = fields.One2many('safety.action', 'hse_hygiene_study_id', 'Acciones')
    next_date = fields.Date('Próxima medición')
    conclusions = fields.Html('Conclusiones y recomendaciones')
    state = fields.Selection([('draft', 'Borrador'), ('done', 'Revisada')], default='draft', required=True,
                             tracking=True, string='Estado')

    @api.depends('line_ids.result')
    def _compute_counts(self):
        for rec in self:
            rec.exceed_count = len(rec.line_ids.filtered(lambda l: l.result == 'exceeds'))
            rec.action_count = len(rec.line_ids.filtered(lambda l: l.result == 'action'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.hygiene.study') or '/'
        return super().create(vals_list)

    def action_done(self):
        Action = self.env['safety.action']
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('Registre las mediciones.'))
            if rec.calibration_date and rec.calibration_date < rec.date - timedelta(days=366):
                raise UserError(_('El equipo no tenía calibración vigente (más de un año) en la fecha de medición.'))
            for line in rec.line_ids.filtered(lambda l: l.result == 'exceeds' and not l.action_id):
                line.action_id = Action.create({
                    'name': _('Controlar %s en %s', dict(AGENTS)[rec.agent], line.point),
                    'action_type': 'corrective', 'priority': '2', 'company_id': rec.company_id.id,
                    'hse_hygiene_study_id': rec.id,
                    'notes': _('Medido %s %s; límite %s.', line.value, line.unit or '', line.limit_value),
                })
            if rec.exceed_count:
                for hline in rec.hazard_line_ids:
                    hline.matrix_id.message_post(body=_(
                        'La medición %s supera el valor límite: revise la valoración y los controles de "%s".',
                        rec.name, hline.description))
        self.write({'state': 'done'})

    def action_reset(self):
        self.write({'state': 'draft'})


class HseHygieneMeasurement(models.Model):
    _name = 'hse.hygiene.measurement'
    _description = 'Punto de medición higiénica'
    _order = 'study_id, id'

    study_id = fields.Many2one('hse.hygiene.study', required=True, ondelete='cascade', string='Evaluación')
    point = fields.Char('Punto, área o puesto', required=True)
    job_id = fields.Many2one('hr.job', 'Cargo')
    exposed = fields.Integer('Expuestos')
    exposure_hours = fields.Float('Horas de exposición por jornada')
    value = fields.Float('Valor medido', required=True, digits=(12, 4))
    limit_id = fields.Many2one('hse.hygiene.limit', 'Criterio', domain="[('agent', '=', parent.agent)]")
    unit = fields.Char('Unidad', compute='_compute_from_limit', store=True, readonly=False)
    limit_value = fields.Float('Valor límite', compute='_compute_from_limit', store=True, readonly=False,
                               digits=(12, 4))
    action_value = fields.Float('Nivel de acción', compute='_compute_from_limit', store=True, readonly=False,
                                digits=(12, 4))
    kind = fields.Selection([('max', 'Máximo'), ('min', 'Mínimo')], 'Tipo', compute='_compute_from_limit',
                            store=True, readonly=False)
    result = fields.Selection([('ok', 'Dentro del límite'), ('action', 'Sobre el nivel de acción'),
                               ('exceeds', 'Fuera del límite')], 'Resultado', compute='_compute_result',
                              store=True)
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True)

    @api.depends('limit_id')
    def _compute_from_limit(self):
        for rec in self:
            if rec.limit_id:
                rec.unit = rec.limit_id.unit
                rec.limit_value = rec.limit_id.limit_value
                rec.action_value = rec.limit_id.action_value
                rec.kind = rec.limit_id.kind

    @api.depends('value', 'limit_value', 'action_value', 'kind')
    def _compute_result(self):
        for rec in self:
            if not rec.limit_value:
                rec.result = False
            elif rec.kind == 'min':
                rec.result = 'exceeds' if rec.value < rec.limit_value else 'ok'
            elif rec.value > rec.limit_value:
                rec.result = 'exceeds'
            elif rec.action_value and rec.value >= rec.action_value:
                rec.result = 'action'
            else:
                rec.result = 'ok'


class HseHazardMatrixLine(models.Model):
    _inherit = 'hse.hazard.matrix.line'

    hygiene_study_ids = fields.Many2many('hse.hygiene.study', string='Mediciones higiénicas')
    chemical_ids = fields.Many2many('hse.chemical.product', string='Sustancias químicas')
