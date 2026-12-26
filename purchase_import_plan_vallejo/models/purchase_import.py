# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError

SYNC_KEYS = {'purchases_ids', 'pickings_ids', 'date_levante', 'state'}

# Campos de costos que se copian tal cual desde purchase.import.line
# (y su versión "..._currency", en moneda de la compañía).
COST_FIELDS = [
    'price_unit', 'price_cost', 'price_insurance', 'price_freight', 'price_cif',
    'price_tariff', 'price_import_tax', 'price_expense', 'price_subtotal',
    'price_total', 'price_total_unit',
]


class PurchaseImport(models.Model):
    _name = 'purchase.import'
    _inherit = ['purchase.import', 'plan.vallejo.block.mixin']

    date_levante = fields.Date(
        string='Fecha de levante', copy=False, tracking=True,
        help='Fecha de levante de la importación. Determina la asignación '
             'Plan Vallejo que se afecta de forma definitiva. Es obligatoria '
             'solo si la importación tiene líneas Plan Vallejo.')
    plan_vallejo_detail_ids = fields.One2many(
        'plan.vallejo.detail', 'import_id', string='Detalle Plan Vallejo')
    plan_vallejo_detail_count = fields.Integer(
        string='Plan Vallejo', compute='_compute_plan_vallejo_detail_count')

    # ------------------------------------------------------------------
    # Campos calculados / acciones de vista
    # ------------------------------------------------------------------
    @api.depends('plan_vallejo_detail_ids')
    def _compute_plan_vallejo_detail_count(self):
        counts = {}
        real_ids = [r.id for r in self if isinstance(r.id, int)]
        if real_ids:
            data = self.env['plan.vallejo.detail'].sudo()._read_group(
                [('import_id', 'in', real_ids)], ['import_id'], ['__count'])
            counts = {imp.id: count for imp, count in data}
        for rec in self:
            rec.plan_vallejo_detail_count = counts.get(rec.id, 0)

    def action_view_plan_vallejo_details(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'purchase_import_plan_vallejo.action_plan_vallejo_detail')
        action['domain'] = [('import_id', '=', self.id)]
        action['context'] = {}
        return action

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._plan_vallejo_sync()
        return records

    def write(self, vals):
        res = super().write(vals)
        if SYNC_KEYS & set(vals):
            self._plan_vallejo_sync()
        return res

    def unlink(self):
        self.env['plan.vallejo.detail'].sudo().search([('import_id', 'in', self.ids)]).unlink()
        return super().unlink()

    def action_confirm(self):
        for imp in self.filtered(lambda i: i._plan_vallejo_has_lines()):
            imp._plan_vallejo_check_lines()
            imp._plan_vallejo_sync()
            if not imp._plan_vallejo_enforce():
                return imp._plan_vallejo_blocked_notification()
        return super().action_confirm()

    def action_lines(self):
        for imp in self.filtered(lambda i: i._plan_vallejo_has_lines()):
            imp._plan_vallejo_check_lines()
            imp._plan_vallejo_require_levante()
        res = super().action_lines()
        self._plan_vallejo_sync()
        for imp in self:
            if not imp._plan_vallejo_enforce():
                return imp._plan_vallejo_blocked_notification()
        return res

    def action_validate(self):
        self.ensure_one()
        if self._plan_vallejo_has_lines():
            self._plan_vallejo_require_levante()
            self.action_moves()
            res = self.action_lines()
            if self.plan_vallejo_blocked:
                return res
        return super().action_validate()

    def action_done(self):
        # Otros módulos validan la importación sin pasar por action_validate:
        # una importación bloqueada por exceso de cupo nunca se cierra.
        for imp in self.filtered('plan_vallejo_blocked'):
            raise UserError(_(
                'La importación %s está bloqueada por Plan Vallejo. Un usuario '
                'autorizado debe liberar el exceso de cupo antes de finalizarla.', imp.name))
        return super().action_done()

    # ------------------------------------------------------------------
    # Plan Vallejo
    # ------------------------------------------------------------------
    def _plan_vallejo_po_lines(self):
        """Líneas de compra (directas) relacionadas con la importación."""
        self.ensure_one()
        lines = self.purchases_ids.order_line | self.moves_ids.purchase_line_id \
            | self.line_ids.line_id
        return lines.filtered(lambda l: not l.display_type)

    def _plan_vallejo_active_lines(self):
        """Líneas Plan Vallejo de órdenes confirmadas."""
        self.ensure_one()
        return self._plan_vallejo_po_lines().filtered(
            lambda l: l.plan_vallejo_apply and l.order_id.state in ('purchase', 'done'))

    def _plan_vallejo_has_lines(self):
        self.ensure_one()
        return bool(self._plan_vallejo_po_lines().filtered('plan_vallejo_apply'))

    def _plan_vallejo_check_lines(self):
        self.ensure_one()
        missing = self._plan_vallejo_po_lines().filtered(
            lambda l: l.plan_vallejo_apply and not l.plan_vallejo_allocation_id)
        if missing:
            raise UserError(_(
                'Seleccione la Asignación Plan Vallejo en las líneas de compra marcadas '
                'como Plan Vallejo: %s', ', '.join(missing.mapped('display_name'))))

    def _plan_vallejo_require_levante(self):
        self.ensure_one()
        if not self.date_levante:
            raise UserError(_(
                'La importación %s tiene líneas Plan Vallejo: registre la Fecha de '
                'levante para consolidar el consumo del cupo.', self.name))

    def _plan_vallejo_levante_allocation(self):
        self.ensure_one()
        alloc = self.env['plan.vallejo.allocation'].sudo()._get_active_for_date(
            self.date_levante, self.company_id)
        if not alloc:
            raise UserError(_(
                'No existe una asignación Plan Vallejo activa para la Fecha de levante '
                '%(date)s de la importación %(name)s. Configure una asignación vigente '
                'antes de continuar.', date=self.date_levante, name=self.name))
        return alloc

    def _plan_vallejo_sync(self):
        """Reconstruye los movimientos Plan Vallejo de cada importación.

        Comprometido: valor de las líneas de compra aún no recibidas en la
        importación. Utilizado: costos de ``purchase.import.line`` (ya
        distribuidos por Importaciones) cuando existe Fecha de levante.
        Se reconstruye completo en cada llamada, por lo que no hay duplicados.
        """
        Detail = self.env['plan.vallejo.detail'].sudo()
        for imp in self:
            if not isinstance(imp.id, int) or imp.state == 'done':
                continue
            existing = Detail.search([('import_id', '=', imp.id)])
            if imp.state == 'cancel':
                vals_list = []
                if imp.plan_vallejo_validated:
                    imp.plan_vallejo_validated = False
            else:
                vals_list = imp._plan_vallejo_prepare_details()
            existing.unlink()
            if vals_list:
                Detail.create(vals_list)

    def _plan_vallejo_enforce(self):
        """Valida el cupo con los movimientos de la importación.

        Si se excede y no hay autorización, deja la importación bloqueada y
        retira sus movimientos para no distorsionar el saldo.
        :return: True si la operación puede continuar
        """
        self.ensure_one()
        details = self.env['plan.vallejo.detail'].sudo().search([('import_id', '=', self.id)])
        validated = self.plan_vallejo_validated or {}
        infos = []
        for alloc in details.allocation_id:
            mine = details.filtered(lambda d: d.allocation_id == alloc)
            infos.append(alloc._plan_vallejo_info(
                sum(mine.mapped('amount_affected')), exclude=mine,
                validated=validated.get(str(alloc.id), 0.0)))
        ok = self._plan_vallejo_evaluate(infos)
        if not ok:
            details.unlink()
        return ok

    def _plan_vallejo_prepare_details(self):
        self.ensure_one()
        po_lines = self._plan_vallejo_active_lines()
        if not po_lines:
            return []
        vals_list = []
        used_qty = defaultdict(float)
        if self.date_levante:
            levante_alloc = self._plan_vallejo_levante_allocation()
            for il in self.line_ids.filtered(lambda l: l.line_id in po_lines):
                vals_list.append(self._plan_vallejo_used_vals(il, levante_alloc))
                uom = il.product_uom or il.line_id.product_uom_id
                used_qty[il.line_id.id] += uom._compute_quantity(
                    il.product_qty, il.line_id.product_uom_id)
        for pol in po_lines:
            alloc = pol.plan_vallejo_allocation_id
            remaining = pol.product_qty - used_qty[pol.id]
            if not alloc or remaining <= 0 or not pol.product_qty:
                continue
            vals_list.append(self._plan_vallejo_committed_vals(pol, alloc, remaining))
        return vals_list

    def _plan_vallejo_common_vals(self, pol, alloc):
        order = pol.order_id
        return {
            'allocation_id': alloc.id,
            'company_id': self.company_id.id,
            'import_id': self.id,
            'purchase_id': order.id,
            'purchase_line_id': pol.id,
            'product_id': pol.product_id.id,
            'partner_id': order.partner_id.id,
            'project_name': self._plan_vallejo_project_name(pol),
            'document_origin': '%s / %s' % (self.name, order.name),
            'levante_date': self.date_levante,
            'currency_id': self.currency_id.id,
        }

    def _plan_vallejo_project_name(self, pol):
        order = pol.order_id
        if 'bl_task_id' in order._fields and order.bl_task_id.project_id:
            return order.bl_task_id.project_id.display_name
        distribution = pol.analytic_distribution or {}
        ids = {int(i) for key in distribution for i in key.split(',') if i}
        if ids:
            return ', '.join(self.env['account.analytic.account'].sudo().browse(ids).mapped('name'))
        return False

    def _plan_vallejo_committed_vals(self, pol, alloc, remaining_qty):
        self.ensure_one()
        date = self.date_rate or fields.Date.context_today(self)
        ratio = remaining_qty / pol.product_qty
        cost = pol.price_subtotal * ratio
        cost_company = self.currency_id._convert(cost, self.company_currency_id, self.company_id, date)
        amount = self.currency_id._convert(cost, alloc.currency_id, self.company_id, date)
        unit_company = self.currency_id._convert(
            pol.price_unit, self.company_currency_id, self.company_id, date)
        vals = self._plan_vallejo_common_vals(pol, alloc)
        vals.update({
            'affectation_type': 'committed',
            'movement_type': 'purchase',
            'amount_affected': amount,
            'quantity': remaining_qty,
            'uom_id': pol.product_uom_id.id,
            'weight': remaining_qty * pol.product_id.weight,
            'volume': remaining_qty * pol.product_id.volume,
            'price_unit': pol.price_unit,
            'price_unit_currency': unit_company,
            'price_cost': cost,
            'price_cost_currency': cost_company,
            'price_subtotal': cost,
            'price_subtotal_currency': cost_company,
            'price_total': cost,
            'price_total_currency': cost_company,
            'price_total_unit': cost / remaining_qty,
            'price_total_unit_currency': cost_company / remaining_qty,
        })
        return vals

    def _plan_vallejo_used_vals(self, il, alloc):
        """Valores definitivos: se leen de Importaciones, sin prorratear de nuevo.

        Valor afectado = mercancía + transporte + aranceles + gastos de aduana
        (fórmula de referencia de la tarea); no incluye seguro ni impuestos.
        """
        self.ensure_one()
        amount = il.price_cost + il.price_freight + il.price_tariff + il.price_expense
        amount = self.currency_id._convert(
            amount, alloc.currency_id, self.company_id, self.date_levante)
        vals = self._plan_vallejo_common_vals(il.line_id, alloc)
        vals.update({
            'affectation_type': 'used',
            'movement_type': 'import',
            'amount_affected': amount,
            'import_line_id': il.id,
            'quantity': il.product_qty,
            'uom_id': il.product_uom.id,
            'weight': il.product_weight,
            'volume': il.product_volume,
        })
        for name in COST_FIELDS:
            vals[name] = il[name]
            vals[name + '_currency'] = il[name + '_currency']
        return vals


class PurchaseImportLine(models.Model):
    _inherit = 'purchase.import.line'

    def unlink(self):
        self.env['plan.vallejo.detail'].sudo().search(
            [('import_line_id', 'in', self.ids)]).unlink()
        return super().unlink()
