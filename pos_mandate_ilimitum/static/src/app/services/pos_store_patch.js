/** @odoo-module */

import { PosStore } from "@point_of_sale/app/services/pos_store";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { integrationLock } from "@pos_mandate_ilimitum/app/utils/integration_lock";

patch(PosStore.prototype, {
    /**
     * As soon as a Mandate Invoicing product is added to the order, force it
     * to be invoiced - don't wait for the cashier to notice and check the
     * "Invoice" box on the payment screen themselves.
     */
    async addLineToOrder(vals, order, opts, configure) {
        if (this.isIntegrationOrderLocked(order)) {
            this.showIntegrationLockAlert();
            return;
        }
        const result = await super.addLineToOrder(...arguments);
        if (order.hasMandateProduct()) {
            order.setToInvoice(true);
        }
        return result;
    },

    /**
     * Orders that come from an integration are read-only (lines, quantities,
     * prices and customer) unless the cashier belongs to the group allowed to
     * edit them. Refunds are never locked.
     */
    isIntegrationOrderLocked(order = this.getOrder()) {
        return Boolean(
            order &&
                !order.isRefund &&
                !integrationLock.settling &&
                order.isFromIntegration() &&
                !this.getCashier()?._can_edit_integration_orders
        );
    },

    showIntegrationLockAlert() {
        this.dialog.add(AlertDialog, {
            title: _t("Read-only order"),
            body: _t(
                "This order comes from an integration and cannot be modified: lines, quantities, prices and customer are read-only."
            ),
        });
    },

    async selectPartner(currentOrder = this.getOrder()) {
        if (this.isIntegrationOrderLocked(currentOrder)) {
            this.showIntegrationLockAlert();
            return currentOrder.getPartner();
        }
        return super.selectPartner(...arguments);
    },

    async _processSaleOrder() {
        integrationLock.settling++;
        try {
            return await super._processSaleOrder(...arguments);
        } finally {
            integrationLock.settling--;
        }
    },
});
