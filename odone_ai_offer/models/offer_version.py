import base64
import datetime
import json
import math

from babel.dates import format_date
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_sanitize

from odoo.addons.base.models.ir_actions_report import _wkhtml

from ..lib import content as content_lib
from ..lib import pricing
from ..lib import styles

MONTHS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
TIPOS = [("implementacion", "Implementación / módulo"), ("desarrollo", "Desarrollo a medida"),
         ("integracion", "Integración"), ("capacitacion", "Capacitación"),
         ("consultoria", "Consultoría / gerencia de proyecto"), ("otro", "Otro")]
TIPO_TITLES = {"implementacion": "Implementación de módulos", "desarrollo": "Desarrollos a medida",
               "integracion": "Integraciones", "capacitacion": "Capacitación",
               "consultoria": "Consultoría y gerencia de proyecto", "otro": "Otros servicios"}
SECTION_LABELS = {"portada": "Portada", "indice": "Contenido", "resumen": "Resumen ejecutivo",
                  "metodologia": "Metodología", "roadmap": "Cronograma", "inversion": "Inversión",
                  "opcionales": "Adicionales", "plan_pagos": "Plan de pagos", "soporte": "Soporte",
                  "alcance": "Alcance", "condiciones": "Condiciones", "aceptacion": "Aceptación", "cierre": "Contacto"}
# De dónde saca sus datos cada página que no se edita en la propia diapositiva
DATA_SOURCES = {"metodologia": "/fases", "roadmap": "/fases y /meta/fecha_inicio", "inversion": "/inversion",
                "opcionales": "/opcionales", "plan_pagos": "/plan_pagos", "soporte": "/soporte",
                "alcance": "/alcance", "portada": "/meta"}


# Geometría de página (px a 96 dpi): ancho, alto, márgenes (arriba, derecha, abajo, izquierda)
GEOMETRY = {
    "vertical": {"W": 812, "H": 1050, "pad": (76, 56, 62, 56)},
    "horizontal": {"W": 1270, "H": 706, "pad": (56, 60, 46, 60)},
}
CHAR_W = 0.52  # ancho medio de un carácter respecto al tamaño de la fuente


def _chunks(items, size):
    size = max(int(size), 1)
    return [items[i:i + size] for i in range(0, len(items), size)] or [[]]


def _uri(b64):
    if not b64:
        return False
    if isinstance(b64, bytes):
        b64 = b64.decode()
    mime = "image/jpeg" if b64.startswith("/9j/") else "image/svg+xml" if b64.startswith("PHN2") else \
        "image/webp" if b64.startswith("UklG") else "image/png"
    return "data:%s;base64,%s" % (mime, b64)


def _grid(items, cols):
    rows = []
    for row in _chunks(items, cols):
        rows.append(row + [None] * (cols - len(row)))
    return rows


def _lines(text, width, size, bold=False):
    """Líneas aproximadas que ocupa un texto en un ancho dado (para paginar sin cortar contenido)."""
    if not text:
        return 0
    cpl = max(int(width / (size * (CHAR_W + (0.04 if bold else 0)))), 6)
    return sum(max(1, math.ceil(len(p) / cpl)) for p in str(text).split("\n"))


def _paginate(blocks, first, nxt, tail=0):
    """Reparte bloques {'h': alto} en páginas. `tail` es lo que debe caber al final de la última página."""
    # margen de seguridad: la estimación de líneas es aproximada y nada debe quedar cortado
    first, nxt = first * 0.96, nxt * 0.96
    pages, cur, used = [], [], 0
    budget = first
    for b in blocks:
        if cur and used + b["h"] > budget:
            # no dejar un título de grupo huérfano al final de la página
            carry = [cur.pop()] if cur[-1].get("keep_next") else []
            pages.append(cur)
            cur, used, budget = carry, sum(x["h"] for x in carry), nxt
        cur.append(b)
        used += b["h"]
    pages.append(cur)
    if tail:
        last = pages[-1]
        limit = first if len(pages) == 1 else nxt
        moved = []
        while last and sum(x["h"] for x in last) + tail > limit and len(last) > 1:
            moved.insert(0, last.pop())
        # la página de totales no queda sola: se lleva al menos 3 filas de contexto
        while moved and len(moved) < 3 and len(last) > 1:
            moved.insert(0, last.pop())
        if moved:
            pages.append(moved)
    return pages


def _hex_rgb(color):
    c = (color or "#1F3A6B").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (31, 58, 107)


def _mix(color, ratio):
    """Mezcla un color con blanco (ratio 0 = color, 1 = blanco)."""
    r, g, b = _hex_rgb(color)
    return "#%02x%02x%02x" % tuple(round(v + (255 - v) * ratio) for v in (r, g, b))


def _rgba(color, alpha):
    return "rgba(%d,%d,%d,%s)" % (_hex_rgb(color) + (alpha,))


