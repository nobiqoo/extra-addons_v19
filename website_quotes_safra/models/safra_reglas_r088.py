# -*- coding: utf-8 -*-
"""Hallazgo R-088 (Safra, 04-dic): las validaciones que tenían como condición
solo «hallazgo» (lo decidía el cálculo interno) quedan con su condición y su
mensaje escritos en Validaciones, para que Safra las administre. El código
solo calcula los datos (variables); lo que se revisa está en la condición.

CONDICIONES = {clave interna: (condición, mensaje, descripción)}.
"""

CONDICIONES = {
    'V_ALINEADO_ALTURA': (
        "# Las persianas alineadas de la misma referencia deben tener la misma altura\n"
        "# (sin tela de franjas: con franjas es V_ALINEADO_FRANJAS).\n"
        "grupo = [l for l in lineas if l['alineado'] and l['tela'] == tela]\n"
        "alturas = set([round(l['alto'], 3) for l in grupo])\n"
        "franjas = [t for l in grupo for t in l['telas'] if t.is_sheer]\n"
        "result = alineado and len(grupo) > 1 and len(alturas) > 1 and not franjas "
        "and numero == grupo[0]['numero']",
        'Las líneas alineadas no tienen la misma altura; revise antes de enviar el pedido.',
        'Persianas alineadas de la misma referencia con distinta altura. Sale una vez, en la '
        'primera de ellas.'),
    'V_ALINEADO_FRANJAS': (
        "# Con tela de franjas (familia Sheer) las alineadas de la misma referencia deben\n"
        "# tener exactamente la misma altura.\n"
        "grupo = [l for l in lineas if l['alineado'] and l['tela'] == tela]\n"
        "alturas = set([round(l['alto'], 3) for l in grupo])\n"
        "franjas = [t for l in grupo for t in l['telas'] if t.is_sheer]\n"
        "tela_franjas = franjas[0] if franjas else tela\n"
        "result = alineado and len(grupo) > 1 and len(alturas) > 1 and bool(franjas) "
        "and numero == grupo[0]['numero']",
        'E20013: Las líneas alineadas con {tela_franjas.name} (familia Sheer: franjas) deben '
        'tener exactamente la misma altura.',
        'Persianas alineadas de la misma referencia, con una tela de la familia Sheer, con '
        'distinta altura. Sale una vez, en la primera de ellas.'),
    'V_BOLSILLO_TELA': (
        "linea.bolsillo_size and tela and not tela.permite_bolsillo",
        'E20035: La tela {tela.name} no permite bolsillo; quite el Tamaño del bolsillo o '
        'elija otra tela.',
        'Tamaño del bolsillo con una tela que no tiene marcado «Permite bolsillo» en '
        'Referencias.'),
    'V_CANAL_SIN_CONTROL': (
        "bool(canal_compartido) and not canal_compartido['canales_disponibles']",
        'E20019: Para dejar la persiana sin control debe existir otra persiana del mismo '
        'sistema en el pedido con un control multicanal asignado.',
        'Persiana con motor, «Sin control» y un canal: debe haber en el pedido otra persiana '
        'del mismo sistema con un control multicanal.'),
    'V_CANAL_FUERA_RANGO': (
        "bool(canal_compartido) and canal_compartido['canales_disponibles'] > 0 "
        "and canal_compartido['canal_numero'] > canal_compartido['canales_disponibles']",
        'E20020: El canal {canal_compartido[canal]} no existe en el control compartido (tiene '
        '{canal_compartido[canales_disponibles]} canales).',
        'Persiana con motor y «Sin control»: el canal elegido debe existir en el control '
        'multicanal del mismo sistema (Cantidad de canales del maestro).'),
    'V_CANAL_TOMADO': (
        "bool(canal_compartido) and canal_compartido['canales_disponibles'] > 0 "
        "and canal_compartido['tomado_por'] > 0",
        'E20021: El canal {canal_compartido[canal]} ya está tomado por la persiana '
        '{canal_compartido[tomado_por]}.',
        'Persiana con motor y «Sin control»: el canal elegido no puede estar en uso por otra '
        'persiana del mismo sistema.'),
    'V_CONTROL_REQUERIDO': (
        "bool(control_pedido) and not control_pedido['control']",
        'E20030: La persiana lleva motor: elija el control (o «Sin control» si usará un canal '
        'del control de otra persiana).',
        'Persiana con motor sin control elegido. No aplica con «Sin interruptor» ni mientras '
        'falte el Módulo de Control RF.'),
    'V_CANAL_REQUERIDO': (
        "bool(control_pedido) and control_pedido['control'] and control_pedido['pide_canal'] "
        "and not control_pedido['canal']",
        'E20032: Elija el canal del control para esta persiana.',
        'Con control multicanal o «Sin control» el canal es obligatorio; con monocanal no se '
        'pide.'),
    'V_CONTROL_PEDIDO': (
        "bool(control_pedido) and not control_pedido['hay_control'] "
        "and numero == control_pedido['primera']",
        'E20031: El pedido tiene persianas con motor pero ninguna lleva control: al menos una '
        'debe pedir el control.',
        'Pedido con persianas con motor y ninguna con un control real. Sale en la primera '
        'persiana con motor.'),
    'V_CONTROL_MOTOR': (
        "bool(controles_del_motor) and linea.control not in (False, '', '0', 'sin') "
        "and linea.control not in controles_del_motor['controles']",
        'E13095: El control seleccionado no es compatible con el motor '
        '«{controles_del_motor[motor]}».',
        'El control elegido debe estar entre los del motor: la columna «Motores (solo estos)» '
        'de la referencia de controles o, sin ella, el kit del motor.'),
    'V_DISENO_RESOLUCION': (
        "d = diseno_impresion\n"
        "baja = bool(d) and d['dpi'] < d['dpi_minimo']\n"
        "proporcion = bool(d) and not baja and d['tolerancia'] > 0 and "
        "abs(d['proporcion_imagen'] - d['proporcion_persiana']) / d['proporcion_persiana'] * 100 "
        "> d['tolerancia']\n"
        "motivo = ('la resolución a %.2f × %.2f m es de %.0f DPI (mínimo %.0f)' % (\n"
        "              ancho, alto, d['dpi'], d['dpi_minimo']) if baja\n"
        "          else 'la proporción de la imagen (%.2f) no coincide con la de la persiana "
        "(%.2f)' % (\n"
        "              d['proporcion_imagen'], d['proporcion_persiana']) if proporcion\n"
        "          else '')\n"
        "result = baja or proporcion",
        'E20043: El diseño {diseno_impresion[nombre]} no se puede imprimir a esta medida: '
        '{motivo}. Elija otro diseño o marque «Diseño propio» para que el área de diseño lo '
        'revise.',
        'Diseño del catálogo cuya imagen no alcanza la resolución mínima a esta medida, o cuya '
        'proporción no coincide con la de la persiana (criterios en Ajustes).'),
    'V_EXPRESS_CANTIDAD': (
        "pedido['express'] and pedido['unidades'] > pedido['express_maximo']",
        'E20041: Safra Express no se puede pedir en pedidos de más de '
        '{pedido[express_maximo]} unidades; el pedido tiene {pedido[unidades]}.',
        'Safra Express solo en pedidos de hasta el tope de unidades de Ajustes.'),
    'V_OPCION_AUTO': (
        "mensaje = ' '.join(['E20042: Con estas medidas %s debe ser «%s». %s' % (\n"
        "    o['campo'], o['opcion'], o['aviso']) for o in opcion_automatica])\n"
        "result = bool(opcion_automatica)",
        '{mensaje}',
        'Con estas medidas el campo debe llevar la opción que se elige sola (fórmula de la '
        'opción en el Catálogo de Campos, p. ej. riel o cenefa dividida).'),
    'V_OPCION_DEPENDENCIA': (
        "mensaje = ' '.join(['E20033: La opción «%s» de %s no aplica con lo elegido en %s.' % (\n"
        "    o['opcion'], o['campo'], o['padre']) for o in opciones_dependencia])\n"
        "result = bool(opciones_dependencia)",
        '{mensaje}',
        'Opción que depende de otro campo («Solo con el campo» en el Catálogo de Campos o en '
        'Campos por sistema) y lo elegido allí no es lo que pide.'),
    'V_OPCION_FORMULA': (
        "mensaje = ' '.join(['E20037: La opción «%s» de %s no aplica con estas medidas "
        "(alto %s m, ancho del rollo %s m).' % (\n"
        "    o['opcion'], o['campo'], alto, round(ancho_rollo, 3)) "
        "for o in opciones_formula])\n"
        "result = bool(opciones_formula)",
        '{mensaje}',
        'Opción con fórmula (Catálogo de Campos) que no aplica con estas medidas, p. ej. un '
        'dobladillo que no cabe en el rollo.'),
    'V_OPCION_TELA': (
        "mensaje = ' '.join(['E20039: La opción «%s» de %s no aplica con la tela %s.' % (\n"
        "    o['opcion'], o['campo'], o['telas']) for o in opciones_tela])\n"
        "result = bool(opciones_tela)",
        '{mensaje}',
        'Opción de Referencias con «Solo con estas telas» elegida con otra tela.'),
    'V_OPCION_TUBO': (
        "mensaje = ' '.join(['E20040: La opción «%s» de %s no se fabrica con el tubo %s.' % (\n"
        "    o['opcion'], o['campo'], o['tubo']) for o in opciones_tubo])\n"
        "result = bool(opciones_tubo)",
        '{mensaje}',
        'Opción cuyo producto tiene «Tubos» en el maestro y el tubo de la persiana no está '
        'entre ellos (p. ej. el cabezal cuadrado, solo R8 y R16).'),
    'V_PANEL_LAMAS': (
        "p = panel\n"
        "libre = bool(p) and p['libre'] and not (2 <= p['lamas'] <= p['telos_max'] "
        "and ancho <= p['ancho_max'] and p['telo_min_cm'] <= p['telo_cm'] <= p['telo_max_cm'])\n"
        "sin_combinacion = bool(p) and not p['libre'] and not p['combinaciones']\n"
        "mensaje = ('E20001: Con apertura %s, %d telos en %s m dan telos de %.2f cm; cada telo "
        "debe medir entre %.2f y %.2f cm (hasta %d telos y %s m de ancho).' % (\n"
        "               p['apertura_nombre'], p['lamas'], ancho, p['telo_cm'], p['telo_min_cm'],\n"
        "               p['telo_max_cm'], p['telos_max'], p['ancho_max']) if libre\n"
        "           else 'E20001: Con ancho %s m y traslape %s m no existe una configuración "
        "válida de %d telos (revise la tabla de configuraciones posibles).' % (\n"
        "               ancho, p['traslape'], p['lamas']) if sin_combinacion\n"
        "           else '')\n"
        "result = libre or sin_combinacion",
        '{mensaje}',
        'Panel Track: con Apertura Libre (o Doble función) cada telo debe quedar entre el '
        'mínimo y el máximo; con las demás aperturas, el ancho, el traslape y los telos deben '
        'tener una combinación en la tabla de combinaciones.'),
    'V_PANEL_APERTURA': (
        "p = panel\n"
        "combinaciones = ', '.join(p['combinaciones']) if p else ''\n"
        "result = bool(p) and not p['libre'] and bool(p['combinaciones']) and bool(p['apertura']) "
        "and p['apertura_codigo'] not in p['aperturas_validas']",
        'E20014: Con {total_lamas} telos y ancho {ancho} m la apertura seleccionada no se puede '
        'fabricar; las combinaciones posibles son: {combinaciones}.',
        'Panel Track: la apertura elegida debe estar entre las de la tabla de combinaciones '
        'para ese ancho y esos telos.'),
    'V_PLANO_SEGMENTOS': (
        "d = plano_segmentos\n"
        "errores = []\n"
        "if d and d['mezclados']:\n"
        "    errores.append('E20022: Todas las persianas de %s van en el mismo cabezal: deben "
        "tener el mismo Tipo de Plano y el mismo Segmento.' % d['nombre'])\n"
        "elif d and d['segmentos'] and not d['segmento']:\n"
        "    errores.append('E20022: Con Tipo de Plano %s falta elegir el Segmento de %s.' % (\n"
        "        d['plano'], d['nombre']))\n"
        "elif d and d['segmentos']:\n"
        "    if d['segmento'] not in d['segmentos']:\n"
        "        errores.append('E20022: El Plano %s tiene los segmentos %s; %s trae el segmento "
        "%s.' % (\n"
        "            d['plano'], ', '.join(d['segmentos']), d['nombre'], d['segmento']))\n"
        "    elif d['usado_por']:\n"
        "        errores.append('E20022: El segmento %s del Plano %s ya lo usa %s; %s debe ser "
        "otro segmento.' % (\n"
        "            d['segmento'], d['plano'], d['usado_por'], d['nombre']))\n"
        "    if d['faltan']:\n"
        "        errores.append('E20022: El Plano %s requiere en el pedido los segmentos %s (uno "
        "por secuencia o persiana); falta%s el %s.' % (\n"
        "            d['plano'], ', '.join(d['segmentos']), 'n' if len(d['faltan']) > 1 else '',\n"
        "            ', '.join(d['faltan'])))\n"
        "mensaje = ' '.join(errores)\n"
        "result = bool(errores)",
        '{mensaje}',
        'Tipo de Plano: las persianas de un mismo cabezal llevan el mismo plano y segmento, y '
        'el pedido debe traer cada segmento del plano (Segmentos del catálogo) una sola vez.'),
    'V_ROLLO_ALINEADO': (
        "bool(rollo) and alineado and rollo['alineadas'] > 1 "
        "and rollo['largo_alineadas'] > rollo['rollo_mas_largo'] "
        "and numero == rollo['primera_alineada']",
        'E20028: Las persianas alineadas de {rollo[tela]} necesitan {rollo[largo_alineadas]:.2f} '
        'm de un mismo rollo y el rollo más largo disponible tiene {rollo[rollo_mas_largo]:.2f} '
        'm; la planta revisará cómo alinearlas.',
        'Telas controladas por lotes: las persianas alineadas de una misma tela y color deben '
        'salir de un mismo rollo.'),
    'V_ROLLO_DISPONIBLE': (
        "mensaje = ('E20027: No hay un rollo de %s con %.2f m libres para esta persiana (el "
        "rollo más largo que queda tiene %.2f m); la planta revisará el corte.' % (\n"
        "               rollo['tela'], rollo['largo_sin_rollo'], rollo['libre_mas_largo'])\n"
        "           if rollo and rollo['hay_rollos']\n"
        "           else 'E20027: No hay rollos disponibles de %s; la planta revisará el corte.' "
        "% rollo['tela'] if rollo\n"
        "           else '')\n"
        "result = bool(rollo) and rollo['sin_rollo']",
        '{mensaje}',
        'Telas controladas por lotes: cada persiana necesita una pieza continua de un rollo; '
        'las piezas se reparten de la más larga a la más corta.'),
    'V_SECUENCIA_NOMBRE': (
        "linea.same_header and not (linea.sequence_name or '').strip()",
        'E20015: Con «Mismo cabezal o soporte intermedio» debe diligenciar el Nombre de la '
        'secuencia.',
        'Mismo cabezal sin Nombre de la secuencia.'),
    'V_SECUENCIA_MIN': (
        "linea.same_header and bool((linea.sequence_name or '').strip()) "
        "and len(secuencia_lineas) < 2",
        'E20023: La secuencia «{linea.sequence_name}» tiene una sola persiana; una secuencia '
        'necesita al menos dos (agregue otra con el mismo nombre o desmarque «Mismo cabezal»).',
        'Una secuencia (Mismo cabezal y el mismo nombre) es de dos o más persianas.'),
    'V_SECUENCIA_ALTO': (
        "mismas = [l for l in secuencia_lineas if tela and l['tela'] == tela]\n"
        "altos = set([round(l['alto'], 3) for l in mismas])\n"
        "result = len(mismas) > 1 and len(altos) > 1 and numero == mismas[0]['numero']",
        'E20024: En la secuencia «{linea.sequence_name}» las persianas de la referencia {tela.name} '
        'deben tener el mismo alto.',
        'Dentro de una secuencia, las persianas de la misma referencia de tela llevan el mismo '
        'alto (el cabezal es uno solo).'),
    'V_SECUENCIA_PENDIENTE': (
        "incompletas = [l['numero'] for l in secuencia_lineas\n"
        "               if not (l['soporte_izq'] and l['soporte_der'])]\n"
        "result = len(secuencia_lineas) > 1 and bool(incompletas) and numero == incompletas[0]",
        'E20016: Las persianas con «Mismo cabezal» aún no tienen configurada la secuencia '
        'completa (botón Configurar Secuencia).',
        'Todas las persianas de la secuencia deben tener sus dos soportes (Configurar '
        'Secuencia).'),
    'V_SECUENCIA': (
        "# Soportes de la secuencia (configurador): MANDO, MOTOR, DEP, INDEP, TERMINAL.\n"
        "traccion = ('MANDO', 'MOTOR')\n"
        "conectores = ('DEP', 'INDEP')\n"
        "sops = [(l['soporte_izq'], l['soporte_der']) for l in secuencia_lineas]\n"
        "nums = [l['numero'] for l in secuencia_lineas]\n"
        "completa = len(sops) > 1 and all([a and b for a, b in sops])\n"
        "i = nums.index(numero) if completa else -1\n"
        "errores = []\n"
        "if i == 0 and (sops[0][0] in conectores or sops[-1][1] in conectores):\n"
        "    errores.append('La secuencia no puede iniciar ni terminar con un soporte "
        "dependiente/independiente.')\n"
        "if 0 <= i < len(sops) - 1:\n"
        "    der, izq = sops[i][1], sops[i + 1][0]\n"
        "    if (der in conectores or izq in conectores) and der != izq:\n"
        "        errores.append('Los soportes que se enfrentan entre las persianas %d y %d deben "
        "coincidir.' % (nums[i], nums[i + 1]))\n"
        "    if der in traccion and izq in traccion:\n"
        "        errores.append('No puede haber dos fuentes de tracción (mando/motor) "
        "enfrentadas entre las persianas %d y %d.' % (nums[i], nums[i + 1]))\n"
        "if i >= 0 and sops[i][0] in traccion and sops[i][1] in traccion:\n"
        "    errores.append('La persiana no puede tener dos fuentes de tracción (mando/motor) en "
        "sus dos soportes.')\n"
        "# Tramo unido por soportes dependientes que empieza en esta persiana: un solo\n"
        "# mando o motor entre todas.\n"
        "if i >= 0 and (i == 0 or not (sops[i - 1][1] == 'DEP' and sops[i][0] == 'DEP')):\n"
        "    j = i\n"
        "    while j < len(sops) - 1 and sops[j][1] == 'DEP' and sops[j + 1][0] == 'DEP':\n"
        "        j += 1\n"
        "    total = len([s for a, b in sops[i:j + 1] for s in (a, b) if s in traccion])\n"
        "    nombres = ', '.join(['persiana %d' % n for n in nums[i:j + 1]])\n"
        "    if total > 1:\n"
        "        errores.append('Conflicto de tracción: %s quedarían unidas por soportes "
        "dependientes y no pueden tener más de un mando/motor entre todas.' % nombres)\n"
        "    elif total == 0:\n"
        "        errores.append('Falta una fuente de tracción: %s quedarían sin mando ni motor.' "
        "% nombres)\n"
        "mensaje = ' '.join(errores)\n"
        "result = bool(errores)",
        '{mensaje}',
        'Reglas del configurador de secuencia: no empieza ni termina en soporte dependiente o '
        'independiente, los soportes enfrentados coinciden, una sola fuente de tracción por '
        'persiana y por tramo unido con soportes dependientes, y cada tramo tiene mando o '
        'motor.'),
    'V_SEGMENTOS_CORTINA': (
        "r = riel_curvo\n"
        "incompleto = bool(r) and not all(r['partes'])\n"
        "no_suma = bool(r) and not incompleto and len(r['partes']) > 1 and ancho > 0 "
        "and abs(sum(r['partes']) - ancho) > 0.005\n"
        "mensaje = ('E20036: Complete los segmentos del Riel curvo (%s).' % r['plano'] if incompleto\n"
        "           else 'E20036: Los segmentos del Riel curvo (%s) suman %s m y el ancho es %s "
        "m: deben sumar el ancho total.' % (\n"
        "               r['plano'], r['suma'], ancho) if no_suma\n"
        "           else '')\n"
        "result = incompleto or no_suma",
        '{mensaje}',
        'Cortinas con Riel curvo: todos los segmentos del plano digitados y que sumen el '
        'ancho.'),
    'V_TELO_FIJO': (
        "'posicion_telo' in campos and total_lamas in (7, 12) and not atributos.get('posicion_telo')",
        'E20034: Con {total_lamas} telos debe indicar la Posición Telo Fijo.',
        'Panel con 7 o 12 telos: la Posición Telo Fijo es obligatoria (cambia el alto de '
        'corte).'),
}
