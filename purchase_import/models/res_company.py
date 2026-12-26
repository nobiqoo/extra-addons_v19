# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, sql

# Menús y vistas de lista/búsqueda de las funciones avanzadas: solo quedan activos mientras
# alguna compañía tenga la política. En los formularios la visibilidad es por compañía, con
# el campo relacionado «purchase_import_advanced» de cada modelo.
ADVANCED_UI_XMLIDS = (
    "purchase_import.menu_purchase_import_type",
    "purchase_import.menu_purchase_import_transit_line",
    "purchase_import.menu_import_zf_transfer",
    "purchase_import.menu_purchase_import_transit_report",
    "purchase_import.menu_account_transit_report",
    "purchase_import.view_purchase_import_tree_transit",
    "purchase_import.view_move_line_tree_import",
    "purchase_import.view_account_move_line_filter_import",
)


class ResCompany(models.Model):
    _inherit = "res.company"

    # Sin uso: el arancel sale de la tabla del producto y se reemplaza por el facturado. Ya no se
    # muestra en Ajustes; se conserva el campo por compatibilidad.
    purchase_import_tariff = fields.Selection(
        selection=[("tariff", "Tax"), ("invoice", "Invoice")], default="tariff"
    )

    purchase_import_freight = fields.Selection(
        selection=[("freight", "Freight"), ("invoice", "Invoice")], default="freight"
    )

    purchase_import_tax = fields.Boolean(
        string="Create Invoice Tax?",
        default=False,
    )

    purchase_import_type = fields.Selection(
        selection=[
            ("amount_untaxed_signed", "Amount Untaxed"),
            ("amount_total_signed", "Amount Total"),
        ],
        string="Invoice Value",
        required=True,
        default="amount_untaxed_signed",
        help="The value of invoices in imports.",
    )

    purchase_import_advanced = fields.Boolean(
        string="Funciones avanzadas de importación",
        help="Activa el flujo de validación desde la recepción con recepciones parciales, el "
        "arancel y el IVA teóricos (IVA descontable fuera del costo, reparto «Por arancel»), los "
        "tipos de importación con mercancía en tránsito, la Zona Franca con traslados parciales, "
        "el packing list en la factura y el cargue masivo de lotes.\n"
        "Inactivo: la importación trabaja con el flujo y los cálculos anteriores.",
    )
    purchase_import_flow = fields.Selection(
        selection=[
            ("import", "Desde la importación"),
            ("picking", "Desde la recepción"),
        ],
        string="Flujo de validación de importaciones",
        required=True,
        default="import",
        help="Desde la importación: la recepción solo se valida con «Hecho» en la importación.\n"
        "Desde la recepción: la recepción se valida en Inventario/Compras y la importación "
        "se cierra sola al recibir el 100 %.",
    )
    purchase_import_close_partial = fields.Boolean(
        string='Cerrar importaciones con ingresos parciales',
        help='Permite finalizar la importación con lo recibido aunque tenga recepciones '
             'pendientes (backorders). Lo pendiente queda libre para otra importación.',
    )

    def _purchase_import_flow(self):
        """Flujo de validación vigente: sin las funciones avanzadas siempre es desde la importación."""
        self.ensure_one()
        return self.purchase_import_flow if self.purchase_import_advanced else "import"

    # -------------------------------------------------------------------------
    # Política «Funciones avanzadas de importación»
    # -------------------------------------------------------------------------

    def _auto_init(self):
        is_new = not sql.column_exists(self.env.cr, "res_company", "purchase_import_advanced")
        res = super()._auto_init()
        if is_new:
            self._purchase_import_advanced_init()
        return res

    def _purchase_import_advanced_init(self):
        """La política nace inactiva, salvo en las compañías que ya usaban las funciones avanzadas
        cuando llega a su base: esas la conservan para no cambiarles el comportamiento."""
        cr = self.env.cr
        used = []
        if sql.column_exists(cr, "res_company", "purchase_import_flow"):
            used.append(SQL("c.purchase_import_flow = 'picking'"))
        if sql.column_exists(cr, "res_company", "purchase_import_close_partial"):
            used.append(SQL("c.purchase_import_close_partial IS TRUE"))
        if sql.table_exists(cr, "purchase_import_type"):
            used.append(SQL("EXISTS (SELECT 1 FROM purchase_import_type t WHERE t.company_id = c.id)"))
        if sql.table_exists(cr, "purchase_import"):
            used.append(SQL(
                "EXISTS (SELECT 1 FROM purchase_import i WHERE i.company_id = c.id AND i.state = 'partial')"
            ))
        if not used:
            return
        cr.execute(SQL(
            "UPDATE res_company c SET purchase_import_advanced = TRUE WHERE %s", SQL(" OR ").join(used),
        ))
        self.env.invalidate_all()

    @api.model
    def _purchase_import_sync_advanced_ui(self):
        """Deja activos los menús y vistas de las funciones avanzadas solo si alguna compañía las usa."""
        enabled = bool(self.sudo().with_context(active_test=False).search_count(
            [("purchase_import_advanced", "=", True)], limit=1,
        ))
        for xmlid in ADVANCED_UI_XMLIDS:
            record = self.env.ref(xmlid, raise_if_not_found=False)
            if record and record.active != enabled:
                record.sudo().active = enabled

    def _purchase_import_check_disable(self):
        """Con mercancía a medio camino no se apaga la política: quedaría sin quién la libere."""
        for company in self:
            domain = [("company_id", "=", company.id)]
            pending = []
            if self.env["purchase.import"].sudo().search_count(domain + [("state", "=", "partial")], limit=1):
                pending.append(_("importaciones en recepción parcial"))
            if self.env["purchase.import.transit.line"].sudo().search_count(
                domain + [("state", "in", ("transit", "partial"))], limit=1,
            ):
                pending.append(_("saldo de mercancía o gastos en tránsito"))
            if self.env["import.zf.transfer"].sudo().search_count(
                domain + [("state", "not in", ("done", "cancel"))], limit=1,
            ):
                pending.append(_("traslados de Zona Franca sin ingresar a bodega"))
            if pending:
                raise UserError(_(
                    "No se pueden desactivar las funciones avanzadas de importación en %(company)s: "
                    "tiene %(pending)s. Termínelos o anúlelos primero.",
                    company=company.display_name, pending=", ".join(pending),
                ))

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        if any(companies.mapped("purchase_import_advanced")):
            self._purchase_import_sync_advanced_ui()
        return companies

    def write(self, vals):
        if "purchase_import_advanced" not in vals:
            return super().write(vals)
        if not vals["purchase_import_advanced"]:
            self.filtered("purchase_import_advanced")._purchase_import_check_disable()
        res = super().write(vals)
        self._purchase_import_sync_advanced_ui()
        return res