class OdoneOfferVersion(models.Model):
    _name = "odone.offer.version"
    _description = "Versión de oferta con IA"
    _order = "offer_id, number desc"

    offer_id = fields.Many2one("odone.offer", required=True, ondelete="cascade", index=True)
    number = fields.Integer("Versión", required=True, default=1)
    name = fields.Char(compute="_compute_name", store=True)
    summary = fields.Char("Cambio")
    content_json = fields.Text("Contenido (JSON)", required=True, default="{}")
    line_ids = fields.One2many("odone.offer.version.line", "version_id", string="Valores", copy=True)
    is_current = fields.Boolean(compute="_compute_is_current")
    currency_id = fields.Many2one(related="offer_id.currency_id")
    amount_untaxed = fields.Monetary("Subtotal", compute="_compute_amounts", store=True)
    amount_tax = fields.Monetary("IVA", compute="_compute_amounts", store=True)
    amount_total = fields.Monetary("Total", compute="_compute_amounts", store=True)
    amount_support = fields.Monetary("Soporte mensual (sin IVA)", compute="_compute_amounts", store=True)

    @api.depends("number")
    def _compute_name(self):
        for v in self:
            v.name = "v%d" % v.number

    def _compute_is_current(self):
        for v in self:
            v.is_current = v.offer_id.current_version_id == v

    @api.depends("content_json")
    def _compute_amounts(self):
        for v in self:
            calc = v._calc()
            v.amount_untaxed = calc["subtotal"]
            v.amount_tax = calc["tax"]
            v.amount_total = calc["total"]
            v.amount_support = calc["support_sub"]

    # ------------------------------------------------------------------ contenido
    def get_content(self):
        self.ensure_one()
        try:
            data = json.loads(self.content_json or "{}")
        except ValueError:
            data = {}
        return content_lib.normalize(data)

    def _rates(self):
        icp = self.env["ir.config_parameter"].sudo()
        return (float(icp.get_param("odone_ai_offer.iva_rate", "19") or 19),
                float(icp.get_param("odone_ai_offer.hourly_rate", "166000") or 166000))

    def _calc(self, content=None):
        iva, rate = self._rates()
        return pricing.compute(content or self.get_content(), iva, rate)

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs.filtered(lambda r: not r.line_ids)._sync_json_to_lines()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if "content_json" in vals and not self.env.context.get("odone_no_sync"):
            for v in self:
                try:
                    json.loads(v.content_json)
                except ValueError as e:
                    raise UserError("El JSON de la oferta no es válido: %s" % e) from e
            self._sync_json_to_lines()
        return res

    def _sync_json_to_lines(self):
        Line = self.env["odone.offer.version.line"].with_context(odone_no_sync=True)
        for v in self:
            v.line_ids.with_context(odone_no_sync=True).unlink()
            c = v.get_content()
            vals = []
            seq = 0
            for kind in ("inversion", "opcionales", "soporte"):
                for it in c.get(kind, []):
                    seq += 1
                    vals.append({
                        "version_id": v.id, "sequence": seq, "kind": kind,
                        "concepto": it.get("concepto") or "-", "descripcion": it.get("descripcion") or "",
                        "usuarios": str(it.get("usuarios") or ""), "valor": it.get("valor") or 0,
                        "horas": it.get("horas") or 0,
                        "tipo": it.get("tipo") if it.get("tipo") in dict(TIPOS) else "implementacion",
                        "periodicidad": it.get("periodicidad") or "",
                        "nuevo": bool(it.get("nuevo")),
                    })
            Line.create(vals)

    def _sync_lines_to_json(self):
        for v in self:
            c = v.get_content()
            for kind in ("inversion", "opcionales", "soporte"):
                c[kind] = [{
                    "concepto": ln.concepto, "descripcion": ln.descripcion or "", "usuarios": ln.usuarios or "",
                    "valor": ln.valor, "horas": ln.horas, "tipo": ln.tipo, "nuevo": ln.nuevo,
                    **({"periodicidad": ln.periodicidad or "Mensual"} if kind == "soporte" else {}),
                } for ln in v.line_ids.sorted("sequence") if ln.kind == kind]
            v.with_context(odone_no_sync=True).write({"content_json": content_lib.dumps(c)})

    # ------------------------------------------------------------------ geometría
    def _design(self):
        return self.offer_id.design_id or self.env["odone.offer.design"]._get_default()

    def _is_vertical(self):
        design = self._design()
        return bool(design) and design.orientation == "vertical"

    def _geometry(self):
        g = dict(GEOMETRY["vertical" if self._is_vertical() else "horizontal"])
        top, right, bottom, left = g["pad"]
        g["CW"] = g["W"] - left - right
        g["CH"] = g["H"] - top - bottom
        return g

    def _page_px(self):
        """Tamaño de la página en px (96 dpi). Vertical = carta 216 x 279 mm; horizontal = 16:9 338 x 190 mm."""
        g = self._geometry()
        return g["W"], g["H"]

    def _report_xmlid(self):
        return "odone_ai_offer.action_report_offer_v" if self._is_vertical() else "odone_ai_offer.action_report_offer"

    def _pdf_zoom(self):
        """wkhtmltopdf sin "patched qt" (servidores propios) ignora --zoom/--disable-smart-shrinking y reduce
        el contenido a ~76%: se compensa con zoom CSS. En Odoo.sh (patched qt) la escala es 1:1."""
        if _wkhtml().is_patched_qt:
            return 1
        return float(self.env["ir.config_parameter"].sudo().get_param("odone_ai_offer.unpatched_zoom", "1.30"))

    @staticmethod
    def _head_h(s, cw):
        """Alto del encabezado de una página (sección, título, subtítulo e introducción)."""
        h = 22 + 14 + _lines(s.get("titulo") or " ", cw, 34) * 40
        if s.get("subtitulo"):
            h += 8 + _lines(s["subtitulo"], cw, 17) * 24
        if s.get("intro"):
            h += 12 + _lines(s["intro"], cw, 15) * 23
        return h + 8

    @staticmethod
    def _note_h(s, cw):
        return 30 + 24 + _lines(s["nota"], cw - 60, 14) * 20 if s.get("nota") else 0

    # ------------------------------------------------------------------ render
    def _date_es(self, d, fmt="d 'de' MMMM 'de' y"):
        return format_date(d, fmt, locale="es_CO") if d else ""

    def _context_values(self, c, calc):
        """Datos de la propuesta que no vienen de la IA: fechas, comercial, resumen del plan de pagos."""
        offer = self.offer_id
        meta = c["meta"]
        date = (self.create_date or fields.Datetime.now()).date()
        valid = int(meta.get("vigencia_dias") or 0)
        user = offer.user_id
        pays = calc["payments"]
        pp = c["plan_pagos"]
        if pp.get("modo") == "hitos":
            pay_txt = "%d pagos por hitos" % len(pays)
        elif pp.get("anticipo_pct") and pp.get("cuotas"):
            pay_txt = "Anticipo %s y %d cuotas mensuales de %s + IVA" % (
                pays[0]["pct"], pp["cuotas"], pays[1]["base"] if len(pays) > 1 else "")
        elif pays:
            pay_txt = "%s (%s + IVA)" % (pays[0]["label"], pays[0]["base"])
        else:
            pay_txt = ""
        cal = calc
        kpis = [{"label": "Inversión sin IVA", "value": cal["subtotal_fmt"], "sub": "Total con IVA: %s" % cal["total_fmt"],
                 "dark": True}]
        months = meta.get("duracion_meses") or max([f["mes_fin"] for f in c["fases"]] or [0])
        if months:
            kpis.append({"label": "Duración", "value": "%d meses" % months, "sub": "%d fases%s" % (
                len(c["fases"]), (" · inicio %s" % self._month_label(meta)) if self._start(meta) else "")})
        pay_kpis = []
        if pays:
            if pp.get("modo") != "hitos" and pp.get("anticipo_pct") and pp.get("cuotas") and len(pays) > 1:
                kpis.append({"label": "Forma de pago", "value": "%s + %d cuotas" % (pays[0]["pct"], pp["cuotas"]),
                             "sub": "Anticipo %s + IVA" % pays[0]["base"]})
                pay_kpis = [
                    {"label": "Anticipo · %s" % pays[0]["pct"], "value": pays[0]["total"],
                     "sub": "%s + IVA, a la firma del contrato" % pays[0]["base"]},
                    {"label": "%d cuotas mensuales" % pp["cuotas"], "value": pays[1]["total"],
                     "sub": "%s + IVA%s" % (pays[1]["base"], (", día %s de cada mes" % pp["dia_vencimiento"])
                                            if pp.get("dia_vencimiento") else "")}]
            else:
                kpis.append({"label": "Forma de pago", "value": "%d pagos" % len(pays), "sub": pay_txt})
                pay_kpis = [{"label": "Pagos", "value": str(len(pays)), "sub": pay_txt}]
            pay_kpis.append({"label": "Total con IVA", "value": cal["total_fmt"],
                             "sub": "%s sin IVA" % cal["subtotal_fmt"], "dark": True})
        if cal["support"]:
            kpis.append({"label": "Soporte mensual", "value": cal["support_sub_fmt"], "sub": "+ IVA · se contrata aparte"})
        client = meta.get("cliente") or offer.partner_id.commercial_partner_id.name or ""
        ficha = [("Cliente", client), ("Propuesta", "N° %s · %s" % (meta["numero"], self.name) if meta.get("numero") else self.name),
                 ("Fecha", self._date_es(date)),
                 ("Vigencia", ("%d días · hasta el %s" % (valid, self._date_es(date + datetime.timedelta(days=valid))))
                  if valid else ""),
                 ("Inicio estimado", self._month_label(meta)),
                 ("Duración", ("%d meses · %d fases" % (months, len(c["fases"]))) if months else ""),
                 ("Preparado por", " · ".join(x for x in (user.name, user.email) if x) if user else ""),
                 ("Ciudad", meta.get("ciudad") or "")]
        summary = "%s propone a %s %s%s, con una inversión de %s sin IVA (%s con IVA)." % (
            offer.company_id.name, client, (meta.get("subtitulo") or meta.get("titulo") or "").lower(),
            (" en %d meses y %d fases" % (months, len(c["fases"]))) if months else "",
            cal["subtotal_fmt"], cal["total_fmt"])
        return {
            "kpis": kpis, "pay_kpis": pay_kpis, "ficha": [f for f in ficha if f[1]], "summary_txt": summary,
            "date": self._date_es(date),
            "valid_until": self._date_es(date + datetime.timedelta(days=valid)) if valid else "",
            "valid_days": valid,
            "user": user, "user_name": user.name or "", "user_email": user.email or "",
            "user_phone": user.partner_id.phone or "",
            "pay_txt": pay_txt,
            "start": self._month_label(meta),
            "phases": len(c["fases"]),
            "months": meta.get("duracion_meses") or max([f["mes_fin"] for f in c["fases"]] or [0]),
        }

    def _month_label(self, meta):
        st = self._start(meta)
        if not st:
            return ""
        return "%s %d" % (MONTHS[st[1] - 1], st[0])

    def _layout_slides(self, c):
        """Diapositivas visibles (con su índice en el JSON) + páginas automáticas de una propuesta completa."""
        slides = [(i, s) for i, s in enumerate(c["diapositivas"]) if not s.get("oculta")]
        present = {s["layout"] for s in c["diapositivas"]}
        if c["meta"].get("estructura_automatica", True) is not False and slides:
            pos = 1 if slides[0][1]["layout"] == "portada" else 0
            if "indice" not in present:
                slides.insert(pos, (None, {"layout": "indice", "titulo": "Contenido", "auto": True}))
            pos = next((k + 1 for k, (_i, s) in enumerate(slides) if s["layout"] == "indice"), pos)
            if "resumen" not in present:
                slides.insert(pos, (None, {"layout": "resumen", "titulo": "Resumen Ejecutivo", "auto": True}))
            if "aceptacion" not in present:
                pos = len(slides) - 1 if slides[-1][1]["layout"] == "cierre" else len(slides)
                slides.insert(pos, (None, {"layout": "aceptacion", "titulo": "Aceptación de la Propuesta",
                                           "auto": True}))
        return slides

    def get_render_data(self):
        """Datos ya calculados y paginados para la plantilla QWeb del PDF."""
        self.ensure_one()
        c = self.get_content()
        calc = self._calc(c)
        design = self._design()
        pal = design._palette() if design else {
            "primary": "#1F3A6B", "secondary": "#2E5C9A", "card": "#E8EEF7", "text": "#2B2F38",
            "highlight": "#FCF3C7", "font": "Raleway"}
        imgs = design._images() if design else {"cover": False, "decor": False}
        company = self.offer_id.company_id
        meta = c["meta"]
        meta.setdefault("cliente", self.offer_id.partner_id.commercial_partner_id.name or "")
        meta.setdefault("numero", self.offer_id.sale_order_id.name or "")
        vertical = self._is_vertical()
        geo = self._geometry()
        logos = self.env["odone.offer.client.logo"].search([])
        ctx = self._context_values(c, calc)
        ctx["has_logos"] = bool(logos)
        slides, sec_no = [], 0
        for src, s in self._layout_slides(c):
            if s["layout"] == "logos" and not logos:
                continue  # sin logos cargados no se imprime una página vacía (la revisión lo advierte)
            pages = self._prepare_slide(s, c, calc, vertical, src=src, ctx=ctx)
            if s["layout"] not in ("portada", "indice"):
                sec_no += 1
            for p in pages:
                p["src"] = src
                p["path"] = "/diapositivas/%d" % src if src is not None else ""
                p["sec_no"] = sec_no if s["layout"] not in ("portada", "indice") else 0
                label = s.get("seccion") or SECTION_LABELS.get(s["layout"]) or ""
                p["section"] = label or (s.get("titulo") or "")
                p["kicker"] = ("%02d · %s" % (sec_no, label) if label else "Sección %02d" % sec_no) if p["sec_no"] else label
            slides.extend(pages)
        for i, s in enumerate(slides, 1):
            s["page"] = i
        toc = [{"no": s["sec_no"], "title": s.get("titulo") or SECTION_LABELS.get(s["layout"], ""), "page": s["page"]}
               for s in slides if s["sec_no"] and not s.get("cont")]
        for s in slides:
            if s["layout"] == "indice":
                s["toc"] = toc
                s["toc_cols"] = _chunks(toc, 22 if vertical else 10)[:2]
        pad = "%dpx %dpx %dpx %dpx" % geo["pad"]
        style = styles.clean_style(design._style() if design else {},
                                   meta.get("estilo") if isinstance(meta.get("estilo"), dict) else {})
        r, r2 = styles.RADIUS[style["esquinas"]]
        fonts = styles.font_face(pal.get("font") or "Raleway", "OfxFont")
        if pal.get("font_heading"):
            fonts += "\n" + styles.font_face(pal["font_heading"], "OfxHead")
        ficha = ctx["ficha"]
        return {
            "style": style, "r": r,
            "style_classes": "st-c-%(tarjetas)s st-h-%(encabezado)s st-t-%(titulos)s st-tb-%(tablas)s st-p-%(portada)s" % style,
            "ficha_rows": [ficha[i:i + 2] + [None] * (2 - len(ficha[i:i + 2])) for i in range(0, len(ficha), 2)],
            "zoom": self._pdf_zoom(), "V": vertical, "W": geo["W"], "H": geo["H"], "CW": geo["CW"],
            "c": c, "meta": meta, "calc": calc, "pal": pal, "slides": slides, "total_pages": len(slides),
            "ctx": ctx, "version": self,
            "css": Markup(self._css(dict(
                pal, W=geo["W"], H=geo["H"], pad=pad, padl=geo["pad"][3], padr=geo["pad"][1], r=r, r2=r2,
                band=40 if not vertical else 50, hd_top=8 if not vertical else 13,
                card_border=_mix(pal["primary"], 0.78), soft=_mix(pal["primary"], 0.93),
                line=_mix(pal["primary"], 0.85), sec_soft=_mix(pal["secondary"], 0.55),
                overlay=_rgba(pal["primary"], 0.86), overlay2=_rgba(pal["primary"], 0.55)))),
            "fonts": Markup(fonts),
            "company": company,
            "company_logo": _uri(company.logo),
            "cover_img": _uri(imgs["cover"]), "decor_img": _uri(imgs["decor"]),
            "logos": _grid([{"name": lg.name, "img": _uri(lg.image)} for lg in logos[:24]], 4 if vertical else 6),
            "presenter": "%s — NIT %s" % (company.name, company.vat or "") if company.vat else company.name,
            "quienes": self.env["odone.offer.knowledge"].search([("kind", "=", "quienes_somos")], limit=1),
            "policies": self._policies(),
            "tipo_shades": {k: _mix(pal["primary"], r) for k, r in zip(
                ("implementacion", "desarrollo", "integracion", "consultoria", "capacitacion", "otro"),
                (0, 0.25, 0.45, 0.6, 0.72, 0.82))},
        }

    def _policies(self, limit=8):
        """Políticas estándar de la base de conocimiento, una por renglón (para la página de condiciones)."""
        out = []
        for k in self.env["odone.offer.knowledge"].search([("kind", "=", "politica")]):
            for ln in (k.content or "").split("\n"):
                ln = ln.strip().lstrip("-•* ").strip()
                if ln:
                    out.append(ln)
        return out[:limit]

    def _prepare_slide(self, s, c, calc, vertical=False, src=None, ctx=None):
        layout = s["layout"]
        title = s.get("titulo") or ""
        base = "/diapositivas/%d" % src if src is not None else ""
        geo = self._geometry()
        cw, ch = geo["CW"], geo["CH"]
        out = []

        def page(extra, idx, total):
            d = dict(s, **extra)
            d["last"] = idx == total - 1
            if total > 1 and idx > 0:
                d["titulo"] = "%s (continuación)" % title
                d["cont"] = True
                d["intro"] = ""
            return d

        def body(sl, first=True):
            return ch - self._head_h(sl if first else dict(sl, intro="", subtitulo=""), cw)

        if layout in ("tarjetas", "equipo"):
            items = [dict(it, _path="%s/items/%d" % (base, k) if base else "") for k, it in enumerate(s["items"])]
            n = len(items)
            cols = int(s.get("columnas") or (2 if n in (2, 4) else 3 if n <= 9 else 4))
            cols = min(max(cols, 1), 3 if vertical else 4)
            if vertical and cols == 3 and n <= 4:
                cols = 2
            card_w = (cw - (cols - 1) * 14) / cols - 36
            rows = []
            for row in _chunks(items, cols):
                hs = [34 + _lines(it.get("titulo"), card_w - 40, 16.5, True) * 22 + _lines(it.get("texto"), card_w, 13.5) * 20
                      + sum(_lines(b, card_w - 16, 13.5) * 20 + 2 for b in it.get("bullets") or []) for it in row]
                rows.append({"h": max(hs or [0]) + 14, "row": row + [None] * (cols - len(row))})
            groups = _paginate(rows, body(s), body(s, False), tail=self._note_h(s, cw))
            for i, g in enumerate(groups):
                out.append(page({"rows": [r["row"] for r in g], "cols": cols}, i, len(groups)))
        elif layout == "pasos":
            items = [dict(it, _path="%s/items/%d" % (base, k) if base else "") for k, it in enumerate(s["items"])]
            if vertical:
                step_w = cw / 3 - 30
                rows = [{"h": 40 + max(_lines(it.get("titulo"), step_w, 17) * 24 + _lines(it.get("texto"), step_w, 13.5) * 20
                                       for it in row) + 18, "row": row + [None] * (3 - len(row))}
                        for row in _chunks(items, 3)]
                groups = _paginate(rows, body(s), body(s, False), tail=self._note_h(s, cw))
                for i, g in enumerate(groups):
                    out.append(page({"step_rows": [r["row"] for r in g], "offset": sum(
                        len([x for x in r["row"] if x]) for gg in groups[:i] for r in gg)}, i, len(groups)))
            else:
                groups = _chunks(items, 6)
                for i, g in enumerate(groups):
                    out.append(page({"steps": g, "offset": i * 6}, i, len(groups)))
        elif layout in ("linea_tiempo", "metodologia"):
            if layout == "metodologia":
                items = [{"titulo": f.get("nombre"), "texto": f.get("descripcion") or "",
                          "periodo": self._period(f, c["meta"]), "badge": "NUEVO" if f.get("nuevo") else "",
                          "entregables": f.get("entregables") or [], "_path": "/fases/%d" % k}
                         for k, f in enumerate(c["fases"])]
            else:
                items = [dict(it, _path="%s/items/%d" % (base, k) if base else "") for k, it in enumerate(s["items"])]
            col_w = cw - 60 if vertical else cw / 2 - 70
            for i, it in enumerate(items, 1):
                it["num"] = i
                it["h"] = 18 + _lines(it.get("titulo"), col_w, 16.5, True) * 22 + _lines(it.get("texto"), col_w, 13.5) * 20 \
                    + (14 + _lines(", ".join(it.get("entregables") or []), col_w, 12) * 17 if it.get("entregables") else 0) \
                    + (16 if it.get("periodo") else 0)
            if vertical:
                groups = _paginate(items, body(s), body(s, False), tail=self._note_h(s, cw))
                for i, g in enumerate(groups):
                    out.append(page({"col_a": g, "col_b": []}, i, len(groups)))
            else:
                cols = _paginate(items, body(s), body(s, False))
                pairs = [cols[k:k + 2] for k in range(0, len(cols), 2)]
                for i, pr in enumerate(pairs):
                    out.append(page({"col_a": pr[0], "col_b": pr[1] if len(pr) > 1 else []}, i, len(pairs)))
        elif layout == "roadmap":
            g = self._gantt(c, vertical)
            head = 34 * (2 if g["years"] else 1)
            avail = body(s) - head - 30 - self._note_h(s, cw)
            avail_next = body(s, False) - head - 30
            # alto de cada fase: nombre (1-2 líneas) + periodo; si no cabe, se quita el periodo y luego se pagina
            name_w = g["name_w"] - 50
            for gr in g["g_rows"]:
                gr["h"] = 10 + _lines(gr["name"], name_w, 11.5, True) * 15 + 13
            if sum(r["h"] for r in g["g_rows"]) > avail:
                g["show_period"] = False
                for gr in g["g_rows"]:
                    gr["h"] -= 13
            groups = _paginate(g["g_rows"], avail, avail_next)
            for i, grp in enumerate(groups):
                spare = (avail if i == 0 else avail_next) - sum(r["h"] for r in grp)
                row_h = min(40, max([r["h"] for r in grp] or [26]) + max(0, int(spare * 0.6 / max(len(grp), 1))))
                out.append(page(dict(g, g_rows=grp, row_h=row_h), i, len(groups)))
        elif layout == "inversion":
            out += self._prepare_investment(s, c, calc, vertical, page, body)
        elif layout == "plan_pagos":
            rows = [dict(r, h=27) for r in calc["payments"]]
            pp = c["plan_pagos"]
            tail = 34 + (16 + _lines(pp.get("nota"), cw, 11.5) * 17 if pp.get("nota") else 0) + \
                (60 if not calc["payments_pct_ok"] else 0) + self._note_h(s, cw)
            # vertical: indicadores arriba; horizontal: indicadores a la derecha de la tabla
            groups = _paginate(rows, body(s) - (150 if vertical else 40), body(s, False) - 40, tail=tail)
            for i, g in enumerate(groups):
                out.append(page({"pay_rows": g}, i, len(groups)))
        elif layout == "soporte":
            desc_w = cw - 230 - 110 - 110
            rows = [dict(ln, h=14 + 17 * max(_lines(ln.get("descripcion"), desc_w, 12.5), _lines(ln.get("concepto"), 210, 12.5, True), 1),
                         _path="/soporte/%d" % k) for k, ln in enumerate(calc["support"])]
            groups = _paginate(rows, body(s) - 120, body(s, False) - 40, tail=100 + self._note_h(s, cw))
            for i, g in enumerate(groups):
                out.append(page({"sup_rows": g}, i, len(groups)))
        elif layout == "opcionales":
            rows = [dict(ln, h=14 + 17 * max(_lines(ln.get("descripcion"), cw - 420, 12.5), 1), _path="/opcionales/%d" % k)
                    for k, ln in enumerate(calc["optional"])]
            groups = _paginate(rows, body(s) - 40, body(s, False) - 40, tail=80)
            for i, g in enumerate(groups):
                out.append(page({"opt_rows": g}, i, len(groups)))
        elif layout == "alcance":
            out += self._prepare_scope(s, c, calc, page, body, cw)
        elif layout == "condiciones":
            items = [dict(it, _path="%s/items/%d" % (base, k) if base else "") for k, it in enumerate(s["items"])]
            if not items:
                items = [{"titulo": "", "texto": p, "_path": ""} for p in self._policies()]
            col_w = cw / 2 - 50
            blocks = [{"h": max(_lines(a.get("titulo"), col_w, 14, True) * 20 + _lines(a.get("texto"), col_w, 13) * 19
                                for a in row if a) + 22, "row": row + [None] * (2 - len(row))}
                      for row in _chunks(items, 2)]
            groups = _paginate(blocks, body(s) - 250, body(s, False))
            for i, g in enumerate(groups):
                out.append(page({"crows2": [b["row"] for b in g], "show_terms": i == 0}, i, len(groups)))
        elif layout == "cierre":
            items = [dict(it, _path="%s/items/%d" % (base, k) if base else "") for k, it in enumerate(s["items"])]
            out.append(dict(s, last=True, crows=_grid(items[:6], 3)))
        elif layout == "html":
            out.append(dict(s, last=True, safe_html=Markup(html_sanitize(s.get("html") or "", sanitize_style=False,
                                                                         strip_classes=False))))
        elif layout == "tabla":
            tabla = s.get("tabla") or {}
            cols = tabla.get("columnas") or []
            col_w = cw / max(len(cols), 1) - 16
            rows = [{"h": 14 + 17 * max([_lines(str(cell), col_w, 12.5) for cell in (r or [])] + [1]), "cells": r,
                     "_path": "%s/tabla/filas/%d" % (base, k) if base else ""}
                    for k, r in enumerate(tabla.get("filas") or [])]
            head = 14 + 17 * max([_lines(str(h), col_w, 12.5, True) for h in cols] + [1])
            groups = _paginate(rows, body(s) - head, body(s, False) - head, tail=self._note_h(s, cw))
            for i, g in enumerate(groups):
                out.append(page({"t_cols": cols, "t_rows": g}, i, len(groups)))
        elif layout == "resumen":
            concepts = [ln.get("concepto") for ln in calc["lines"] if ln.get("concepto")]
            out.append(dict(s, last=True, concepts=_grid(concepts[:24], 3 if vertical else 4)))
        else:
            out.append(dict(s, last=True))
        return out

    def _prepare_investment(self, s, c, calc, vertical, page, body):
        """Tabla de inversión agrupada por tipo, con subtotales, paginada por altura (nunca corta los totales)."""
        geo = self._geometry()
        cw = geo["CW"]
        concept_w = 200 if vertical else 270
        desc_w = cw - 26 - concept_w - 70 - 110 - 30
        groups = {}
        for ln in calc["lines"]:
            groups.setdefault(ln.get("tipo") if ln.get("tipo") in TIPO_TITLES else "otro", []).append(ln)
        order = [k for k in TIPO_TITLES if k in groups]
        grouped = len(order) > 1
        rows = []
        for tipo in order:
            lines = groups[tipo]
            if grouped:
                rows.append({"kind": "group", "label": TIPO_TITLES[tipo], "tipo": tipo, "h": 32, "keep_next": True,
                             "count": len(lines)})
            for ln in lines:
                rows.append(dict(ln, kind="line", _path="/inversion/%d" % (ln["n"] - 1), h=14 + 17 * max(
                    _lines(ln.get("descripcion"), desc_w, 12), _lines(ln.get("concepto"), concept_w - 20, 12.5, True), 1)))
            if grouped:
                rows.append({"kind": "subtotal", "label": "Subtotal %s" % TIPO_TITLES[tipo].lower(), "h": 29,
                             "value_fmt": pricing.money(sum(x["value"] for x in lines))})
        notes = c.get("notas_inversion") or []
        tail = 3 * 32 + 90 + sum(6 + _lines(n, cw, 10.5) * 15 for n in notes) + self._note_h(s, cw)
        k = 0
        for r in rows:
            if r["kind"] == "line":
                k += 1
                r["disp_n"] = k
        pages = _paginate(rows, body(s) - 96 - 34, body(s, False) - 34, tail=tail)
        dist = []
        if calc["subtotal"]:
            for tipo in order:
                val = sum(x["value"] for x in groups[tipo])
                pct = val * 100.0 / calc["subtotal"]
                dist.append({"tipo": tipo, "label": TIPO_TITLES[tipo], "pct": pct, "pct_fmt": pricing.pct(round(pct)),
                             "value_fmt": pricing.money(val)})
        return [page({"inv_rows": g, "dist": dist, "kpis": i == 0}, i, len(pages)) for i, g in enumerate(pages)]

    def _prepare_scope(self, s, c, calc, page, body, cw):
        inc = c["alcance"]["incluye"] or [ln.get("concepto") for ln in calc["lines"] if ln.get("concepto")]
        exc = c["alcance"]["no_incluye"]
        src_inc = "/alcance/incluye" if c["alcance"]["incluye"] else "/inversion"
        col_w = cw / 2 - 70
        a = [{"text": t, "h": 10 + _lines(t, col_w, 13.5) * 20, "_path": "%s/%d" % (src_inc, k)} for k, t in enumerate(inc)]
        b = [{"text": t, "h": 10 + _lines(t, col_w, 13.5) * 20, "_path": "/alcance/no_incluye/%d" % k} for k, t in enumerate(exc)]
        pa = _paginate(a, body(s) - 70, body(s, False) - 70)
        pb = _paginate(b, body(s) - 70, body(s, False) - 70, tail=self._note_h(s, cw))
        n = max(len(pa), len(pb))
        return [page({"inc": pa[i] if i < len(pa) else [], "exc": pb[i] if i < len(pb) else []}, i, n) for i in range(n)]

    @staticmethod
    def _start(meta):
        try:
            y, m = (meta.get("fecha_inicio") or "").split("-")[:2]
            return int(y), int(m)
        except ValueError:
            return None

    def _period(self, f, meta):
        a, b = f["mes_inicio"], f["mes_fin"]
        txt = "Mes %d" % a if a == b else "Mes %d-%d" % (a, b)
        st = self._start(meta)
        if st:
            def lbl(k):
                mm = (st[1] - 1 + k - 1) % 12
                yy = st[0] + (st[1] - 1 + k - 1) // 12
                return "%s %d" % (MONTHS[mm], yy)
            txt += " — %s" % (lbl(a) if a == b else "%s–%s" % (lbl(a), lbl(b)))
        return txt

    def _gantt(self, c, vertical=False):
        meta = c["meta"]
        n = max([meta.get("duracion_meses") or 0] + [f["mes_fin"] for f in c["fases"]] + [1])
        st = self._start(meta)
        months = []
        for k in range(1, n + 1):
            lbl = ["M%d" % k]
            if st:
                lbl.append(MONTHS[(st[1] - 1 + k - 1) % 12])
            months.append(lbl)
        years = []
        if st:
            for k in range(1, n + 1):
                yy = st[0] + (st[1] - 1 + k - 1) // 12
                if years and years[-1]["year"] == yy:
                    years[-1]["span"] += 1
                else:
                    years.append({"year": yy, "span": 1})
        rows = []
        for k, f in enumerate(c["fases"]):
            cells = []
            for m in range(1, n + 1):
                on = f["mes_inicio"] <= m <= f["mes_fin"]
                cells.append({"on": on, "first": on and m == f["mes_inicio"], "end": on and m == f["mes_fin"]})
            rows.append({"name": f.get("nombre"), "nuevo": f.get("nuevo"), "num": k + 1, "cells": cells,
                         "period": self._period(f, meta), "_path": "/fases/%d" % k})
        return {"months": months, "years": years, "g_rows": rows, "name_w": 250 if vertical else 360,
                "show_period": True}

    # ------------------------------------------------------------------ mapa de páginas (para el agente)
    def get_page_map(self, data=None):
        """Qué hay en cada página del PDF y con qué ruta del JSON se edita. Odoo lo arma en cada mensaje."""
        self.ensure_one()
        data = data or self.get_render_data()
        pages = []
        for s in data["slides"]:
            layout = s["layout"]
            title = s.get("titulo") or SECTION_LABELS.get(layout, layout)
            elements = []

            def add(path, label):
                if path:
                    elements.append({"path": path, "label": (label or "").strip()[:90]})

            for row in s.get("rows") or []:
                for it in row:
                    if it:
                        add(it.get("_path"), it.get("titulo") or it.get("texto"))
            for row in s.get("step_rows") or []:
                for it in row:
                    if it:
                        add(it.get("_path"), it.get("titulo"))
            for it in s.get("steps") or []:
                add(it.get("_path"), it.get("titulo"))
            for it in (s.get("col_a") or []) + (s.get("col_b") or []):
                add(it.get("_path"), it.get("titulo"))
            for r in s.get("inv_rows") or []:
                if r["kind"] == "line":
                    add(r["_path"], "%s %s" % (r.get("concepto"), r["value_fmt"]))
            for r in s.get("sup_rows") or []:
                add(r["_path"], "%s %s" % (r.get("concepto"), r["value_fmt"]))
            for r in s.get("opt_rows") or []:
                add(r["_path"], "%s %s" % (r.get("concepto"), r["value_fmt"]))
            for r in s.get("g_rows") or []:
                add(r["_path"], r["name"])
            for r in s.get("t_rows") or []:
                add(r["_path"], " | ".join(str(x) for x in (r["cells"] or [])[:3]))
            for r in (s.get("inc") or []) + (s.get("exc") or []):
                add(r["_path"], r["text"])
            for row in (s.get("crows") or []) + (s.get("crows2") or []):
                for it in row:
                    if it:
                        add(it.get("_path"), it.get("titulo") or it.get("texto"))
            pages.append({
                "page": s["page"], "layout": layout, "title": title, "path": s.get("path") or "",
                "auto": s.get("src") is None, "cont": bool(s.get("cont")),
                "source": DATA_SOURCES.get(layout, ""), "elements": elements,
            })
        return pages

    def get_page_map_text(self, pages=None):
        pages = pages or self.get_page_map()
        out = []
        for p in pages:
            head = "Pág. %d · %s «%s»" % (p["page"], p["layout"], p["title"])
            if p["auto"]:
                head += " (automática: se quita poniendo /meta/estructura_automatica en false, o agregando la " \
                        "diapositiva {\"layout\": \"%s\", \"oculta\": true})" % p["layout"]
            elif p["path"]:
                head += " → %s" % p["path"]
            if p["source"]:
                head += " · datos en %s" % p["source"]
            out.append(head)
            for e in p["elements"]:
                out.append("    · «%s» → %s" % (e["label"], e["path"]))
        return "\n".join(out)

    def pages_for_paths(self, paths, pages=None):
        """Páginas en las que se ve alguna de las rutas (para saltar a lo que cambió)."""
        pages = pages or self.get_page_map()
        roots = {"portada": "/meta", "plan_pagos": "/plan_pagos", "alcance": "/alcance", "roadmap": "/fases",
                 "metodologia": "/fases"}
        found = []
        for p in pages:
            refs = [e["path"] for e in p["elements"]] + [r for r in (p["path"], roots.get(p["layout"])) if r]
            if any(content_lib.is_related(path, r) for path in paths for r in refs):
                found.append(p["page"])
        return found

    # ------------------------------------------------------------------ revisión de completitud
    def get_review(self, data=None):
        """Lista de lo que le falta a la propuesta para estar completa: secciones, datos y textos pendientes."""
        self.ensure_one()
        data = data or self.get_render_data()
        c, calc = data["c"], data["calc"]
        visible = [s for s in c["diapositivas"] if not s.get("oculta")]
        pages = self.get_page_map(data)
        out = []

        def first_page(layout=None, path=None):
            for p in pages:
                if (layout and p["layout"] == layout) or (path and p["path"] == path):
                    return p["page"]
            return False

        for _key, name, layouts, words in content_lib.REQUIRED_SECTIONS:
            ok = any(s["layout"] in layouts or any(w in (s.get("titulo") or "").lower() for w in words)
                     for s in visible)
            if not ok:
                out.append({"level": "warning", "text": "Falta la sección: %s." % name, "page": False})
        if not calc["lines"]:
            out.append({"level": "danger", "text": "La oferta no tiene valores de inversión.", "page": False})
        if not c["fases"]:
            out.append({"level": "warning", "text": "No hay fases: la metodología y el roadmap salen vacíos.", "page": False})
        if calc["payments"] and not calc["payments_pct_ok"]:
            out.append({"level": "danger", "text": "Los porcentajes del plan de pagos suman %g%%." % calc["payments_pct_sum"],
                        "page": first_page("plan_pagos")})
        if not c["alcance"]["no_incluye"]:
            out.append({"level": "warning", "text": "No está definido qué NO incluye la oferta (/alcance/no_incluye).",
                        "page": first_page("alcance")})
        meta = c["meta"]
        for key, label in (("numero", "el número de la propuesta"), ("fecha_inicio", "la fecha de inicio (AAAA-MM)"),
                           ("vigencia_dias", "la vigencia de la oferta")):
            if not meta.get(key):
                out.append({"level": "info", "text": "Falta %s (/meta/%s)." % (label, key), "page": 1})
        if any(s["layout"] == "logos" for s in visible) and not data["ctx"]["has_logos"]:
            out.append({"level": "info", "text": "No hay logos de clientes cargados: la página de logos se omitió.",
                        "page": False})
        for i, s in enumerate(c["diapositivas"]):
            if s.get("oculta"):
                continue
            empty = (s["layout"] in ("tarjetas", "pasos", "equipo", "linea_tiempo") and not s["items"]) or (
                s["layout"] == "cifras" and not (s["cifras"] or s["datos"] or s["parrafos"]))
            if empty:
                out.append({"level": "warning", "text": "La página «%s» está vacía." % (s.get("titulo") or s["layout"]),
                            "page": first_page(path="/diapositivas/%d" % i)})
        mark = content_lib.PENDING_MARK
        pend = []
        for i, s in enumerate(c["diapositivas"]):
            if not s.get("oculta") and mark in json.dumps(s, ensure_ascii=False):
                pend.append(first_page(path="/diapositivas/%d" % i))
        for key, layout in (("meta", "portada"), ("fases", "metodologia"), ("inversion", "inversion"),
                            ("soporte", "soporte"), ("plan_pagos", "plan_pagos"), ("alcance", "alcance")):
            if mark in json.dumps(c.get(key), ensure_ascii=False):
                pend.append(first_page(layout))
        pend = sorted({p for p in pend if p})
        if pend:
            out.append({"level": "warning", "text": "Hay datos %s en %s %s." % (
                mark, "la página" if len(pend) == 1 else "las páginas", ", ".join(str(p) for p in pend)),
                "page": pend[0]})
        return out

    @staticmethod
    def _css(p):
        return """
.ofx{font-family:'OfxFont','Lato','Helvetica Neue',Arial,sans-serif;color:%(text)s;-webkit-font-smoothing:antialiased;}
.ofx *{box-sizing:border-box;}
.ofx table,.ofx table td,.ofx table th{border:0 none;}
.ofx .sym{font-family:'DejaVu Sans',Arial,sans-serif;}
.ofx .slide{position:relative;width:%(W)spx;height:%(H)spx;overflow:hidden;page-break-after:always;padding:%(pad)s;background:#fff;}
.ofx.o_preview{background:#d9dde4;padding:20px 0;}
.ofx.o_preview .slide{margin:0 auto 20px auto;box-shadow:0 4px 18px rgba(0,0,0,.18);}
.ofx.o_preview [data-path]{cursor:pointer;}
.ofx.o_preview [data-path]:hover{outline:2px dashed %(sec_soft)s;outline-offset:2px;}
.ofx.o_preview .ofx-sel{outline:3px solid #f0ad4e !important;outline-offset:2px;}
.ofx.o_preview .slide.ofx-flash{box-shadow:0 0 0 5px #f0ad4e,0 4px 18px rgba(0,0,0,.18);}
/* encabezado y pie de página */
.ofx .topbar{position:absolute;left:0;top:0;width:%(W)spx;height:6px;background:%(primary)s;}
.ofx .topbar span{display:block;width:120px;height:6px;background:%(secondary)s;}
.ofx .hd{position:absolute;left:%(padl)spx;right:%(padr)spx;top:20px;height:24px;font-size:10px;color:#8a93a3;letter-spacing:.4px;}
.ofx .hd td{vertical-align:middle;padding:0;}
.ofx .hd img{max-height:22px;max-width:120px;}
.ofx .ft{position:absolute;left:%(padl)spx;right:%(padr)spx;bottom:16px;height:18px;font-size:9.5px;color:#9aa3b2;border-top:1px solid %(line)s;padding-top:5px;}
.ofx .ft b{color:%(primary)s;font-weight:600;}
/* títulos */
.ofx .kick{font-size:11px;font-weight:600;letter-spacing:1.6px;text-transform:uppercase;color:%(secondary)s;margin:0 0 4px 0;}
.ofx h1{font-family:'OfxHead','OfxFont',Arial,sans-serif;font-weight:300;color:%(primary)s;font-size:34px;margin:0;line-height:1.17;}
.ofx .tbar{width:56px;height:4px;background:%(secondary)s;margin:10px 0 12px 0;border-radius:2px;}
.ofx h2{font-weight:400;color:%(secondary)s;font-size:17px;margin:0 0 10px 0;line-height:1.35;}
.ofx .intro{font-size:15px;line-height:1.5;margin:0 0 14px 0;}
.ofx .badge{display:inline-block;background:%(secondary)s;color:#fff;font-size:8.5px;font-weight:700;padding:2px 6px;border-radius:3px;letter-spacing:.6px;vertical-align:middle;margin-left:6px;}
/* tarjetas */
.ofx .card-tab{width:100%%;border-collapse:separate;border-spacing:14px;margin:-14px;table-layout:fixed;}
.ofx .card{display:table-cell;position:static;min-width:0;vertical-align:top;padding:16px 18px;border-radius:%(r)spx;font-size:13.5px;line-height:1.45;}
.ofx .card.claro{background:%(soft)s;border:1px solid %(card_border)s;border-top:4px solid %(primary)s;}
.ofx .card.azul{background:%(primary)s;color:#fff;border-top:4px solid %(secondary)s;}
.ofx .card .ct{font-size:16.5px;font-weight:600;margin-bottom:6px;line-height:1.3;}
.ofx .card.claro .ct{color:%(primary)s;}
.ofx .card ul{margin:6px 0 0 0;padding-left:16px;}
.ofx .card li{margin-bottom:2px;}
.ofx .card .cn{font-size:11px;font-weight:700;color:%(secondary)s;letter-spacing:1px;}
.ofx .card.azul .cn{color:%(sec_soft)s;}
/* notas */
.ofx .nota{margin-top:18px;padding:12px 16px;border-radius:%(r2)spx;font-size:13.5px;line-height:1.45;}
.ofx .nota.info{background:%(soft)s;border-left:4px solid %(primary)s;}
.ofx .nota.alerta{background:%(highlight)s;border-left:4px solid #e0b100;}
/* tablas */
.ofx table.grid{width:100%%;border-collapse:collapse;font-size:12px;line-height:1.4;}
.ofx table.grid th{background:%(primary)s;color:#fff;font-weight:600;padding:8px 9px;text-align:left;font-size:11.5px;letter-spacing:.3px;}
.ofx table.grid td{padding:7px 9px;border-bottom:1px solid %(line)s;vertical-align:top;}
.ofx table.grid tr.alt td{background:#f7f9fc;}
.ofx table.grid.compact td{padding:5px 9px;}
.ofx table.grid td.num,.ofx table.grid th.num{text-align:right;white-space:nowrap;}
.ofx table.grid tr.grp td{background:%(soft)s;color:%(primary)s;font-weight:700;font-size:11.5px;letter-spacing:.6px;text-transform:uppercase;border-bottom:2px solid %(card_border)s;padding-top:9px;}
.ofx table.grid tr.sub td{color:%(primary)s;font-weight:600;font-size:11.5px;border-bottom:1px solid %(card_border)s;}
.ofx table.grid tr.tot td{background:%(soft)s;font-weight:700;color:%(primary)s;padding:8px 9px;}
.ofx table.grid tr.gtot td{background:%(primary)s;color:#fff;font-weight:700;font-size:13.5px;padding:9px;}
.ofx .dot{display:inline-block;width:9px;height:9px;border-radius:5px;margin-right:6px;vertical-align:middle;}
/* indicadores */
.ofx .kpis{width:100%%;border-collapse:separate;border-spacing:12px 0;margin:0 -12px 18px -12px;table-layout:fixed;}
.ofx .kpi{background:%(soft)s;border-radius:%(r)spx;padding:12px 16px;vertical-align:top;border:1px solid %(card_border)s;}
.ofx .kpi.dark{background:%(primary)s;color:#fff;border-color:%(primary)s;}
.ofx .kpi .kl{font-size:10.5px;letter-spacing:1px;text-transform:uppercase;color:%(secondary)s;font-weight:600;}
.ofx .kpi.dark .kl{color:%(sec_soft)s;}
.ofx .kpi .kv{font-size:22px;font-weight:600;color:%(primary)s;margin-top:4px;white-space:nowrap;}
.ofx .kpi.dark .kv{color:#fff;}
.ofx .kpi .ks{font-size:11px;color:#6b7383;margin-top:2px;}
.ofx .kpi.dark .ks{color:%(sec_soft)s;}
.ofx .distbar{width:100%%;border-collapse:collapse;height:14px;margin:16px 0 6px 0;border-radius:7px;}
.ofx .legend{font-size:10.5px;color:#4b5363;}
.ofx .legend span{margin-right:14px;white-space:nowrap;}
/* pasos */
.ofx .step{vertical-align:top;border-top:3px solid %(primary)s;padding:12px 8px;font-size:13.5px;line-height:1.45;}
.ofx .step .sn{display:inline-block;width:30px;height:30px;border-radius:15px;background:%(primary)s;color:#fff;text-align:center;line-height:30px;font-size:12px;font-weight:700;margin-bottom:6px;}
.ofx .step .st{color:%(primary)s;font-size:17px;font-weight:600;margin:2px 0 6px 0;line-height:1.3;}
.ofx .arrow{width:22px;text-align:center;color:%(secondary)s;font-size:22px;vertical-align:middle;}
/* línea de tiempo */
.ofx .tl{width:100%%;border-collapse:collapse;}
.ofx .tl td{vertical-align:top;padding:0 0 14px 0;font-size:13.5px;line-height:1.45;}
.ofx .tl .tn{width:48px;}
.ofx .tl .tn span{display:inline-block;width:32px;height:32px;border-radius:16px;background:%(primary)s;color:#fff;text-align:center;line-height:32px;font-weight:700;font-size:13px;}
.ofx .tl .tt{color:%(primary)s;font-size:16.5px;font-weight:600;line-height:1.3;}
.ofx .tl .tp{color:%(secondary)s;font-size:10.5px;font-weight:600;letter-spacing:.8px;text-transform:uppercase;margin-bottom:2px;}
.ofx .tl .te{font-size:11.5px;color:#6b7383;margin-top:3px;}
/* gantt */
.ofx table.gantt{width:100%%;border-collapse:collapse;table-layout:fixed;font-size:11.5px;}
.ofx table.gantt th{background:%(primary)s;color:#fff;font-weight:600;text-align:center;padding:5px 0;font-size:10.5px;border-left:1px solid %(overlay2)s;}
.ofx table.gantt th.yr{background:%(secondary)s;font-size:10px;letter-spacing:1px;}
.ofx table.gantt th.nm{text-align:left;padding-left:10px;}
.ofx table.gantt td{border-bottom:1px solid %(line)s;border-left:1px solid %(line)s;padding:0;vertical-align:middle;}
.ofx table.gantt td.nm{padding:4px 10px 4px 6px;border-left:none;}
.ofx table.gantt td.nm .gn{display:inline-block;width:20px;height:20px;border-radius:10px;background:%(soft)s;color:%(primary)s;font-weight:700;font-size:10px;text-align:center;line-height:20px;margin-right:6px;vertical-align:middle;}
.ofx table.gantt td.nm .gp{font-size:9.5px;color:#8a93a3;margin-left:26px;}
.ofx .bar{height:16px;background:%(primary)s;margin:0 -1px;}
.ofx .bar.nuevo{background:%(secondary)s;}
.ofx .bar.first{border-radius:8px 0 0 8px;margin-left:4px;}
.ofx .bar.end{border-radius:0 8px 8px 0;margin-right:4px;}
.ofx .bar.first.end{border-radius:8px;}
/* portada */
.ofx .cover{width:%(W)spx;height:%(H)spx;border-collapse:collapse;}
.ofx .cover-img{background-color:%(primary)s;background-size:cover;background-position:center;vertical-align:bottom;padding:0;}
.ofx .cover-ov{background:%(overlay)s;}
.ofx .cover-title{font-family:'OfxHead','OfxFont',Arial,sans-serif;color:#fff;font-size:40px;font-weight:300;line-height:1.15;}
.ofx .cover-client{color:#fff;font-size:26px;font-weight:600;margin-top:10px;line-height:1.2;}
.ofx .cover-sub{color:%(sec_soft)s;font-size:16px;margin-top:10px;}
.ofx .logo-box{display:inline-block;background:#fff;padding:14px 18px;border-radius:%(r2)spx;}
.ofx .ficha{width:100%%;border-collapse:collapse;font-size:12.5px;}
.ofx .ficha td{padding:9px 0;border-bottom:1px solid %(line)s;vertical-align:top;}
.ofx .ficha td.fl{color:%(secondary)s;font-size:10px;font-weight:600;letter-spacing:1px;text-transform:uppercase;width:42%%;padding-top:11px;}
.ofx .ficha td.fv{color:%(primary)s;font-weight:600;}
.ofx .pill{display:inline-block;padding:7px 14px;border-radius:16px;font-size:11.5px;color:#fff;background:%(secondary)s;font-weight:600;letter-spacing:.4px;}
/* índice */
.ofx .toc{width:100%%;border-collapse:collapse;}
.ofx .toc td{padding:9px 0;border-bottom:1px solid %(line)s;font-size:15px;vertical-align:middle;}
.ofx .toc td.tn{width:46px;color:%(secondary)s;font-weight:700;font-size:13px;}
.ofx .toc td.tt{color:%(primary)s;}
.ofx .toc td.tpg{width:40px;text-align:right;color:%(secondary)s;font-weight:600;}
/* alcance */
.ofx .scope td.col{vertical-align:top;border-radius:%(r)spx;padding:16px 18px;}
.ofx .scope .yes{background:%(soft)s;border:1px solid %(card_border)s;}
.ofx .scope .no{background:#fbf6f4;border:1px solid #edd9d2;}
.ofx .scope .sh{font-size:15px;font-weight:700;margin-bottom:10px;}
.ofx .scope .yes .sh{color:%(primary)s;}
.ofx .scope .no .sh{color:#9b3d2a;}
.ofx .scope table.li{width:100%%;border-collapse:collapse;}
.ofx .scope table.li td{padding:4px 0;font-size:13.5px;line-height:1.45;vertical-align:top;}
.ofx .scope .ic{width:26px;}
.ofx .scope .ic span{display:inline-block;width:18px;height:18px;border-radius:9px;text-align:center;line-height:18px;font-size:11px;color:#fff;}
.ofx .scope .yes .ic span{background:%(primary)s;}
.ofx .scope .no .ic span{background:#c0573f;}
/* firmas */
.ofx .sign td.sg{vertical-align:top;padding:18px 20px;border:1px solid %(card_border)s;border-radius:%(r)spx;background:%(soft)s;}
.ofx .sign .sl{height:70px;border-bottom:1px solid %(primary)s;}
.ofx .sign .sf{font-size:11px;color:#6b7383;padding-top:8px;}
.ofx .sign .sk{font-size:11px;font-weight:700;letter-spacing:1px;text-transform:uppercase;color:%(secondary)s;margin-bottom:12px;}
.ofx .big{font-family:'OfxHead','OfxFont',Arial,sans-serif;font-size:50px;font-weight:300;color:%(primary)s;line-height:1;}
.ofx .bigl{font-size:12px;color:#6b7383;margin:4px 0 18px 0;}
.ofx .muted{color:#6b7383;}
.ofx .hl{color:%(primary)s;}
.ofx .chip{background:%(soft)s;border-radius:4px;padding:6px 10px;font-size:12px;color:%(primary)s;border-left:3px solid %(secondary)s;}
.ofx .dec{border-radius:%(r)spx;background-size:cover;background-position:center;}
/* variantes de tarjetas */
.ofx.st-c-solida .card.claro{background:%(card)s;border:none;}
.ofx.st-c-solida .card.azul{border-top:none;}
.ofx.st-c-contorno .card.claro{background:#fff;border:1.5px solid %(card_border)s;}
.ofx.st-c-contorno .card.azul{background:#fff;color:%(text)s;border:2px solid %(primary)s;}
.ofx.st-c-contorno .card.azul .ct{color:%(primary)s;}
.ofx.st-c-contorno .card.azul .cn{color:%(secondary)s;}
.ofx.st-c-sombra .card.claro{background:#fff;border:1px solid #edf0f5;-webkit-box-shadow:0 3px 12px rgba(20,30,50,.12);box-shadow:0 3px 12px rgba(20,30,50,.12);}
.ofx.st-c-sombra .card.azul{border-top:none;-webkit-box-shadow:0 3px 12px rgba(20,30,50,.18);box-shadow:0 3px 12px rgba(20,30,50,.18);}
.ofx.st-c-sombra .kpi{background:#fff;border-color:#edf0f5;-webkit-box-shadow:0 2px 8px rgba(20,30,50,.10);box-shadow:0 2px 8px rgba(20,30,50,.10);}
.ofx.st-c-sombra .kpi.dark{background:%(primary)s;}
/* variantes del encabezado de página */
.ofx.st-h-banda .topbar{height:%(band)spx;}
.ofx.st-h-banda .topbar span{height:%(band)spx;width:8px;}
.ofx.st-h-banda .hd{top:%(hd_top)spx;color:#fff;}
.ofx.st-h-banda .hd b{color:#fff;}
.ofx.st-h-banda .hd img{background:#fff;padding:3px 8px;border-radius:4px;max-height:26px;}
.ofx.st-h-minimo .topbar{display:none;}
/* variantes de títulos */
.ofx.st-t-simple .tbar{display:none;}
.ofx.st-t-simple .kick{display:none;}
.ofx .secno{font-family:'OfxHead','OfxFont',Arial,sans-serif;font-size:54px;font-weight:300;color:%(sec_soft)s;line-height:1;padding-right:18px;vertical-align:top;width:1%%;white-space:nowrap;}
/* variantes de tablas */
.ofx.st-tb-claro table.grid th{background:transparent;color:%(primary)s;border-bottom:2px solid %(primary)s;}
.ofx.st-tb-claro table.grid tr.gtot td{background:%(soft)s;color:%(primary)s;border-top:2px solid %(primary)s;}
.ofx.st-tb-claro table.gantt th{background:%(soft)s;color:%(primary)s;}
.ofx.st-tb-claro table.gantt th.yr{background:%(card)s;}
""" % p


class OdoneOfferVersionLine(models.Model):
    _name = "odone.offer.version.line"
    _description = "Valor de la oferta con IA"
    _order = "kind, sequence, id"

    version_id = fields.Many2one("odone.offer.version", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection([("inversion", "Inversión"), ("opcionales", "Opcional"), ("soporte", "Soporte")],
                            string="Sección", required=True, default="inversion")
    concepto = fields.Char("Concepto", required=True)
    descripcion = fields.Text("Descripción")
    usuarios = fields.Char("Usuarios")
    horas = fields.Float("Horas", help="Si el valor es 0 se calcula como horas × tarifa.")
    valor = fields.Float("Valor sin IVA", digits=(16, 0))
    tipo = fields.Selection(TIPOS, string="Tipo", default="implementacion")
    periodicidad = fields.Char("Periodicidad")
    nuevo = fields.Boolean("Nuevo")

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        if not self.env.context.get("odone_no_sync"):
            recs.version_id._sync_lines_to_json()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get("odone_no_sync"):
            self.version_id._sync_lines_to_json()
        return res

    def unlink(self):
        versions = self.version_id
        res = super().unlink()
        if not self.env.context.get("odone_no_sync"):
            versions.exists()._sync_lines_to_json()
        return res
