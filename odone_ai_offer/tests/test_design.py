import base64
import io
import json
from unittest.mock import patch

from PIL import Image

from odoo.tests import TransactionCase, tagged

from ..lib import ai_client, content as content_lib, pdf_images, styles


@tagged("post_install", "-at_install")
class TestDesign(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.base = cls.env.ref("odone_ai_offer.design_odone_implementacion")
        cls.partner = cls.env["res.partner"].create({"name": "Industrias Bisonte S.A.", "is_company": True})
        cls.offer = cls.env["odone.offer"].create({
            "name": "Bisonte", "partner_id": cls.partner.id, "design_id": cls.base.id,
            "initial_content": cls.base.example_json,
        })

    @staticmethod
    def _pdf_with_image(size=(640, 420)):
        buf = io.BytesIO()
        Image.new("RGB", size, (30, 90, 120)).save(buf, format="PDF")
        return buf.getvalue()

    def test_extract_images_from_pdf(self):
        imgs = pdf_images.extract_images(self._pdf_with_image())
        self.assertEqual(len(imgs), 1)
        self.assertEqual((imgs[0]["width"], imgs[0]["height"]), (640, 420))
        self.assertEqual(pdf_images.extract_images(self._pdf_with_image((900, 90))), [], "las franjas se descartan")
        att = self.env["ir.attachment"].create({"name": "ref.pdf", "mimetype": "application/pdf",
                                               "datas": base64.b64encode(self._pdf_with_image())})
        design = self.env["odone.offer.design"].create({"name": "Nuevo", "source_attachment_ids": [(6, 0, att.ids)]})
        self.assertEqual(len(design.image_ids), 1)
        self.assertTrue(design.cover_image, "la imagen más grande se propone como portada")
        design.cover_image = False
        design.image_ids.action_use_cover()
        self.assertTrue(design.cover_image)

    def test_analysis_sets_style_fonts_and_images(self):
        att = self.env["ir.attachment"].create({"name": "ref.pdf", "mimetype": "application/pdf",
                                               "datas": base64.b64encode(self._pdf_with_image())})
        design = self.env["odone.offer.design"].create({"name": "Nuevo", "source_attachment_ids": [(6, 0, att.ids)]})
        reply = {"paleta": {"primario": "#0E4D45"}, "fuente": "Inter", "fuente_titulos": "Playfair Display",
                 "orientacion": "horizontal", "imagenes": {"decorativa": 1},
                 "estilo": {"portada": "imagen", "tarjetas": "sombra", "titulos": "numero", "esquinas": "nada"}}
        with patch.object(ai_client, "call_ai", return_value=json.dumps(reply)):
            design.action_analyze_with_ai()
        self.assertEqual((design.font_family, design.font_heading), ("Inter", "Playfair Display"))
        self.assertEqual(design.orientation, "horizontal")
        self.assertEqual(design._style()["portada"], "imagen")
        self.assertEqual(design._style()["esquinas"], "suave", "un valor inválido conserva el anterior")
        self.assertTrue(design.decor_image)

    def test_all_fonts_and_styles_render(self):
        for family in styles.FONTS:
            self.assertIn("@font-face", styles.font_face(family, "OfxFont"), family)
        version = self.offer.current_version_id
        for cover, _label in styles.STYLE_OPTIONS["portada"]:
            for orientation in ("vertical", "horizontal"):
                self.base.write({"style_cover": cover, "orientation": orientation, "style_titles": "numero",
                                 "font_heading": "Lora"})
                html = self.env["ir.actions.report"]._render_qweb_html(version._report_xmlid(), version.ids)[0].decode()
                self.assertIn("st-p-%s" % cover, html)
                self.assertIn("class=\"secno\"", html)

    def test_offer_style_override(self):
        content = content_lib.apply_ops(self.offer.current_version_id.get_content(),
                                        [{"op": "add", "path": "/meta/estilo/tarjetas", "value": "contorno"}])
        version = self.offer._new_version(content, "estilo")
        self.assertEqual(version.get_render_data()["style"]["tarjetas"], "contorno")
        with self.assertRaises(content_lib.PatchError):
            content_lib.apply_ops(content, [{"op": "add", "path": "/diapositivas/99/items/-", "value": {}}])

    def test_rebuild_keeps_business_data(self):
        """Rearmar con otro diseño cambia estructura y textos, nunca valores, fases, plan de pagos ni cliente."""
        other = self.base.copy({"name": "Editorial", "style_cover": "minimal", "is_default": False})
        fake = json.loads(self.base.example_json)
        fake["inversion"][0]["valor"] = 1
        fake["plan_pagos"]["cuotas"] = 2
        fake["meta"]["cliente"] = "Otro cliente"
        fake["diapositivas"] = fake["diapositivas"][:4]
        reply = {"respuesta": "Rearmada.", "accion": "oferta_completa", "oferta": fake, "resumen_cambios": "Rearmada"}
        with patch.object(ai_client, "call_ai", return_value=json.dumps(reply)) as ai:
            data = self.offer.studio_apply_design(other.id, True)
        parts = ai.call_args.args[2]
        self.assertTrue(any("Rearma la propuesta completa" in p.get("text", "") for p in parts))
        content = self.offer.current_version_id.get_content()
        self.assertEqual(self.offer.design_id, other)
        self.assertEqual(len(content["diapositivas"]), 4)
        self.assertEqual(self.offer.amount_untaxed, 427000000)
        self.assertEqual(content["plan_pagos"]["cuotas"], 11)
        self.assertEqual(content["meta"]["cliente"], "Industrias Bisonte S.A.")
        self.assertEqual(data["messages"][-2]["body"], "🎨 Rearmar la propuesta con el diseño «Editorial»")
