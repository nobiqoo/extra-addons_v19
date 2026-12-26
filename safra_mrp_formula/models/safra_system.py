# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SafraSystem(models.Model):
    _inherit = 'safra.system'

    formula_field_ids = fields.Many2many(
        'safra.formula.field', 'safra_system_formula_field_rel', 'system_id', 'field_id',
        string='Campos de la LdM',
        help='Matriz Sistemas × Campos: los campos generales que lleva este sistema. Un campo que no está '
             'aquí no entra en su LdM aunque tenga fórmulas globales.')
    formula_source = fields.Char(string='Ficha de origen', help='Hoja del Excel de fichas técnicas del sistema.')
    formula_location_id = fields.Many2one(
        'stock.location', string='Ubicación de accesorios', domain=[('usage', '=', 'internal')],
        help='Bodega de la que salen en la orden de fabricación los insumos de los campos sin «Ubicación de '
             'origen» (accesorios), p. ej. Enrollable 10013-4 ENROLLABLES, Sheer 10013-5 SHEER, 2 en 1 10013-6 '
             'PREMIUN MOTORIZADA. Vacía: la de la orden.')
    formula_location_motor_id = fields.Many2one(
        'stock.location', string='Ubicación de accesorios motorizada', domain=[('usage', '=', 'internal')],
        help='Igual que «Ubicación de accesorios», pero cuando la persiana lleva motor, p. ej. 10013-15 '
             'MOTORIZADAS. Vacía: la de accesorios.')
    formula_case_ids = fields.One2many(
        'safra.formula.case', 'system_id', string='Casos de prueba',
        help='Persianas de ejemplo con el resultado esperado. Sirven para probar las fórmulas al guardarlas y en '
             '«Probar fórmulas», sin crear pedidos.')
    formula_bom_id = fields.Many2one(
        'mrp.bom', string='LdM estándar', compute='_compute_formula_bom',
        help='Lista de materiales del producto terminado del sistema, con una línea por fórmula. Se crea con '
             '«Generar LdM estándar»; las cantidades reales se calculan en cada orden de fabricación.')
    formula_bom_aviso = fields.Char(string='Estado de la LdM', compute='_compute_formula_bom',
                                    help='Avisa cuando la LdM falta o ya no coincide con las fórmulas.')

    def _bom_estandar(self):
        self.ensure_one()
        if not self.product_tmpl_id:
            return self.env['mrp.bom']
        return self.env['mrp.bom'].sudo().search([
            ('product_tmpl_id', '=', self.product_tmpl_id.id), ('type', '=', 'normal'),
            ('company_id', 'in', (False, self.env.company.id))], order='sequence, id', limit=1)

    def _compute_formula_bom(self):
        Engine = self.env['safra.formula.engine']
        for system in self:
            bom = system._bom_estandar() if system.id else self.env['mrp.bom']
            system.formula_bom_id = bom
            if not system.id or not system.formula_field_ids:
                system.formula_bom_aviso = False
                continue
            esperadas = set(Engine._formulas_sistema(system).filtered(
                lambda f: f.product_type != 'validacion').mapped('code'))
            en_ldm = set(bom.bom_line_ids.mapped('safra_formula_id.code'))
            if not bom:
                system.formula_bom_aviso = _('Sin LdM estándar: pulse «Generar LdM estándar».')
            elif esperadas != en_ldm:
                system.formula_bom_aviso = _('La LdM no coincide con el catálogo (faltan %(f)s, sobran %(s)s): '
                                             'pulse «Generar LdM estándar».') % {
                    'f': len(esperadas - en_ldm), 's': len(en_ldm - esperadas)}
            else:
                system.formula_bom_aviso = False

    def action_generar_ldm(self):
        """Crea o actualiza la LdM estándar del producto del sistema con una línea por
        fórmula resuelta, enlazada a ella. Conserva las operaciones de la LdM y las
        líneas que no vienen de fórmulas."""
        Engine = self.env['safra.formula.engine']
        Bom = self.env['mrp.bom'].sudo()
        avisos = []
        for system in self:
            if not system.product_tmpl_id:
                raise UserError(_('El sistema %s no tiene producto terminado.') % system.name)
            # Las validaciones no llevan componente: no van en la LdM (la OF las evalúa igual).
            formulas = Engine._formulas_sistema(system).filtered(lambda f: f.product_type != 'validacion')
            if not formulas:
                raise UserError(_('El sistema %s no tiene fórmulas que apliquen: revise los Campos de la LdM y '
                                  'el alcance de las fórmulas.') % system.name)
            bom = system._bom_estandar() or Bom.create({
                'product_tmpl_id': system.product_tmpl_id.id, 'type': 'normal', 'product_qty': 1.0,
                'product_uom_id': system.product_tmpl_id.uom_id.id,
            })
            existentes = {l.safra_formula_id.code: l for l in bom.bom_line_ids if l.safra_formula_id}
            casos = system.formula_case_ids
            for secuencia, formula in enumerate(formulas, start=1):
                producto = formula._producto_representativo(casos)
                if not producto:
                    avisos.append(_('%(s)s · %(f)s: sin producto representativo (llene «Producto representativo» o '
                                    'agregue un caso de prueba en el que aplique).') % {
                        's': system.name, 'f': formula.code})
                    continue
                operacion = bom.operation_ids.filtered(
                    lambda o: formula.field_id.safra_etapa and o.safra_etapa == formula.field_id.safra_etapa)[:1]
                vals = {'product_id': producto.id, 'product_qty': 1.0, 'product_uom_id': producto.uom_id.id,
                        'sequence': secuencia, 'safra_formula_id': formula.id, 'operation_id': operacion.id or False}
                linea = existentes.pop(formula.code, None)
                if linea:
                    linea.write(vals)
                else:
                    bom.write({'bom_line_ids': [fields.Command.create(vals)]})
            if existentes:
                self.env['mrp.bom.line'].browse([l.id for l in existentes.values()]).unlink()
            bom.message_post(body=_('LdM estándar generada desde el catálogo de fórmulas: %s líneas.')
                             % len(bom.bom_line_ids.filtered('safra_formula_id')))
        if avisos:
            return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
                'title': _('LdM generada con avisos'), 'message': '\n'.join(avisos), 'type': 'warning', 'sticky': True,
                'next': {'type': 'ir.actions.act_window_close'}}}
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': _('LdM estándar generada'), 'type': 'success',
            'message': ', '.join(self.mapped('name')), 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def action_ver_ldm(self):
        self.ensure_one()
        bom = self._bom_estandar()
        if not bom:
            raise UserError(_('El sistema aún no tiene LdM estándar.'))
        return {'type': 'ir.actions.act_window', 'res_model': 'mrp.bom', 'res_id': bom.id, 'view_mode': 'form'}

    def action_probar_formulas(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Probar fórmulas'), 'res_model': 'safra.formula.simulator',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_system_id': self.id, 'default_case_id': self.formula_case_ids[:1].id},
        }

    def action_ver_formulas(self):
        self.ensure_one()
        formulas = self.env['safra.formula.engine']._formulas_sistema(self)
        action = self.env['ir.actions.act_window']._for_xml_id('safra_mrp_formula.action_safra_formula')
        action['domain'] = [('id', 'in', formulas.ids)]
        action['context'] = {'search_default_group_field': 1}
        action['name'] = _('Fórmulas de %s') % self.name
        return action


class SafraFormulaRepresentativo(models.Model):
    _inherit = 'safra.formula'

    def _producto_representativo(self, casos=None):
        """Producto para la línea de la LdM estándar: el fijo, el representativo o el
        que da el primer caso de prueba del sistema en que la fórmula aplica (la felpa o
        la cenefa no salen en todos los casos)."""
        self.ensure_one()
        if self.product_type == 'fijo' and self.product_id:
            return self.product_id
        if self.product_rep_id:
            return self.product_rep_id
        for caso in casos or []:
            res = self.env['safra.formula.engine']._calcular(caso._linea_virtual(), caso.system_id, formulas=self)
            if res['componentes']:
                return res['componentes'][0].get('kit') or res['componentes'][0]['producto']
        return self.env['product.product']
