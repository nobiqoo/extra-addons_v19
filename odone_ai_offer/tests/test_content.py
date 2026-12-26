from odoo.tests import TransactionCase, tagged

from ..lib import content as content_lib


@tagged("post_install", "-at_install")
class TestContent(TransactionCase):

    def test_apply_ops_uses_current_indexes(self):
        """Las rutas se refieren a la oferta actual: borrar 1 y 3 no corre los índices."""
        doc = {"items": ["a", "b", "c", "d", "e"]}
        out = content_lib.apply_ops(doc, [
            {"op": "remove", "path": "/items/1"},
            {"op": "remove", "path": "/items/3"},
            {"op": "add", "path": "/items/4", "value": "x"},
            {"op": "replace", "path": "/items/0", "value": "A"},
        ])
        self.assertEqual(out["items"], ["A", "c", "x", "e"])
        self.assertEqual(doc["items"], ["a", "b", "c", "d", "e"], "el original no se modifica")

    def test_apply_ops_rejects_missing_paths(self):
        with self.assertRaises(content_lib.PatchError):
            content_lib.apply_ops({"items": ["a"]}, [{"op": "replace", "path": "/items/5", "value": "x"}])
        with self.assertRaises(content_lib.PatchError):
            content_lib.apply_ops({"items": ["a", "b"]}, [{"op": "remove", "path": "/items/1"},
                                                          {"op": "remove", "path": "/items/1"}])

    def test_changed_paths_and_description(self):
        old = content_lib.normalize({"inversion": [{"concepto": "CRM", "valor": 10}, {"concepto": "Ventas", "valor": 5}],
                                     "diapositivas": [{"layout": "tarjetas", "titulo": "Procesos",
                                                       "items": [{"titulo": "A"}, {"titulo": "B"}]}]})
        new = content_lib.apply_ops(old, [{"op": "replace", "path": "/inversion/1/valor", "value": 8},
                                          {"op": "replace", "path": "/diapositivas/0/items/1/titulo", "value": "C"}])
        paths = content_lib.changed_paths(old, new)
        self.assertIn("/inversion/1/valor", paths)
        self.assertIn("/diapositivas/0/items/1/titulo", paths)
        txt = "\n".join(content_lib.describe_changes(old, new))
        self.assertIn("«Ventas»: $5 → $8.", txt)
        self.assertIn("cambié «B» por «C»", txt)

    def test_is_related(self):
        self.assertTrue(content_lib.is_related("/inversion/1", "/inversion/1/valor"))
        self.assertFalse(content_lib.is_related("/inversion/1", "/inversion/18"))
