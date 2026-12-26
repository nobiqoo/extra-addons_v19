# -*- coding: utf-8 -*-
from odoo import api, fields, models

from odoo.addons.safra_mrp_cotizador.models.mrp_routing import ETAPAS


def _tipos_pieza(model):
    return model.env['stock.move']._fields['safra_tipo_pieza'].selection


class SafraFormulaField(models.Model):
    """Campo general: el rubro de la LdM al que pertenece el insumo (tela, tubo,
    perfil…). Ingeniería crea los que necesite sin desarrollo."""
    _name = 'safra.formula.field'
    _description = 'Campo general de la LdM Safra'
    _inherit = ['mail.thread']
    _order = 'sequence, id'

    _code_uniq = models.Constraint('UNIQUE(code)', 'El código del campo general debe ser único.')

    code = fields.Char(string='Código', required=True, index=True, tracking=True,
                       help='Identificador del campo, p. ej. TUBO. Con él se cruzan las hojas del Excel.')
    name = fields.Char(string='Campo', required=True, tracking=True)
    description = fields.Char(string='Qué agrupa', tracking=True, help='Informativo: qué productos entran en el campo.')
    uom_text = fields.Char(string='Unidad típica', tracking=True, help='Informativo. La unidad real la da cada fórmula.')
    sequence = fields.Integer(string='Secuencia', default=10, tracking=True,
                              help='Orden de los campos en la LdM y en la orden de fabricación.')
    active = fields.Boolean(default=True, tracking=True)
    safra_etapa = fields.Selection(
        ETAPAS, string='Etapa de planta', tracking=True,
        help='Operación de la LdM (por su Etapa Safra) en la que se consumen los insumos de este campo.')
    tipo_pieza = fields.Selection(
        selection=_tipos_pieza, string='Tipo de pieza', default='kit', tracking=True,
        help='Tipo de pieza en la orden de fabricación; da el prefijo del código de corte (TE tela, TU tubo, PE '
             'perfil, ME mecanismo, SO soporte…). Tela, cenefa, tubo, perfil y cabezal son piezas de corte: las '
             'consume quien corta (KISS / planta) y viajan a KISS en OrderList.')
    en_orden_corte = fields.Boolean(
        string='Va en la orden de corte', tracking=True,
        help='Los consumos de este campo salen en el PDF «Orden de corte» de la orden de fabricación.')
    location_id = fields.Many2one(
        'stock.location', string='Ubicación de origen', tracking=True, domain=[('usage', '=', 'internal')],
        help='Bodega de la que salen los insumos de este campo en la orden de fabricación, p. ej. telas 10001 '
             'PRINCIPAL TELAS, perfiles y tubos 10013-8 PERFILERIA, empaque 10013-10 EMPAQUE. Vacía: los accesorios '
             'salen de la ubicación del sistema (pestaña Lista de materiales) y, si tampoco tiene, de la de la orden.')
    # Safra (17-dic, destino de fabricación): con maquila, la categoría dice si
    # el insumo se envía al confeccionista (sale de su ubicación de control) o
    # lo aporta él (no se consume). Vacía: siempre lo pone SAFRA.
    categoria_maquila = fields.Selection(
        [('tela', 'Tela'), ('perfileria', 'Perfilería'), ('accesorios', 'Accesorios')],
        string='Categoría en maquila', compute='_compute_categoria_maquila', store=True, readonly=False,
        tracking=True,
        help='Categoría del documento de destino de fabricación (Tela, Perfilería, Accesorios). Con un destino de '
             'fabricación en el pedido: «Se envía desde SAFRA al confeccionista» saca el insumo de la ubicación de '
             'control del confeccionista; «Material lo aporta el confeccionista» lo quita de la orden. Vacía: no '
             'cambia con la maquila (p. ej. el empaque).')
    formula_ids = fields.One2many('safra.formula', 'field_id', string='Fórmulas')
    formula_count = fields.Integer(compute='_compute_formula_count', string='N.º de fórmulas')
    system_ids = fields.Many2many(
        'safra.system', 'safra_system_formula_field_rel', 'field_id', 'system_id',
        string='Sistemas que lo usan',
        help='Se marca en cada sistema, pestaña Lista de materiales › Campos de la LdM.')

    @api.depends('formula_ids')
    def _compute_formula_count(self):
        for rec in self:
            rec.formula_count = len(rec.formula_ids)

    @api.depends('tipo_pieza', 'code')
    def _compute_categoria_maquila(self):
        for rec in self:
            if rec.categoria_maquila:
                continue
            if (rec.code or '').upper() == 'EMPAQUE':
                rec.categoria_maquila = False
            elif rec.tipo_pieza == 'tela':
                rec.categoria_maquila = 'tela'
            elif rec.tipo_pieza in ('tubo', 'perfil', 'cabezal'):
                rec.categoria_maquila = 'perfileria'
            else:
                rec.categoria_maquila = 'accesorios'

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s · %s' % (rec.code, rec.name) if rec.code else (rec.name or '')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code'):
                vals['code'] = vals['code'].strip().upper()
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('code'):
            vals['code'] = vals['code'].strip().upper()
        return super().write(vals)

    def action_ver_formulas(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('safra_mrp_formula.action_safra_formula')
        action['domain'] = [('field_id', '=', self.id)]
        action['context'] = {'default_field_id': self.id}
        return action
