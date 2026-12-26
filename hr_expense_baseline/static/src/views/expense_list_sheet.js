import { patch } from "@web/core/utils/patch";
import { ExpenseListController } from "@hr_expense/views/list";

/**
 * RF-02 / RF-05: en v19 la lista de gastos muestra Enviar / Aprobar / Contabilizar
 * al seleccionar registros. Ese flujo ahora se hace desde el reporte de gastos, así
 * que se ocultan esos botones y se muestra "Agregar al reporte".
 */
patch(ExpenseListController.prototype, {
    displaySubmit() {
        return false;
    },
    displayApprove() {
        return false;
    },
    displayPost() {
        return false;
    },
    displayAddToSheet() {
        return this.model.root.selection.length > 0;
    },
});
