"""Estructura de la oferta (JSON), normalización, aplicación de cambios parciales y comparación de versiones."""
import copy
import difflib
import json

LAYOUTS = {
    "portada": "Portada con logo, número de oferta, cliente, subtítulo y ficha de la propuesta (fecha, vigencia, versión, comercial).",
    "indice": "Índice con el número de página de cada sección (lo arma Odoo; no lleva datos).",
    "resumen": "Resumen ejecutivo: cifras clave calculadas por Odoo (inversión, total, duración, fases, plan de pagos, soporte) + parrafos[] y bullets[] (objetivos o beneficios).",
    "texto_imagen": "Texto (parrafos[] y bullets[]) a la izquierda e imagen decorativa a la derecha. Ej.: Quiénes somos.",
    "logos": "Rejilla de logos de clientes de referencia (se toman de la configuración).",
    "cifras": "Descripción + datos[{etiqueta,valor}] a la izquierda y cifras grandes[{valor,etiqueta}] a la derecha. Ej.: Entendimiento del cliente.",
    "tarjetas": "Rejilla de tarjetas items[{titulo,texto,bullets[],badge}] en 2-4 columnas; estilo 'claro' (celeste) o 'azul' (azul oscuro). Ej.: situación actual, procesos a implementar, objetivos, funcionalidad estándar.",
    "pasos": "Flujo numerado items[{titulo,texto}] (3-9 pasos). Ej.: flujo de un proceso o de una app.",
    "linea_tiempo": "Lista vertical numerada items[{titulo,periodo,texto}]. Ej.: próximos pasos.",
    "dos_columnas": "Dos listas: izquierda{titulo,items[]} y derecha{titulo,items[]}. Ej.: cubierto estándar vs requiere desarrollo.",
    "tabla": "Tabla libre tabla{columnas[],filas[[...]]}. Ej.: niveles de cobertura, SLA.",
    "destacado": "Mensaje grande (titulo + intro) con imagen decorativa. Ej.: separador de etapa.",
    "equipo": "Equipo ofertado items[{titulo: rol, texto: nombre/perfil}].",
    "metodologia": "Fases del proyecto (toma los datos de 'fases').",
    "roadmap": "Diagrama de Gantt por meses (toma los datos de 'fases' y meta.fecha_inicio).",
    "alcance": "Qué incluye y qué NO incluye la oferta, con chulos y equis (toma 'alcance.incluye' y 'alcance.no_incluye').",
    "inversion": "Tabla de inversión agrupada por tipo con totales e IVA (toma 'inversion'; los totales los calcula Odoo).",
    "opcionales": "Adicionales opcionales no incluidos en el valor (toma 'opcionales').",
    "plan_pagos": "Plan de pagos (toma 'plan_pagos'; los valores los calcula Odoo).",
    "soporte": "Costo de soporte post Go-Live (toma 'soporte'; totales calculados por Odoo).",
    "condiciones": "Condiciones comerciales: vigencia, forma de pago y moneda (las arma Odoo) + items[{titulo,texto}] con premisas y políticas.",
    "aceptacion": "Aceptación de la propuesta con espacios de firma del cliente y de la empresa (lo arma Odoo; 'intro' opcional).",
    "html": "Diapositiva libre: 'html' con HTML+estilos en línea (sin scripts). Usar tablas para diagramar (el motor PDF no soporta flexbox ni grid). Usar los colores del diseño.",
    "cierre": "Cierre: próximos pasos items[{titulo,texto}] y datos de contacto del comercial.",
}

# Páginas que Odoo agrega solas si la oferta no las trae (meta.estructura_automatica = false las desactiva)
AUTO_LAYOUTS = ("indice", "resumen", "aceptacion")

