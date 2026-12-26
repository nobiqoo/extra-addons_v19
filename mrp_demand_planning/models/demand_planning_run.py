# -*- coding: utf-8 -*-
import logging
import traceback

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class DemandPlanningRun(models.Model):
    """A planning cycle: one version of the forecast, computed in background,
    approved and published to the MPS or to the replenishment rules."""
    _name = 'demand.planning.run'
    _description = 'Plan de demanda'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'

    name = fields.Char('Nombre', required=True, default=lambda self: _('Plan %s', fields.Date.context_today(self)),
                       tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company,
                                 readonly=True)
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('queued', 'En cola'),
        ('running', 'Calculando'),
        ('done', 'Calculado'),
        ('approved', 'Aprobado'),
        ('published', 'Publicado'),
        ('cancel', 'Cancelado'),
    ], 'Estado', default='draft', required=True, tracking=True, index=True)
    warehouse_ids = fields.Many2many('stock.warehouse', string='Almacenes',
                                     domain="[('company_id', '=', company_id)]",
                                     help='Vacío: todos los almacenes de la compañía.')
    categ_ids = fields.Many2many('product.category', string='Categorías', help='Vacío: todas.')
    product_ids = fields.Many2many('product.product', string='Productos', domain=[('is_storable', '=', True)],
                                   help='Vacío: todos los productos almacenables.')
    auto_publish = fields.Boolean('Publicar al terminar',
                                  help='Aprueba y publica el plan al terminar el cálculo si no hay errores '
                                       'bloqueantes en productos clase A.')
    pending_item_ids = fields.Json('Por calcular', copy=False, default=list)
    item_count = fields.Integer('Productos a calcular', readonly=True)
    done_count = fields.Integer('Calculados', readonly=True)
    error_count = fields.Integer('Con error', readonly=True)
    error_log = fields.Text('Errores', readonly=True)
    progress = fields.Float('Avance', compute='_compute_progress')
    date_start = fields.Datetime('Inicio', readonly=True)
    date_done = fields.Datetime('Fin', readonly=True)
    approved_by = fields.Many2one('res.users', 'Aprobado por', readonly=True)
    published_by = fields.Many2one('res.users', 'Publicado por', readonly=True)
    published_on = fields.Datetime('Publicado el', readonly=True)
    forecast_ids = fields.One2many('demand.planning.forecast', 'run_id', 'Pronósticos')
    forecast_count = fields.Integer(compute='_compute_counts')
    blocking_count = fields.Integer('Bloqueantes clase A', compute='_compute_counts')
    revision_of_id = fields.Many2one('demand.planning.run', 'Revisión de', readonly=True)

    def _compute_progress(self):
        for run in self:
            run.progress = run.done_count / run.item_count * 100 if run.item_count else 0.0

    def _compute_counts(self):
        for run in self:
            run.forecast_count = len(run.forecast_ids)
            run.blocking_count = self.env['demand.planning.item'].search_count([
                ('id', 'in', run.forecast_ids.item_id.ids), ('abc_class', '=', 'A'),
                ('health_state', '=', 'blocking')])

    # ── Cálculo ─────────────────────────────────────────────────────────────

    def action_start(self):
        for run in self:
            if run.state not in ('draft', 'done'):
                raise UserError(_('Solo se calcula un plan en borrador o ya calculado.'))
            company = run.company_id
            run = run.with_company(company)
            self.env['demand.planning.segment.history']._segment_company(company)
            alert = max(self.env['demand.planning.profile'].search([]).mapped('lead_time_alert_percent') or [30.0])
            self.env['demand.planning.leadtime']._measure_company(company, alert_percent=alert)
            warehouses = run.warehouse_ids or self.env['stock.warehouse'].search([('company_id', '=', company.id)])
            product_domain = []
            if run.categ_ids:
                product_domain.append(('categ_id', 'child_of', run.categ_ids.ids))
            if run.product_ids:
                product_domain.append(('id', 'in', run.product_ids.ids))
            items = self.env['demand.planning.item']._sync_items(company, warehouses, product_domain)
            run.forecast_ids.with_context(demand_planning_system=True).unlink()
            run.write({
                'state': 'queued', 'pending_item_ids': items.ids, 'item_count': len(items), 'done_count': 0,
                'error_count': 0, 'error_log': False, 'date_start': fields.Datetime.now(), 'date_done': False,
            })
        self.env.ref('mrp_demand_planning.ir_cron_demand_planning_run')._trigger()
        return True

    @api.model
    def _cron_process(self):
        Cron = self.env['ir.cron']
        runs = self.search([('state', 'in', ('queued', 'running'))], order='id')
        for run in runs:
            run = run.with_company(run.company_id)
            run.state = 'running'
            batch_size = max(run.company_id.dp_batch_size, 1)
            while run.pending_item_ids:
                batch_ids, rest = run.pending_item_ids[:batch_size], run.pending_item_ids[batch_size:]
                items = self.env['demand.planning.item'].browse(batch_ids).exists()
                run._process_items(items)
                run.write({'pending_item_ids': rest, 'done_count': run.done_count + len(batch_ids)})
                remaining_time = Cron._commit_progress(len(batch_ids), remaining=len(rest))
                if rest and remaining_time <= 0:
                    # Out of time: the cron is re-triggered and continues where it left
                    self.env.ref('mrp_demand_planning.ir_cron_demand_planning_run')._trigger()
                    return
            run._finish()
            Cron._commit_progress(0)

    def _process_items(self, items):
        """Compute a batch of items. An error in one product does not stop the others."""
        self.ensure_one()
        errors = []
        try:
            with self.env.cr.savepoint():
                items._build_history()
                items._clean_history()
        except Exception:  # noqa: BLE001 - logged per run, the batch continues item by item
            _logger.exception('Demand planning: history of a batch failed, retrying item by item')
            for item in items:
                try:
                    with self.env.cr.savepoint():
                        item._build_history()
                        item._clean_history()
                except Exception as e:  # noqa: BLE001
                    errors.append('%s: %s' % (item.display_name, e))
                    items -= item
        for item in items:
            try:
                with self.env.cr.savepoint():
                    item._compute_forecast(self)
                    item._compute_parameters()
                    item._check_health()
            except Exception as e:  # noqa: BLE001
                _logger.warning('Demand planning: item %s failed\n%s', item.id, traceback.format_exc())
                errors.append('%s: %s' % (item.display_name, e))
        if errors:
            self.write({
                'error_count': self.error_count + len(errors),
                'error_log': '\n'.join(filter(None, [self.error_log] + errors)),
            })

    def _finish(self):
        self.ensure_one()
        self.write({'state': 'done', 'date_done': fields.Datetime.now()})
        body = _('Plan calculado: %(done)s productos, %(errors)s con error, %(blocking)s bloqueantes clase A.',
                 done=self.item_count, errors=self.error_count, blocking=self.blocking_count)
        self.message_post(body=body, partner_ids=self.create_uid.partner_id.ids, subtype_xmlid='mail.mt_comment')
        if self.auto_publish and not self.blocking_count:
            self.action_approve()
            self.action_publish()

    # ── Aprobación y publicación ────────────────────────────────────────────

    def action_approve(self):
        for run in self:
            if run.state != 'done':
                raise UserError(_('Solo se aprueba un plan calculado.'))
            run.write({'state': 'approved', 'approved_by': self.env.user.id})
        return True

    def action_publish(self):
        for run in self:
            if run.state != 'approved':
                raise UserError(_('Apruebe el plan antes de publicarlo.'))
            if run.blocking_count:
                raise UserError(_(
                    'Hay %s productos clase A con errores bloqueantes de datos maestros. Corríjalos en '
                    'Salud de datos y recalcule el plan.', run.blocking_count))
            items = run.forecast_ids.item_id
            items.with_company(run.company_id).with_context(demand_planning_system=True)._publish(run)
            run.write({'state': 'published', 'published_by': self.env.user.id,
                       'published_on': fields.Datetime.now()})
            run.message_post(body=_('Plan publicado en %s productos.', len(items)))
        return True

    def action_revise(self):
        """An approved plan is not modified: a revision copies it to draft."""
        self.ensure_one()
        revision = self.copy({'name': _('%s (revisión)', self.name), 'revision_of_id': self.id, 'state': 'done',
                              'item_count': self.item_count, 'done_count': self.done_count})
        for line in self.forecast_ids:
            line.copy({'run_id': revision.id, 'published': False})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': revision.id, 'view_mode': 'form'}

    def action_cancel(self):
        if self.filtered(lambda r: r.state == 'published'):
            raise UserError(_('Un plan publicado no se cancela: publique otro que lo reemplace.'))
        self.write({'state': 'cancel', 'pending_item_ids': []})

    def action_draft(self):
        self.filtered(lambda r: r.state == 'cancel').write({'state': 'draft'})

    def action_view_forecasts(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('mrp_demand_planning.action_demand_planning_forecast')
        action['domain'] = [('run_id', '=', self.id)]
        action['context'] = {'search_default_group_product': 1}
        return action

    def action_export_excel(self):
        """Audit workbook with every figure of the plan and the formulas behind it."""
        self.ensure_one()
        return self.env['demand.planning.excel']._export(self, self.forecast_ids.item_id)

    @api.model
    def _cron_auto_cycle(self):
        """Automatic cycle: computes a plan per company and publishes it when it finishes."""
        for company in self.env['res.company'].search([]):
            if not self.env['demand.planning.assignment'].search_count([('company_id', '=', company.id)]):
                continue
            run = self.with_company(company).create({
                'company_id': company.id, 'name': _('Ciclo automático %s', fields.Date.context_today(self)),
                'auto_publish': True,
            })
            run.action_start()
