# -*- coding: utf-8 -*-
from collections import defaultdict

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STATES = [
    ('applied', 'Aplicado automáticamente'),
    ('suggested', 'Sugerido'),
    ('accepted', 'Aprobado'),
    ('rejected', 'Rechazado'),
    ('superseded', 'Reemplazado'),
]
SUGGESTION_SUMMARY = 'Sugerencias de cambio de mín/máx'
OVERRIDE_SUMMARY = 'Regla mín/máx modificada a mano'


class DemandPlanningMinmaxChange(models.Model):
    """Each change of a min/max that follows the forecast: applied, or suggested for approval."""
    _name = 'demand.planning.minmax.change'
    _description = 'Cambio de mín/máx por pronóstico'
    _order = 'create_date desc, id desc'

    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', required=True, index=True,
                              ondelete='cascade')
    company_id = fields.Many2one(related='item_id.company_id', store=True, index=True)
    product_id = fields.Many2one(related='item_id.product_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='item_id.warehouse_id', store=True)
    categ_id = fields.Many2one(related='item_id.product_id.categ_id', store=True, string='Categoría')
    planner_id = fields.Many2one(related='item_id.planner_id', store=True)
    orderpoint_id = fields.Many2one('stock.warehouse.orderpoint', 'Regla', ondelete='cascade', index=True)
    run_id = fields.Many2one('demand.planning.run', 'Plan', ondelete='set null')
    origin = fields.Selection([('publish', 'Publicación del plan'), ('refresh', 'Recálculo diario')], 'Origen',
                              required=True, default='refresh')
    state = fields.Selection(STATES, 'Estado', required=True, default='applied', index=True)
    old_min = fields.Float('Mínimo anterior', digits='Product Unit')
    old_max = fields.Float('Máximo anterior', digits='Product Unit')
    new_min = fields.Float('Mínimo nuevo', digits='Product Unit')
    new_max = fields.Float('Máximo nuevo', digits='Product Unit')
    diff_min = fields.Float('Variación del mínimo', digits='Product Unit', compute='_compute_diff', store=True)
    change_percent = fields.Float('Variación (%)', digits=(16, 1))
    old_demand_lt = fields.Float('Demanda en LT anterior', digits='Product Unit')
    new_demand_lt = fields.Float('Demanda en LT nueva', digits='Product Unit')
    safety_stock = fields.Float('Stock de seguridad', digits='Product Unit')
    calculation = fields.Text('Cálculo')
    note = fields.Char('Nota')
    decided_by = fields.Many2one('res.users', 'Decidido por', readonly=True)
    decided_on = fields.Datetime('Decidido el', readonly=True)

    @api.depends('old_min', 'new_min')
    def _compute_diff(self):
        for change in self:
            change.diff_min = change.new_min - change.old_min

    @api.depends('product_id', 'create_date')
    def _compute_display_name(self):
        for change in self:
            change.display_name = '%s: %s → %s' % (change.product_id.display_name or '', change.old_min, change.new_min)

    # ── Decisiones ──────────────────────────────────────────────────────────

    def action_accept(self):
        for change in self:
            if change.state != 'suggested':
                raise UserError(_('Solo se aprueba una sugerencia pendiente.'))
            orderpoint = change.orderpoint_id.with_context(demand_planning_system=True)
            orderpoint.write({
                'product_min_qty': change.new_min, 'product_max_qty': change.new_max,
                'dp_min_planned': change.new_min, 'dp_max_planned': change.new_max,
                'dp_demand_lt': change.new_demand_lt, 'dp_safety_stock': change.safety_stock,
                'dp_calculation': change.calculation, 'dp_updated_on': fields.Datetime.now(),
                'dp_manual_override': False,
            })
            change.write({'state': 'accepted', 'decided_by': self.env.user.id, 'decided_on': fields.Datetime.now()})
            change.item_id.message_post(body=_(
                '%(user)s aprobó el cambio de la regla: mínimo %(old_min)s → %(min)s, máximo %(old_max)s → %(max)s.',
                user=self.env.user.name, old_min=change.old_min, min=change.new_min, old_max=change.old_max,
                max=change.new_max))
        self._close_activities()
        return True

    def action_reject(self):
        pending = self.filtered(lambda c: c.state == 'suggested')
        pending.write({'state': 'rejected', 'decided_by': self.env.user.id, 'decided_on': fields.Datetime.now()})
        for change in pending:
            change.item_id.message_post(body=_(
                '%(user)s rechazó la sugerencia de mínimo %(min)s y máximo %(max)s: la regla sigue en %(cur_min)s / %(cur_max)s.',
                user=self.env.user.name, min=change.new_min, max=change.new_max, cur_min=change.old_min,
                cur_max=change.old_max))
        pending._close_activities()
        return True

    def _close_activities(self):
        for item in self.item_id:
            if not self.search_count([('item_id', '=', item.id), ('state', '=', 'suggested')]):
                item.activity_ids.filtered(lambda a: a.summary == SUGGESTION_SUMMARY).action_feedback(
                    feedback=_('Sugerencias atendidas.'))

    # ── Avisos ──────────────────────────────────────────────────────────────

    def _notify_planners(self):
        """One notice per planner with the changes of the day, and an activity per product
        that has suggestions waiting for approval."""
        if not self:
            return
        root = self.env.ref('base.user_root')
        planners = self.env.ref('mrp_demand_planning.group_demand_planner').all_user_ids.filtered(
            lambda u: u.active and not u.share and u != root)
        by_user = defaultdict(lambda: self.browse())
        for change in self:
            users = change.item_id.planner_id or planners.filtered(lambda u, c=change: c.company_id in u.company_ids)[:1]
            for user in users:
                by_user[user] |= change
        action = self.env.ref('mrp_demand_planning.action_demand_planning_minmax_change')
        for user, changes in by_user.items():
            applied = changes.filtered(lambda c: c.state == 'applied')
            suggested = changes.filtered(lambda c: c.state == 'suggested')
            rows = Markup('').join(
                Markup('<tr><td>%s</td><td>%s</td><td style="text-align:right">%s → <b>%s</b></td>'
                       '<td style="text-align:right">%s → <b>%s</b></td><td style="text-align:right">%s %%</td></tr>') % (
                    escape(change.product_id.display_name), dict(STATES)[change.state],
                    round(change.old_min, 2), round(change.new_min, 2), round(change.old_max, 2),
                    round(change.new_max, 2), round(change.change_percent, 1))
                for change in changes.sorted(lambda c: (c.state != 'suggested', -c.change_percent)))
            body = Markup(
                '<p>%s</p><table class="table table-sm"><thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th>'
                '<th>%s</th></tr></thead><tbody>%s</tbody></table><p><a href="/odoo/action-%s">%s</a></p>') % (
                _('El pronóstico movió %(applied)s reglas mín/máx y dejó %(suggested)s sugerencias por aprobar.',
                  applied=len(applied), suggested=len(suggested)),
                _('Producto'), _('Estado'), _('Mínimo'), _('Máximo'), _('Variación'), rows,
                action.id, _('Ver cambios de mín/máx'))
            self.env['mail.thread'].sudo().message_notify(
                partner_ids=user.partner_id.ids, subject=_('Mín/máx actualizados por el pronóstico'), body=body,
                subtype_xmlid='mail.mt_note')
            for item in suggested.item_id:
                if not item.activity_ids.filtered(lambda a: a.summary == SUGGESTION_SUMMARY):
                    item.sudo().activity_schedule(
                        'mail.mail_activity_data_todo', user_id=user.id, summary=SUGGESTION_SUMMARY,
                        note=_('El pronóstico sugiere cambiar la regla mín/máx. Apruébela o recházela en '
                               'Abastecimiento › Cambios de mín/máx.'))