SCHEMA_DOC = """
{
  "meta": {"numero": "S01492", "titulo": "Propuesta de Implementación", "subtitulo": "Proyecto de Implementación ERP Odoo — 12 meses",
           "cliente": "Nombre del cliente", "ciudad": "Bogotá, Colombia", "sector": "...", "fecha_inicio": "2026-10",
           "duracion_meses": 12, "version_odoo": "19", "vigencia_dias": 30, "estructura_automatica": true,
           "estilo": {"tarjetas": "contorno"}},
  "fases": [{"nombre": "Fase 1: Kick-off", "descripcion": "...", "mes_inicio": 1, "mes_fin": 2, "entregables": ["..."], "nuevo": false}],
  "inversion": [{"concepto": "CRM y Ventas", "descripcion": "...", "usuarios": "100", "valor": 22000000, "horas": 0,
                 "tipo": "implementacion|desarrollo|integracion|capacitacion|consultoria|otro", "nuevo": false,
                 "fase": 2}],
  "opcionales": [{"concepto": "...", "descripcion": "...", "valor": 0, "tipo": "desarrollo"}],
  "soporte": [{"concepto": "Soporte Funcional", "descripcion": "...", "periodicidad": "Mensual", "valor": 4250000}],
  "plan_pagos": {"modo": "anticipo_cuotas|hitos", "anticipo_pct": 30, "cuotas": 11, "dia_vencimiento": 5,
                 "hitos": [{"hito": "Firma del contrato", "pct": 40}], "nota": "..."},
  "alcance": {"incluye": ["..."], "no_incluye": ["Licenciamiento de Odoo Enterprise", "..."]},
  "notas_inversion": ["La oferta NO incluye licenciamiento de Odoo Enterprise..."],
  "diapositivas": [
    {"layout": "<uno de los layouts>", "titulo": "...", "seccion": "texto corto del encabezado de página (opcional)",
     "subtitulo": "...", "intro": "...",
     "items": [{"titulo": "...", "texto": "...", "bullets": ["..."], "periodo": "", "badge": ""}],
     "columnas": 3, "estilo": "claro|azul", "badge": "NUEVO", "nota": "...", "nota_estilo": "info|alerta",
     "parrafos": ["..."], "bullets": ["..."], "datos": [{"etiqueta": "Sector", "valor": "..."}],
     "cifras": [{"valor": "300", "etiqueta": "Trabajadores"}], "izquierda": {"titulo": "", "items": []},
     "derecha": {"titulo": "", "items": []}, "tabla": {"columnas": [], "filas": [[]]}, "html": "", "oculta": false}
  ]
}
"""

# Secciones que debe tener una propuesta completa: (clave, nombre, layouts que la cubren, palabras en el título)
REQUIRED_SECTIONS = [
    ("entendimiento", "Entendimiento del cliente", ("cifras",), ("entendimiento", "situación", "situacion", "contexto")),
    ("objetivos", "Objetivos o procesos a implementar", (), ("objetivo", "procesos a implementar", "proceso")),
    ("alcance", "Alcance: qué incluye y qué no incluye", ("alcance", "dos_columnas"), ("alcance", "incluye", "cobertura")),
    ("metodologia", "Metodología", ("metodologia",), ("metodolog",)),
    ("roadmap", "Cronograma (roadmap)", ("roadmap",), ("roadmap", "road map", "cronograma")),
    ("equipo", "Equipo del proyecto", ("equipo",), ("equipo",)),
    ("inversion", "Inversión", ("inversion",), ()),
    ("plan_pagos", "Plan de pagos", ("plan_pagos",), ()),
    ("soporte", "Soporte post Go-Live", ("soporte",), ()),
    ("condiciones", "Condiciones comerciales", ("condiciones",), ("condicion", "premisa")),
    ("cierre", "Próximos pasos y contacto", ("cierre",), ("próximos pasos", "proximos pasos")),
]

PENDING_MARK = "[POR CONFIRMAR]"


def _list(v):
    return v if isinstance(v, list) else ([] if v in (None, "", False) else [v])


def _num(v, default=0):
    try:
        if isinstance(v, str):
            v = v.replace("$", "").replace(".", "").replace(",", ".").strip() or default
        return float(v)
    except (TypeError, ValueError):
        return default


