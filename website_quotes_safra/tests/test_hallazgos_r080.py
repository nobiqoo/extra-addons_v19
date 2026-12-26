# -*- coding: utf-8 -*-
"""Hallazgos del consolidado de Safra: R-015 (máximo de lamas con «¿Se usará
para?») y R-024 (un color por nombre, el rollo lo escoge el servidor)."""
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged

from .test_ajustes_16 import Ajustes16Common


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosR080(Ajustes16Common):

    def _rollos(self, nombre, anchos):
        """Un color con el mismo nombre en varios rollos de la misma tela."""
        colores = [self._color(self.tela, 'ZTR%s' % ancho, nombre, ancho_rollo=ancho) for ancho in anchos]
        for color in colores:
            color.etiqueta = nombre
        return colores

    def _rollo(self, color, ancho, alto=1.8):
        vals = {'system_id': self.enrollable.id, 'fabric_id': self.tela.id,
                'color_id': color.id, 'width': ancho, 'height': alto}
        return self.Line._resolver_colores(vals)['color_id']

    # --- R-024: el rollo más cercano al ancho de la persiana
    def test_color_con_varios_rollos_escoge_el_mas_cercano(self):
        angosto, medio, ancho = self._rollos('Café Rollos', [2.0, 2.5, 3.0])
        self.assertEqual(angosto._hermanas_de_color(self.enrollable), angosto | medio | ancho)
        self.assertEqual(self._rollo(medio, 1.9), angosto.id)
        self.assertEqual(self._rollo(medio, 2.4), medio.id)
        self.assertEqual(self._rollo(medio, 2.9), ancho.id)
        # Si no cabe en ninguno, el más ancho (ahí se decide el atravesado o el añadido).
        self.assertEqual(self._rollo(medio, 3.4), ancho.id)
        # Escoja el que escoja el portal, sale el mismo rollo.
        self.assertEqual(self._rollo(ancho, 1.9), angosto.id)
        # Sin medidas se deja el elegido.
        self.assertEqual(self.Line._resolver_colores(
            {'system_id': self.enrollable.id, 'color_id': medio.id})['color_id'], medio.id)

    def test_rollo_sin_existencias_toma_el_siguiente(self):
        angosto, medio, ancho = self._rollos('Gris Rollos', [2.0, 2.5, 3.0])
        Color = type(self.env['safra.fabric.color'])
        with patch.object(Color, '_is_available_for_portal', lambda c: c != angosto):
            self.assertEqual(self._rollo(angosto, 1.9), medio.id)
        with patch.object(Color, '_is_available_for_portal', lambda c: c == ancho):
            self.assertEqual(self._rollo(angosto, 1.9), ancho.id)

    def test_color_sin_rollos_repetidos_no_cambia(self):
        self.assertEqual(self._rollo(self.blanco, 1.0, 1.0), self.blanco.id)

    # --- R-015: la opción de «¿Se usará para?» por su nombre
    def test_regla_de_lamas_por_nombre_de_opcion(self):
        Rule = self.env['safra.lamas.rule']
        campo = self.env['safra.field'].create({'code': 'zt_se_usara', 'name': 'Se usará (prueba)',
                                                'field_type': 'selection',
                                                'section_id': self._campo('width').section_id.id})
        self.env['safra.field.option'].create([
            {'field_id': campo.id, 'value': '2', 'name': 'Prueba Hannas'},
            {'field_id': campo.id, 'value': '3', 'name': 'Prueba Vértical'}])
        riel = self._sistema('ZTRL', 'PRUEBA RIEL LAMAS', ['width', 'zt_se_usara'], (0.3, 6, 0.3, 4))
        hanas = self._sistema('ZTHN', 'PRUEBA HANAS', ['width'], (0.3, 6, 0.3, 4))
        vertical = self._sistema('ZTVT', 'PRUEBA VERTICAL', ['width'], (0.3, 6, 0.3, 4))
        Rule.create({'system_ids': [(6, 0, (riel | hanas).ids)], 'apertura': 'any', 'drive_type': 'any',
                     'aux': 0, 'divisor': 0.1, 'adicional': 0})
        Rule.create({'system_ids': [(6, 0, (riel | vertical).ids)], 'apertura': 'any', 'drive_type': 'any',
                     'aux': 0, 'divisor': 0.2, 'adicional': 0})
        self.assertEqual(Rule.compute_max(riel, 2.0, 'derecha', campos={'zt_se_usara': '2'}), 20)
        self.assertEqual(Rule.compute_max(riel, 2.0, 'derecha', campos={'zt_se_usara': '3'}), 10)


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosR080Portal(HttpCase, Ajustes16Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_r080', groups='base.group_portal')

    def setUp(self):
        super().setUp()
        self.authenticate('safra_r080', 'safra_r080')

    # --- R-024: el desplegable trae un color por nombre
    def test_colores_un_solo_color_por_nombre(self):
        rollos = [self._color(self.tela, 'ZTQ%s' % a, 'Beige Rollos', ancho_rollo=a) for a in (2.0, 3.0)]
        for color in rollos:
            color.etiqueta = 'Beige Rollos'
        colores = self.make_jsonrpc_request('/cotizador/ajax/colores', {'fabric_id': self.tela.id})
        beige = [c for c in colores if c['name'] == 'Beige Rollos']
        self.assertEqual(len(beige), 1)
        self.assertEqual(set(beige[0]['ids']), {c.id for c in rollos})
