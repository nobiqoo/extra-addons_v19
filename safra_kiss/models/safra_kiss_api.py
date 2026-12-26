# -*- coding: utf-8 -*-
"""API de negocio para KISS (corte) sobre la API JSON-2 de Odoo 19.

Cada método público se llama con:  POST /json/2/safra.kiss.api/<metodo>
    Authorization: Bearer <api key del usuario técnico>
    Content-Type: application/json
    body: {"<parametro>": <valor>, ...}

Errores de negocio → HTTP 422 con {"name": "...UserError", "message": "CODIGO: detalle"}; KISS no los reintenta.
Las escrituras reciben request_id: si llega dos veces, Odoo devuelve la respuesta guardada (idempotencia).
"""
import base64
import json
import logging
from datetime import timedelta

import requests

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

_logger = logging.getLogger(__name__)

ETAPA_KISS = {'CUTTING': 'corte_tela', 'PROFILING': 'corte_perfil', 'corte_tela': 'corte_tela', 'corte_perfil': 'corte_perfil'}
PIEZAS_CORTE = ('tela', 'cenefa', 'tubo', 'perfil', 'cabezal')

# Campo del contrato DocumentLineDTO (SIRIUS → KISS) ← campo de safra.quote.line (columna o attribute_values).
# Se puede reemplazar por línea con safra.field.safra_kiss_udf.
UDF_POR_DEFECTO = {
    'U_Localizacion': 'location', 'U_Coordinado': 'coordinado', 'U_Enrrollado': 'orientation',
    'U_MandoEnrrollable': 'mando_position', 'U_Cenefa': 'cenefa_type', 'U_CenefaDividida': 'cenefa_dividida',
    'U_PerCovLi': 'cover_light_profile', 'U_Corte45': 'coverlight_45', 'U_ExtraCadena': 'extra_chain',
    'U_MismoCabezal': 'same_header', 'U_UnificMando': 'unificacion_mando', 'U_SoporteIntD': 'soporte_der',
    'U_SoporteIntI': 'soporte_izq', 'U_TipoRiel': 'riel_tipo', 'U_RielJunto': 'riel_junto',
    'U_TipoCabezal': 'cabezal_tipo', 'U_Sesgo': 'sesgo', 'U_DisenImp': 'design_print', 'U_M2Imp': 'print_m2',
    'U_Comentarios': 'description', 'U_Alineado': 'aligned', 'U_Encajonado': 'enclosed', 'U_TipoPlano': 'tipo_plano',
    'U_TamBolsillo': 'bolsillo_size', 'U_BajoFalso': 'bajofalso', 'U_AperturaP': 'apertura',
    'U_AnchoTelo': 'ancho_telo', 'U_NoDeLamasP': 'quantity_lamas', 'U_TraslapeCentroPAN': 'traslape_centro',
    'U_TamTraslape': 'tamano_traslape', 'U_PerfilCenefaPAN': 'perfil_cenefa', 'U_ColorCenefaPAC': 'color_cenefa',
    'U_ColorCordonPAC': 'color_cordon', 'U_CanalCont': 'control_channel', 'U_Interruptor': 'interruptor_rf',
    'U_TelaCabezalForrado': 'cabezal_tela', 'U_Perfileria': 'perfil', 'U_CenefaP': 'cenefa_panel',
}


class KissError(UserError):
    """Error de negocio con código (HTTP 422 en JSON-2)."""

    def __init__(self, codigo, mensaje):
        self.codigo = codigo
        super().__init__('%s: %s' % (codigo, mensaje))


