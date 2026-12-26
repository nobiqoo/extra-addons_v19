# -*- coding: utf-8 -*-
"""Cliente de los servicios de Coordinadora.

* SOAP (servicio que hoy usa Safra en producción, agw/ws/guias/1.6): Guias_generarGuia, Guias_imprimirRotulos,
  Guias_anularGuia. Respuesta: id_remision, codigo_remision, pdf_guia (base64), url_terceros / rotulos (base64).
* Suite REST (OAuth2 client_credentials): POST /suite/guias, POST /etiquetas/imprimir, POST /cotizador/nacional.
* JSON-RPC (ags/1.5): Seguimiento.simple, Guias_reportarNovedad.
Referencia: KISS DeliveryService (SoapRequestTemplate, CoordinadoraSuiteClient, docs/coordinadora-api-suite).
"""
import base64
import json
import logging
import time
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import requests

from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

SOAP_URL = {'test': 'https://sandbox.coordinadora.com/agw/ws/guias/1.6/server.php',
            'prod': 'https://ws.coordinadora.com/agw/ws/guias/1.6/server.php'}
SUITE_URL = {'test': 'https://api-test.coordinadora.tech', 'prod': 'https://api.coordinadora.tech'}
JSONRPC_URL = {'test': 'https://sandbox.coordinadora.com/ags/1.5/server.php',
               'prod': 'https://ws.coordinadora.com/ags/1.5/server.php'}

_TOKENS = {}  # (base_url, client_id) -> (token, vence)


def _x(valor):
    return escape('' if valor is None else str(valor))


