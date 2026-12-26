# -*- coding: utf-8 -*-
"""26-nov (Safra): en Descuentos por tela, la combinación 2 en 1 lleva el
color de las dos telas, y «Traer telas» puede traer una línea por color."""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .test_precio_sprint2 import Sprint2Common


@tagged('post_install', '-at_install', 'safra')
class TestDescuentoColores(Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Param.set_param('safra.descuento_modo', 'mayor')
        cls.LineaDto = cls.env['safra.precio.descuento.linea']

    def lista(self, **vals):
        return self.Descuento.create(dict({
            'name': 'Promo colores', 'tipo': 'mes', 'porcentaje': 10,
            'system_ids': [(6, 0, self.enrollable.ids)],
            'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)}, **vals))

    def combinacion(self):
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.precio(e, self.tela_sheer, 91200)
        return self.Base.create({'system_id': e.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
                                 'precio': 80000, 'vigencia': '112026'})

    def test_traer_por_color(self):
        """La lista base con un solo precio por tela trae una línea por cada
        color de la tela; la combinación, por cada color de las dos."""
        self.combinacion()
        lista = self.lista()
        self.assertTrue(lista.traer_colores)
        lista.action_traer_telas()
        claves = {(l.fabric_id, l.color_id, l.fabric2_id, l.color2_id) for l in lista.linea_ids}
        nada = self.env['safra.fabric.color']
        sin_tela = self.env['safra.fabric']
        self.assertTrue({(self.tela, self.blanco, sin_tela, nada), (self.tela, self.gris, sin_tela, nada),
                         (self.tela_sheer, self.sheer, sin_tela, nada),
                         (self.tela_sheer, self.sheer, self.tela, self.blanco),
                         (self.tela_sheer, self.sheer, self.tela, self.gris)} <= claves)
        self.assertFalse([c for c in claves if c[0] == self.tela and not c[1]])
        # Un color archivado no se trae.
        self.assertFalse(lista.linea_ids.filtered(lambda l: not l.color_id.active))
        # Pulsar otra vez no repite.
        antes = len(lista.linea_ids)
        lista.action_traer_telas()
        self.assertEqual(len(lista.linea_ids), antes)

    def test_traer_por_color_toma_el_de_la_linea_sin_color(self):
        """Si la lista ya tenía la línea de toda la tela, las de cada color
        salen con su %."""
        lista = self.lista(traer_colores=False)
        lista.action_traer_telas()
        lista.linea_ids.filtered(lambda l: l.fabric_id == self.tela and not l.color_id).porcentaje = 22
        lista.traer_colores = True
        lista.action_traer_telas()
        por_color = lista.linea_ids.filtered(lambda l: l.fabric_id == self.tela and l.color_id)
        self.assertEqual(set(por_color.color_id.ids) >= {self.blanco.id, self.gris.id}, True)
        self.assertEqual(set(por_color.mapped('porcentaje')), {22})

    def test_color_combinado(self):
        """La línea de la combinación con «Color combinado» aplica solo si la
        segunda tela va en ese color, y manda sobre la de todos sus colores."""
        self.combinacion()
        lista = self.lista(porcentaje=0, traer_colores=False)
        self.LineaDto.create([
            {'descuento_id': lista.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
             'porcentaje': 20},
            {'descuento_id': lista.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
             'color2_id': self.gris.id, 'porcentaje': 30}])
        con_blanco = self.calculo(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertEqual(con_blanco['descuento'], 20)
        con_gris = self.calculo(width=2.5, height=2, color_id=self.gris.id,
                                fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertEqual(con_gris['descuento'], 30)
        linea = lista.linea_ids.filtered('color2_id')
        self.assertIn('Tela Prueba Gris Prueba', linea.display_name)
        # El color combinado es de la tela de «Combinada con».
        with self.assertRaises(ValidationError):
            linea.color2_id = self.sheer

    def test_importar_con_color_combinado(self):
        """Al importar, el color combinado se busca en la tela de «Combinada
        con» aunque el nombre se repita, y la fila que ya está se actualiza."""
        self.combinacion()
        lista = self.lista(porcentaje=0, traer_colores=False)
        otro_gris = self._color(self.tela_sheer, 'ZTSGR', 'Gris Prueba')
        Linea = self.LineaDto.with_context(import_file=True)
        fila = {'descuento_id': lista.id, 'system_id': self.enrollable.id, 'fabric_id': self.tela_sheer.id,
                'color_id': self.sheer.id, 'fabric2_id': self.tela.id, 'color2_id': otro_gris.id,
                'porcentaje': 18}
        creada = Linea.create([fila])
        self.assertEqual(creada.color2_id, self.gris)
        Linea.create([dict(fila, porcentaje=19)])
        self.assertEqual((len(lista.linea_ids), creada.porcentaje), (1, 19))

    def test_lista_base_importa_el_color_combinado(self):
        otro_gris = self._color(self.tela_sheer, 'ZTSGR2', 'Gris Prueba')
        self.enrollable.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        fila = self.Base.create({'system_id': self.enrollable.id, 'fabric_id': self.tela_sheer.id,
                                 'fabric2_id': self.tela.id, 'color2_id': otro_gris.id,
                                 'precio': 80000, 'vigencia': '112026'})
        self.assertEqual(fila.color2_id, self.gris)

    def test_plantilla_con_color_combinado(self):
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento_linea')
        plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in (
            'descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'porcentaje')]
        self.Descuento._descuento_linea_color2()
        self.assertEqual(plantilla.export_fields.mapped('name'),
                         ['descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id',
                          'porcentaje'])
