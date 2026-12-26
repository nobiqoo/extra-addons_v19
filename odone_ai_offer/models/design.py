import base64
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..lib import ai_client, content as content_lib, pdf_images, styles

_logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 30 * 1024 * 1024

DESIGN_SYSTEM_PROMPT = """Eres director de arte y preventa senior de una firma de consultoría Odoo en Colombia.
Recibes uno o varios documentos de diseño o propuestas comerciales de referencia (PDF o imágenes).
Analízalos visualmente y en contenido, y devuelve UN único objeto JSON con esta forma:
{
 "nombre_sugerido": "nombre corto del diseño",
 "paleta": {"primario": "#hex (títulos, tarjetas oscuras, tablas)", "secundario": "#hex (subtítulos/acentos)",
            "tarjeta": "#hex (fondo de tarjetas claras)", "texto": "#hex", "resaltado": "#hex (cajas de nota/alerta)"},
 "fuente": "tipografía del texto, la más parecida entre: %(fonts)s",
 "fuente_titulos": "tipografía de los títulos si es distinta (misma lista; vacío si es la misma)",
 "orientacion": "vertical | horizontal (según las páginas de la referencia)",
 "estilo": {"portada": "...", "tarjetas": "...", "encabezado": "...", "titulos": "...", "tablas": "...", "esquinas": "..."},
 "imagenes": {"portada": <número de la imagen candidata que sirve de portada o null>,
              "decorativa": <número de la imagen candidata para páginas de texto o null>},
 "reglas_diseno": ["reglas concretas para reproducir este estilo: orden típico de secciones, cuándo usar tarjetas oscuras vs claras, densidad de texto, uso de badges, notas destacadas, etc."],
 "tono": "descripción del tono de redacción",
 "oferta_ejemplo": <la propuesta de referencia reconstruida completa en el esquema de abajo, diapositiva por diapositiva, con sus textos, fases, inversión, alcance, plan de pagos y soporte>
}
Para "estilo" elige, para cada clave, la variante que más se parezca a la referencia:
%(styles)s
Esquema de la oferta:
%(schema)s
Layouts disponibles para "diapositivas":
%(layouts)s
Responde solo el JSON."""


