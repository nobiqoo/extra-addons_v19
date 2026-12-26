"""Catálogo de tipografías y variantes de estilo de los diseños base.

Las variantes cambian la forma de la propuesta (portada, tarjetas, encabezado, títulos, tablas y esquinas), no solo
los colores. La IA las elige al analizar un diseño de referencia y cada oferta las puede ajustar en /meta/estilo.
"""
import base64

from odoo.tools import file_open

_ODOO = "web/static/fonts/"
_OWN = "odone_ai_offer/static/fonts/"


def _own(slug, weights):
    return {w: "%s%s/%s-%d.ttf" % (_OWN, slug, slug, w) for w in weights}


def _odoo(pattern, names):
    return {w: _ODOO + pattern % n for w, n in names.items()}


_STD = {300: "Light", 400: "Regular", 600: "SemiBold", 700: "Bold"}
FONTS = {
    # sans serif
    "Raleway": _odoo("google/Raleway/Raleway-%s.ttf", _STD),
    "Montserrat": _odoo("google/Montserrat/Montserrat-%s.ttf", _STD),
    "Roboto": _odoo("google/Roboto/Roboto-%s.ttf", {300: "Light", 400: "Regular", 600: "Medium", 700: "Bold"}),
    "Open Sans": _odoo("google/Open_Sans/Open_Sans-%s.ttf", _STD),
    "Oswald": _odoo("google/Oswald/Oswald-%s.ttf", _STD),
    "Lato": _odoo("lato/Lato-%s-webfont.ttf", {300: "Lig", 400: "Reg", 700: "Bol"}),
    "Inter": _own("inter", (300, 400, 600, 700)),
    "Poppins": _own("poppins", (300, 400, 600, 700)),
    "Nunito Sans": _own("nunito-sans", (300, 400, 600, 700)),
    "Work Sans": _own("work-sans", (300, 400, 600, 700)),
    "DM Sans": _own("dm-sans", (300, 400, 600, 700)),
    "Source Sans 3": _own("source-sans-3", (300, 400, 600, 700)),
    "Barlow": _own("barlow", (300, 400, 600, 700)),
    "Manrope": _own("manrope", (300, 400, 600, 700)),
    "Libre Franklin": _own("libre-franklin", (300, 400, 600, 700)),
    # serif (para títulos o diseños editoriales)
    "Playfair Display": _own("playfair-display", (400, 600, 700)),
    "Merriweather": _own("merriweather", (300, 400, 700)),
    "Lora": _own("lora", (400, 600, 700)),
}
SERIF = {"Playfair Display", "Merriweather", "Lora"}
FONT_SELECTION = [(name, name + (" (serif)" if name in SERIF else "")) for name in FONTS]

STYLE_OPTIONS = {
    "portada": [("banda", "Imagen arriba y ficha abajo"), ("imagen", "Imagen a página completa con el título encima"),
                ("dividida", "Dividida: imagen a un lado, título y ficha al otro"),
                ("minimal", "Minimalista: fondo blanco, título grande y línea de color")],
    "tarjetas": [("linea", "Fondo suave con línea de color arriba"), ("solida", "Sólidas de color"),
                 ("contorno", "Solo contorno"), ("sombra", "Blancas con sombra suave")],
    "encabezado": [("linea", "Línea de color arriba"), ("banda", "Banda de color con logo"), ("minimo", "Solo texto")],
    "titulos": [("barra", "Título con barra de color"), ("numero", "Número de sección grande"),
                ("simple", "Título simple")],
    "tablas": [("oscuro", "Encabezado de color"), ("claro", "Encabezado claro con línea")],
    "esquinas": [("suave", "Suaves"), ("recto", "Rectas"), ("redondo", "Redondeadas")],
}
STYLE_DEFAULTS = {"portada": "banda", "tarjetas": "linea", "encabezado": "linea", "titulos": "barra",
                  "tablas": "oscuro", "esquinas": "suave"}
RADIUS = {"recto": (0, 0), "suave": (8, 6), "redondo": (16, 12)}

STYLE_DOC = "\n".join("- %s: %s" % (key, " | ".join("%s (%s)" % (k, v) for k, v in opts))
                      for key, opts in STYLE_OPTIONS.items())

_FACE_CACHE = {}


def clean_style(*layers):
    """Combina estilos (diseño y luego la oferta), dejando solo valores válidos."""
    style = dict(STYLE_DEFAULTS)
    for layer in layers:
        for key, val in (layer or {}).items():
            if key in STYLE_OPTIONS and val in dict(STYLE_OPTIONS[key]):
                style[key] = val
    return style


def font_face(family, alias):
    """@font-face con la tipografía incrustada en base64 (wkhtmltopdf no tiene las fuentes del sistema).
    Los pesos que la familia no trae se apuntan al más cercano."""
    key = (family, alias)
    if key in _FACE_CACHE:
        return _FACE_CACHE[key]
    files = FONTS.get(family) or FONTS["Raleway"]
    css = []
    for weight in (300, 400, 600, 700):
        path = files.get(weight) or files[min(files, key=lambda w: abs(w - weight))]
        try:
            with file_open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
        except (OSError, FileNotFoundError):
            continue
        css.append("@font-face{font-family:'%s';font-weight:%d;font-style:normal;"
                   "src:url(data:font/truetype;base64,%s) format('truetype');}" % (alias, weight, data))
    _FACE_CACHE[key] = "\n".join(css)
    return _FACE_CACHE[key]
