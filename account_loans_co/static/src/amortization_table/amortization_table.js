import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { useRecordObserver } from "@web/model/relational_model/utils";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { formatFloat, formatMonetary } from "@web/views/fields/formatters";
import { parseFloat } from "@web/views/fields/parsers";

/**
 * Plan de amortización de préstamos bancarios.
 *
 * Muestra una columna por cada concepto de cobro del crédito (distinta por
 * préstamo), permite editar las celdas de las cuotas no causadas y causar cada
 * cuota. Toda la lógica (recálculo, IVA, asientos) vive en el servidor:
 * el widget solo pinta lo que devuelve account.loan.get_amortization_table()
 * y envía cada edición a account.loan.update_amortization_cell().
 */
export class LoanAmortizationTable extends Component {
    static template = "account_loans_co.LoanAmortizationTable";
    static props = { ...standardFieldProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({ data: null, busy: false });
        useRecordObserver(async (record) => {
            // Se vuelve a leer cuando cambia el registro, su estado o sus líneas.
            const resId = record.resId;
            void record.data.state;
            void record.data.line_ids.records.length;
            void record.data.charge_ids?.records.length;
            await this.fetch(resId);
        });
    }

    get resId() {
        return this.props.record.resId;
    }

    async fetch(resId = this.resId) {
        if (!resId) {
            this.state.data = null;
            return;
        }
        this.state.data = await this.orm.call("account.loan", "get_amortization_table", [[resId]]);
    }

    async refresh() {
        await this.props.record.load();
        await this.fetch();
    }

    async ensureSaved() {
        const record = this.props.record;
        if (record.isNew || (await record.isDirty())) {
            const saved = await record.save();
            if (!saved) {
                return false;
            }
        }
        return true;
    }

    // ---------------------------------------------------------------
    // Formato
    // ---------------------------------------------------------------
    money(value) {
        if (value === null || value === undefined || value === false) {
            return "";
        }
        return formatMonetary(value, { currencyId: this.state.data.currency_id });
    }

    number(value) {
        if (value === null || value === undefined || value === false) {
            return "";
        }
        return formatFloat(value, { digits: [16, 2] });
    }

    date(value) {
        return value ? formatDate(deserializeDate(value)) : "";
    }

    rowClass(row) {
        if (row.is_historical) {
            return "text-muted o_loan_row_historical";
        }
        if (row.line_type !== "installment") {
            return "o_loan_row_special";
        }
        return row.is_posted ? "o_loan_row_posted" : "";
    }

    // ---------------------------------------------------------------
    // Acciones
    // ---------------------------------------------------------------
    async onCellChange(row, field, ev) {
        let value = ev.target.value;
        if (field !== "date") {
            try {
                value = value.trim() === "" ? 0 : parseFloat(value);
            } catch {
                this.notification.add(_t("Valor no válido: %s", ev.target.value), { type: "danger" });
                ev.target.value = this.number(this.currentValue(row, field));
                return;
            }
        }
        if (this.state.busy || !(await this.ensureSaved())) {
            return;
        }
        this.state.busy = true;
        try {
            await this.orm.call("account.loan", "update_amortization_cell", [
                [this.resId],
                row.id,
                field,
                value,
            ]);
        } finally {
            this.state.busy = false;
            await this.refresh();
        }
    }

    currentValue(row, field) {
        if (field.startsWith("charge_")) {
            return row.charges[field.slice(7)];
        }
        return row[field];
    }

    async openAction(actionPromise) {
        if (!(await this.ensureSaved())) {
            return;
        }
        const action = await actionPromise();
        await this.action.doAction(action, { onClose: () => this.refresh() });
    }

    onPost(row) {
        return this.openAction(() =>
            this.orm.call("account.loan.line", "action_open_post_wizard", [[row.id]])
        );
    }

    onAddCharge() {
        return this.openAction(() => this.orm.call("account.loan", "action_add_charge", [[this.resId]]));
    }

    onOpenMove(row) {
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "account.move",
            res_id: row.move_id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("fields").add("loan_amortization_table", {
    component: LoanAmortizationTable,
    supportedTypes: ["one2many"],
    relatedFields: [],
});
