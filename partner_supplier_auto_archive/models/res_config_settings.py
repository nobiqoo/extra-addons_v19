# -*- coding: utf-8 -*-
from odoo import models, fields
from odoo.exceptions import AccessError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    supplier_archive_enabled = fields.Boolean(
        related='company_id.supplier_archive_enabled', readonly=False)
    supplier_archive_period = fields.Integer(
        related='company_id.supplier_archive_period', readonly=False)
    supplier_archive_period_unit = fields.Selection(
        related='company_id.supplier_archive_period_unit', readonly=False)
    supplier_archive_include_refunds = fields.Boolean(
        related='company_id.supplier_archive_include_refunds', readonly=False)
    supplier_archive_exclude_balance = fields.Boolean(
        related='company_id.supplier_archive_exclude_balance', readonly=False)
    supplier_archive_exclude_open_po = fields.Boolean(
        related='company_id.supplier_archive_exclude_open_po', readonly=False)
    supplier_archive_simulation = fields.Boolean(
        related='company_id.supplier_archive_simulation', readonly=False)

    def _supplier_archive_check_access(self):
        if not self.env.user.has_group('account.group_account_manager'):
            raise AccessError(self.env._('Solo el Administrador de contabilidad puede ejecutar el archivado de proveedores.'))

    def action_supplier_archive_run(self):
        """Botón "Ejecutar ahora": guarda los ajustes y ejecuta el proceso
        respetando el modo simulación de la compañía."""
        self.ensure_one()
        self._supplier_archive_check_access()
        self.execute()
        company = self.company_id
        log = self.env['supplier.archive.engine']._run_for_company(
            company, simulation=company.supplier_archive_simulation, trigger='manual')
        return log._action_open_form()

    def action_supplier_archive_candidates(self):
        """Botón "Ver candidatos": ejecuta una simulación y muestra el listado."""
        self.ensure_one()
        self._supplier_archive_check_access()
        self.execute()
        log = self.env['supplier.archive.engine']._run_for_company(
            self.company_id, simulation=True, trigger='manual')
        return log._action_open_lines()

    def action_supplier_archive_logs(self):
        self.ensure_one()
        self._supplier_archive_check_access()
        return self.env['ir.actions.act_window']._for_xml_id(
            'partner_supplier_auto_archive.action_supplier_archive_log')
