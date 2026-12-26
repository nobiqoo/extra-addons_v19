# -*- coding: utf-8 -*-
"""Ayudas de la plantilla de fórmulas de LdM: hoja «Instrucciones», una nota en el
título de cada columna y listas desplegables. Solo usa openpyxl, para poder aplicarla
también a un archivo fuera de Odoo."""
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

SI_NO = ['Sí', 'No']
ETAPAS = ['Corte de tela', 'Corte de perfilería', 'Costura / termosellado', 'Ensamble', 'Calidad', 'Empaque']
TIPOS_PIEZA = ['Tela', 'Cenefa en tela', 'Tubo', 'Perfil / riel', 'Mecanismo', 'Soporte', 'Terminal', 'Cabezal',
               'Motor', 'Kit / accesorio']
ALCANCE_FORMULA = ['Global', 'Específica · reemplaza', 'Específica · adiciona', 'Global con excepción']
ALCANCE_VARIABLE = ['Global', 'Específica (reemplaza)']
TIPO_PRODUCTO = ['Fijo', 'Grupo por atributo', 'Elegido en el portal', 'Fórmula de producto',
                 'Validación (sin componente)']
REDONDEO = ['Ninguno', 'Hacia arriba', 'Par superior', '2 decimales', '3 decimales']

# Por hoja: (para qué sirve, {columna: (qué va, ejemplo)}, {columna: opciones de la lista})
AYUDA = {
    'Campos': (
        'Los campos generales: los grupos de la lista de materiales (Tela, Tubo, Perfil, Mecanismo, Empaque…). '
        'Cada fórmula pertenece a un campo, y en la hoja Sistemas se marca qué campos lleva cada sistema. '
        'Odoo no trae campos al instalar: se cargan con esta hoja.',
        {
            'Código': ('Código único, en mayúsculas y sin espacios. Es el que se escribe en la columna Campo de la '
                       'hoja Fórmulas y el título de su columna en la hoja Sistemas.', 'TUBO'),
            'Nombre': ('Nombre que se ve en Odoo y en la orden de corte.', 'Tubo'),
            'Qué agrupa': ('Texto informativo: qué productos entran en este campo.', 'R8, R16, R24, 2 1/2, 3'),
            'Unidad típica': ('Texto informativo.', 'Metro'),
            'Secuencia': ('Orden en que se calculan y se muestran los campos (menor primero).', '20'),
            'Etapa': ('Operación de la orden de fabricación en la que queda la pieza.', 'Corte de perfilería'),
            'Tipo de pieza': ('Tipo de pieza en la orden de fabricación. Da el prefijo del código de corte: '
                              'TE tela, TU tubo, PE perfil, ME mecanismo, SO soporte, KI kit…', 'Tubo'),
            'Orden de corte': ('Sí si sus piezas salen en el PDF de la orden de corte.', 'Sí'),
            'Ubicación de origen': ('Bodega de la que salen sus insumos en la orden de fabricación: código de bodega '
                                    'SAP / KISS o nombre de la ubicación en Odoo. Vacía en los campos de accesorios: '
                                    'salen de la ubicación del sistema (hoja Sistemas).', '10013-8'),
            'Activo': ('No para dejar de usarlo sin borrarlo. Vacío es Sí.', 'Sí'),
        },
        {'Etapa': ETAPAS, 'Tipo de pieza': TIPOS_PIEZA, 'Orden de corte': SI_NO, 'Activo': SI_NO},
    ),
    'Grupos': (
        'Qué producto corresponde a cada valor elegido en el portal (normalmente el color coordinado). '
        'Una fila por valor. La fórmula grupo(\'Perfil cuadrado\', color) toma de aquí el producto del color '
        'elegido. Si falta un valor, la orden de fabricación queda en revisión.',
        {
            'Grupo': ('Nombre del grupo: el mismo que se escribe en grupo(\'…\') en las fórmulas.', 'Perfil cuadrado'),
            'Atributo': ('Qué valor elige el producto. Informativo: sale en los mensajes de error.', 'Color coordinado'),
            'Valor': ('El valor que llega del portal, tal como lo usa la fórmula.', 'Gris'),
            'Código de producto': ('Referencia interna del producto en Odoo.', 'I100001896'),
        },
        {},
    ),
    'Tablas': (
        'Valores por rangos de medidas, para consumos que no salen de una fórmula sino de una tabla de la ficha '
        '(por ejemplo, metros de cadena según el alto). Una fila por rango. En la fórmula, '
        'tabla(\'Cadena por alto\', alto=alto) devuelve el Valor de la fila cuyo rango contiene esa medida; '
        'con ancho=ancho también filtra por ancho. Si una tabla se carga, sus rangos se reemplazan completos por '
        'los del archivo. La plantilla piloto no usa tablas: por eso la hoja viene vacía.',
        {
            'Tabla': ('Nombre de la tabla: el mismo que se escribe en tabla(\'…\').', 'Cadena por alto'),
            'Alto desde': ('Inicio del rango de alto, en metros. Vacío: desde 0.', '1,51'),
            'Alto hasta': ('Fin del rango de alto, en metros (incluido). Vacío: sin tope.', '2,5'),
            'Ancho desde': ('Inicio del rango de ancho, en metros. Vacío si la tabla no depende del ancho.', ''),
            'Ancho hasta': ('Fin del rango de ancho, en metros (incluido). Vacío: sin tope.', ''),
            'Valor': ('Número que devuelve la tabla para ese rango.', '3,5'),
        },
        {},
    ),
    'Sistemas': (
        'Qué campos generales lleva cada sistema. El sistema ya debe existir en Cotizador Safra › Sistemas: '
        'esta hoja no lo crea. Hay una columna por cada código de la hoja Campos; si se crea un campo nuevo, '
        'agregue aquí su columna con el mismo código.',
        {
            'Código sistema': ('Código del sistema en el cotizador.', '01'),
            'Nombre': ('Informativo.', 'ENROLLABLE'),
            'Producto fabricado': ('Informativo: referencia del producto terminado. Si no coincide con el del '
                                   'cotizador, la carga avisa y no lo cambia.', 'P200001313'),
            'Ficha de origen': ('Hoja de la ficha técnica de la que salió el sistema.', 'ENROLLABLE VF'),
            'Ubicación accesorios': ('Bodega de la que salen los insumos de los campos sin «Ubicación de origen» '
                                     '(accesorios). Código de bodega SAP / KISS o nombre de la ubicación en Odoo. '
                                     'Vacía: la de la orden de fabricación.', '10013-4'),
            'Ubicación motorizada': ('Lo mismo cuando la persiana lleva motor. Vacía: la de accesorios.', '10013-15'),
        },
        {},
    ),
    'Valores de prueba': (
        'Casos de prueba de cada sistema con el resultado esperado. Una fila por producto esperado: las filas '
        'con el mismo Sistema y Caso forman un caso. Al cargar, lo esperado del caso se reemplaza completo. '
        'Odoo compara cada fórmula con estos casos al cargarla y en «Probar fórmulas».',
        {
            'Sistema': ('Código del sistema.', '01'),
            'Caso': ('Nombre del caso; único por sistema.', 'Documento 2,50 x 2,00 Blanco cuadrado'),
            'Ancho': ('Ancho de la persiana, en metros.', '2,5'),
            'Alto': ('Alto de la persiana, en metros.', '2'),
            'Cantidad': ('Número de persianas. Vacío: 1.', '1'),
            'Tela': ('Referencia interna de la tela. Debe estar en Cotizador Safra › Referencias / Telas.',
                     'I100000001'),
            'Tela 2': ('Segunda tela (2 en 1). Vacío si no aplica.', ''),
            'Atributos': ('Opciones del portal: código del campo del cotizador = valor, separadas por «;».',
                          'coordinado=blanco; perfil=I100001852; has_motor=No'),
            'Producto esperado': ('Referencia interna del producto que debe salir.', 'I100000424'),
            'Cantidad esperada': ('Cantidad por persiana, en la unidad de la fórmula.', '2,475'),
            'Ancho corte esperado': ('Ancho de corte en metros. Vacío si no aplica.', '2,475'),
            'Alto corte esperado': ('Alto de corte en metros. Vacío si no aplica.', '2,2'),
        },
        {},
    ),
    'Variables': (
        'Valores intermedios que usan las fórmulas (por ejemplo, qué tubo lleva según el ancho). Se calculan '
        'antes que las fórmulas, en orden de Secuencia; una variable puede usar las de secuencia menor.',
        {
            'Código': ('Nombre con el que se usa en las fórmulas: minúsculas, sin espacios ni tildes.', 'desc_tubo'),
            'Nombre': ('Descripción.', 'Descuento del tubo'),
            'Alcance': ('Global: para todos los sistemas. Específica (reemplaza): para los sistemas de la columna '
                        'Sistemas, en lugar de la global con el mismo código.', 'Global'),
            'Sistemas': ('Códigos de sistema separados por coma. Solo con alcance Específica.', '02'),
            'Secuencia': ('Orden de cálculo (menor primero).', '20'),
            'Fórmula': ('Expresión que da el valor.', "{'R8': 0.025, 'R16': 0.025, 'R24': 0.03}[tubo]"),
            'Activa': ('No para dejar de usarla sin borrarla. Vacío es Sí.', 'Sí'),
        },
        {'Alcance': ALCANCE_VARIABLE, 'Activa': SI_NO},
    ),
    'Fórmulas': (
        'Una fila por fórmula. Cada fórmula da un componente de un campo general: qué producto y cuánto por '
        'persiana, con sus cortes. El Código junto con Vigente desde identifican la fila: con otra fecha en '
        'Vigente desde se crea otra versión de la fórmula.',
        {
            'Código': ('Código de la fórmula.', 'F-TUBO-01'),
            'Campo': ('Código del campo general (hoja Campos).', 'TUBO'),
            'Nombre': ('Descripción.', 'Tubo según ancho'),
            'Alcance': ('Global: todos los sistemas que usan el campo. Específica · reemplaza: para los sistemas '
                        'de la columna Sistemas, en lugar de las globales del campo. Específica · adiciona: se '
                        'suma a las globales (p. ej. la segunda tela del 2 en 1). Global con excepción: todos '
                        'menos los de la columna Sistemas.', 'Global'),
            'Sistemas': ('Códigos de sistema separados por coma. Vacío con alcance Global.', '32'),
            'Secuencia': ('Orden dentro del campo (menor primero).', '10'),
            'Aplica si': ('Condición: si da falso, la fórmula no entra. Vacía: siempre.',
                          "not (motorizado and tubo in ('R8', 'R16'))"),
            'Tipo de producto': ('Cómo se elige el producto: Fijo, Grupo por atributo, Elegido en el portal, '
                                 'Fórmula de producto o Validación (sin componente).', 'Grupo por atributo'),
            'Producto o fórmula de producto': (
                'Fijo: la referencia del producto. Grupo: grupo(\'Tubo\', tubo). Portal: portal(\'tela\'). '
                'Fórmula: una expresión que combine las anteriores. Validación: el mensaje que se muestra '
                'cuando «Aplica si» da verdadero (la persiana queda en revisión).', "grupo('Tubo', tubo)"),
            'Producto representativo': ('El producto que va en la LdM estándar cuando el producto depende de la '
                                        'persiana. Vacío con tipo Fijo. Vacío en los demás: el que da el primer caso de prueba del sistema en '
                                        'que la fórmula aplica.', 'I100000423'),
            'Fórmula de cantidad': ('Cantidad por persiana. Vacía: 1.', 'ancho - desc_tubo'),
            'Unidad': ('Unidad de la cantidad. Vacía: la del producto.', 'm'),
            'Redondeo': ('Ninguno, Hacia arriba, Par superior o «N decimales» (por ejemplo 3 decimales).',
                         '3 decimales'),
            'Cortes': ('Número de cortes (expresión). Vacío si no va a corte.', '1'),
            'Ancho de corte': ('Ancho de corte en metros (expresión).', 'ancho - desc_tela'),
            'Alto de corte': ('Alto de corte en metros (expresión).', 'alto + alto_adic'),
            'Ancho estampado': ('Ancho del estampado en metros, para telas estampadas.', ''),
            'Alto estampado': ('Alto del estampado en metros, para telas estampadas.', ''),
            'Nota de planta': ('Texto que sale en la orden de corte.', 'Con su coordinado'),
            'Ubicación de origen': ('Solo si este insumo sale de otra bodega que la de su campo general. Vacía: la '
                                    'del campo o la del sistema.', ''),
            'Vigente desde': ('Fecha AAAA-MM-DD. Vacía: sin inicio.', '2026-12-01'),
            'Vigente hasta': ('Fecha AAAA-MM-DD. Vacía: sin fin.', ''),
            'Ficha de origen': ('Celdas de la ficha técnica de las que salió.', 'ENROLLABLE VF E72:E77'),
            'Activa': ('No para dejar de usarla sin borrarla. Vacío es Sí.', 'Sí'),
        },
        {'Alcance': ALCANCE_FORMULA, 'Tipo de producto': TIPO_PRODUCTO, 'Redondeo': REDONDEO, 'Activa': SI_NO},
    ),
}