def normalize(c):
    c = copy.deepcopy(c) if isinstance(c, dict) else {}
    meta = c.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = c["meta"] = {}
    meta.setdefault("titulo", "Propuesta de Implementación")
    meta["duracion_meses"] = int(_num(meta.get("duracion_meses"), 0) or 0)
    for key in ("fases", "inversion", "opcionales", "soporte", "notas_inversion", "diapositivas"):
        c[key] = _list(c.get(key))
    for f in c["fases"]:
        f["mes_inicio"] = int(_num(f.get("mes_inicio"), 1) or 1)
        f["mes_fin"] = max(int(_num(f.get("mes_fin"), f["mes_inicio"]) or f["mes_inicio"]), f["mes_inicio"])
        f["entregables"] = _list(f.get("entregables"))
    for key in ("inversion", "opcionales", "soporte"):
        for it in c[key]:
            it["valor"] = _num(it.get("valor"))
    pp = c.get("plan_pagos")
    if not isinstance(pp, dict):
        pp = c["plan_pagos"] = {}
    pp.setdefault("modo", "hitos" if pp.get("hitos") else "anticipo_cuotas")
    pp["anticipo_pct"] = _num(pp.get("anticipo_pct"), 30)
    pp["cuotas"] = int(_num(pp.get("cuotas"), 0) or 0)
    pp["hitos"] = _list(pp.get("hitos"))
    alc = c.get("alcance")
    if not isinstance(alc, dict):
        alc = c["alcance"] = {}
    alc["incluye"] = _list(alc.get("incluye"))
    alc["no_incluye"] = _list(alc.get("no_incluye"))
    slides = []
    for s in c["diapositivas"]:
        if not isinstance(s, dict):
            continue
        if s.get("layout") not in LAYOUTS:
            s["layout"] = "tarjetas"
        for key in ("items", "parrafos", "bullets", "datos", "cifras"):
            s[key] = _list(s.get(key))
        for it in s["items"]:
            if isinstance(it, dict):
                it["bullets"] = _list(it.get("bullets"))
        s["items"] = [it if isinstance(it, dict) else {"titulo": "", "texto": str(it), "bullets": []}
                      for it in s["items"]]
        slides.append(s)
    c["diapositivas"] = slides
    return c


