# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    dp_abc_a_percent = fields.Float('Corte clase A (%)', default=80.0)
    dp_abc_b_percent = fields.Float('Corte clase B (%)', default=95.0)
    dp_xyz_x_cv = fields.Float('Corte clase X (coef. de variación)', default=0.5)
    dp_xyz_y_cv = fields.Float('Corte clase Y (coef. de variación)', default=1.0)
    dp_segment_months = fields.Integer('Meses para segmentar', default=12)
    dp_batch_size = fields.Integer('Productos por lote', default=200)
    dp_abc_basis = fields.Selection(
        [('sale', 'Valor vendido'), ('cost', 'Costo de lo vendido (cantidad × costo)'), ('qty', 'Cantidad vendida')],
        'Base de la clasificación ABC', default='sale', required=True,
        help='Valor vendido: a precio de venta. Costo: cantidad × costo del producto, útil cuando los márgenes son '
             'muy distintos. Cantidad: unidades, útil para el esfuerzo de bodega y producción.')
    dp_mps_mo_draft = fields.Boolean(
        'Órdenes de fabricación del MPS en borrador', default=True,
        help='Las órdenes que lanza el MPS quedan en borrador para que el planificador las confirme. Las de las '
             'reglas mín/máx con componentes ya quedan en borrador en Odoo.')
    dp_mps_late_incoming = fields.Boolean(
        'Contar en el MPS las entradas atrasadas', default=True,
        help='Compras y fabricaciones confirmadas cuya fecha prevista ya pasó y no han llegado: Odoo las ignora y '
             'vuelve a sugerir comprar. Con esta opción cuentan como entrada del periodo actual.')
    dp_mps_consume_forecast = fields.Boolean(
        'Consumir el pronóstico del mes en curso', default=True,
        help='Cada día, el pronóstico del periodo actual en el MPS se ajusta a lo vendido + lo que falta '
             '(el mayor entre el resto del plan y los pedidos en firme), para que el MPS proyecte con la realidad '
             'del día y no con la foto del inicio del mes.')
