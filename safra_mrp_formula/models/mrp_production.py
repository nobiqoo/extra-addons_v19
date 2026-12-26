# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.safra_mrp_cotizador.models.mrp_production import PIEZAS_CORTE, PREFIJO


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    safra_formula_estado = fields.Selection(
        [('ok', 'Componentes calculados'), ('revision', 'En revisión')], string='Fórmulas',
        copy=False, readonly=True, index='btree_not_null',
        help='En revisión: una fórmula falló o un grupo no tiene producto para lo elegido. La orden no se '
             'confirma hasta corregir el catálogo y pulsar «Recalcular componentes».')
    safra_formula_error = fields.Text(string='Error de las fórmulas', copy=False, readonly=True,
                                      help='Qué fórmula falló y por qué. Después de corregir el catálogo, pulse '
                                           '«Recalcular componentes».')

    # ------------------------------------------------------------------ cálculo
    def _safra_clave_cache(self):
        return ('safra_formula', self.sale_line_id.id, self.bom_id.id, self.product_qty, self.product_uom_id.id)

    def _safra_calcular_formulas(self):
        """Componentes de la persiana con las fórmulas enlazadas a la LdM estándar
        (la versión vigente de cada una). Se guarda en la transacción: la orden lo
        usa al crear los consumos y al registrar el resultado."""
        self.ensure_one()
        cache = self.env.cr.cache.setdefault('safra_formula', {})
        clave = self._safra_clave_cache()
        if clave in cache:
            return cache[clave]
        persiana = self.sale_line_id.safra_quote_line_id
        hoy = fields.Date.context_today(self)
        Formula = self.env['safra.formula']
        lineas = self.bom_id.bom_line_ids.filtered('safra_formula_id').sorted('sequence')
        formulas = Formula
        for linea in lineas:
            formulas |= Formula._vigente_por_codigo(linea.safra_formula_id.code, hoy) or linea.safra_formula_id
        if not formulas:
            res = {'componentes': [], 'variables': [], 'no_aplican': [], 'errores': [
                _('El sistema %s no tiene fórmulas cargadas en su lista de materiales: cargue sus fórmulas y '
                  'pulse «Generar LdM estándar» en el sistema.') % (persiana.system_id.name or '')]}
        else:
            Engine = self.env['safra.formula.engine']
            # Las validaciones vigentes del sistema no están en la LdM: se evalúan siempre.
            validaciones = Engine._formulas_sistema(persiana.system_id, hoy).filtered(
                lambda f: f.product_type == 'validacion')
            res = Engine._calcular(persiana, persiana.system_id, hoy, formulas=validaciones | formulas)
        cache[clave] = res
        return res

    def _safra_moves_raw_values(self):
        """Consumos de la OF por fórmulas (reemplaza el cálculo fijo de safra_mrp_cotizador).
        Con errores no se crea ninguno: la orden queda en revisión."""
        self.ensure_one()
        res = self._safra_calcular_formulas()
        if res['errores']:
            return []
        venta = self.sale_line_id
        unidades = self.product_uom_id._compute_quantity(self.product_qty, self.product_id.uom_id)
        persiana = venta.safra_quote_line_id
        motorizado = bool(persiana and persiana._con_motor())
        # Safra (17-dic): destino de fabricación (maquila) del pedido.
        cotizacion = persiana.quote_id if persiana else None
        maquilador = cotizacion.destino_fabricacion_id if cotizacion else None
        vals = []
        for i, comp in enumerate(res['componentes'], start=1):
            campo, producto, formula = comp['campo'], comp['producto'], comp['formula']
            maquila = maquilador and campo.categoria_maquila and cotizacion['maquila_%s' % campo.categoria_maquila]
            if maquila == 'aporta':
                # El material lo aporta el confeccionista: no sale de SAFRA.
                continue
            pieza = campo.tipo_pieza or 'kit'
            operacion = self._safra_operacion(campo.safra_etapa) if campo.safra_etapa else self.env['mrp.routing.workcenter']
            data = self._get_move_raw_values(producto, comp['cantidad'] * unidades, producto.uom_id,
                                             operation_id=operacion.id or False)
            data.update({
                'sequence': i,
                'safra_tipo_pieza': pieza,
                'safra_tipo_corte': '%s-%s-%s-%s' % (PREFIJO.get(pieza, 'XX'), venta.order_id.id, venta.id, i),
                'safra_corte': 'normal' if (comp['ancho'] or comp['alto']) and pieza in PIEZAS_CORTE else '',
                'safra_ancho_corte': comp['ancho'],
                'safra_alto_corte': comp['alto'],
                'safra_cantidad_piezas': comp['cortes'] or 1,
                'safra_ancho_estampado': comp['ancho_estampado'],
                'safra_alto_estampado': comp['alto_estampado'],
                'safra_nota_planta': comp['nota'],
                'safra_campo_id': campo.id,
                'safra_formula_id': formula.id,
                'safra_formula_version': formula.version,
                'safra_ubicacion_id': self._safra_ubicacion(formula, campo, persiana.system_id, motorizado).id,
                # Las piezas de corte las consume quien corta (KISS / planta), no la OF al terminar.
                'manual_consumption': pieza in PIEZAS_CORTE,
            })
            if maquila == 'envia' and maquilador.location_id:
                # Se envía al confeccionista: sale de su ubicación de control.
                data['safra_ubicacion_id'] = maquilador.location_id.id
            if data['safra_ubicacion_id']:
                data['location_id'] = data['safra_ubicacion_id']
            vals.append(data)
        # Líneas de la LdM que no vienen de fórmulas: cantidad fija, como en Odoo estándar.
        factor = unidades / (self.bom_id.product_qty or 1.0)
        for linea in self.bom_id.bom_line_ids.filtered(lambda l: not l.safra_formula_id):
            if linea._skip_bom_line(self.product_id, self.never_product_template_attribute_value_ids):
                continue
            vals.append(self._get_move_raw_values(linea.product_id, linea.product_qty * factor, linea.product_uom_id,
                                                  operation_id=linea.operation_id.id, bom_line=linea))
        return vals

    @api.model
    def _safra_ubicacion(self, formula, campo, sistema, motorizado):
        """Bodega de la que sale el insumo (reglas de bodega de CORE): la de la fórmula,
        la de su campo general (tela, perfilería, empaque…) o, para los accesorios, la del
        sistema (la motorizada si la persiana lleva motor). Vacía: la de la orden."""
        return (formula.location_id or campo.location_id
                or (sistema.formula_location_motor_id if motorizado else sistema.formula_location_id)
                or sistema.formula_location_id)

    # ------------------------------------------------------------------ resultado
    @api.model_create_multi
    def create(self, vals_list):
        productions = super().create(vals_list)
        productions.filtered(lambda p: p.sale_line_id.safra_quote_line_id and p.bom_id)._safra_registrar_formulas()
        return productions

    def _safra_registrar_formulas(self):
        """Deja el resultado del cálculo en la OF y en la línea del pedido; con errores,
        en revisión y con una actividad para ingeniería."""
        for production in self:
            res = production._safra_calcular_formulas()
            venta = production.sale_line_id.sudo()
            if res['errores']:
                mensaje = '\n'.join(res['errores'])
                production.write({'safra_formula_estado': 'revision', 'safra_formula_error': mensaje})
                venta.write({'safra_config_state': 'revision', 'safra_config_error': mensaje})
                production._safra_actividad_ingenieria(mensaje)
                production.message_post(body=Markup('<p>%s</p><ul>%s</ul>') % (
                    _('Componentes sin calcular: la orden queda en revisión.'),
                    Markup('').join(Markup('<li>%s</li>') % e for e in res['errores'])))
            else:
                production.write({'safra_formula_estado': 'ok', 'safra_formula_error': False})
                venta.write({'safra_config_state': 'ok', 'safra_config_error': False})
                production._safra_cerrar_actividades()
                filas = Markup('').join(
                    Markup('<li>%s v%s → %s: %s %s</li>') % (
                        c['formula'].code, c['formula'].version, c['producto'].display_name,
                        round(c['cantidad'], 4), c['uom'].name)
                    for c in res['componentes'])
                production.message_post(body=Markup('<p>%s</p><ul>%s</ul>') % (
                    _('Componentes calculados con las fórmulas (por unidad):'), filas))

    def _safra_responsable_formulas(self):
        param = self.env['ir.config_parameter'].sudo().get_param('safra_mrp_formula.responsable_id')
        usuario = self.env['res.users'].sudo().browse(int(param)).exists() if param and param.isdigit() else False
        if not usuario:
            grupo = self.env.ref('safra_mrp_formula.group_safra_formula_ingenieria', raise_if_not_found=False)
            usuario = grupo.user_ids.filtered(lambda u: not u.share and u.active)[:1] if grupo else False
        return usuario or self.sale_line_id.order_id.user_id or self.env.ref('base.user_admin')

    def _safra_actividad_ingenieria(self, mensaje):
        self.ensure_one()
        tipo = self.env.ref('mail.mail_activity_data_todo')
        resumen = _('Revisar fórmulas de la LdM')
        abierta = self.activity_ids.filtered(lambda a: a.activity_type_id == tipo and a.summary == resumen)
        nota = Markup('<p>%s</p>') % escape(mensaje).replace('\n', Markup('<br/>'))
        if abierta:
            abierta[:1].note = nota
            return
        self.sudo().activity_schedule('mail.mail_activity_data_todo', summary=resumen, note=nota,
                                      user_id=self._safra_responsable_formulas().id)

    def _safra_cerrar_actividades(self):
        resumen = _('Revisar fórmulas de la LdM')
        self.activity_ids.filtered(lambda a: a.summary == resumen).sudo().action_feedback(
            feedback=_('Componentes recalculados sin errores.'))

    # ------------------------------------------------------------------ acciones
    def action_safra_recalcular(self):
        """Vuelve a calcular los consumos con el catálogo vigente (orden en borrador) y,
        si ya no hay errores, confirma la orden."""
        for production in self:
            if production.state != 'draft':
                raise UserError(_('Solo se recalculan órdenes en borrador (%s).') % production.name)
            if not production.sale_line_id.safra_quote_line_id:
                raise UserError(_('La orden %s no viene de una persiana del cotizador.') % production.name)
            self.env.cr.cache.get('safra_formula', {}).pop(production._safra_clave_cache(), None)
            production.move_raw_ids.filtered(lambda m: m.safra_tipo_corte or m.bom_line_id).unlink()
            nuevos = production._safra_moves_raw_values()
            if nuevos:
                production.write({'move_raw_ids': [fields.Command.create(v) for v in nuevos]})
            production._safra_registrar_formulas()
            if production.safra_formula_estado == 'ok':
                production.action_confirm()
        return True

    def action_confirm(self):
        revision = self.filtered(lambda p: p.safra_formula_estado == 'revision')
        if revision:
            raise UserError(_('Las fórmulas de %(of)s están en revisión:\n%(error)s\n\nCorrija el catálogo y pulse '
                              '«Recalcular componentes».') % {
                'of': ', '.join(revision.mapped('name')), 'error': revision[:1].safra_formula_error or ''})
        return super().action_confirm()

    def action_safra_orden_corte(self):
        return self.env.ref('safra_mrp_formula.action_report_orden_corte').report_action(self)