def dumps(c):
    return json.dumps(c, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------- rutas JSON Pointer
def tokens(path):
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("Ruta inválida: %s" % path)
    return [t.replace("~1", "/").replace("~0", "~") for t in path.split("/")[1:]]


def to_path(toks):
    return "/" + "/".join(str(t).replace("~", "~0").replace("/", "~1") for t in toks) if toks else ""


def is_related(a, b):
    """True si una ruta contiene a la otra (comparación por tramos: /inversion/1 no contiene /inversion/18)."""
    ta, tb = a.strip("/").split("/") if a.strip("/") else [], b.strip("/").split("/") if b.strip("/") else []
    n = min(len(ta), len(tb))
    return ta[:n] == tb[:n]


def resolve(doc, path):
    """Devuelve el valor en la ruta o lanza KeyError/IndexError si no existe."""
    node = doc
    for t in tokens(path):
        if isinstance(node, list):
            if not t.isdigit() or int(t) >= len(node):
                raise IndexError(path)
            node = node[int(t)]
        elif isinstance(node, dict):
            if t not in node:
                raise KeyError(path)
            node = node[t]
        else:
            raise KeyError(path)
    return node


def exists(doc, path):
    try:
        resolve(doc, path)
        return True
    except (KeyError, IndexError, ValueError):
        return False


# --------------------------------------------------------------------------- JSON Patch (RFC 6902 simplificado)
class PatchError(ValueError):
    pass


def _parent(doc, toks, create=False):
    parent = doc
    for t in toks[:-1]:
        if isinstance(parent, list):
            parent = parent[int(t)]
        elif create:
            parent = parent.setdefault(t, {})
        else:
            parent = parent[t]
    return parent


def _sort_key(op):
    """Orden descendente por ruta (los índices altos primero) para que borrar o insertar no corra los demás."""
    key = []
    for t in tokens(op["path"]):
        key.append((2, 0, "") if t == "-" else (1, int(t), "") if t.isdigit() else (0, 0, t))
    # a igual ruta: primero se borra y luego se inserta (equivale a reemplazar en esa posición)
    return key, 1 if op["op"] == "remove" else 0


def validate_ops(doc, ops):
    """Comprueba que las rutas existan en la oferta ACTUAL. Devuelve la lista de problemas (vacía si todo está bien)."""
    problems = []
    seen = set()
    for op in ops or []:
        kind, path = op.get("op"), op.get("path", "")
        try:
            toks = tokens(path)
        except ValueError:
            problems.append("ruta inválida «%s»" % path)
            continue
        if kind not in ("add", "replace", "remove", "move"):
            problems.append("operación no soportada «%s»" % kind)
            continue
        if kind in ("replace", "remove"):
            if not exists(doc, path):
                problems.append("no existe %s" % path)
            if kind == "remove":
                if path in seen:
                    problems.append("%s se borra dos veces (las rutas se refieren a la oferta actual)" % path)
                seen.add(path)
        elif kind == "add":
            parent_path = to_path(toks[:-1])
            if toks[:-1] and not exists(doc, parent_path):
                # se permite crear objetos nuevos (ej. /meta/estilo/tarjetas) si lo que falta son claves, no índices
                k = len(toks) - 1
                while k > 0 and not exists(doc, to_path(toks[:k])):
                    k -= 1
                base = resolve(doc, to_path(toks[:k])) if k else doc
                if not isinstance(base, dict) or any(t.isdigit() or t == "-" for t in toks[k:-1]):
                    problems.append("no existe %s" % parent_path)
                continue
            parent = resolve(doc, parent_path) if toks[:-1] else doc
            last = toks[-1] if toks else ""
            if isinstance(parent, list) and last != "-" and (not last.isdigit() or int(last) > len(parent)):
                problems.append("posición inválida %s (la lista tiene %d elementos)" % (path, len(parent)))
        elif kind == "move" and not exists(doc, op.get("from", "")):
            problems.append("no existe %s" % op.get("from", ""))
    return problems


def _apply_one(doc, op):
    kind, toks = op["op"], tokens(op["path"])
    parent = _parent(doc, toks, create=kind == "add")
    last = toks[-1] if toks else None
    if kind in ("add", "replace"):
        if isinstance(parent, list):
            if last == "-":
                parent.append(op.get("value"))
            elif kind == "add":
                parent.insert(int(last), op.get("value"))
            else:
                parent[int(last)] = op.get("value")
        else:
            parent[last] = op.get("value")
    elif kind == "remove":
        if isinstance(parent, list):
            parent.pop(int(last))
        else:
            parent.pop(last, None)
    elif kind == "move":
        src = tokens(op.get("from", ""))
        sparent = _parent(doc, src)
        val = sparent.pop(int(src[-1])) if isinstance(sparent, list) else sparent.pop(src[-1])
        if isinstance(parent, list):
            parent.insert(len(parent) if last == "-" else int(last), val)
        else:
            parent[last] = val


def apply_ops(doc, ops):
    """Aplica operaciones cuyas rutas se refieren TODAS a la oferta actual (antes de cualquier cambio).

    Así "quita las tarjetas 2 y 4" son dos `remove` con los índices que se ven en el PDF: primero se hacen los
    `replace`, luego los `add`/`remove` de la ruta más alta a la más baja (ningún índice se corre) y al final los `move`.
    """
    ops = [op for op in (ops or []) if isinstance(op, dict)]
    problems = validate_ops(doc, ops)
    if problems:
        raise PatchError("; ".join(problems))
    doc = copy.deepcopy(doc)
    for op in [o for o in ops if o["op"] == "replace"]:
        _apply_one(doc, op)
    for op in sorted([o for o in ops if o["op"] in ("add", "remove")], key=_sort_key, reverse=True):
        _apply_one(doc, op)
    for op in [o for o in ops if o["op"] == "move"]:
        _apply_one(doc, op)
    return doc


# --------------------------------------------------------------------------- comparación de versiones
def _sig(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def changed_paths(old, new, path=""):
    """Rutas (en la versión NUEVA) de lo que cambió entre dos contenidos."""
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for k in list(new.keys()) + [k for k in old.keys() if k not in new]:
            if k not in old or k not in new:
                out.append(to_path(tokens(path) + [k]) if path else "/" + k)
            elif _sig(old[k]) != _sig(new[k]):
                out += changed_paths(old[k], new[k], (path or "") + "/" + str(k))
        return out
    if isinstance(old, list) and isinstance(new, list):
        out = []
        sm = difflib.SequenceMatcher(a=[_sig(x) for x in old], b=[_sig(x) for x in new], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            if tag == "replace" and i2 - i1 == j2 - j1:
                for k in range(i2 - i1):
                    out += changed_paths(old[i1 + k], new[j1 + k], "%s/%d" % (path, j1 + k))
            elif j2 > j1:
                out += ["%s/%d" % (path, j) for j in range(j1, j2)]
            else:
                # borrado: se marca la posición donde estaba (o la lista si quedó al final)
                out.append("%s/%d" % (path, j1) if j1 < len(new) else (path or "/"))
        return out
    return [] if _sig(old) == _sig(new) else [path or "/"]


def _money(v):
    return "$" + "{:,.0f}".format(round(v or 0)).replace(",", ".")


def _keyed(items, key):
    return {(it.get(key) or "").strip().lower(): it for it in items if isinstance(it, dict) and it.get(key)}


def describe_changes(old, new, calc_old=None, calc_new=None, limit=8):
    """Resumen en español de lo que cambió (lo arma Odoo, no la IA): sirve para confirmar por voz."""
    lines = []
    for key, label in (("inversion", "inversión"), ("opcionales", "opcionales"), ("soporte", "soporte")):
        a, b = _keyed(old.get(key, []), "concepto"), _keyed(new.get(key, []), "concepto")
        for k, it in b.items():
            if k not in a:
                lines.append("Agregué «%s» a %s (%s)." % (it["concepto"], label, _money(it.get("valor"))))
            elif (a[k].get("valor") or 0) != (it.get("valor") or 0):
                lines.append("«%s»: %s → %s." % (it["concepto"], _money(a[k].get("valor")), _money(it.get("valor"))))
            elif _sig(a[k]) != _sig(it):
                lines.append("Ajusté «%s» en %s." % (it["concepto"], label))
        for k, it in a.items():
            if k not in b:
                lines.append("Quité «%s» de %s." % (it["concepto"], label))
    fa, fb = _keyed(old.get("fases", []), "nombre"), _keyed(new.get("fases", []), "nombre")
    for k, f in fb.items():
        if k not in fa:
            lines.append("Agregué la fase «%s»." % f["nombre"])
        elif (fa[k].get("mes_inicio"), fa[k].get("mes_fin")) != (f.get("mes_inicio"), f.get("mes_fin")):
            lines.append("«%s»: ahora va del mes %s al %s." % (f["nombre"], f.get("mes_inicio"), f.get("mes_fin")))
        elif _sig(fa[k]) != _sig(f):
            lines.append("Ajusté la fase «%s»." % f["nombre"])
    for k, f in fa.items():
        if k not in fb:
            lines.append("Quité la fase «%s»." % f["nombre"])
    pa, pb = old.get("plan_pagos") or {}, new.get("plan_pagos") or {}
    if _sig(pa) != _sig(pb):
        bits = []
        if pa.get("anticipo_pct") != pb.get("anticipo_pct"):
            bits.append("anticipo %g%% → %g%%" % (pa.get("anticipo_pct") or 0, pb.get("anticipo_pct") or 0))
        if pa.get("cuotas") != pb.get("cuotas"):
            bits.append("cuotas %s → %s" % (pa.get("cuotas") or 0, pb.get("cuotas") or 0))
        lines.append("Plan de pagos: %s." % (", ".join(bits) if bits else "ajustado"))
    if _sig(old.get("alcance")) != _sig(new.get("alcance")):
        lines.append("Actualicé el alcance (incluye / no incluye).")
    # diapositivas
    so, sn = old.get("diapositivas", []), new.get("diapositivas", [])
    title = lambda s: (s.get("titulo") or s.get("layout") or "").strip()  # noqa: E731
    sm = difflib.SequenceMatcher(a=[title(s) for s in so], b=[title(s) for s in sn], autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                a, b = so[i1 + k], sn[j1 + k]
                if _sig(a) == _sig(b):
                    continue
                if a.get("oculta") != b.get("oculta"):
                    lines.append("%s la página «%s»." % ("Oculté" if b.get("oculta") else "Mostré", title(b)))
                    continue
                ta = [(it.get("titulo") or "").strip() for it in a.get("items", []) if isinstance(it, dict)]
                tb = [(it.get("titulo") or "").strip() for it in b.get("items", []) if isinstance(it, dict)]
                added, removed, renamed = [], [], []
                for tag2, x1, x2, y1, y2 in difflib.SequenceMatcher(a=ta, b=tb, autojunk=False).get_opcodes():
                    if tag2 == "replace" and x2 - x1 == y2 - y1:
                        renamed += list(zip(ta[x1:x2], tb[y1:y2]))
                    elif tag2 != "equal":
                        removed += ta[x1:x2]
                        added += tb[y1:y2]
                for x, y in renamed:
                    lines.append("En «%s» cambié «%s» por «%s»." % (title(b), x, y))
                if added:
                    lines.append("En «%s» agregué: %s." % (title(b), ", ".join("«%s»" % t for t in added)))
                if removed:
                    lines.append("En «%s» quité: %s." % (title(b), ", ".join("«%s»" % t for t in removed)))
                if not added and not removed and not renamed:
                    lines.append("Ajusté el contenido de «%s»." % title(b))
        elif tag == "replace" and i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                lines.append("Cambié el título «%s» por «%s»." % (title(so[i1 + k]), title(sn[j1 + k])))
        else:
            for s in so[i1:i2]:
                lines.append("Quité la página «%s»." % title(s))
            for s in sn[j1:j2]:
                lines.append("Agregué la página «%s»." % title(s))
    ma, mb = old.get("meta", {}) or {}, new.get("meta", {}) or {}
    if _sig(ma.get("estilo")) != _sig(mb.get("estilo")):
        ea, eb = ma.get("estilo") or {}, mb.get("estilo") or {}
        bits = ["%s %s" % (k, eb.get(k) or "del diseño") for k in sorted(set(ea) | set(eb)) if ea.get(k) != eb.get(k)]
        lines.append("Estilo de la propuesta: %s." % ", ".join(bits))
    keys = [k for k in set(ma) | set(mb) if k != "estilo" and _sig(ma.get(k)) != _sig(mb.get(k))]
    if keys:
        lines.append("Portada / datos generales: %s." % ", ".join(sorted(keys)))
    if len(lines) > limit:
        lines = lines[:limit] + ["… y %d cambios más." % (len(lines) - limit)]
    if calc_old and calc_new and calc_old["subtotal"] != calc_new["subtotal"]:
        lines.append("Subtotal sin IVA: %s → %s; total con IVA: %s." % (
            calc_old["subtotal_fmt"], calc_new["subtotal_fmt"], calc_new["total_fmt"]))
    return lines


def default_content(client_name="", number=""):
    return normalize({
        "meta": {"numero": number, "cliente": client_name, "ciudad": "Bogotá, Colombia",
                 "subtitulo": "Proyecto de Implementación ERP Odoo", "version_odoo": "19", "vigencia_dias": 30},
        "plan_pagos": {"modo": "anticipo_cuotas", "anticipo_pct": 30, "cuotas": 3, "dia_vencimiento": 5},
        "diapositivas": [
            {"layout": "portada"},
            {"layout": "indice", "titulo": "Contenido"},
            {"layout": "resumen", "titulo": "Resumen Ejecutivo"},
            {"layout": "texto_imagen", "titulo": "Quiénes Somos", "parrafos": [], "bullets": []},
            {"layout": "logos", "titulo": "Clientes que Confían en Nosotros"},
            {"layout": "cifras", "titulo": "Entendimiento del Cliente"},
            {"layout": "tarjetas", "titulo": "Objetivos del Proyecto", "estilo": "azul"},
            {"layout": "alcance", "titulo": "Alcance de la Propuesta"},
            {"layout": "metodologia", "titulo": "Metodología de Implementación"},
            {"layout": "roadmap", "titulo": "Road Map"},
            {"layout": "equipo", "titulo": "Equipo del Proyecto"},
            {"layout": "inversion", "titulo": "Inversión"},
            {"layout": "plan_pagos", "titulo": "Plan de Pagos — Forma de Pago Propuesta"},
            {"layout": "soporte", "titulo": "Costo de Soporte Post Go-Live (No Incluido en la Implementación)"},
            {"layout": "condiciones", "titulo": "Condiciones Comerciales"},
            {"layout": "aceptacion", "titulo": "Aceptación de la Propuesta"},
            {"layout": "cierre", "titulo": "Próximos Pasos"},
        ],
    })
