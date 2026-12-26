import base64
import json
from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged

from ..lib import ai_client, content as content_lib, voice as voice_lib


@tagged("post_install", "-at_install")
class TestVoiceAgent(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.design = cls.env.ref("odone_ai_offer.design_odone_implementacion")
        cls.partner = cls.env["res.partner"].create({"name": "Industrias Bisonte S.A.", "is_company": True})
        cls.offer = cls.env["odone.offer"].create({
            "name": "Bisonte", "partner_id": cls.partner.id, "design_id": cls.design.id,
            "initial_content": cls.design.example_json,
        })

    def _ask(self, message, reply, ctx=None):
        with patch.object(ai_client, "call_ai", return_value=json.dumps(reply)):
            data = self.offer.agent_send(message, ctx or {})
        return data, data["messages"][-1]

    def _page_of(self, path):
        pages = self.offer.current_version_id.get_page_map()
        return next(p["page"] for p in pages if any(e["path"] == path for e in p["elements"]) or p["path"] == path)

    def test_page_map_paths_exist(self):
        """Cada elemento del mapa apunta a una ruta real del JSON y las páginas son consecutivas."""
        version = self.offer.current_version_id
        content = version.get_content()
        pages = version.get_page_map()
        self.assertEqual([p["page"] for p in pages], list(range(1, len(pages) + 1)))
        for p in pages:
            for e in p["elements"]:
                self.assertTrue(content_lib.exists(content, e["path"]), e["path"])
        # la página N del PDF no es /diapositivas/N: hay portada, índice y resumen automáticos
        self.assertEqual([p["layout"] for p in pages[:3]], ["portada", "indice", "resumen"])
        text = version.get_page_map_text(pages)
        self.assertIn("/inversion/18", text)

    def test_new_empty_offer_renders(self):
        """Una oferta recién creada (sin fases ni valores) abre el estudio y genera la vista previa."""
        offer = self.env["odone.offer"].create({"name": "Nueva", "partner_id": self.partner.id})
        data = offer.studio_get_data()
        self.assertTrue(data["page_count"])
        self.assertTrue(any("inversión" in r["text"] for r in data["review"]))
        version = offer.current_version_id
        html = self.env["ir.actions.report"]._render_qweb_html(version._report_xmlid(), version.ids)[0].decode()
        self.assertEqual(html.count('class="slide"'), data["page_count"])

    def test_totals_unchanged(self):
        """CA-06: los valores de Bisonte no cambian con el nuevo diseño."""
        calc = self.offer.current_version_id._calc()
        self.assertEqual(calc["subtotal"], 427000000)
        self.assertEqual(calc["tax"], 81130000)
        self.assertEqual(calc["payments"][0]["base_value"], 128100000)

    def test_change_by_page_applies_and_focuses(self):
        page = self._page_of("/inversion/18")
        data, msg = self._ask("En la página %d sube capacitación a 10 millones" % page, {
            "respuesta": "Listo.", "accion": "operaciones", "paginas": [page],
            "operaciones": [{"op": "replace", "path": "/inversion/18/valor", "value": 10000000}]})
        self.assertEqual(data["version"]["name"], "v2")
        self.assertEqual(msg["focus_page"], page)
        self.assertIn("«Capacitación»: $8.000.000 → $10.000.000.", msg["changes"])
        self.assertEqual(self.offer.amount_untaxed, 429000000)

    def test_wrong_page_is_held_and_confirmed(self):
        """Si el cambio cae en otra página distinta a la nombrada, no se aplica hasta que el comercial confirme."""
        page = self._page_of("/diapositivas/6")
        data, msg = self._ask("En la página %d quita la tarjeta CRM" % page, {
            "respuesta": "Quitada.", "accion": "operaciones",
            "operaciones": [{"op": "remove", "path": "/diapositivas/%d" % page}]})
        self.assertTrue(msg["pending"])
        self.assertEqual(data["version"]["name"], "v1")
        with patch.object(ai_client, "call_ai") as ai:
            data = self.offer.agent_send("sí, aplícalo")
            ai.assert_not_called()
        self.assertEqual(data["version"]["name"], "v2")
        data = self.offer.studio_undo()
        self.assertEqual(data["version"]["name"], "v3")
        self.assertEqual(self.offer.current_version_id.get_content(), self.offer.version_ids.filtered(
            lambda v: v.number == 1).get_content())

    def test_selection_this(self):
        sel = {"path": "/diapositivas/5/items/2", "label": "WMS", "page": self._page_of("/diapositivas/5/items/2")}
        data, msg = self._ask("cambia esto por Bodegas y WMS", {
            "respuesta": "Hecho.", "accion": "operaciones",
            "operaciones": [{"op": "replace", "path": "/diapositivas/5/items/2/titulo", "value": "Bodegas y WMS"}]},
            {"voice": True, "page": sel["page"], "selection": sel})
        self.assertFalse(msg["pending"])
        self.assertIn("por «Bodegas y WMS»", msg["changes"])
        self.assertTrue(data["messages"][-2]["body"].startswith("🎤"))

    def test_mentioned_pages(self):
        Offer = self.env["odone.offer"]
        self.assertEqual(Offer._mentioned_pages("en la página ocho y en la pág. 13"), [8, 13])
        self.assertEqual(Offer._mentioned_pages("la última página", 21), [21])
        self.assertEqual(Offer._mentioned_pages("sube capacitación"), [])

    def test_review_and_html(self):
        version = self.offer.current_version_id
        texts = [r["text"] for r in version.get_review()]
        self.assertFalse(any("Falta la sección: Alcance" in t for t in texts))
        html = self.env["ir.actions.report"]._render_qweb_html(version._report_xmlid(), version.ids)[0].decode()
        self.assertEqual(html.count('class="slide"'), len(version.get_page_map()))
        self.assertIn('data-path="/inversion/18"', html)
        self.assertIn("Aceptación de la Propuesta", html)

    def test_voice_server(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("odone_ai_offer.voice_provider", "openai")
        icp.set_param("odone_ai_offer.voice_api_key", "sk-test")
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"text": "En la página ocho quita CRM"}
        with patch.object(voice_lib.requests, "post", return_value=resp) as post:
            res = self.offer.studio_transcribe(base64.b64encode(b"audio").decode(), "audio/webm;codecs=opus")
        self.assertEqual(res, {"text": "En la página ocho quita CRM"})
        self.assertEqual(post.call_args.kwargs["data"]["model"], "gpt-4o-transcribe")
        self.assertIn("Industrias Bisonte", post.call_args.kwargs["data"]["prompt"])
        # Gemini devuelve PCM: se entrega como WAV
        icp.set_param("odone_ai_offer.voice_provider", "gemini")
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"candidates": [{"content": {"parts": [{"inlineData": {
            "mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(b"\0\0" * 10).decode()}}]}}]}
        with patch.object(voice_lib.requests, "post", return_value=resp):
            audio = self.offer.studio_tts("Listo")
        self.assertEqual(audio["mime"], "audio/wav")
        self.assertTrue(base64.b64decode(audio["data"]).startswith(b"RIFF"))
        # sin proveedor: voz del navegador
        icp.set_param("odone_ai_offer.voice_provider", "browser")
        self.assertFalse(self.offer.studio_tts("Listo"))
        self.assertFalse(self.offer.studio_get_data()["voice"]["server"])
