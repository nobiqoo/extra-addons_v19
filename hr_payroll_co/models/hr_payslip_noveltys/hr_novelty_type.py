# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.exceptions import ValidationError
from ..hr_payslip_period.hr_period import TYPE_BIWEEKLY

MODALITY = [
    ('EXT', 'Exento de retención'),
    ('AVP', 'Aporte voluntario de pensión'),
    ('AFC', 'Ahorro y fomento a la construcción')
]


class HrNoveltyType(models.Model):
    _name = 'hr.novelty.type'
    _inherit = 'model.basic.payslip.novelty.type'
    _description = 'Categoría de Novedades'
    _order = 'name'

    name = fields.Char(string='Nombre de concepto')
    dep_days_worked = fields.Boolean(
        string='Depende de días trabajados', default=False)
    modality = fields.Selection(
        string='Modalidad de retención', selection=MODALITY, default=False)

    single_biweekly_payment = fields.Boolean('Pago único quincenal')
    biweekly_type = fields.Selection(TYPE_BIWEEKLY, string='Tipo de quincena')
    apply_in_pila = fields.Boolean(
        string='Aplicar en PILA', default=True)

    use_by_default_retroactive = fields.Boolean(
        string='Usar por defecto en novedades generadas automaticas en retroactivos'
    )
    include_like_vst_pila = fields.Boolean(
        string='Incluir en PILA como VST'
    )
    ces_part_request = fields.Boolean(
        string='Retiro parcial de cesantías',
        help='La novedad no genera línea propia: su valor se liquida con el '
             'concepto de cesantías parciales (CES_PART) hasta el saldo '
             'disponible, con sus intereses si así se configura, y no afecta '
             'otros cálculos.')
    ces_part_interest = fields.Boolean(
        string='Calcular intereses de cesantías', default=True,
        help='Liquida los intereses (ICES_PART) sobre el valor retirado en la '
             'misma nómina. Si no se marca, los intereses se pagan con los '
             'intereses anuales de cesantías.')

    @api.constrains('ces_part_request', 'modality', 'dep_days_worked',
                    'use_by_default_retroactive', 'include_like_vst_pila')
    def _check_ces_part_request(self):
        for record in self:
            if record.ces_part_request and (
                    record.modality or record.dep_days_worked
                    or record.use_by_default_retroactive
                    or record.include_like_vst_pila):
                raise ValidationError(
                    'Una categoría de novedad de retiro parcial de cesantías no '
                    'puede tener modalidad de retención, depender de días '
                    'trabajados, usarse en retroactivos ni incluirse en PILA.')
