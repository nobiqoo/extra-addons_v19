# -*- coding: utf-8 -*-
import re

from markupsafe import Markup

from odoo import api, fields, models

from .safra_precio_calculo import numero, pesos

VACIO = '(vacío)'


class SafraQuoteCambio(models.Model):
    """Safra (14-dic): quién cambió qué en la cotización desde el portal.
    Con el grupo «Ver las cotizaciones de todos» se editan cotizaciones de
    otros usuarios; cada edición queda aquí y en el chatter, y el resumen
    del pedido la muestra."""
    _name = 'safra.quote.cambio'
    _description = 'Cambio de una cotización desde el portal'
    _order = 'fecha desc, id desc'

    quote_id = fields.Many2one('safra.quote', string='Cotización', required=True, ondelete='cascade',
                               index=True)
    user_id = fields.Many2one('res.users', string='Usuario', required=True, ondelete='restrict',
                              default=lambda self: self.env.user)
    fecha = fields.Datetime(string='Fecha', required=True, default=fields.Datetime.now)
    detalle = fields.Text(string='Cambios', required=True,
                          help='Un cambio por renglón: persiana, campo, antes → después.')
    de_otro = fields.Boolean(string='Editada por otro usuario',
                             help='Quien la cambió no es el dueño de la cotización.')

    def _renglones(self):
        self.ensure_one()
        return [r for r in (self.detalle or '').split('\n') if r.strip()]