GENERAL = [
    'Cómo se carga: Manufactura › Configuración › Fórmulas de LdM Safra › Importar / exportar desde Excel › '
    'Sube tu archivo › Simular (no guarda nada y muestra las filas aceptadas, las rechazadas con su motivo y los '
    'avisos) › Confirmar carga.',
    'Para cambiar lo que ya está en Odoo, descargue el archivo con «Exportar catálogo» en esa misma pantalla, '
    'edítelo y vuelva a cargarlo.',
    'La fila 1 de cada hoja son los títulos: no los cambie. Pase el cursor sobre cada título para ver qué va en '
    'la columna.',
    'Cada fila lleva su código: si ya existe en Odoo, la fila lo actualiza; si no, lo crea. Las hojas que no estén '
    'en el archivo no se tocan, así que se puede cargar un archivo con una sola hoja.',
    'Números con coma o punto decimal. Sí / No en las casillas. Fechas AAAA-MM-DD.',
    'Esta hoja (Instrucciones) y la hoja Pendientes Safra no se cargan.',
]

FORMULAS_TXT = [
    ('Variables de la persiana', 'ancho, alto, cantidad · color (color coordinado) · perfil, perfil_2 · cabezal · '
     'motorizado · accionamiento · extra_cadena, riel_dividido · lado_mando, enrolle · adc, adc_2 · ancho_rollo · '
     'y las de la hoja Variables'),
    ('Funciones', "grupo('Grupo', valor) · portal('campo del cotizador') · eti('campo') o eti('campo', 'Etiqueta') · "
     "producto('referencia') · "
     "tabla('Tabla', alto=alto, ancho=ancho) · ceil, floor, round, min, max, abs · par_superior"),
    ('Operadores', "+ - * / · == != < <= > >= · and, or, not · in ('R8', 'R16') · valor_si if condición else otro"),
    ('Más detalle', 'Manufactura › Configuración › Fórmulas de LdM Safra › Fórmulas › una fórmula › pestaña '
     '«Cómo escribir las fórmulas».'),
]

