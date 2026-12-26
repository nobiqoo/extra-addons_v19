# -*- coding: utf-8 -*-
"""Reunión 02-dic (validación final Sprint 2): alineadas limitadas por el
largo del rollo y el diseño con una imagen de 123RF por su código."""
from odoo.tests import tagged

from ..models import safra_reglas_17 as R17
from .common import SafraCommon


@tagged('post_install', '-at_install', 'safra')
class TestAlineadoRollo(SafraCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.regla = cls.env['safra.validation.rule'].with_context(active_test=False).search(
            [('code', '=', 'V_ALINEADO_MAXIMO')], limit=1)
        if not cls.regla:
            cls.regla = cls.env['safra.validation.rule'].create({
                'code': 'V_ALINEADO_MAXIMO', 'name': 'Alineado máximo'})
        # El sistema de prueba no es el 01 de Safra: se agrega a la lista.
        cls.regla.write({
            'active': True, 'severity': 'error', 'momento': 'pedido', 'system_ids': [(5, 0, 0)],
            'condition_code': R17.ALINEADO_ROLLO_CONDICION.replace("('01', ", "('ZT01', '01', "),
            'message': R17.ALINEADO_ROLLO_MENSAJE,
        })

    def alineada(self, **vals):
        return self.linea(aligned=True, **vals)

    def largo(self, **vals):
        return self.Line.new(self.alineada(**vals))._largo_corte()

    def test_largo_corte(self):
        """Alto por el factor del sistema más el aumento del tubo."""
        base = self.largo()
        self.assertGreaterEqual(base, 1.8)
        self.enrollable.weight_factor = 2.0
        self.assertAlmostEqual(self.largo(), base + 1.8, places=4)

    def test_mas_de_cuatro_si_caben_en_el_rollo(self):
        """Antes eran 4 fijas; seis persianas pequeñas sí salen de un rollo."""
        lineas = [self.alineada(height=1.0) for _i in range(6)]
        self.assertNotIn('V_ALINEADO_MAXIMO', self.codigos(lineas))

    def test_no_caben_en_un_rollo(self):
        unidades = int(25.0 // self.largo()) + 1
        issues = self.mensajes([self.alineada(quantity=unidades), self.alineada()], 'V_ALINEADO_MAXIMO')
        self.assertTrue(issues)
        self.assertIn('25.00', issues[0]['message'])
        self.assertIn('Sala', issues[0]['message'])

    def test_otro_color_no_suma(self):
        unidades = int(25.0 // self.largo())
        lineas = [self.alineada(quantity=unidades), self.alineada(color_id=self.gris.id),
                  self.alineada(color_id=self.gris.id)]
        self.assertNotIn('V_ALINEADO_MAXIMO', self.codigos(lineas))

    def test_ajuste_una_vez(self):
        self.regla.write({'condition_code': R17.ALINEADO_MAXIMO_CONDICION_ANTERIOR,
                          'message': R17.ALINEADO_MAXIMO_MENSAJE_ANTERIOR})
        self.env['safra.validation.rule']._ajuste_alineado_rollo()
        self.assertEqual(self.regla.condition_code, R17.ALINEADO_ROLLO_CONDICION)
        self.assertEqual(self.regla.message, R17.ALINEADO_ROLLO_MENSAJE)

    def test_ajuste_respeta_lo_editado(self):
        propia = 'maximo = 6\nresult = alineado and cantidad > maximo'
        self.regla.write({'condition_code': propia, 'message': 'Mensaje de Safra'})
        self.env['safra.validation.rule']._ajuste_alineado_rollo()
        self.assertEqual(self.regla.condition_code, propia)
        self.assertEqual(self.regla.message, 'Mensaje de Safra')


@tagged('post_install', '-at_install', 'safra')
class TestDiseno123rf(SafraCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Rule = cls.env['safra.validation.rule'].with_context(active_test=False)
        if not Rule.search([('code', '=', 'V_DISENO_123RF')]):
            Rule._crear_regla_123rf()
        Rule.search([('code', '=', 'V_DISENO_123RF')]).write({
            'active': True, 'condition_code': R17.DISENO_123RF['condition'],
            'message': R17.DISENO_123RF['message'], 'system_ids': [(5, 0, 0)]})

    def disenada(self, **vals):
        return self.linea(design_print=True, custom_design='123RF', **vals)

    def test_pide_el_codigo(self):
        self.assertIn('V_DISENO_123RF', self.codigos([self.disenada()], cross=False))
        self.assertNotIn('V_DISENO_123RF', self.codigos(
            [self.disenada(design_code_123rf='123456789')], cross=False))

    def test_catalogo_no_pide_codigo(self):
        self.assertNotIn('V_DISENO_123RF', self.codigos(
            [self.linea(design_print=True, custom_design='OTROS')], cross=False))

    def test_ticket_con_el_codigo(self):
        quote = self.env['safra.quote'].create({'partner_id': self.env.user.partner_id.id})
        line = self.Line.create(dict(self.disenada(design_code_123rf='AB-98765'), quote_id=quote.id))
        self.assertEqual(line._design_display(), 'Imagen 123RF: AB-98765')
        ticket = line._create_design_ticket()
        self.assertIn('Código 123RF', str(ticket.description))
        self.assertIn('AB-98765', str(ticket.description))
        self.assertNotIn('Sin archivo', str(ticket.description))


@tagged('post_install', '-at_install', 'safra')
class TestLlevarAlCampoObligatorios(SafraCommon):

    def test_llena_solo_las_vacias(self):
        Rule = self.env['safra.validation.rule'].with_context(active_test=False)
        Field = self.env['safra.field'].with_context(active_test=False)
        campos = {}
        for code in ('mando_position', 'location', 'has_motor'):
            campos[code] = Field.search([('code', '=', code)], limit=1) or Field.create(
                {'code': code, 'name': code, 'field_type': 'char'})
        reglas = {}
        for clave in ('V_MANDO_OBLIGATORIO', 'V_LOCALIZACION'):
            reglas[clave] = Rule.search([('code', '=', clave)], limit=1) or Rule.create(
                {'code': clave, 'name': clave})
        # Safra ya cambió la de Localización: no se toca.
        reglas['V_MANDO_OBLIGATORIO'].campo_error_id = False
        reglas['V_LOCALIZACION'].campo_error_id = campos['has_motor']
        Rule._llevar_al_campo_obligatorios()
        self.assertEqual(reglas['V_MANDO_OBLIGATORIO'].campo_error_id, campos['mando_position'])
        self.assertEqual(reglas['V_LOCALIZACION'].campo_error_id, campos['has_motor'])

    def test_corre_una_sola_vez(self):
        Param = self.env['ir.config_parameter'].sudo()
        marca = 'website_quotes_safra.una_vez.safra.validation.rule._llevar_al_campo_obligatorios'
        Param.set_param(marca, '1')
        regla = self.env['safra.validation.rule'].with_context(active_test=False).search(
            [('code', '=', 'V_MANDO_OBLIGATORIO')], limit=1) or self.env['safra.validation.rule'].create(
            {'code': 'V_MANDO_OBLIGATORIO', 'name': 'Mando'})
        regla.campo_error_id = False
        self.env['safra.system']._una_vez('safra.validation.rule', '_llevar_al_campo_obligatorios')
        self.assertFalse(regla.campo_error_id)