class SafraKissApi(models.AbstractModel):
    _name = 'safra.kiss.api'
    _description = 'API de integración KISS (corte)'

    # ------------------------------------------------------------------ utilidades
    @api.model
    def _check_acceso(self):
        if not self.env.user.has_group('safra_kiss.group_safra_kiss_api') and not self.env.is_superuser():
            raise KissError('AUTH', 'El usuario no tiene el grupo «Integración KISS / API».')

    @api.model
    def _ejecutar(self, metodo, request_id, payload, funcion):
        """Ejecuta una escritura con idempotencia y bitácora."""
        self._check_acceso()
        Log = self.env['safra.kiss.log'].sudo()
        if request_id:
            previo = Log.search([('direccion', '=', 'entrada'), ('metodo', '=', metodo),
                                 ('request_id', '=', str(request_id)), ('estado', '=', 'ok')], limit=1)
            if previo:
                return json.loads(previo.respuesta or 'null')
        try:
            with self.env.cr.savepoint():
                resultado = funcion()
        except UserError as e:
            Log._registrar_error(metodo, request_id and str(request_id), payload, e)
            raise
        Log.create({'metodo': metodo, 'request_id': request_id and str(request_id), 'estado': 'ok',
                    'payload': Log._dump(payload), 'respuesta': Log._dump(resultado)})
        return resultado

    @api.model
    def _ubicacion(self, codigo, requerida=True):
        Loc = self.env['stock.location'].sudo()
        if not codigo:
            if requerida:
                raise KissError('VALIDATION', 'Falta la bodega / ubicación.')
            return Loc
        loc = Loc.search([('safra_codigo_sap', '=', codigo)], limit=1) or \
            Loc.search([('complete_name', '=', codigo)], limit=1)
        if not loc and requerida:
            raise KissError('NOT_FOUND', 'Bodega %s no existe en Odoo (campo «Código de bodega SAP / KISS»).' % codigo)
        return loc

    @api.model
    def _producto(self, item_code):
        Product = self.env['product.product'].sudo().with_context(active_test=False)
        prod = Product.search([('default_code', '=', item_code)], limit=1) or \
            Product.search([('product_tmpl_id.safra_item_code', '=', item_code)], limit=1)
        if not prod:
            raise KissError('NOT_FOUND', 'Artículo %s no existe en Odoo.' % item_code)
        return prod

    @api.model
    def _lote(self, product, nombre, crear=False):
        Lot = self.env['stock.lot'].sudo()
        lot = Lot.search([('product_id', '=', product.id), ('name', '=', nombre)], limit=1)
        if not lot and crear:
            lot = Lot.create({'product_id': product.id, 'name': nombre, 'company_id': self.env.company.id})
        if not lot:
            raise KissError('LOT_NOT_FOUND', 'El lote %s del artículo %s no existe.' % (nombre, product.default_code))
        return lot

    @api.model
    def _produccion(self, docentry, abierta=True):
        mo = self.env['mrp.production'].sudo().browse(int(docentry or 0)).exists()
        if not mo:
            raise KissError('NOT_FOUND', 'La OP %s no existe.' % docentry)
        if abierta and mo.state in ('done', 'cancel'):
            raise KissError('MO_DONE', 'La OP %s está %s.' % (mo.name, mo.state))
        return mo

    @api.model
    def _move_de(self, mo, linea):
        moves = mo.move_raw_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        move = moves.filtered(lambda m: linea.get('tipo_corte') and m.safra_tipo_corte == linea['tipo_corte'])[:1]
        if not move and linea.get('line'):
            move = moves.filtered(lambda m: m.id == int(linea['line']))[:1]
        if not move and linea.get('item_code'):
            move = moves.filtered(lambda m: m.product_id.default_code == linea['item_code'])[:1]
        if not move:
            raise KissError('NOT_FOUND', 'La OP %s no tiene el componente %s.' % (mo.name, linea.get('tipo_corte') or linea.get('item_code')))
        return move

    @api.model
    def _disponible(self, product, location, lot=None):
        return self.env['stock.quant'].sudo()._get_available_quantity(product, location, lot_id=lot, strict=False)

    @api.model
    def _codigo_bodega(self, location):
        return location.safra_codigo_sap or location.complete_name or ''

    @api.model
    def _udm_lineal(self, product):
        return self.env['safra.quote.line']._safra_es_lineal(product)

    # ------------------------------------------------------------------ órdenes (ERP-O01/O02/O03)
    @api.model
    def ordenes_pendientes(self, dias_atras=None, limite=500):
        """ERP-O01. Pedidos (DocNum = id del sale.order) con OP de persianas pendientes de integrar a KISS."""
        self._check_acceso()
        if dias_atras is None:
            dias_atras = int(self.env['ir.config_parameter'].sudo().get_param('safra_kiss.dias_atras') or 15)
        desde = fields.Datetime.now() - timedelta(days=int(dias_atras))
        mos = self.env['mrp.production'].sudo().search([
            ('safra_kiss_estado', '=', 'pendiente'), ('state', 'in', ('confirmed', 'progress')), ('sale_line_id', '!=', False),
        ], order='priority desc, date_start, id')
        # Igual que el filtro de KISS sobre SAP: entrega desde hace N días en adelante (sin fecha comprometida, entra).
        mos = mos.filtered(lambda m: not m.sale_line_id.order_id.commitment_date or m.sale_line_id.order_id.commitment_date >= desde)
        pedidos = []
        for mo in mos:
            oid = mo.sale_line_id.order_id.id
            if oid not in pedidos:
                pedidos.append(oid)
        return pedidos[:int(limite)]

    @api.model
    def order_list(self, docnums):
        """ERP-O02. Detalle de pedidos con el contrato OrderList de SIRIUS (OrderDTO[])."""
        self._check_acceso()
        orders = self.env['sale.order'].sudo().browse([int(d) for d in docnums or []]).exists()
        return [self._order_dto(o) for o in orders]

    @api.model
    def marcar_integrada(self, docnums, request_id=None):
        """ERP-O03. KISS confirma que integró los pedidos: sus OP pasan a «Integrada en KISS»."""
        def hacer():
            mos = self.env['mrp.production'].sudo().search([
                ('sale_line_id.order_id', 'in', [int(d) for d in docnums or []]), ('safra_kiss_estado', '=', 'pendiente')])
            mos.write({'safra_kiss_estado': 'integrada', 'safra_kiss_fecha_integracion': fields.Datetime.now()})
            return {'ok': True, 'ops': mos.mapped('name')}
        return self._ejecutar('marcar_integrada', request_id, {'docnums': docnums}, hacer)

    @api.model
    def reintegrar(self, docnum, request_id=None):
        """Vuelve a dejar pendientes las OP del pedido para que KISS lo integre de nuevo."""
        def hacer():
            mos = self.env['mrp.production'].sudo().search([
                ('sale_line_id.order_id', '=', int(docnum)), ('safra_kiss_estado', '=', 'integrada'), ('state', 'not in', ('done', 'cancel'))])
            mos.write({'safra_kiss_estado': 'pendiente'})
            return {'ok': True, 'ops': mos.mapped('name')}
        return self._ejecutar('reintegrar', request_id, {'docnum': docnum}, hacer)

    def _order_dto(self, order):
        quote = order.safra_quote_id
        partner = order.partner_id
        ship = order.partner_shipping_id or partner
        icp = self.env['ir.config_parameter'].sudo()
        despacho = icp.get_param('safra_kiss.despacho_recoge', '2') if quote.recoge_fabrica else icp.get_param('safra_kiss.despacho_envio', '1')
        fecha_entrega = order.commitment_date or (quote.despacho_fecha and fields.Datetime.to_datetime(quote.despacho_fecha)) or order.date_order
        lineas = []
        for idx, sol in enumerate(order.order_line.filtered('safra_quote_line_id')):
            lineas.append(self._document_line_dto(sol, idx))
        return {
            'DocNum': order.id, 'DocEntry': order.id,
            'CardCode': partner.vat or partner.ref or str(partner.id), 'CardName': partner.name or '',
            'Address': partner.contact_address_inline if 'contact_address_inline' in partner._fields else (partner.street or ''),
            'Address2': ship.street or '', 'CreationDate': fields.Date.to_string(order.date_order.date()),
            'DocDueDate': fields.Date.to_string(fecha_entrega.date()), 'DocTotal': order.amount_total,
            'NumAtCard': order.client_order_ref or '',
            'U_CiudadEnt': quote.despacho_city_id.name or ship.city or '',
            'U_DESPACHO': str(despacho), 'U_DESTINO': quote.cliente_final or '',
            'U_DepartEnt': (quote.despacho_city_id.state_id.name if 'state_id' in quote.despacho_city_id._fields else '') or ship.state_id.name or '',
            'U_DirEnt': quote.despacho_direccion or ship.street or '', 'U_NroPedidoPortal': quote.name or '',
            'U_PaisEnt': quote.despacho_country_id.name or ship.country_id.name or '',
            'U_PerContact': quote.despacho_destinatario or ship.name or '', 'U_ValorFlete': 0.0, 'U_CobroFlete': '',
            'DocumentLines': lineas,
        }

    def _valor_campo(self, linea, codigo):
        if codigo in linea._fields:
            valor = linea[codigo]
            if isinstance(valor, models.BaseModel):
                return valor.display_name or ''
            if isinstance(valor, bool):
                return 'SI' if valor else 'NO'
            return '' if valor in (None, False) else valor
        valor = (linea.attribute_values or {}).get(codigo)
        return '' if valor in (None, False) else valor

    def _document_line_dto(self, sol, idx):
        ql = sol.safra_quote_line_id
        mo = self.env['mrp.production'].sudo().search([('sale_line_id', '=', sol.id), ('state', '!=', 'cancel')], limit=1)
        corte = ql._corte_tela() or {}
        tela = ql.color_id.product_tmpl_id
        dto = {
            'LineNum': idx, 'DocEntry': sol.order_id.id, 'ItemCode': sol.product_id.default_code or '',
            'ItemDescription': sol.name or '', 'Quantity': sol.product_uom_qty, 'Width1': ql.width or 0.0,
            'Height1': ql.height or 0.0, 'Height2': (ql.attribute_values or {}).get('height2') or 0.0,
            'U_MetrosCuadrados': round((ql.width or 0.0) * (ql.height or 0.0), 3),
            'U_Tela': ql.fabric_id.code or '', 'U_NomTela': ql.fabric_id.name or '',
            'U_ReferenciaTela': ql.fabric_id.code or '', 'U_ColorTela': ql.color_id.code or '',
            'U_TelaPersiana': tela.default_code or tela.safra_item_code or '', 'U_AnchoTela': str(tela.safra_u_ancho or ''),
            'U_Atravesado': 'SI' if corte.get('tipo') == 'atravesado' else 'NO',
            'U_MotorEMR': ql.motor or '', 'U_ControlMotEMR': (ql.control or '') if 'control' in ql._fields else '',
            'U_NumPersiana': str(idx + 1), 'U_SafraExpress': 'SI' if ql.quote_id.safra_express else 'NO',
            'Price': sol.price_unit,
        }
        udf = dict(UDF_POR_DEFECTO)
        for campo in self.env['safra.field'].sudo().search([('safra_kiss_udf', '!=', False)]):
            udf[campo.safra_kiss_udf] = campo.code
        for nombre, codigo in udf.items():
            dto.setdefault(nombre, self._valor_campo(ql, codigo))
        dto['userFields'] = [{'name': k, 'value': v} for k, v in (ql.attribute_values or {}).items()]
        dto['productionOrder'] = self._production_order_dto(mo, sol, idx) if mo else None
        return dto

    def _production_order_dto(self, mo, sol, idx):
        piezas = mo.move_raw_ids.filtered(lambda m: m.safra_tipo_corte and m.safra_tipo_pieza in PIEZAS_CORTE and m.state != 'cancel')
        lineas = []
        for i, mv in enumerate(piezas.sorted('sequence')):
            tmpl = mv.product_id.product_tmpl_id
            grupo = tmpl.safra_u_grupo_prod
            lineas.append({
                'LineNumber': mv.id, 'VisualOrder': i, 'ItemNo': mv.product_id.default_code or '',
                'ItemName': mv.product_id.name or '', 'ItemType': 'pit_Item', 'LineText': mv.safra_tipo_pieza or '',
                'ProductionOrderIssueType': 'im_Manual', 'Warehouse': self._codigo_bodega(mv.location_id),
                'BaseQuantity': (mv.product_uom_qty / mo.product_qty) if mo.product_qty else mv.product_uom_qty,
                'PlannedQuantity': mv.product_uom_qty, 'IssuedQuantity': mv.quantity if mv.picked else 0.0,
                'AdditionalQuantity': 0.0, 'U_Alto': mv.safra_alto_corte, 'U_Ancho': mv.safra_ancho_corte,
                'U_AltoEstampado': 0.0, 'U_AnchoEstampado': 0.0, 'U_Cantidad': float(mv.safra_cantidad_piezas or 1),
                'U_TipoCorte': mv.safra_tipo_corte, 'U_GrupoProd': grupo.safra_kiss_codigo or grupo.name or '',
                'U_LoteRetazo': '', 'U_EsReproceso': 'Y' if mv.safra_es_reproceso else 'N',
                'U_Colores': (tmpl.safra_u_color.name or '') if 'safra_u_color' in tmpl._fields else '',
                'U_Referencia': ', '.join(tmpl.safra_u_referencia_ids.mapped('code')) if 'safra_u_referencia_ids' in tmpl._fields else '',
                'ItmsGrpCod': tmpl.categ_id.id or 0, 'RequiredDays': 0,
                'StartDate': fields.Date.to_string(mo.date_start.date()) if mo.date_start else None,
                'EndDate': fields.Date.to_string(mo.date_finished.date()) if mo.date_finished else None,
                'DocumentAbsoluteEntry': mo.id, 'DocEntryOrder': str(sol.order_id.id),
            })
        return {
            'AbsoluteEntry': mo.id, 'DocumentNumber': mo.id, 'ItemNo': mo.product_id.default_code or '',
            'PlannedQuantity': mo.product_qty, 'ProductionOrderOriginEntry': sol.order_id.id,
            'ProductionOrderOriginNumber': sol.order_id.id, 'ProductDescription': mo.product_id.name or '',
            'U_Linea_Pedido': idx, 'CreationDate': fields.Date.to_string(mo.create_date.date()),
            'ProductionOrderLines': lineas,
        }

    # ------------------------------------------------------------------ lecturas (ERP-R01/R02/R03/R07)
    @api.model
    def articulos(self, prefijo=None, desde=None, item_codes=None, limite=5000):
        """ERP-R01. Maestro de artículos para el corte (equivale a OITM)."""
        self._check_acceso()
        dom = [('default_code', '!=', False)]
        if prefijo:
            dom.append(('default_code', '=like', '%s%%' % prefijo))
        if item_codes:
            dom.append(('default_code', 'in', item_codes))
        if desde:
            dom.append(('write_date', '>=', desde))
        res = []
        for p in self.env['product.product'].sudo().with_context(active_test=False).search(dom, limit=int(limite)):
            t = p.product_tmpl_id
            res.append({
                'ItemCode': p.default_code, 'ItemName': p.name, 'U_ModoCorte': t.safra_u_modo_corte.name or '',
                'U_AnchoTela': t.safra_u_ancho or 0.0, 'U_GrupoProd': t.safra_u_grupo_prod.safra_kiss_codigo or t.safra_u_grupo_prod.name or '',
                'ItmsGrpCod': t.categ_id.id or 0, 'validFor': 'Y' if p.active else 'N',
                'ManBtchNum': 'Y' if t.tracking == 'lot' else 'N', 'U_Atravesado': '2' if t.safra_tela_atravesable else '0',
                'U_Colores': t.safra_u_color.name or '', 'U_Referencia': ', '.join(t.safra_u_referencia_ids.mapped('code')),
                'UomCode': p.uom_id.name, 'AvgPrice': p.standard_price,
            })
        return res

    @api.model
    def lotes(self, item_code=None, bodega=None, lote=None, solo_disponibles=True, limite=5000):
        """ERP-R02. Lotes (rollos, finales, retazos, barras) por ubicación (equivale a OIBT/OBTN/OBTQ)."""
        self._check_acceso()
        dom = [('location_id.usage', '=', 'internal'), ('lot_id', '!=', False)]
        if item_code:
            dom.append(('product_id', '=', self._producto(item_code).id))
        if bodega:
            loc = self._ubicacion(bodega)
            dom.append(('location_id', 'child_of', loc.id))
        if lote:
            dom.append(('lot_id.name', '=', lote))
        res = []
        for q in self.env['stock.quant'].sudo().search(dom, limit=int(limite)):
            disponible = q.quantity - q.reserved_quantity
            if solo_disponibles and disponible <= 0:
                continue
            res.append({
                'ItemCode': q.product_id.default_code, 'BatchNum': q.lot_id.name, 'WhsCode': self._codigo_bodega(q.location_id),
                'Quantity': disponible, 'OnHand': q.quantity, 'Reserved': q.reserved_quantity,
                'U_HBT_Ancho': q.lot_id.safra_ancho_m or q.product_id.safra_u_ancho or 0.0, 'U_HBT_Alto': q.lot_id.safra_alto_m or 0.0,
                'U_HBT_Ubicacion': q.location_id.name, 'EsRetazo': q.lot_id.safra_es_retazo,
                'LoteOrigen': q.lot_id.safra_lote_origen_id.name or '', 'Defecto': q.lot_id.safra_defecto,
                'CreateDate': fields.Datetime.to_string(q.lot_id.create_date),
            })
        return res

    @api.model
    def stock(self, item_codes=None, bodegas=None):
        """ERP-R03. Existencia, comprometido y costo por artículo y bodega (equivale a OITW)."""
        self._check_acceso()
        dom = [('location_id.usage', '=', 'internal')]
        if item_codes:
            dom.append(('product_id.default_code', 'in', item_codes))
        locs = self.env['stock.location']
        for b in bodegas or []:
            locs |= self._ubicacion(b)
        if locs:
            dom.append(('location_id', 'child_of', locs.ids))
        agrupado = {}
        for q in self.env['stock.quant'].sudo().search(dom):
            clave = (q.product_id.default_code, self._codigo_bodega(q.location_id))
            fila = agrupado.setdefault(clave, {'ItemCode': clave[0], 'WhsCode': clave[1], 'OnHand': 0.0, 'IsCommited': 0.0,
                                               'AvgPrice': q.product_id.standard_price})
            fila['OnHand'] += q.quantity
            fila['IsCommited'] += q.reserved_quantity
        return list(agrupado.values())

    @api.model
    def config_corte(self):
        """ERP-R07. Mínimos de retazo y final de rollo por referencia de tela."""
        self._check_acceso()
        return [{'Referencia': f.code, 'Nombre': f.name, 'MinRetazoAncho': f.safra_min_retazo_ancho,
                 'MinRetazoAlto': f.safra_min_retazo_alto, 'MinFinalRollo': f.safra_min_final_rollo,
                 'Atravesable': f.pierceable_type or 'no'}
                for f in self.env['safra.fabric'].sudo().search([])]

    # ------------------------------------------------------------------ escrituras (ERP-W01/W03/W04/W05/P01/O06)
    @api.model
    def solicitar_traslado(self, origen, destino, lineas, request_id=None, maquina=None, estante=None):
        """ERP-W01. Picking interno bodega → mesa con el lote sugerido; lo ejecuta el bodeguero en Código de barras."""
        def hacer():
            src, dst = self._ubicacion(origen), self._ubicacion(destino)
            wh = src.warehouse_id or dst.warehouse_id or self.env['stock.warehouse'].sudo().search([('company_id', '=', self.env.company.id)], limit=1)
            picking = self.env['stock.picking'].sudo().create({
                'picking_type_id': wh.int_type_id.id, 'location_id': src.id, 'location_dest_id': dst.id,
                'origin': 'KISS %s' % (request_id or ''), 'safra_kiss_request_id': request_id,
                'safra_kiss_maquina': maquina or dst.safra_kiss_maquina, 'safra_kiss_estante': estante,
                'move_ids': [(0, 0, {'product_id': self._producto(l['item_code']).id,
                                     'product_uom_qty': float(l['cantidad']),
                                     'product_uom': self._producto(l['item_code']).uom_id.id,
                                     'location_id': src.id, 'location_dest_id': dst.id,
                                     'description_picking': l.get('lote') and 'Lote sugerido: %s' % l['lote'] or False})
                             for l in lineas],
            })
            picking.with_context(safra_kiss_reservar=True).action_confirm()
            # Con lote sugerido se reserva SOLO ese rollo (lo que tenga libre): un rollo no se completa con otro.
            # El bodeguero puede sustituirlo al escanear. Sin lote, reserva estándar.
            con_lote = self.env['stock.move']
            for move, l in zip(picking.move_ids, lineas):
                if not l.get('lote'):
                    continue
                lot = self.env['stock.lot'].sudo().search([('product_id', '=', move.product_id.id), ('name', '=', l['lote'])], limit=1)
                if not lot:
                    raise KissError('LOT_NOT_FOUND', 'El lote %s del artículo %s no existe.' % (l['lote'], l['item_code']))
                move.move_line_ids.unlink()
                libre = min(self._disponible(move.product_id, src, lot), float(l['cantidad']))
                if libre > 0:
                    self.env['stock.move.line'].sudo().create({
                        'move_id': move.id, 'picking_id': picking.id, 'product_id': move.product_id.id, 'lot_id': lot.id,
                        'quantity': libre, 'location_id': src.id, 'location_dest_id': dst.id,
                        'product_uom_id': move.product_uom.id})
                con_lote |= move
            (picking.move_ids - con_lote).with_context(safra_kiss_reservar=True)._action_assign()
            return {'ok': True, 'picking_id': picking.id, 'picking': picking.name, 'estado': picking.state}
        return self._ejecutar('solicitar_traslado', request_id,
                              {'origen': origen, 'destino': destino, 'lineas': lineas, 'maquina': maquina,
                               'estante': estante}, hacer)

    @api.model
    def emitir_produccion(self, docentry, lineas, etapa=None, request_id=None):
        """ERP-W03. Consumo real de componentes de la OP con el lote cortado (equivale a InventoryGenExits BaseType 202)."""
        def hacer():
            mo = self._produccion(docentry)
            resultado = []
            for l in lineas:
                move = self._move_de(mo, l)
                cantidad = float(l['cantidad'])
                loc = self._ubicacion(l['bodega']) if l.get('bodega') else move.location_id
                lot = self._lote(move.product_id, l['lote']) if l.get('lote') else self.env['stock.lot']
                if move.product_id.tracking != 'none' and not lot:
                    raise KissError('VALIDATION', 'El artículo %s exige lote.' % move.product_id.default_code)
                disponible = self._disponible(move.product_id, loc, lot or None)
                if float_compare(disponible, cantidad, precision_rounding=move.product_uom.rounding) < 0:
                    raise KissError('LOT_NO_STOCK', 'El lote %s tiene %s en %s y se piden %s.' % (
                        lot.name or '-', disponible, self._codigo_bodega(loc), cantidad))
                # La reserva automática de la OP no es consumo: se reemplaza por el corte real informado por KISS.
                move.move_line_ids.filtered(lambda x: not x.picked).unlink()
                ml = self.env['stock.move.line'].sudo().create({
                    'move_id': move.id, 'product_id': move.product_id.id, 'lot_id': lot.id or False,
                    'quantity': cantidad, 'location_id': loc.id, 'location_dest_id': move.location_dest_id.id,
                    'product_uom_id': move.product_uom.id, 'picked': True})
                move.picked = True
                resultado.append({'move_line_id': ml.id, 'tipo_corte': move.safra_tipo_corte,
                                  'consumido': sum(move.move_line_ids.filtered('picked').mapped('quantity')),
                                  'planeado': move.product_uom_qty})
            return {'ok': True, 'op': mo.name, 'lineas': resultado}
        return self._ejecutar('emitir_produccion', request_id, {'docentry': docentry, 'lineas': lineas, 'etapa': etapa}, hacer)

    @api.model
    def salida_manual(self, lineas, concepto=None, request_id=None, docentry=None):
        """ERP-W04. Desecho / final de rollo / defecto (stock.scrap con motivo)."""
        def hacer():
            mo = self._produccion(docentry, abierta=False) if docentry else self.env['mrp.production']
            scraps = self.env['stock.scrap']
            for l in lineas:
                prod = self._producto(l['item_code'])
                loc = self._ubicacion(l['bodega'])
                lot = self._lote(prod, l['lote']) if l.get('lote') else self.env['stock.lot']
                scrap = self.env['stock.scrap'].sudo().create({
                    'product_id': prod.id, 'lot_id': lot.id or False, 'scrap_qty': float(l['cantidad']),
                    'product_uom_id': prod.uom_id.id, 'location_id': loc.id, 'production_id': mo.id or False,
                    'origin': 'KISS %s %s' % (concepto or '', request_id or '')})
                if float_compare(self._disponible(prod, loc, lot or None), float(l['cantidad']), precision_rounding=prod.uom_id.rounding) < 0:
                    raise KissError('LOT_NO_STOCK', 'No hay %s de %s en %s.' % (l['cantidad'], l['item_code'], l['bodega']))
                # Al desechar con la OP, Odoo quita la marca de consumido a las líneas de la OP con ese
                # lote. Lo que KISS ya informó con emitir_produccion se vuelve a marcar: sin la marca,
                # al cerrar la OP la cantidad vuelve a la planeada y la pieza se podría sustituir.
                consumido = mo.move_raw_ids.move_line_ids.filtered(
                    lambda ml: ml.picked and ml.lot_id == lot) if mo and lot else self.env['stock.move.line']
                scrap.do_scrap()
                if consumido:
                    consumido.move_id.picked = True
                    consumido.picked = True
                scraps |= scrap
            return {'ok': True, 'desechos': scraps.mapped('name')}
        return self._ejecutar('salida_manual', request_id, {'lineas': lineas, 'concepto': concepto, 'docentry': docentry}, hacer)

    @api.model
    def entrada(self, lineas, tipo='retazo', request_id=None):
        """ERP-W05. Entrada de retazo BR (tela) / barra PBR (perfil) / final de rollo como lote nuevo con dimensiones."""
        def hacer():
            creados = []
            for l in lineas:
                prod = self._producto(l['item_code'])
                loc = self._ubicacion(l['bodega'])
                origen = self._lote(prod, l['lote_origen']) if l.get('lote_origen') else self.env['stock.lot']
                lot = self._lote(prod, l['lote'], crear=True)
                lot.write({'safra_es_retazo': tipo in ('retazo', 'pbr', 'final'), 'safra_lote_origen_id': origen.id or False,
                           'safra_ancho_m': float(l.get('ancho') or 0.0), 'safra_alto_m': float(l.get('alto') or 0.0)})
                quant = self.env['stock.quant'].sudo().with_context(inventory_mode=True).create({
                    'product_id': prod.id, 'location_id': loc.id, 'lot_id': lot.id,
                    'inventory_quantity': self._disponible(prod, loc, lot) + float(l['cantidad'])})
                quant.with_context(inventory_name='KISS %s %s' % (tipo, request_id or '')).action_apply_inventory()
                creados.append({'lote': lot.name, 'lot_id': lot.id, 'cantidad': float(l['cantidad'])})
            return {'ok': True, 'lotes': creados}
        return self._ejecutar('entrada', request_id, {'lineas': lineas, 'tipo': tipo}, hacer)

    @api.model
    def avance_etapa(self, docentry, etapa, terminado=False, empleado=None, maquina=None, inicio=None, fin=None,
                     request_id=None):
        """ERP-P01. Avance de la OT de corte (tiempo y empleado); con terminado=True la OT queda hecha."""
        def hacer():
            mo = self._produccion(docentry)
            clave = ETAPA_KISS.get(etapa)
            if not clave:
                raise KissError('VALIDATION', 'Etapa %s no reconocida (CUTTING / PROFILING).' % etapa)
            wo = mo.workorder_ids.filtered(lambda w: w.operation_id.safra_etapa == clave and w.state not in ('done', 'cancel'))[:1]
            if not wo:
                return {'ok': True, 'op': mo.name, 'ot': False, 'mensaje': 'La OP no tiene OT abierta de %s.' % clave}
            emp = self.env['hr.employee'].sudo().search(['|', ('barcode', '=', empleado), ('name', '=', empleado)], limit=1) \
                if empleado and 'hr.employee' in self.env else False
            if inicio and fin:
                loss = self.env['mrp.workcenter.productivity.loss'].sudo().search([('loss_type', '=', 'productive')], limit=1)
                vals = {'workcenter_id': wo.workcenter_id.id, 'workorder_id': wo.id, 'production_id': mo.id,
                        'date_start': fields.Datetime.to_datetime(inicio[:19].replace('T', ' ')),
                        'date_end': fields.Datetime.to_datetime(fin[:19].replace('T', ' ')),
                        'loss_id': loss.id, 'description': 'KISS %s %s' % (maquina or '', empleado or '')}
                if emp and 'employee_id' in self.env['mrp.workcenter.productivity']._fields:
                    vals['employee_id'] = emp.id
                self.env['mrp.workcenter.productivity'].sudo().create(vals)
            if terminado:
                if wo.state in ('pending', 'waiting', 'ready', 'blocked'):
                    wo.with_context(mrp_workorder_skip_quality_check=True).button_start()
                wo.button_finish()
                if not mo.workorder_ids.filtered(lambda w: w.operation_id.safra_etapa in ('corte_tela', 'corte_perfil') and w.state != 'done'):
                    mo.safra_kiss_estado = 'cortada'
            return {'ok': True, 'op': mo.name, 'ot': wo.name, 'estado_ot': wo.state}
        return self._ejecutar('avance_etapa', request_id, {'docentry': docentry, 'etapa': etapa, 'terminado': terminado,
                                                           'empleado': empleado, 'maquina': maquina,
                                                           'inicio': inicio, 'fin': fin}, hacer)

    @api.model
    def actualizar_componentes(self, docentry, lineas, request_id=None):
        """ERP-O06. Sustitución de tela (misma familia) u otro componente de la OP antes de consumirlo."""
        def hacer():
            mo = self._produccion(docentry)
            cambios = []
            for l in lineas:
                move = self._move_de(mo, l)
                nuevo = self._producto(l['nuevo_item_code'])
                if move.picked:
                    raise KissError('VALIDATION', 'El componente %s ya tiene consumo.' % move.safra_tipo_corte)
                move.move_line_ids.unlink()
                move.write({'product_id': nuevo.id, 'product_uom': nuevo.uom_id.id,
                            'product_uom_qty': float(l.get('cantidad') or move.product_uom_qty)})
                cambios.append({'tipo_corte': move.safra_tipo_corte, 'item_code': nuevo.default_code})
            return {'ok': True, 'op': mo.name, 'cambios': cambios}
        return self._ejecutar('actualizar_componentes', request_id, {'docentry': docentry, 'lineas': lineas}, hacer)

    # ------------------------------------------------------------------ cliente hacia KISS (Odoo → KISS)
    @api.model
    def _kiss_client(self):
        """Devuelve una función llamar(metodo, ruta, params=None, json_body=None) autenticada contra KISS
        (OAuth2 client_credentials en AuthorizationService, igual que los demás clientes de KISS)."""
        icp = self.env['ir.config_parameter'].sudo()
        base = (icp.get_param('safra_kiss.url') or '').rstrip('/')
        if not base:
            raise UserError('Falta la URL de KISS en Ajustes › Integración KISS.')
        timeout = int(icp.get_param('safra_kiss.timeout') or 15)
        cliente, secreto = icp.get_param('safra_kiss.client_id'), icp.get_param('safra_kiss.client_secret')

        def token():
            basic = base64.b64encode(('%s:%s' % (cliente, secreto)).encode()).decode()
            r = requests.post('%s/authentication/oauth2/token' % base, data={'grant_type': 'client_credentials'},
                              headers={'Authorization': 'Basic %s' % basic}, timeout=timeout)
            r.raise_for_status()
            return r.json()['access_token']

        def llamar(metodo, ruta, params=None, json_body=None):
            headers = {'Authorization': 'Bearer %s' % token()} if cliente else {}
            r = requests.request(metodo, '%s%s' % (base, ruta), params=params, json=json_body, headers=headers, timeout=timeout)
            r.raise_for_status()
            try:
                return r.json()
            except ValueError:
                return r.text
        return llamar
