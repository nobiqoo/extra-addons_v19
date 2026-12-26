/** @odoo-module */

/**
 * Shared state of the read-only lock of POS orders coming from an integration.
 * `settling` is raised while a Sales Order is being loaded into the order, so
 * the lines the POS itself adds are not rejected by the lock.
 */
export const integrationLock = { settling: 0 };
