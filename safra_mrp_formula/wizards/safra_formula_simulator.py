# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models

TOLERANCIA = 0.001


class SafraFormulaSimulator(models.TransientModel):
    """Probar fórmulas: el sistema, las medidas y las opciones de una persiana dan, sin
    crear pedido ni orden, las variables, cada producto con su cantidad y cortes, la
    fórmula que lo produjo y las que no aplicaron."""
    _name = 'safra.formula.simulator'
    _description = 'Probar fórmulas de LdM Safra'

    system_id = fields.Many2one('safra.system', string='Sistema', required=True)
    case_id = fields.Many2one('safra.formula.case', string='Caso de prueba', domain="[('system_id', '=', system_id)]",
                              help='Al elegirlo se llenan las medidas, la tela y las opciones del portal del caso; '
                                   'se pueden cambiar antes de probar.')
    ancho = fields.Float(string='Ancho (m)', digits=(12, 3))
    alto = fields.Float(string='Alto (m)', digits=(12, 3))
    cantidad = fields.Integer(string='Cantidad', default=1)
    tela_id = fields.Many2one('safra.fabric.color', string='Tela')
    tela2_id = fields.Many2one('safra.fabric.color', string='Tela 2')
    attributes = fields.Text(string='Opciones del portal',
                             help='Una por línea o separadas por «;»: coordinado=gris; perfil=I100001896; has_motor=No')
    fecha = fields.Date(string='Fecha de vigencia', default=fields.Date.context_today,
                        help='Se usan las fórmulas vigentes en esta fecha (Vigente desde / hasta). Sirve para '
                             'probar una versión que empieza más adelante.')
    resultado = fields.Html(string='Resultado', readonly=True, sanitize=False)

    @api.onchange('case_id')
    def _onchange_case_id(self):
        caso = self.case_id
        if caso:
            self.update({'ancho': caso.ancho, 'alto': caso.alto, 'cantidad': caso.cantidad, 'tela_id': caso.tela_id,
                         'tela2_id': caso.tela2_id, 'attributes': caso.attributes})

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        caso = self.env['safra.formula.case'].browse(res.get('case_id') or 0).exists()
        if caso:
            res.update({'ancho': caso.ancho, 'alto': caso.alto, 'cantidad': caso.cantidad,
                        'tela_id': caso.tela_id.id, 'tela2_id': caso.tela2_id.id, 'attributes': caso.attributes})
        return res

    def _reabrir(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'target': 'new', 'name': _('Probar fórmulas')}

    def action_probar(self):
        self.ensure_one()
        linea = self.env['safra.formula.case']._persiana_en_memoria({
            'system_id': self.system_id, 'ancho': self.ancho, 'alto': self.alto, 'cantidad': self.cantidad,
            'tela_id': self.tela_id, 'tela2_id': self.tela2_id, 'attributes': self.attributes})
        res = self.env['safra.formula.engine']._calcular(linea, self.system_id, self.fecha, detalle=True)
        self.resultado = self._html_resultado(res)
        return self._reabrir()

    def action_probar_todos(self):
        """Corre todos los casos del sistema y marca las diferencias contra lo esperado."""
        self.ensure_one()
        Engine = self.env['safra.formula.engine']
        bloques = []
        for caso in self.system_id.formula_case_ids:
            res = Engine._calcular(caso._linea_virtual(), self.system_id, self.fecha)
            diferencias = self._diferencias(caso, res)
            estado = (Markup('<span class="badge text-bg-success">%s</span>') % _('Coincide')) if not diferencias \
                else (Markup('<span class="badge text-bg-danger">%s</span>') % (_('%s diferencias') % len(diferencias)))
            filas = Markup('').join(Markup('<li>%s</li>') % d for d in diferencias)
            bloques.append(Markup('<h6 class="mt-3">%s · %s × %s m %s</h6><ul>%s</ul>') % (
                caso.name, caso.ancho, caso.alto, estado, filas))
        if not bloques:
            bloques.append(Markup('<p>%s</p>') % _('El sistema no tiene casos de prueba.'))
        self.resultado = Markup('').join(bloques)
        return self._reabrir()

    @api.model
    def _diferencias(self, caso, res):
        diferencias = list(res['errores'])
        obtenidos = {}
        for comp in res['componentes']:
            dato = obtenidos.setdefault(comp['producto'], {'qty': 0.0, 'ancho': comp['ancho'], 'alto': comp['alto']})
            dato['qty'] += comp['cantidad']
        for esperado in caso.line_ids:
            got = obtenidos.pop(esperado.product_id, None)
            nombre = esperado.product_id.display_name
            if got is None:
                diferencias.append(_('Falta %(p)s (esperado %(q)s).') % {'p': nombre, 'q': esperado.qty})
                continue
            if esperado.qty and abs(got['qty'] - esperado.qty) > TOLERANCIA:
                diferencias.append(_('%(p)s: cantidad %(g)s, esperada %(e)s.') % {
                    'p': nombre, 'g': round(got['qty'], 4), 'e': esperado.qty})
            for clave, esperado_valor, rotulo in (('ancho', esperado.cut_width, _('ancho de corte')),
                                                  ('alto', esperado.cut_height, _('alto de corte'))):
                if esperado_valor and abs(got[clave] - esperado_valor) > TOLERANCIA:
                    diferencias.append(_('%(p)s: %(r)s %(g)s, esperado %(e)s.') % {
                        'p': nombre, 'r': rotulo, 'g': got[clave], 'e': esperado_valor})
        for producto, got in obtenidos.items():
            diferencias.append(_('Sobra %(p)s (%(q)s), no está en lo esperado.') % {
                'p': producto.display_name, 'q': round(got['qty'], 4)})
        return diferencias

    @api.model
    def _html_resultado(self, res):
        alcance = dict(self.env['safra.formula']._fields['scope'].selection)
        partes = []
        if res['errores']:
            partes.append(Markup('<div class="alert alert-danger"><b>%s</b><ul>%s</ul></div>') % (
                _('Errores'), Markup('').join(Markup('<li>%s</li>') % e for e in res['errores'])))
        filas = Markup('').join(
            Markup('<tr><td>%s</td><td>%s</td><td class="text-end">%s</td><td>%s</td><td class="text-end">%s</td>'
                   '<td class="text-end">%s</td><td class="text-end">%s</td><td>%s v%s</td><td>%s</td></tr>') % (
                c['campo'].name, c['producto'].display_name, round(c['cantidad'], 4), c['uom'].name,
                c['cortes'] or '', c['ancho'] or '', c['alto'] or '', c['formula'].code, c['formula'].version,
                alcance.get(c['formula'].scope, ''))
            for c in res['componentes'])
        partes.append(Markup(
            '<h6>%s</h6><table class="table table-sm table-bordered"><thead><tr><th>%s</th><th>%s</th>'
            '<th class="text-end">%s</th><th>%s</th><th class="text-end">%s</th><th class="text-end">%s</th>'
            '<th class="text-end">%s</th><th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>') % (
            _('Componentes por unidad fabricada'), _('Campo'), _('Producto'), _('Cantidad'), _('Unidad'), _('Cortes'),
            _('Ancho corte'), _('Alto corte'), _('Fórmula'), _('Alcance'), filas))
        variables = Markup('').join(Markup('<tr><td><code>%s</code></td><td>%s</td></tr>') % (k, v)
                                    for k, v in res['variables'])
        partes.append(Markup('<h6>%s</h6><table class="table table-sm table-bordered w-auto"><tbody>%s</tbody>'
                             '</table>') % (_('Variables calculadas'), variables or _('Sin variables en el catálogo.')))
        if res['no_aplican']:
            no = Markup('').join(Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (
                f.code, f.name, motivo) for f, motivo in res['no_aplican'])
            partes.append(Markup('<h6>%s</h6><table class="table table-sm table-bordered"><tbody>%s</tbody></table>')
                          % (_('Fórmulas que no aplicaron'), no))
        return Markup('').join(partes)