_TITULO = Font(bold=True, size=13)
_NEGRITA = Font(bold=True)
_FONDO = PatternFill('solid', fgColor='DDEBF7')
_AJUSTE = Alignment(wrap_text=True, vertical='top')


def _encabezados(ws):
    return [c.value for c in ws[1] if c.value]


def _ayuda_columna(hoja, titulo, codigos_campos):
    columnas = AYUDA[hoja][1]
    if titulo in columnas:
        return columnas[titulo]
    if hoja == 'Sistemas' and str(titulo).upper() in codigos_campos:
        return ('Sí si el sistema lleva el campo %s; vacío o No si no lo lleva.' % titulo, 'Sí')
    return None


def _notas_y_listas(ws, hoja, codigos_campos):
    titulos = _encabezados(ws)
    listas = AYUDA[hoja][2]
    for i, titulo in enumerate(titulos, start=1):
        ayuda = _ayuda_columna(hoja, titulo, codigos_campos)
        if not ayuda:
            continue
        que, ejemplo = ayuda
        texto = que + ('\nEjemplo: %s' % ejemplo if ejemplo else '')
        nota = Comment(texto, 'Safra')
        nota.width, nota.height = 320, 40 + 18 * (len(texto) // 45 + 1)
        ws.cell(row=1, column=i).comment = nota
        opciones = listas.get(titulo) or (SI_NO if hoja == 'Sistemas' and str(titulo).upper() in codigos_campos
                                          else None)
        if opciones:
            letra = get_column_letter(i)
            dv = DataValidation(type='list', formula1='"%s"' % ','.join(opciones), allow_blank=True)
            # Redondeo admite «N decimales» con cualquier N: la lista sugiere, no obliga.
            dv.showErrorMessage = titulo != 'Redondeo'
            dv.error = 'Elija un valor de la lista.'
            ws.add_data_validation(dv)
            dv.add('%s2:%s1000' % (letra, letra))


def _hoja_instrucciones(libro, codigos_campos):
    if 'Instrucciones' in libro.sheetnames:
        del libro['Instrucciones']
    ws = libro.create_sheet('Instrucciones', 0)
    ws.column_dimensions['A'].width = 26
    ws.column_dimensions['B'].width = 90
    ws.column_dimensions['C'].width = 42
    ws.append(['Plantilla de fórmulas de LdM Safra'])
    ws['A1'].font = _TITULO
    for texto in GENERAL:
        ws.append(['', texto])
    ws.append([])
    ws.append(['En las fórmulas'])
    ws.cell(row=ws.max_row, column=1).font = _TITULO
    for titulo, texto in FORMULAS_TXT:
        ws.append([titulo, texto])
        ws.cell(row=ws.max_row, column=1).font = _NEGRITA
    for hoja, (para_que, columnas, _listas) in AYUDA.items():
        if hoja not in libro.sheetnames:
            continue
        ws.append([])
        ws.append([hoja])
        ws.cell(row=ws.max_row, column=1).font = _TITULO
        ws.append(['', para_que])
        ws.append(['Columna', 'Qué va', 'Ejemplo'])
        for celda in ws[ws.max_row]:
            celda.font, celda.fill = _NEGRITA, _FONDO
        for titulo in _encabezados(libro[hoja]):
            ayuda = _ayuda_columna(hoja, titulo, codigos_campos)
            if ayuda:
                ws.append([titulo, ayuda[0], ayuda[1]])
    for fila in ws.iter_rows():
        for celda in fila:
            celda.alignment = _AJUSTE
    ws.sheet_view.showGridLines = False


def agregar_ayudas(libro, codigos_campos):
    """Agrega la hoja Instrucciones, las notas de cada título y las listas desplegables."""
    codigos = {str(c).upper() for c in codigos_campos}
    for hoja in AYUDA:
        if hoja in libro.sheetnames:
            _notas_y_listas(libro[hoja], hoja, codigos)
    _hoja_instrucciones(libro, codigos)
    libro.active = 0
