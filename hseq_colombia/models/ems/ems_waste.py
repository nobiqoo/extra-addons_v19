# -*- coding: utf-8 -*-
"""Gestión integral de residuos, incluidos los peligrosos (RESPEL).

Decreto 1076 de 2015 (Título 6, que compila el Decreto 4741 de 2005): categoría del generador por
promedio mensual, almacenamiento de RESPEL máximo 12 meses y entrega a gestores con licencia
ambiental. Res. 2184 de 2019: código de colores para la separación en la fuente.
"""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

DISPOSAL = [
    ('recycling', 'Aprovechamiento / reciclaje'), ('reuse', 'Reutilización'), ('composting', 'Compostaje'),
    ('coprocessing', 'Coprocesamiento'), ('incineration', 'Incineración'), ('treatment', 'Tratamiento físico-químico'),
    ('security_cell', 'Celda de seguridad'), ('landfill', 'Relleno sanitario'),
    ('post_consumer', 'Plan posconsumo / devolución al productor'),
]


class EmsWasteType(models.Model):
    _name = 'ems.waste.type'
    _description = 'Tipo de residuo'
    _order = 'hazardous desc, name'

    name = fields.Char('Residuo', required=True)
    hazardous = fields.Boolean('Peligroso (RESPEL)')
    code = fields.Char('Corriente o código (Y / A)', help='Clasificación del anexo de residuos peligrosos '
                                                            '(Decreto 4741 de 2005, compilado en el Decreto 1076).')
    hazard_characteristics = fields.Char('Características de peligrosidad (CRETIB)')
    physical_state = fields.Selection([('solid', 'Sólido'), ('liquid', 'Líquido'), ('sludge', 'Lodo'),
                                       ('gas', 'Gas')], 'Estado', default='solid')
    container_color = fields.Selection([('white', 'Blanco – aprovechables'), ('black', 'Negro – no aprovechables'),
                                        ('green', 'Verde – orgánicos aprovechables'),
                                        ('red', 'Rojo – peligrosos'), ('other', 'Otro')], 'Recipiente (Res. 2184/2019)')
    default_disposal = fields.Selection(DISPOSAL, 'Gestión habitual')
    active = fields.Boolean('Activo', default=True)


class EmsWasteRecord(models.Model):
    _name = 'ems.waste.record'
    _description = 'Registro de generación y gestión de residuos'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date = fields.Date('Fecha de generación', required=True, default=fields.Date.context_today)
    waste_type_id = fields.Many2one('ems.waste.type', 'Residuo', required=True)
    hazardous = fields.Boolean(related='waste_type_id.hazardous', store=True, string='Peligroso')
    quantity_kg = fields.Float('Cantidad (kg)', required=True, digits=(16, 2))
    location_id = fields.Many2one('safety.location', 'Sede / área', check_company=True)
    process_id = fields.Many2one('qms.process', 'Proceso que lo genera', check_company=True)
    storage_location = fields.Char('Almacenamiento temporal')
    manager_id = fields.Many2one('res.partner', 'Gestor / transportador')
    manager_license = fields.Char('Licencia o permiso ambiental del gestor')
    delivery_date = fields.Date('Fecha de entrega al gestor', tracking=True)
    disposal = fields.Selection(DISPOSAL, 'Gestión / disposición')
    manifest_number = fields.Char('Manifiesto o remisión de transporte')
    certificate_number = fields.Char('N.º de certificado de disposición')
    certificate = fields.Binary('Certificado', attachment=True)
    certificate_name = fields.Char('Nombre del certificado')
    storage_days = fields.Integer('Días almacenado', compute='_compute_storage_days')
    state = fields.Selection([('stored', 'En almacenamiento'), ('delivered', 'Entregado al gestor'),
                              ('certified', 'Con certificado de disposición')], 'Estado', default='stored',
                             required=True, tracking=True)

    def _compute_storage_days(self):
        today = fields.Date.context_today(self)
        for rec in self:
            end = rec.delivery_date or today
            rec.storage_days = (end - rec.date).days if rec.date else 0

    @api.onchange('waste_type_id')
    def _onchange_waste_type(self):
        if self.waste_type_id.default_disposal and not self.disposal:
            self.disposal = self.waste_type_id.default_disposal

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('ems.waste.record') or '/'
        return super().create(vals_list)

    def action_deliver(self):
        for rec in self:
            if not rec.manager_id or not rec.disposal:
                raise UserError(_('Indique el gestor y el tipo de gestión de %s.', rec.name))
            if rec.hazardous and not rec.manager_license:
                raise UserError(_('Los residuos peligrosos solo se entregan a gestores con licencia ambiental: '
                                  'registre la licencia en %s.', rec.name))
        self.write({'state': 'delivered', 'delivery_date': fields.Date.context_today(self)})

    def action_certify(self):
        for rec in self:
            if rec.state != 'delivered':
                raise UserError(_('Primero registre la entrega de %s al gestor.', rec.name))
            if not rec.certificate and not rec.certificate_number:
                raise UserError(_('Adjunte el certificado de disposición de %s.', rec.name))
        self.write({'state': 'certified'})

    @api.model
    def _cron_storage_limit(self):
        """RESPEL almacenados 10 meses o más: aviso antes de cumplir el máximo de 12 meses."""
        limit = fields.Date.context_today(self) - relativedelta(months=10)
        for rec in self.search([('hazardous', '=', True), ('state', '=', 'stored'), ('date', '<=', limit)]):
            summary = _('RESPEL próximo a superar 12 meses de almacenamiento')
            user = rec.company_id.ems_manager_id or rec.create_uid
            if not rec.activity_ids.filtered(lambda a: a.summary == summary):
                rec.activity_schedule('mail.mail_activity_data_warning', summary=summary,
                                      date_deadline=rec.date + relativedelta(months=12), user_id=user.id)


class EmsConsumption(models.Model):
    _name = 'ems.consumption'
    _description = 'Consumo de recursos'
    _order = 'date desc, resource'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date = fields.Date('Mes', required=True, default=lambda self: fields.Date.context_today(self).replace(day=1))
    resource = fields.Selection([
        ('water', 'Agua'), ('energy', 'Energía eléctrica'), ('gas', 'Gas natural'), ('diesel', 'ACPM / diésel'),
        ('gasoline', 'Gasolina'), ('lpg', 'GLP'), ('paper', 'Papel'), ('other', 'Otro'),
    ], 'Recurso', required=True)
    unit = fields.Char('Unidad', compute='_compute_unit', store=True, readonly=False)
    quantity = fields.Float('Consumo', required=True)
    cost = fields.Monetary('Costo', currency_field='currency_id')
    currency_id = fields.Many2one(related='company_id.currency_id')
    location_id = fields.Many2one('safety.location', 'Sede', check_company=True)
    production_qty = fields.Float('Unidad de actividad (producción, empleados…)',
                                  help='Base para el indicador de intensidad: consumo / unidad de actividad.')
    intensity = fields.Float('Intensidad', compute='_compute_intensity', store=True, aggregator='avg',
                             digits=(16, 4))
    source = fields.Char('Fuente (factura, medidor)')

    @api.depends('resource')
    def _compute_unit(self):
        units = {'water': 'm³', 'energy': 'kWh', 'gas': 'm³', 'diesel': 'gal', 'gasoline': 'gal', 'lpg': 'kg',
                 'paper': 'kg'}
        for rec in self:
            rec.unit = units.get(rec.resource, rec.unit or '')

    @api.depends('quantity', 'production_qty')
    def _compute_intensity(self):
        for rec in self:
            rec.intensity = rec.quantity / rec.production_qty if rec.production_qty else 0.0