class CoordinadoraRequest:

    def __init__(self, carrier):
        self.carrier = carrier
        self.ambiente = 'prod' if carrier.prod_environment else 'test'
        self.timeout = 30

    # ------------------------------------------------------------------ registro
    def _log(self, nombre, contenido):
        try:
            self.carrier.log_xml(contenido if isinstance(contenido, str) else json.dumps(contenido, default=str), nombre)
        except Exception:  # noqa: BLE001
            _logger.debug('No se pudo registrar el log de Coordinadora', exc_info=True)

    # ------------------------------------------------------------------ SOAP
    def _soap_url(self):
        return self.carrier.coordinadora_soap_url or SOAP_URL[self.ambiente]

    def _soap(self, operacion, cuerpo):
        url = self._soap_url()
        sobre = (
            '<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:soapenc="http://schemas.xmlsoap.org/soap/encoding/" xmlns:ser="%s"><soapenv:Header/><soapenv:Body>'
            '<ser:%s soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">%s</ser:%s>'
            '</soapenv:Body></soapenv:Envelope>' % (url, operacion, cuerpo, operacion))
        self._log('coordinadora_%s_request' % operacion, sobre.replace(_x(self.carrier.coordinadora_soap_clave or ''), '***'))
        try:
            r = requests.post(url, data=sobre.encode('utf-8'), timeout=self.timeout,
                              headers={'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': '%s#%s' % (url, operacion)})
        except requests.RequestException as e:
            _logger.warning('Coordinadora no responde (%s): %s', operacion, e)
            raise UserError('Coordinadora no responde (%s). Revise la conexión y la URL del servicio en el '
                            'método de entrega; el detalle técnico queda en el registro del servidor.' % operacion)
        self._log('coordinadora_%s_response' % operacion, r.text[:20000])
        try:
            raiz = ElementTree.fromstring(r.content)
        except ElementTree.ParseError:
            raise UserError('Respuesta no válida de Coordinadora (%s, HTTP %s).' % (operacion, r.status_code))
        falla = next((e for e in raiz.iter() if e.tag.split('}')[-1] == 'faultstring'), None)
        if falla is not None:
            raise UserError('Coordinadora rechazó %s: %s' % (operacion, falla.text))
        return {e.tag.split('}')[-1]: (e.text or '') for e in raiz.iter()}

    def _soap_credenciales(self):
        c = self.carrier
        return ('<usuario xsi:type="xsd:string">%s</usuario><clave xsi:type="xsd:string">%s</clave>'
                % (_x(c.coordinadora_soap_usuario), _x(c.coordinadora_soap_clave)))

    def soap_generar_guia(self, envio):
        c = self.carrier
        detalle = ''.join(
            '<item><ubl xsi:type="xsd:int">%s</ubl><alto xsi:type="xsd:float">%s</alto><ancho xsi:type="xsd:float">%s</ancho>'
            '<largo xsi:type="xsd:float">%s</largo><peso xsi:type="xsd:float">%s</peso><unidades xsi:type="xsd:int">%s</unidades>'
            '<referencia xsi:type="xsd:string">%s</referencia><nombre xsi:type="xsd:string"></nombre></item>'
            % (_x(p['ubl']), _x(p['alto']), _x(p['ancho']), _x(p['largo']), _x(p['peso']), _x(p['unidades']), _x(p.get('referencia', '')))
            for p in envio['paquetes'])
        r, d = envio['remitente'], envio['destinatario']
        cuerpo = (
            '<p xsi:type="ser:Agw_typeGenerarGuiaIn">'
            '<codigo_remision xsi:type="xsd:string"></codigo_remision><fecha xsi:type="xsd:string"></fecha>'
            '<id_cliente xsi:type="xsd:int">%(id_cliente)s</id_cliente><id_remitente xsi:type="xsd:int">0</id_remitente>'
            '<nit_remitente xsi:type="xsd:string">%(r_nit)s</nit_remitente><nombre_remitente xsi:type="xsd:string">%(r_nombre)s</nombre_remitente>'
            '<direccion_remitente xsi:type="xsd:string">%(r_dir)s</direccion_remitente><telefono_remitente xsi:type="xsd:string">%(r_tel)s</telefono_remitente>'
            '<ciudad_remitente xsi:type="xsd:string">%(r_ciudad)s</ciudad_remitente>'
            '<nit_destinatario xsi:type="xsd:string">%(d_nit)s</nit_destinatario><div_destinatario xsi:type="xsd:string">1</div_destinatario>'
            '<nombre_destinatario xsi:type="xsd:string">%(d_nombre)s</nombre_destinatario><direccion_destinatario xsi:type="xsd:string">%(d_dir)s</direccion_destinatario>'
            '<ciudad_destinatario xsi:type="xsd:string">%(d_ciudad)s</ciudad_destinatario><telefono_destinatario xsi:type="xsd:string">%(d_tel)s</telefono_destinatario>'
            '<valor_declarado xsi:type="xsd:float">%(valor)s</valor_declarado><codigo_cuenta xsi:type="xsd:int">%(cuenta)s</codigo_cuenta>'
            '<codigo_producto xsi:type="xsd:int">0</codigo_producto><nivel_servicio xsi:type="xsd:int">%(nivel)s</nivel_servicio>'
            '<linea xsi:type="xsd:string"></linea><contenido xsi:type="xsd:string">%(contenido)s</contenido>'
            '<referencia xsi:type="xsd:string">%(referencia)s</referencia><observaciones xsi:type="xsd:string">%(obs)s</observaciones>'
            '<estado xsi:type="xsd:string">IMPRESO</estado>'
            '<detalle xsi:type="ser:ArrayOfAgw_typeGuiaDetalle" soapenc:arrayType="ser:Agw_typeGuiaDetalle[]">%(detalle)s</detalle>'
            '<cuenta_contable xsi:type="xsd:string"></cuenta_contable><centro_costos xsi:type="xsd:string"></centro_costos>'
            '<recaudos xsi:type="ser:ArrayOfAgw_typeGuiaDetalleRecaudo" soapenc:arrayType="ser:Agw_typeGuiaDetalleRecaudo[]"/>'
            '<margen_izquierdo xsi:type="xsd:float"></margen_izquierdo><margen_superior xsi:type="xsd:float"></margen_superior>'
            '<usuario_vmi xsi:type="xsd:string"></usuario_vmi><formato_impresion xsi:type="xsd:string">IMPRESO</formato_impresion>'
            '<atributo1_nombre xsi:type="xsd:string"></atributo1_nombre><atributo1_valor xsi:type="xsd:string"></atributo1_valor>'
            '<notificaciones xsi:type="ser:ArrayOfAgw_typeNotificaciones" soapenc:arrayType="ser:Agw_typeNotificaciones[]"/>'
            '<atributos_retorno xsi:type="ser:Agw_typeAtributosRetorno"><nit xsi:type="xsd:string"></nit><div xsi:type="xsd:string"></div>'
            '<nombre xsi:type="xsd:string"></nombre><direccion xsi:type="xsd:string"></direccion><codigo_ciudad xsi:type="xsd:string"></codigo_ciudad>'
            '<telefono xsi:type="xsd:string"></telefono></atributos_retorno>'
            '<nro_doc_radicados xsi:type="xsd:string">1</nro_doc_radicados><nro_sobre xsi:type="xsd:string">1</nro_sobre>'
            '<codigo_vendedor xsi:type="xsd:int"></codigo_vendedor>%(cred)s</p>'
        ) % {
            'id_cliente': _x(c.coordinadora_id_cliente), 'r_nit': _x(r['nit']), 'r_nombre': _x(r['nombre']), 'r_dir': _x(r['direccion']),
            'r_tel': _x(r['telefono']), 'r_ciudad': _x(r['ciudad']), 'd_nit': _x(d['nit']), 'd_nombre': _x(d['nombre']),
            'd_dir': _x(d['direccion']), 'd_ciudad': _x(d['ciudad']), 'd_tel': _x(d['telefono']), 'valor': _x(envio['valor_declarado']),
            'cuenta': _x(c.coordinadora_codigo_cuenta or 1), 'nivel': _x(c.coordinadora_nivel_servicio or 1),
            'contenido': _x(envio['contenido'])[:120], 'referencia': _x(envio['referencia'])[:30], 'obs': _x(envio.get('observaciones', ''))[:100],
            'detalle': detalle, 'cred': self._soap_credenciales(),
        }
        res = self._soap('Guias_generarGuia', cuerpo)
        guia = res.get('codigo_remision')
        if not guia:
            raise UserError('Coordinadora no devolvió número de guía: %s' % (res.get('return') or res))
        return {'guia': guia, 'id_remision': res.get('id_remision'), 'pdf': res.get('pdf_guia') or '',
                'url': res.get('url_terceros') or ''}

    def soap_imprimir_rotulos(self, guias):
        cuerpo = ('<p xsi:type="ser:Agw_imprimirRotulosIn"><id_rotulo xsi:type="xsd:string">%s</id_rotulo>'
                  '<codigos_remisiones xsi:type="soapenc:Array">%s</codigos_remisiones>%s</p>'
                  % (_x(self.carrier.coordinadora_tipo_etiqueta or '55'), ''.join('<item>%s</item>' % _x(g) for g in guias),
                     self._soap_credenciales()))
        return self._soap('Guias_imprimirRotulos', cuerpo).get('rotulos') or ''

    def soap_anular_guia(self, guia):
        cuerpo = ('<p xsi:type="ser:Agw_typeAnularGuiaIn"><codigo_remision xsi:type="xsd:string">%s</codigo_remision>%s</p>'
                  % (_x(guia), self._soap_credenciales()))
        return self._soap('Guias_anularGuia', cuerpo).get('return')

    # ------------------------------------------------------------------ Suite REST
    def _suite_url(self):
        return (self.carrier.coordinadora_suite_url or SUITE_URL[self.ambiente]).rstrip('/')

    def _suite_token(self):
        c = self.carrier
        clave = (self._suite_url(), c.coordinadora_client_id)
        token, vence = _TOKENS.get(clave, (None, 0))
        if token and vence > time.time() + 60:
            return token
        basic = base64.b64encode(('%s:%s' % (c.coordinadora_client_id, c.coordinadora_client_secret)).encode()).decode()
        try:
            r = requests.post('%s/oauth/token' % self._suite_url(), params={'grant_type': 'client_credentials'},
                              data={'grant_type': 'client_credentials'}, timeout=self.timeout,
                              headers={'Authorization': 'Basic %s' % basic, 'Content-Type': 'application/x-www-form-urlencoded'})
            r.raise_for_status()
            datos = r.json()
        except (requests.RequestException, ValueError) as e:
            raise UserError('No se pudo obtener el token de Coordinadora: %s' % e)
        token = datos.get('access_token') or datos.get('acces_token')
        if not token:
            raise UserError('Coordinadora no devolvió access_token: %s' % datos)
        _TOKENS[clave] = (token, time.time() + int(datos.get('expires_in') or 3599))
        return token

    def _suite(self, ruta, cuerpo):
        url = '%s%s' % (self._suite_url(), ruta)
        self._log('coordinadora_suite_request %s' % ruta, cuerpo)
        try:
            r = requests.post(url, json=cuerpo, timeout=self.timeout,
                              headers={'Authorization': 'Bearer %s' % self._suite_token(), 'Content-Type': 'application/json'})
        except requests.RequestException as e:
            _logger.warning('Coordinadora no responde (%s): %s', ruta, e)
            raise UserError('Coordinadora no responde (%s). Revise la conexión y la URL del servicio en el '
                            'método de entrega; el detalle técnico queda en el registro del servidor.' % ruta)
        self._log('coordinadora_suite_response %s' % ruta, r.text[:20000])
        try:
            datos = r.json()
        except ValueError:
            datos = {'raw': r.text}
        if r.status_code >= 400 or (isinstance(datos, dict) and (datos.get('isError') or datos.get('error'))):
            raise UserError('Coordinadora rechazó %s (HTTP %s): %s' % (ruta, r.status_code, datos))
        return datos

    @staticmethod
    def _buscar(datos, claves):
        """Busca recursivamente la primera clave presente (la Suite no documenta la forma exacta de la respuesta)."""
        if isinstance(datos, dict):
            for k in claves:
                if isinstance(datos.get(k), (str, int)) and datos.get(k):
                    return datos[k]
            for v in datos.values():
                encontrado = CoordinadoraRequest._buscar(v, claves)
                if encontrado:
                    return encontrado
        elif isinstance(datos, list):
            for v in datos:
                encontrado = CoordinadoraRequest._buscar(v, claves)
                if encontrado:
                    return encontrado
        return None

    def suite_crear_guia(self, envio):
        c = self.carrier
        r, d = envio['remitente'], envio['destinatario']
        cuerpo = {
            'identificacion': c.coordinadora_nit, 'idProceso': int(c.coordinadora_id_proceso or 0),
            'divisionCliente': c.coordinadora_division or '00', 'codigoPais': 170,
            'valoracion': str(int(envio['valor_declarado'] or 0)), 'tipoCuenta': int(c.coordinadora_codigo_cuenta or 1),
            'contenido': envio['contenido'][:120], 'nivelServicio': int(c.coordinadora_nivel_servicio or 1),
            'referenciaGuia': envio['referencia'][:30], 'observaciones': envio.get('observaciones', '')[:100],
            'detalle': [{'pesoReal': str(p['peso']), 'largo': str(p['largo']), 'ancho': str(p['ancho']), 'alto': str(p['alto']),
                         'unidades': int(p['unidades']), 'ubl': int(p['ubl']), 'referencia': p.get('referencia', ''),
                         'valorDeclarado': int(p.get('valor') or 0)} for p in envio['paquetes']],
            'datosRemitente': {'identificacionRemitente': r['nit'], 'nombreRemitente': r['nombre'], 'direccionRemitente': r['direccion'],
                               'codigoCiudadRemitente': r['ciudad'], 'celularRemitente': r['telefono'], 'correoRemitente': r.get('correo', '')},
            'datosDestinatario': {'identificacionDestinatario': d['nit'], 'nombreDestinatario': d['nombre'],
                                  'direccionDestinatario': d['direccion'], 'codigoCiudadDestinatario': d['ciudad'],
                                  'celularDestinatario': d['telefono'], 'correoDestinatario': d.get('correo', '')},
            'tipoGuia': 1, 'usuario': c.coordinadora_usuario_suite or '', 'fuente': 'integracion', 'quienPagaEnvio': '1',
        }
        datos = self._suite('/suite/guias', cuerpo)
        guia = self._buscar(datos, ('codigoRemision', 'codigo_remision', 'numeroGuia', 'guia', 'remision'))
        if not guia:
            raise UserError('La Suite de Coordinadora no devolvió el número de guía: %s' % datos)
        return {'guia': str(guia), 'pdf': self._buscar(datos, ('pdf', 'pdfGuia', 'pdf_guia')) or '', 'respuesta': datos}

    def suite_etiqueta(self, guias):
        datos = self._suite('/etiquetas/imprimir', {'tipo_etiqueta': self.carrier.coordinadora_tipo_etiqueta or '55',
                                                     'guias': [str(g) for g in guias]})
        return self._buscar(datos, ('base64', 'etiqueta', 'etiquetas', 'pdf', 'data')) or ''

    def suite_cotizar(self, origen, destino, valor, paquetes):
        c = self.carrier
        datos = self._suite('/cotizador/nacional', {
            'nit': c.coordinadora_nit, 'div': c.coordinadora_division or '00', 'cuenta': str(c.coordinadora_codigo_cuenta or 1),
            'producto': '0', 'codigo_postal_origen': '', 'codigo_postal_destino': '', 'origen': origen, 'destino': destino,
            'valoracion': float(valor or 0), 'nivel_servicio': '',
            'detalle': [{'ubl': str(p['ubl']), 'alto': str(p['alto']), 'ancho': str(p['ancho']), 'largo': str(p['largo']),
                         'peso': str(p['peso']), 'unidades': str(p['unidades'])} for p in paquetes]})
        data = datos.get('data') or {}
        return {'precio': float(data.get('valor_envio') or data.get('flete_total') or 0.0), 'dias': data.get('dias_entrega'), 'respuesta': datos}

    # ------------------------------------------------------------------ JSON-RPC (seguimiento / novedades)
    def _jsonrpc(self, metodo, params):
        url = self.carrier.coordinadora_jsonrpc_url or JSONRPC_URL[self.ambiente]
        params = dict(params, apikey=self.carrier.coordinadora_api_key or '', clave=self.carrier.coordinadora_api_clave or '')
        try:
            r = requests.post(url, json={'jsonrpc': '2.0', 'id': 0, 'method': metodo, 'params': params}, timeout=self.timeout)
            datos = r.json()
        except (requests.RequestException, ValueError) as e:
            _logger.warning('Coordinadora no responde (%s): %s', metodo, e)
            raise UserError('Coordinadora no responde (%s). Revise la conexión y la URL del servicio en el '
                            'método de entrega; el detalle técnico queda en el registro del servidor.' % metodo)
        if datos.get('error'):
            raise UserError('Coordinadora rechazó %s: %s' % (metodo, datos['error']))
        return datos.get('result')

    def seguimiento(self, guia):
        return self._jsonrpc('Seguimiento.simple', {'codigo_remision': guia})

    def reportar_novedad_cancelar(self, guia, autorizado):
        return self._jsonrpc('Guias_reportarNovedad', {'codigo_remision': guia, 'codigo_novedad': 3, 'autorizado': autorizado})
