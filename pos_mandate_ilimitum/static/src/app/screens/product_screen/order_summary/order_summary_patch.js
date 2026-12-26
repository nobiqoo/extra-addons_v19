/** @odoo-module */

import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { patch } from "@web/core/utils/patch";

patch(OrderSummary.prototype, {
    /**
     * Numpad / keyboard edits of the selected line: quantity, price,
     * discount and removal.
     */
    async updateSelectedOrderline() {
        if (this.pos.isIntegrationOrderLocked(this.currentOrder)) {
            this.numberBuffer.reset();
            this.pos.showIntegrationLockAlert();
            return;
        }
        return super.updateSelectedOrderline(...arguments);
    },

    async onOrderlineLongPress() {
        if (this.pos.isIntegrationOrderLocked(this.currentOrder)) {
            this.pos.showIntegrationLockAlert();
            return;
        }
        return super.onOrderlineLongPress(...arguments);
    },

    async setLinePrice() {
        if (this.pos.isIntegrationOrderLocked(this.currentOrder)) {
            this.pos.showIntegrationLockAlert();
            return;
        }
        return super.setLinePrice(...arguments);
    },
});
