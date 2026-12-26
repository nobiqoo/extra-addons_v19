# -*- coding: utf-8 -*-
"""Utilidades comunes del motor de fórmulas."""
import ast
import difflib
import re
import unicodedata

from odoo.tools.safe_eval import test_python_expr


class ErrorFormula(Exception):
    """Error de una fórmula con un mensaje para ingeniería (se muestra tal cual)."""


def normalizar(texto):
    """Texto sin tildes, en minúscula y con un solo espacio: así «Café», «cafe» y
    «CAFÉ » son el mismo valor al buscar en grupos, tablas y columnas del Excel."""
    texto = unicodedata.normalize('NFKD', str(texto if texto is not None else '')).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', texto).strip().lower()


def error_sintaxis(codigo):
    """Mensaje si la fórmula no se puede leer; False si está bien. Una línea es una
    expresión; varias líneas son un bloque que asigna `result`. El mensaje explica en
    palabras el error más común que coincide y deja el detalle técnico al final."""
    codigo = (codigo or '').strip()
    if not codigo:
        return False
    error = test_python_expr(codigo, mode='eval')
    if error and '\n' in codigo:
        error = test_python_expr(codigo, mode='exec')
    if not error:
        return False
    detalle = error.split('\n')[0].replace('SyntaxError : ', '')
    explicacion = explicar_sintaxis(codigo)
    return '%s\n(Detalle: %s)' % (explicacion, detalle) if explicacion else error


# Palabras en español que la gente escribe en lugar de las del lenguaje.
PALABRAS_ES = {'y': 'and', 'o': 'or', 'no': 'not', 'si': 'if', 'sino': 'else', 'entonces': '… if … else …',
               'es': '==', 'igual': '==', 'verdadero': 'True', 'falso': 'False'}


def sin_textos(codigo):
    """El código con los textos entre comillas vaciados, para buscar errores sin
    confundirse con lo que va dentro de las comillas."""
    return re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", "''", codigo or '')


def explicar_sintaxis(codigo):
    """Causa probable, en palabras, de que una fórmula no se pueda leer."""
    codigo = codigo or ''
    if re.search('[‘’“”´`]', codigo):
        return "Use comillas rectas ' (las comillas curvas ‘ ’ “ ” o el acento ´ que pone Word o el celular no sirven)."
    if codigo.count("'") % 2 or codigo.count('"') % 2:
        return "Falta cerrar una comilla: los textos van entre comillas al inicio y al final, p. ej. 'Cuadrado'."
    limpio = sin_textos(codigo)
    abiertos = limpio.count('(') - limpio.count(')')
    if abiertos > 0:
        return 'Falta cerrar %s paréntesis: cada ( necesita su ).' % abiertos
    if abiertos < 0:
        return 'Sobra %s paréntesis de cierre ).' % -abiertos
    for palabra in re.findall(r'[A-Za-zÁÉÍÓÚáéíóúñÑ]+', limpio):
        clave = normalizar(palabra)
        if clave in PALABRAS_ES and palabra == palabra.lower():
            return ('«%s» se escribe %s. Las palabras de la fórmula van en inglés: y → and, o → or, no → not, '
                    '«si … entonces … si no …» → «valor_si if condición else valor_si_no».') % (
                palabra, PALABRAS_ES[clave])
    if '<>' in limpio:
        return 'Para «distinto de» se usa != (p. ej. tubo != \'R8\').'
    if re.search(r'(?<![=!<>])=(?!=)', limpio) and 'result' not in limpio:
        return "Para comparar se usan dos signos igual ==, p. ej. perfil == 'Cuadrado'."
    if re.search(r'[-+*/]\s*$', limpio.strip()) or re.search(r'^\s*[*/]', limpio):
        return 'La fórmula empieza o termina en un signo (+ - * /): falta el número o la variable.'
    if re.search(r'\d,\d', limpio):
        return 'Los decimales se escriben con punto: 0.03 y no 0,03.'
    return ('Revise que entre cada número o variable haya un signo (+ - * / == > <), que las palabras sean '
            'and, or, not, if, else, in, y que los decimales lleven punto.')


