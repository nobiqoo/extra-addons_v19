# -*- coding: utf-8 -*-
"""Validaciones de los campos de despacho (Safra, 17-dic): la condición y
el mensaje quedan escritos en Validaciones; el código solo calcula las
variables (pedido['tipo_despacho'], pedido['reexpedicion'],
pedido['fecha_maxima'], ancho_despacho…)."""

_DESCRIPCION = 'Especificación campos de despacho del portal (Safra, 17-dic), '

REGLAS = [
    {
        'code': 'V_DESPACHO_EXPORTACION_PAIS', 'name': 'Exportación: país distinto de Colombia',
        'funcion_safra': 'ValidaDespacho', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': ("pedido['pide_despacho'] and pedido['exportacion'] and not pedido['recoge_fabrica'] "
                      "and pedido['pais_codigo'] in ('', 'CO')"),
        'message': 'E20044: El pedido de exportación debe ir a un país distinto de Colombia (o marque '
                   '«Recoge en fábrica»).',
        'description': _DESCRIPCION + 'sección 1.3: «¿Es una exportación?» debe ser coherente con el país.',
    },
    {
        'code': 'V_DESPACHO_ANCHO_RUTA', 'name': 'Bogotá: ancho mayor al de Ruta',
        'funcion_safra': 'ValidaDespacho', 'severity': 'warning', 'momento': 'pedido', 'systems': (),
        'condition': ("pedido['ciudad_ruta'] and not pedido['recoge_fabrica'] "
                      "and ancho_despacho > pedido['ancho_ruta_maximo']"),
        'message': 'E20045: La persiana {numero} mide {ancho_despacho} m de ancho (con su secuencia de mismo '
                   'cabezal), más de {pedido[ancho_ruta_maximo]} m: el pedido a Bogotá no va por Ruta, se '
                   'despacha como Nacional.',
        'description': _DESCRIPCION + 'sección 3.1: en Bogotá, una persiana o un ambiente de mismo cabezal de '
                                      'más del ancho de Ajustes (4,20 m) pasa a Nacional. ancho_despacho es el '
                                      'ancho de la persiana o la suma de su secuencia de mismo cabezal.',
    },
    {
        'code': 'V_REEXPEDICION_AVISO', 'name': 'Reexpedición: espera la autorización de despachos',
        'funcion_safra': 'ValidaDespacho', 'severity': 'warning', 'momento': 'pedido', 'systems': (),
        'condition': "pedido['reexpedicion']",
        'message': 'E20050: {pedido[ciudad]} no es destino directo: el pedido es reexpedición y queda '
                   'pendiente de la autorización de despachos, que fija el valor del flete.',
        'description': _DESCRIPCION + 'sección 3.3: ciudad de Colombia sin destino directo y sin recoger en '
                                      'fábrica (Cotizador Safra › Configuración › Despacho › Ciudades de '
                                      'despacho).',
    },
    {
        'code': 'V_REEXPEDICION_ANCHO', 'name': 'Reexpedición: persiana de más de 4,5 m',
        'funcion_safra': 'ValidaDespacho', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': "pedido['reexpedicion'] and ancho > 4.5",
        'message': 'E20046: La persiana {numero} mide {ancho} m de ancho: los pedidos de reexpedición '
                   '({pedido[ciudad]}) no reciben persianas de más de 4,5 m.',
        'description': _DESCRIPCION + 'sección 3.3: la reexpedición rechaza las líneas de más de 4,5 m de ancho.',
    },
    {
        'code': 'V_DESPACHO_FECHA_CLIENTE', 'name': 'Fecha solicitada mayor a la permitida',
        'funcion_safra': 'ValidaDespacho', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': ("pedido['fecha_cliente'] and pedido['fecha_maxima'] "
                      "and pedido['fecha_cliente'] > pedido['fecha_maxima']"),
        'message': 'E20047: No se permite seleccionar una fecha de despacho posterior al '
                   '{pedido[fecha_maxima_texto]}: hasta 3 días hábiles después de la asignada por el sistema '
                   '({pedido[fecha_calculada_texto]}).',
        'description': _DESCRIPCION + 'sección 1.11 y paso 4: el cliente puede mover la fecha tentativa hasta '
                                      'los días hábiles de Ajustes (3).',
    },
    {
        'code': 'V_DESPACHO_FECHA_CLIENTE_HABIL', 'name': 'Fecha solicitada en día no hábil',
        'funcion_safra': 'ValidaDespacho', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': "pedido['fecha_cliente'] and not pedido['fecha_cliente_habil']",
        'message': 'E20051: La fecha solicitada no es un día hábil de despacho (los domingos y los festivos no '
                   'son hábiles): elija otra fecha.',
        'description': _DESCRIPCION + 'sección 3.2: los días se cuentan hábiles, así que la fecha que pide el '
                                      'cliente también debe ser hábil.',
    },
    {
        'code': 'V_MAQUILA_SISTEMA', 'name': 'Destino fabricación: sistema sin fabricación externa',
        'funcion_safra': 'ValidaMaquila', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': "pedido['maquila'] and not fabricacion_externa",
        'message': 'E20048: {sistema_nombre} (persiana {numero}) no permite fabricación externa: quite el '
                   'destino de fabricación {pedido[maquila]} o haga esta persiana en otro pedido.',
        'description': _DESCRIPCION + 'sección 1.5: solo los sistemas con «Permite fabricación externa» van al '
                                      'confeccionista.',
    },
    {
        'code': 'V_MAQUILA_CATEGORIAS', 'name': 'Destino fabricación: ninguna categoría al confeccionista',
        'funcion_safra': 'ValidaMaquila', 'severity': 'error', 'momento': 'pedido', 'systems': (),
        'condition': ("pedido['maquila'] and pedido['maquila_categorias']['tela'] == 'safra' "
                      "and pedido['maquila_categorias']['perfileria'] == 'safra' "
                      "and pedido['maquila_categorias']['accesorios'] == 'safra'"),
        'message': 'E20049: Con destino de fabricación {pedido[maquila]}, al menos una categoría (Tela, '
                   'Perfilería o Accesorios) debe enviarse al confeccionista o aportarla él.',
        'description': _DESCRIPCION + 'sección 1.5: si todo se fabrica en SAFRA, el destino de fabricación '
                                      'sobra.',
    },
]

# V_DESPACHO_DATOS: la dirección es obligatoria si no recoge en fábrica; la
# ciudad, solo en Colombia (en exportación basta el país).
DESPACHO_DATOS_ANTERIOR = (
    "pedido['pide_despacho'] and not pedido['recoge_fabrica'] "
    "and not (pedido['pais'] and pedido['ciudad'] and pedido['destinatario'])")
DESPACHO_DATOS_CONDICION = (
    "pedido['pide_despacho'] and not pedido['recoge_fabrica'] "
    "and not (pedido['pais'] and (pedido['ciudad'] or pedido['pais_codigo'] not in ('', 'CO')) "
    "and pedido['direccion'] and pedido['destinatario'])")
DESPACHO_DATOS_MENSAJE = ('E13095: Complete los datos de despacho: país, ciudad, dirección y nombre del '
                          'destinatario (o marque «Recoge en fábrica»).')
