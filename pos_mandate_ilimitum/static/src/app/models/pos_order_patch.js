/** @odoo-module */

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

patch(PosOrder.prototype, {
    /**
     * Computed live from the current lines, instead of relying on the
     * server-computed `has_mandate_product` field: that field is only
     * refreshed on the next full sync with the backend, so it stays stale
     * while the cashier is still adding lines to the order in the browser.
     */
    hasMandateProduct() {
        return this.lines.some((line) => line.product_id?.mandate_invoicing);
    },

    /**
     * The order was built from a Sales Order created by an integration
     * (the SGFA service order identifier is set on it).
     */
    isFromIntegration() {
        return this.lines.some((line) => line.sale_order_origin_id?.orden_sgfa);
    },

    setToInvoice(to_invoice) {
        if (this.hasMandateProduct() && !to_invoice) {
            // Mandate Invoicing orders must always be invoiced.
            return;
        }
        return super.setToInvoice(...arguments);
    },
});
