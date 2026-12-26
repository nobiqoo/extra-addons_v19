# -*- coding: utf-8 -*-
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class SafraSystem(models.Model):
    _inherit = 'safra.system'

    safra_lleva_costura = fields.Boolean(
        string='Lleva costura / termosellado',
        help='Si está marcado, la OP de este sistema conserva la operación de costura/termosellado.')
    safra_lleva_ensamble = fields.Boolean(
        string='Lleva ensamble', default=True,
        help='Si está marcado, la OP de este sistema conserva la operación de ensamble.')


class SafraQuoteLine(models.Model):
    _inherit = 'safra.quote.line'

    sale_line_ids = fields.One2many('sale.order.line', 'safra_quote_line_id', string='Líneas de venta')

    def _safra_param(self, clave, defecto):
        try:
            return float(self.env['ir.config_parameter'].sudo().get_param(clave) or defecto)
        except ValueError:
            return defecto

    def _safra_lleva_etapa(self, etapa):
        """¿La persiana lleva la etapa? Corte, calidad y empaque siempre; costura y ensamble según el sistema."""
        self.ensure_one()
        if etapa == 'costura':
            return bool(self.system_id.safra_lleva_costura)
        if etapa == 'ensamble':
            return bool(self.system_id.safra_lleva_ensamble)
        return True

    def _safra_componentes_produccion(self):
        """Componentes reales de una persiana para su orden de producción.

        Devuelve una lista de dicts: product (product.product), qty (total para la cantidad de la
        línea, en la UdM del producto), etapa, pieza, corte, ancho, alto, anadidos, piezas.
        Equivale a las líneas WOR1 que hoy crea SIRIUS en la OF de SAP.
        """
        self.ensure_one()
        cant = self.quantity or 1
        w, h = self.width or 0.0, self.height or 0.0
        comps = []

        def add(product, qty, etapa, pieza, **kw):
            if not product or qty <= 0:
                return
            vals = {'product': product, 'qty': qty, 'etapa': etapa, 'pieza': pieza, 'corte': kw.get('corte') or '',
                    'ancho': kw.get('ancho') or 0.0, 'alto': kw.get('alto') or 0.0,
                    'anadidos': kw.get('anadidos') or 0, 'piezas': kw.get('piezas') or 1}
            comps.append(vals)

        # 1. Tela principal: largo de rollo por unidad = alto (o ancho si va atravesada) × factor + aumento del tubo.
        tela = self.color_id.product_tmpl_id.product_variant_id
        if tela and w and h:
            corte = self._corte_tela() or {}
            largo = self._largo_corte() or 0.0
            _tiene, regla, _lim = self._estructura_linea()
            aumento = regla._constantes()['aumento'] if regla else 0.0
            factor = self.system_id.weight_factor or 1.0
            add(tela, round(largo * cant, 4), 'corte_tela', 'tela', corte=corte.get('tipo') or 'normal',
                ancho=w, alto=round(h * factor + (aumento or 0.0), 3), anadidos=corte.get('anadidos') or 0)

        # 2. Cenefa en tela: se corta de la tela de la cenefa (ancho de cenefa × alto configurable).
        cenefa = self._corte_cenefa_tela() or {}
        if cenefa.get('en_tela') and cenefa.get('ancho_cenefa'):
            _f, color = self._tela_de_la_cenefa()
            prod = color.product_tmpl_id.product_variant_id if color else False
            alto_cenefa = self._safra_param('safra_mrp.cenefa_alto_corte', 0.30)
            add(prod, round(cenefa['ancho_cenefa'] * cant, 4) if cenefa.get('tipo') == 'atravesada'
                else round(alto_cenefa * cant, 4), 'corte_tela', 'cenefa', corte=cenefa.get('tipo') or 'entera',
                ancho=cenefa['ancho_cenefa'], alto=alto_cenefa)

        # 3. Estructura (tubo, mecanismo, soporte, terminal, cabezal) de la tabla por rango de ancho.
        tiene, regla, _lim = self._estructura_linea()
        if regla:
            tubo = regla.tubo_ref_id.product_tmpl_id
            largo_tubo = self._safra_largo_tubo(regla)
            if tubo:
                add(tubo.product_variant_id, round(largo_tubo * cant, 4) if self._safra_es_lineal(tubo) else cant,
                    'corte_perfil', 'tubo', corte='normal', ancho=largo_tubo, alto=0.0)
            for campo, pieza, etapa in (('mecanismo_ref_id', 'mecanismo', 'ensamble'),
                                        ('soporte_ref_id', 'soporte', 'ensamble'),
                                        ('terminal_ref_id', 'terminal', 'ensamble'),
                                        ('cabezal_ref_id', 'cabezal', 'corte_perfil')):
                prod = regla[campo].product_tmpl_id.product_variant_id
                if not prod:
                    continue
                es_lineal = self._safra_es_lineal(prod)
                largo = self._safra_largo_perfil(regla) if es_lineal else 0.0
                add(prod, round(largo * cant, 4) if es_lineal else cant, etapa, pieza,
                    corte='normal' if es_lineal else '', ancho=largo)
            # 4. Motor y kit motorizado.
            if self._con_motor() and self.motor:
                Color = self.env['safra.fabric.color']
                motor = Color._linea_desde_valor(self.motor).product_tmpl_id.product_variant_id
                add(motor, cant, 'ensamble', 'motor')
                kit = regla._kit_for(self.motor)
                for comp in kit.component_ids if kit else []:
                    add(comp.product_id, (comp.quantity or 1) * cant, 'ensamble', 'kit')
        elif tiene:
            _logger.info('Persiana %s sin regla de estructura para el ancho %s', self.id, w)
        return comps

    def _safra_es_lineal(self, product):
        """El producto se maneja en metros (m, ml) y no en unidades."""
        uom = product.uom_id
        metro = self.env.ref('uom.product_uom_meter', raise_if_not_found=False)
        if metro and uom and uom._has_common_reference(metro):
            return True
        return (uom.name or '').strip().lower() in ('m', 'ml', 'mts', 'metro', 'metros', 'metro lineal')

    def _safra_largo_tubo(self, regla):
        """Largo de corte del tubo: ancho − descuentos de mando, terminal y corona (tabla de estructura o
        producto del tubo). PROVISIONAL hasta confirmar la regla de SIRIUS."""
        tubo = regla.tubo_ref_id.product_tmpl_id
        desc = sum((getattr(tubo, 'safra_desc_%s' % k, 0.0) or getattr(regla, 'desc_%s' % k, 0.0) or 0.0)
                   for k in ('mando', 'terminal', 'corona'))
        return max(round((self.width or 0.0) - desc, 3), 0.0)

    def _safra_largo_perfil(self, regla):
        """Largo de corte de perfiles y cabezal: ancho + aumento/disminución de perfil. PROVISIONAL."""
        return max(round((self.width or 0.0) + (regla.aumento_perfil or 0.0), 3), 0.0)