class SafraQuote(models.Model):
    _inherit = 'safra.quote'

    cambio_ids = fields.One2many('safra.quote.cambio', 'quote_id', string='Cambios desde el portal',
                                 readonly=True)
    # Safra (14-dic): de qué cotización es copia («Duplicar pedido»).
    origen_id = fields.Many2one('safra.quote', string='Copia de', readonly=True, copy=False, index=True,
                                ondelete='set null')
    copia_ids = fields.One2many('safra.quote', 'origen_id', string='Copias', readonly=True)

    @api.model
    def _origen_de_copias(self):
        """Safra (14-dic), una vez por base: las copias hechas antes de
        «Copia de» lo toman del mensaje «Copia del pedido …» de su chatter."""
        mensajes = self.env['mail.message'].sudo().search([
            ('model', '=', 'safra.quote'), ('body', 'ilike', 'Copia del pedido')], order='id')
        for mensaje in mensajes:
            copia = self.sudo().browse(mensaje.res_id).exists()
            m = re.search(r'Copia del pedido ([^\s<,.(]+)', mensaje.body or '')
            if not copia or copia.origen_id or not m:
                continue
            origen = self.sudo().search([('name', '=', m.group(1)), ('id', '!=', copia.id)], limit=1)
            if origen:
                copia.origen_id = origen
        return True

    def _foto_cambios(self):
        """Lo que se compara al guardar la cotización desde el portal: los
        datos del pedido y, por persiana guardada, lo elegido campo por campo."""
        self.ensure_one()
        return {
            'pedido': self._foto_pedido(),
            'lineas': {line.id: (pos, line._foto_cambios())
                       for pos, line in enumerate(self.line_ids.sorted('sequence'), start=1)},
        }

    def _foto_pedido(self):
        self.ensure_one()

        def si_no(valor):
            return 'Sí' if valor else 'No'

        datos = {
            'Cliente': self.partner_id.display_name or '',
            'Orden de compra': self.orden_compra or '',
            'Cliente final': self.cliente_final or '',
            'Safra Express': si_no(self.safra_express),
            'Embalaje': ', '.join(self.embalaje_ids.mapped('display_name')),
            'Recoge en fábrica': si_no(self.recoge_fabrica),
            'País de despacho': self.despacho_country_id.display_name or '',
            'Ciudad de despacho': self.despacho_city_id.display_name or '',
            'Dirección de despacho': self.despacho_direccion or '',
            'Destinatario': self.despacho_destinatario or '',
            'Fecha de despacho': str(self.despacho_fecha or ''),
            # Safra (17-dic): campos de despacho y maquila.
            'Fecha solicitada por el cliente': str(self.despacho_fecha_cliente or ''),
            'Flete': dict(self._fields['flete_opcion'].selection).get(self.flete_opcion, ''),
            'Destino fabricación': self.destino_fabricacion_id.display_name or '',
        }
        datos['Total'] = pesos(self.amount_total)
        return datos

    def _cambios_desde(self, foto, origenes=None):
        """[renglón] de lo que cambió frente a `foto` (de _foto_cambios).
        `origenes` dice de qué persiana guardada viene cada persiana nueva
        ({secuencia: id de la línea anterior}); sin él, se comparan por su
        posición."""
        self.ensure_one()
        ahora = self._foto_cambios()
        cambios = []

        def comparar(prefijo, antes, despues):
            for etiqueta in list(dict.fromkeys(list(antes) + list(despues))):
                a, d = antes.get(etiqueta) or '', despues.get(etiqueta) or ''
                if a != d:
                    cambios.append('%s%s: %s → %s' % (prefijo, etiqueta, a or VACIO, d or VACIO))

        total_antes = foto['pedido'].get('Total')
        total_ahora = ahora['pedido'].get('Total')
        comparar('Pedido · ', {k: v for k, v in foto['pedido'].items() if k != 'Total'},
                 {k: v for k, v in ahora['pedido'].items() if k != 'Total'})
        previas = foto['lineas']
        por_posicion = {pos: lid for lid, (pos, _d) in previas.items()}
        usadas = set()
        for line in self.line_ids.sorted('sequence'):
            pos, datos = ahora['lineas'][line.id]
            origen = origenes.get(line.sequence) if origenes else por_posicion.get(pos)
            if origen in previas and origen not in usadas:
                usadas.add(origen)
                pos_antes, datos_antes = previas[origen]
                prefijo = 'Persiana %d · ' % pos if pos == pos_antes else \
                    'Persiana %d (antes %d) · ' % (pos, pos_antes)
                comparar(prefijo, datos_antes, datos)
            else:
                cambios.append('Persiana %d agregada: %s' % (pos, datos.get('Producto') or ''))
        for lid, (pos, datos) in sorted(previas.items(), key=lambda x: x[1][0]):
            if lid not in usadas:
                cambios.append('Persiana %d eliminada: %s' % (pos, datos.get('Producto') or ''))
        if cambios and total_antes != total_ahora:
            cambios.append('Total del pedido: %s → %s' % (total_antes, total_ahora))
        return cambios

    def _registrar_cambios(self, cambios, accion='Cotización editada desde el portal'):
        """Deja los cambios en el historial de la cotización y en el chatter,
        con el nombre de quien los hizo."""
        self.ensure_one()
        user = self.env.user
        if cambios:
            self.env['safra.quote.cambio'].sudo().create({
                'quote_id': self.id, 'user_id': user.id, 'detalle': '\n'.join(cambios),
                'de_otro': bool(self.user_id) and self.user_id != user,
            })
            cuerpo = Markup('<p>%s por <strong>%s</strong>:</p><ul>%s</ul>') % (
                accion, user.name, Markup('').join(Markup('<li>%s</li>') % c for c in cambios))
        else:
            cuerpo = Markup('<p>%s por <strong>%s</strong>, sin cambios en sus datos.</p>') % (accion, user.name)
        self.message_post(body=cuerpo)


class SafraQuoteLine(models.Model):
    _inherit = 'safra.quote.line'

    def _foto_cambios(self):
        """{etiqueta: texto} de la persiana: lo elegido en el formulario
        (como el detalle del portal), el producto y su precio."""
        self.ensure_one()
        datos = {'Producto': self._nombre_portal()}
        for etiqueta, texto in self._detalle_portal():
            if isinstance(texto, float):
                texto = numero(texto)
            datos.setdefault(etiqueta, str(texto))
        if self.description and 'Comentarios' not in datos:
            datos['Comentarios'] = self.description
        datos['Precio'] = pesos(self.price_total)
        return datos