def nombres_usados(codigo):
    """Nombres (variables y funciones) que usa una fórmula; vacío si no se lee."""
    codigo = (codigo or '').strip()
    if not codigo:
        return []
    try:
        arbol = ast.parse(codigo, mode='eval')
    except SyntaxError:
        try:
            arbol = ast.parse(codigo, mode='exec')
        except SyntaxError:
            return []
    vistos = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Name) and nodo.id not in vistos:
            vistos.append(nodo.id)
    return vistos


def explicar_error(codigo, error, nombres=()):
    """Error al calcular una fórmula, en palabras y con lo que hay que cambiar.
    `nombres`: las variables que existen, para sugerir la más parecida."""
    nombres = [n for n in nombres if not n.startswith('_')]
    if isinstance(error, NameError):
        nombre = str(error).split("'")[1] if "'" in str(error) else str(error)
        if normalizar(nombre) in PALABRAS_ES and nombre == nombre.lower():
            return '«%s» se escribe %s (las palabras de la fórmula van en inglés).' % (
                nombre, PALABRAS_ES[normalizar(nombre)])
        if nombre.lower() in nombres:
            return 'La variable se escribe en minúscula: %s (no %s).' % (nombre.lower(), nombre)
        if nombre[:1].isupper() or re.search(r'\d', nombre):
            return ("«%s» no es una variable. Si es un valor de texto, va entre comillas: '%s'." % (nombre, nombre))
        parecidos = difflib.get_close_matches(nombre.lower(), nombres, n=1, cutoff=0.6)
        if parecidos:
            return 'No existe la variable «%s». ¿Quiso decir «%s»?' % (nombre, parecidos[0])
        return 'No existe la variable «%s». Las que se pueden usar están en «Cómo escribir las fórmulas».' % nombre
    if isinstance(error, TypeError):
        texto = str(error)
        if 'str' in texto and ('int' in texto or 'float' in texto):
            return ('Se mezcla un texto con un número. Los números van sin comillas (ancho > 2.5) y los textos con '
                    "comillas (tubo == 'R16'). Revise que la variable sea del tipo que cree: tubo es texto, ancho "
                    'es número.')
        if 'NoneType' in texto or 'bool' in texto:
            return ('Una variable está vacía o es Verdadero/Falso y se usó como número o texto (%s).' % texto)
        if 'not callable' in texto:
            return 'Falta un signo antes de un paréntesis, p. ej. 2(ancho) se escribe 2 * (ancho).'
        return 'Tipo de dato equivocado: %s.' % texto
    if isinstance(error, KeyError):
        return ('El valor %s no está en la lista entre llaves { } de la fórmula. Agréguelo, o use '
                '{…}.get(valor, valor_por_defecto) para los que no estén.' % error)
    if isinstance(error, ZeroDivisionError):
        return 'División por cero: el divisor dio 0 con estos datos.'
    if isinstance(error, AttributeError):
        return 'Se usó un dato que esa variable no tiene (%s).' % error
    return str(error)


def explicar_no_numero(valor):
    """Por qué una cantidad o medida no dio un número."""
    if isinstance(valor, bool):
        return ('dio %s (verdadero/falso): parece una condición. Las condiciones van en «Aplica si»; aquí va '
                'el número.' % ('Verdadero' if valor else 'Falso'))
    if isinstance(valor, tuple):
        return ('dio varios valores %r. Si quería un decimal, se escribe con punto: 2.5 y no 2,5.' % (valor,))
    if isinstance(valor, str):
        return "dio el texto %r. Los números van sin comillas: 2.5 y no '2.5'." % valor
    if valor is None:
        return 'no dio nada: si es un bloque de varias líneas, la última debe ser result = …'
    return 'debe dar un número y dio %r' % (valor,)