class OdoneOfferDesign(models.Model):
    _name = "odone.offer.design"
    _description = "Diseño base de ofertas"
    _order = "sequence, id"

    name = fields.Char("Nombre", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    is_default = fields.Boolean("Por defecto")
    description = fields.Text("Cuándo usarlo", help="Ej.: implementaciones grandes, RFP formales, ofertas cortas…")
    orientation = fields.Selection(
        [("vertical", "Vertical (carta)"), ("horizontal", "Horizontal (diapositivas 16:9)")],
        string="Orientación de las páginas", default="vertical", required=True)
    source_attachment_ids = fields.Many2many(
        "ir.attachment", "odone_offer_design_source_rel", "design_id", "attachment_id",
        string="Ofertas / diseños de referencia", help="PDF o imágenes de ofertas reales que sirven de base.")
    color_primary = fields.Char("Color primario", default="#1F3A6B")
    color_secondary = fields.Char("Color secundario", default="#2E5C9A")
    color_card = fields.Char("Color tarjeta", default="#E8EEF7")
    color_text = fields.Char("Color texto", default="#2B2F38")
    color_highlight = fields.Char("Color resaltado", default="#FCF3C7")
    font_family = fields.Selection(styles.FONT_SELECTION, string="Tipografía", default="Raleway")
    font_heading = fields.Selection(styles.FONT_SELECTION, string="Tipografía de títulos",
                                    help="Vacío = la misma del texto. Útil para títulos en serif.")
    # variantes de estilo: cambian la forma de la propuesta, no solo los colores
    style_cover = fields.Selection(styles.STYLE_OPTIONS["portada"], string="Portada",
                                   default=styles.STYLE_DEFAULTS["portada"], required=True)
    style_cards = fields.Selection(styles.STYLE_OPTIONS["tarjetas"], string="Tarjetas",
                                   default=styles.STYLE_DEFAULTS["tarjetas"], required=True)
    style_header = fields.Selection(styles.STYLE_OPTIONS["encabezado"], string="Encabezado de página",
                                    default=styles.STYLE_DEFAULTS["encabezado"], required=True)
    style_titles = fields.Selection(styles.STYLE_OPTIONS["titulos"], string="Títulos",
                                    default=styles.STYLE_DEFAULTS["titulos"], required=True)
    style_tables = fields.Selection(styles.STYLE_OPTIONS["tablas"], string="Tablas",
                                    default=styles.STYLE_DEFAULTS["tablas"], required=True)
    style_corners = fields.Selection(styles.STYLE_OPTIONS["esquinas"], string="Esquinas",
                                     default=styles.STYLE_DEFAULTS["esquinas"], required=True)
    cover_image = fields.Image("Imagen de portada", max_width=1600, max_height=1600)
    decor_image = fields.Image("Imagen decorativa", max_width=1600, max_height=1600,
                               help="Se usa en diapositivas texto+imagen y destacadas.")
    image_ids = fields.One2many("odone.offer.design.image", "design_id", string="Imágenes de la referencia")
    rules = fields.Text("Reglas de diseño y tono", help="Se entregan a la IA cada vez que construye una oferta.")
    example_json = fields.Text("Oferta de ejemplo (JSON)",
                               help="Estructura completa de referencia extraída por la IA o cargada a mano.")
    analysis_date = fields.Datetime("Analizado el", readonly=True)
    offer_count = fields.Integer(compute="_compute_offer_count")

    def _compute_offer_count(self):
        data = self.env["odone.offer"]._read_group([("design_id", "in", self.ids)], ["design_id"], ["__count"])
        counts = {d.id: c for d, c in data}
        for rec in self:
            rec.offer_count = counts.get(rec.id, 0)

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs.filtered("source_attachment_ids").action_extract_images()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if "source_attachment_ids" in vals:
            # al cambiar las referencias se vuelven a sacar sus imágenes candidatas
            self.filtered("source_attachment_ids").action_extract_images()
        return res

    @api.model
    def _get_default(self):
        return self.search([("is_default", "=", True)], limit=1) or self.search([], limit=1)

    # ------------------------------------------------------------------ imágenes de la referencia
    def action_extract_images(self):
        """Saca las fotos e ilustraciones de los PDF e imágenes de referencia y las deja como candidatas.
        Si el diseño no tiene portada o imagen decorativa, propone las dos más grandes."""
        for rec in self:
            rec.image_ids.unlink()
            vals = []
            for att in rec.source_attachment_ids:
                mime = att.mimetype or ""
                raw = base64.b64decode(att.datas or b"")
                if mime == "application/pdf":
                    for k, img in enumerate(pdf_images.extract_images(raw)):
                        vals.append({"design_id": rec.id, "name": "%s · pág. %s" % (att.name, img["page"]),
                                     "page": img["page"], "width": img["width"], "height": img["height"],
                                     "image": base64.b64encode(img["data"]), "sequence": len(vals) + 1})
                elif mime.startswith("image/"):
                    vals.append({"design_id": rec.id, "name": att.name, "image": att.datas,
                                 "sequence": len(vals) + 1})
            images = self.env["odone.offer.design.image"].create(vals)
            big = images.sorted(lambda i: (i.width or 0) * (i.height or 0), reverse=True)
            if not rec.cover_image and big:
                rec.cover_image = big[0].image
            if not rec.decor_image and len(big) > 1:
                rec.decor_image = big[1].image
        return True

    # ------------------------------------------------------------------ IA
    def _source_parts(self):
        parts = []
        for att in self.source_attachment_ids:
            mime = att.mimetype or ""
            if not (mime == "application/pdf" or mime.startswith("image/")):
                continue
            if (att.file_size or 0) > MAX_FILE_BYTES:
                continue
            parts.append({"type": "text", "text": "Documento de referencia: %s" % att.name})
            parts.append({"type": "file", "mime": mime, "name": att.name,
                          "data": att.datas.decode() if isinstance(att.datas, bytes) else att.datas})
        return parts

    def _candidate_parts(self, limit=8):
        """Las imágenes extraídas, numeradas, para que la IA diga cuál es la portada y cuál la decorativa."""
        parts = []
        for n, img in enumerate(self.image_ids.sorted("sequence")[:limit], 1):
            data = img.image.decode() if isinstance(img.image, bytes) else img.image
            parts.append({"type": "text", "text": "Imagen candidata %d (%s)" % (n, img.name)})
            parts.append({"type": "file", "mime": "image/jpeg" if data.startswith("/9j/") else "image/png",
                          "name": "candidata_%d" % n, "data": data})
        return parts

    def action_analyze_with_ai(self):
        for rec in self:
            parts = rec._source_parts()
            if not parts:
                raise UserError("Cargue al menos un PDF o imagen de referencia.")
            if not rec.image_ids:
                rec.action_extract_images()
            parts += rec._candidate_parts()
            parts.append({"type": "text", "text": "Analiza estos documentos y devuelve el JSON pedido."})
            system = DESIGN_SYSTEM_PROMPT % {
                "fonts": ", ".join(styles.FONTS), "styles": styles.STYLE_DOC, "schema": content_lib.SCHEMA_DOC,
                "layouts": "\n".join("- %s: %s" % kv for kv in content_lib.LAYOUTS.items())}
            try:
                data = ai_client.parse_json(ai_client.call_ai(self.env, system, parts))
            except ai_client.AIError as e:
                raise UserError(str(e)) from e
            rec.write(rec._analysis_vals(data))
        return True

    def _analysis_vals(self, data):
        self.ensure_one()
        pal = data.get("paleta") or {}
        vals = {"analysis_date": fields.Datetime.now()}
        for key, field in (("primario", "color_primary"), ("secundario", "color_secondary"),
                           ("tarjeta", "color_card"), ("texto", "color_text"), ("resaltado", "color_highlight")):
            if isinstance(pal.get(key), str) and pal[key].startswith("#"):
                vals[field] = pal[key]
        if data.get("orientacion") in ("vertical", "horizontal"):
            vals["orientation"] = data["orientacion"]
        if data.get("fuente") in styles.FONTS:
            vals["font_family"] = data["fuente"]
        heading = data.get("fuente_titulos")
        vals["font_heading"] = heading if heading in styles.FONTS and heading != vals.get("font_family") else False
        style = styles.clean_style(self._style(), data.get("estilo") if isinstance(data.get("estilo"), dict) else {})
        for key, field in (("portada", "style_cover"), ("tarjetas", "style_cards"), ("encabezado", "style_header"),
                           ("titulos", "style_titles"), ("tablas", "style_tables"), ("esquinas", "style_corners")):
            vals[field] = style[key]
        imgs = data.get("imagenes") if isinstance(data.get("imagenes"), dict) else {}
        candidates = self.image_ids.sorted("sequence")
        for key, field in (("portada", "cover_image"), ("decorativa", "decor_image")):
            n = imgs.get(key)
            if isinstance(n, int) and 1 <= n <= len(candidates):
                vals[field] = candidates[n - 1].image
        rules = list(data.get("reglas_diseno") or [])
        if data.get("tono"):
            rules.append("Tono: %s" % data["tono"])
        if rules:
            vals["rules"] = "\n".join("- %s" % r for r in rules)
        if isinstance(data.get("oferta_ejemplo"), dict):
            vals["example_json"] = content_lib.dumps(content_lib.normalize(data["oferta_ejemplo"]))
        return vals

    def action_preview_example(self):
        """Crea (o reutiliza) una oferta de muestra con el ejemplo del diseño para verlo en PDF."""
        self.ensure_one()
        if not self.example_json:
            raise UserError("El diseño aún no tiene oferta de ejemplo. Use «Analizar con IA».")
        offer = self.env["odone.offer"].create({
            "name": "Muestra — %s" % self.name, "design_id": self.id,
            "partner_id": self.env.company.partner_id.id,
            "initial_content": self.example_json,
        })
        return offer.action_open_studio()

    def action_view_offers(self):
        return {"type": "ir.actions.act_window", "res_model": "odone.offer", "name": "Ofertas",
                "view_mode": "list,form", "domain": [("design_id", "=", self.id)]}

    def _palette(self):
        self.ensure_one()
        return {"primary": self.color_primary or "#1F3A6B", "secondary": self.color_secondary or "#2E5C9A",
                "card": self.color_card or "#E8EEF7", "text": self.color_text or "#2B2F38",
                "highlight": self.color_highlight or "#FCF3C7", "font": self.font_family or "Raleway",
                "font_heading": self.font_heading or ""}

    def _style(self):
        self.ensure_one()
        return {"portada": self.style_cover, "tarjetas": self.style_cards, "encabezado": self.style_header,
                "titulos": self.style_titles, "tablas": self.style_tables, "esquinas": self.style_corners}

    def _summary_for_prompt(self):
        """Identidad visual del diseño en texto, para que el agente sepa cómo se verá la propuesta."""
        self.ensure_one()
        style = self._style()
        return "Colores %s / %s, tipografía %s%s, páginas %s. Estilo: %s." % (
            self.color_primary, self.color_secondary, self.font_family or "Raleway",
            (" con títulos en %s" % self.font_heading) if self.font_heading else "",
            dict(self._fields["orientation"].selection)[self.orientation],
            ", ".join("%s %s" % (k, v) for k, v in style.items()))

    def _example_for_prompt(self, limit=60000):
        self.ensure_one()
        if not self.example_json:
            return ""
        try:
            data = json.loads(self.example_json)
            txt = json.dumps(data, ensure_ascii=False)
        except ValueError:
            txt = self.example_json
        return txt[:limit]

    @staticmethod
    def _b64(img):
        if not img:
            return False
        return img.decode() if isinstance(img, bytes) else img

    def _images(self):
        return {"cover": self._b64(self.cover_image), "decor": self._b64(self.decor_image)}


class OdoneOfferDesignImage(models.Model):
    _name = "odone.offer.design.image"
    _description = "Imagen extraída de un diseño de referencia"
    _order = "sequence, id"

    design_id = fields.Many2one("odone.offer.design", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char("Origen")
    page = fields.Integer("Página")
    width = fields.Integer("Ancho (px)")
    height = fields.Integer("Alto (px)")
    image = fields.Image("Imagen", max_width=1600, max_height=1600, required=True)

    def action_use_cover(self):
        for img in self:
            img.design_id.cover_image = img.image
        return True

    def action_use_decor(self):
        for img in self:
            img.design_id.decor_image = img.image
        return True
