# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

BILL_TYPES = ('in_invoice',)
BILL_AND_REFUND_TYPES = ('in_invoice', 'in_refund')


class SupplierArchiveEngine(models.AbstractModel):
    """Lógica de evaluación y archivado de proveedores inactivos.

    La evaluación se hace siempre sobre el contacto comercial (empresa padre):
    las facturas, saldos, órdenes de compra y usuarios de cualquier contacto
    hijo cuentan para el padre.
    """
    _name = 'supplier.archive.engine'
    _description = 'Motor de archivado de proveedores inactivos'

    # ------------------------------------------------------------------
    # Puntos de entrada
    # ------------------------------------------------------------------
    @api.model
    def _cron_archive_inactive_suppliers(self):
        companies = self.env['res.company'].sudo().search([('supplier_archive_enabled', '=', True)])
        if not companies:
            _logger.info('Archivado de proveedores inactivos: ninguna compañía tiene el proceso activo.')
            return
        for company in companies:
            self._run_for_company(company, simulation=company.supplier_archive_simulation, trigger='cron')

    @api.model
    def _run_for_company(self, company, simulation=False, trigger='manual', partner_ids=None):
        """Evalúa (y, si no es simulación, archiva) los proveedores inactivos
        de una compañía. Devuelve el registro de ejecución creado.

        :param partner_ids: opcional, limita la evaluación a estos contactos
            comerciales (uso técnico / pruebas).
        """
        user = self.env.user
        engine = self.sudo().with_company(company).with_context(active_test=True, tracking_disable=False)
        company = company.sudo()
        today = fields.Date.context_today(engine)
        period_start = company._supplier_archive_period_start(today)
        period_label = company._supplier_archive_period_label()

        evaluated = engine._get_scope_partners(company, partner_ids=partner_ids)
        candidates = engine._filter_candidates(evaluated, company, today, period_start)
        last_bills = engine._get_last_bills(candidates, company)

        log = engine.env['supplier.archive.log'].create({
            'company_id': company.id,
            'user_id': user.id,
            'trigger': trigger,
            'mode': 'simulation' if simulation else 'real',
            'period_label': period_label,
            'period_start': period_start,
            'evaluated_count': len(evaluated),
            'candidate_count': len(candidates),
        })

        line_vals = []
        errors = []
        archived_count = archived_child_count = 0
        for partner in candidates:
            last_bill = last_bills.get(partner.id)
            children = engine._get_active_children(partner)
            vals = {
                'log_id': log.id,
                'partner_id': partner.id,
                'last_bill_id': last_bill and last_bill[0],
                'last_bill_date': last_bill and last_bill[1],
                'child_count': len(children),
                'state': 'candidate',
            }
            if not simulation:
                try:
                    with engine.env.cr.savepoint():
                        engine._archive_partner(partner, children, last_bill and last_bill[1], period_label, today)
                    vals['state'] = 'archived'
                    archived_count += 1
                    archived_child_count += len(children)
                except Exception as e:  # noqa: BLE001 - se registra y se continúa con el siguiente
                    _logger.exception('Error archivando el proveedor %s (%s)', partner.display_name, partner.id)
                    vals.update(state='error', message=str(e)[:250])
                    errors.append('%s (ID %s): %s' % (partner.display_name, partner.id, e))
            line_vals.append(vals)
        engine.env['supplier.archive.log.line'].create(line_vals)
        log.write({
            'archived_count': archived_count,
            'archived_child_count': archived_child_count,
            'error_count': len(errors),
            'error_message': '\n'.join(errors) or False,
        })
        _logger.info(
            'Archivado de proveedores inactivos [%s] %s: evaluados=%s candidatos=%s archivados=%s errores=%s',
            company.name, log.mode, len(evaluated), len(candidates), archived_count, len(errors))
        return log.with_env(self.env)

    # ------------------------------------------------------------------
    # Alcance y exclusiones
    # ------------------------------------------------------------------
    def _get_scope_partners(self, company, partner_ids=None):
        """Contactos comerciales activos que son proveedores: rango de
        proveedor > 0 (en el contacto o en un hijo) o al menos una factura de
        proveedor publicada histórica."""
        Partner = self.env['res.partner']
        supplier_ids = set(
            Partner.with_context(active_test=False).search([('supplier_rank', '>', 0)]).commercial_partner_id.ids)
        groups = self.env['account.move']._read_group(
            [('move_type', 'in', BILL_TYPES), ('state', '=', 'posted')],
            groupby=['commercial_partner_id'],
        )
        supplier_ids.update(partner.id for partner, in groups if partner)
        if partner_ids is not None:
            supplier_ids &= set(partner_ids)
        if not supplier_ids:
            return Partner
        partners = Partner.search([
            ('id', 'in', list(supplier_ids)),
            ('company_id', 'in', [False, company.id]),
        ])
        # Solo contactos comerciales (empresa padre o contacto sin padre).
        return partners.filtered(lambda p: p.commercial_partner_id == p)

    def _filter_candidates(self, partners, company, today, period_start):
        if not partners:
            return partners
        excluded = set()
        excluded |= self._excluded_own_companies(partners)
        excluded |= self._excluded_with_users(partners)
        excluded |= self._excluded_manual(partners, today)
        excluded |= self._excluded_recent(partners, period_start)
        if company.supplier_archive_exclude_balance:
            excluded |= self._excluded_with_balance(partners)
        if company.supplier_archive_exclude_open_po:
            excluded |= self._excluded_with_open_po(partners)
        remaining = partners.filtered(lambda p: p.id not in excluded)
        active_ids = self._partners_with_activity(remaining, today)
        return remaining.filtered(lambda p: p.id not in active_ids)

    def _excluded_own_companies(self, partners):
        companies = self.env['res.company'].with_context(active_test=False).search([])
        return set(companies.partner_id.commercial_partner_id.ids) & set(partners.ids)

    def _excluded_with_users(self, partners):
        users = self.env['res.users'].with_context(active_test=False).search([
            ('partner_id.commercial_partner_id', 'in', partners.ids),
        ])
        return set(users.partner_id.commercial_partner_id.ids)

    def _excluded_manual(self, partners, today):
        return {
            p.id for p in partners
            if p.supplier_no_auto_archive
            or (p.supplier_no_auto_archive_until and p.supplier_no_auto_archive_until >= today)
        }

    def _excluded_recent(self, partners, period_start):
        return {p.id for p in partners if p.create_date and p.create_date.date() >= period_start}

    def _excluded_with_balance(self, partners):
        """Facturas o pagos sin conciliar en cuentas por cobrar / por pagar,
        en cualquier compañía."""
        groups = self.env['account.move.line']._read_group(
            [
                ('parent_state', '=', 'posted'),
                ('account_id.account_type', 'in', ('asset_receivable', 'liability_payable')),
                ('reconciled', '=', False),
                ('amount_residual', '!=', 0),
                ('partner_id.commercial_partner_id', 'in', partners.ids),
            ],
            groupby=['partner_id'],
        )
        return {partner.commercial_partner_id.id for partner, in groups}

    def _excluded_with_open_po(self, partners):
        """Órdenes de compra confirmadas que no están facturadas por completo,
        en cualquier compañía."""
        groups = self.env['purchase.order']._read_group(
            [
                ('state', '=', 'purchase'),
                ('invoice_status', '!=', 'invoiced'),
                ('partner_id.commercial_partner_id', 'in', partners.ids),
            ],
            groupby=['partner_id'],
        )
        return {partner.commercial_partner_id.id for partner, in groups}

    def _partners_with_activity(self, partners, today):
        """Contactos con facturas de proveedor publicadas dentro del periodo.
        En multicompañía, el periodo y la opción de notas crédito de cada
        compañía aplican a sus propias facturas; un contacto compartido tiene
        actividad si la tiene en cualquier compañía."""
        if not partners:
            return set()
        active_ids = set()
        for company in self.env['res.company'].search([]):
            move_types = BILL_AND_REFUND_TYPES if company.supplier_archive_include_refunds else BILL_TYPES
            groups = self.env['account.move']._read_group(
                [
                    ('company_id', '=', company.id),
                    ('state', '=', 'posted'),
                    ('move_type', 'in', move_types),
                    ('invoice_date', '>=', company._supplier_archive_period_start(today)),
                    ('invoice_date', '<=', today),
                    ('commercial_partner_id', 'in', partners.ids),
                ],
                groupby=['commercial_partner_id'],
            )
            active_ids.update(partner.id for partner, in groups)
        return active_ids

    # ------------------------------------------------------------------
    # Archivado
    # ------------------------------------------------------------------
    def _get_last_bills(self, partners, company):
        """{partner_id: (move_id, invoice_date)} con la última factura (o nota
        crédito, si aplica) de proveedor publicada, en cualquier compañía."""
        if not partners:
            return {}
        move_types = BILL_AND_REFUND_TYPES if company.supplier_archive_include_refunds else BILL_TYPES
        self.env['account.move'].flush_model(['state', 'move_type', 'invoice_date', 'commercial_partner_id'])
        self.env.cr.execute("""
            SELECT DISTINCT ON (commercial_partner_id) commercial_partner_id, id, invoice_date
              FROM account_move
             WHERE state = 'posted'
               AND move_type IN %s
               AND invoice_date IS NOT NULL
               AND commercial_partner_id IN %s
          ORDER BY commercial_partner_id, invoice_date DESC, id DESC
        """, (move_types, tuple(partners.ids)))
        return {partner_id: (move_id, invoice_date) for partner_id, move_id, invoice_date in self.env.cr.fetchall()}

    def _get_active_children(self, partner):
        return self.env['res.partner'].search([
            ('id', 'child_of', partner.id),
            ('id', '!=', partner.id),
            ('active', '=', True),
        ])

    def _archive_message(self, last_bill_date, period_label):
        if last_bill_date:
            return self.env._(
                'Archivado automáticamente: sin facturas de proveedor desde %(date)s (periodo: %(period)s)',
                date=last_bill_date.strftime('%d/%m/%Y'), period=period_label)
        return self.env._(
            'Archivado automáticamente: sin facturas de proveedor registradas (periodo: %(period)s)',
            period=period_label)

    def _archive_partner(self, partner, children, last_bill_date, period_label, today):
        to_archive = partner | children
        to_archive.write({
            'active': False,
            'supplier_auto_archived_date': today,
        })
        body = self._archive_message(last_bill_date, period_label)
        for record in to_archive:
            record.message_post(body=body, message_type='comment', subtype_xmlid='mail.mt_note')
