import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { deserializeDate } from "@web/core/l10n/dates";
import { registry } from "@web/core/registry";
import { checkFileSize } from "@web/core/utils/files";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/**
 * Botones "Subir soporte" y "Leer con IA" en el pie del diálogo de una línea del reporte de gastos.
 *
 * El soporte se sube de inmediato y queda pendiente en la línea (receipt_upload_ids); al guardar el
 * reporte se adjunta al gasto. Si la lectura con IA es automática, se lee al subirlo y los datos se
 * llenan en el mismo diálogo; si es manual, se avisa que debe presionar "Leer con IA".
 */
export class ExpenseReceiptUpload extends Component {
    static template = "hr_expense_baseline.ExpenseReceiptUpload";
    static props = { ...standardWidgetProps };

    setup() {
        this.http = useService("http");
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({ busy: false });
        this.fileInput = document.createElement("input");
        this.fileInput.type = "file";
        this.fileInput.accept = "image/jpeg,image/png,image/webp,image/gif,application/pdf";
        this.fileInput.onchange = () => this.onFileSelected();
    }

    get record() {
        return this.props.record;
    }

    get mode() {
        return this.record.data.ai_extract_mode || "off";
    }

    get pendingIds() {
        return this.record.data.receipt_upload_ids?.currentIds || [];
    }

    get isEditable() {
        return !this.props.readonly && this.record.isInEdition;
    }

    get showRead() {
        return this.isEditable && this.mode !== "off" && (this.pendingIds.length || this.record.data.nb_attachment > 0);
    }

    onUploadClick() {
        this.fileInput.value = "";
        this.fileInput.click();
    }

    async onFileSelected() {
        const file = this.fileInput.files[0];
        if (!file || !checkFileSize(file.size, this.notification)) {
            return;
        }
        this.state.busy = true;
        try {
            const response = await this.http.post(
                "/web/binary/upload_attachment",
                { csrf_token: odoo.csrf_token, ufile: [file], model: "hr.expense", id: 0 },
                "text"
            );
            const uploaded = JSON.parse(response);
            if (uploaded.error) {
                this.notification.add(uploaded.error, { type: "danger" });
                return;
            }
            await this.record.data.receipt_upload_ids.addAndRemove({ add: uploaded.map((f) => f.id) });
        } finally {
            this.state.busy = false;
        }
        if (this.mode === "auto") {
            await this.readWithAI();
        } else if (this.mode === "manual") {
            this.notification.add(_t("Soporte cargado. Presione «Leer con IA» para llenar los datos del gasto."), {
                title: _t("Lectura con IA"),
                type: "warning",
            });
        } else {
            this.notification.add(
                _t("Soporte cargado; se adjuntará al gasto al guardar. La lectura con IA está desactivada: para que se lea, actívela en Gastos › Configuración › Ajustes › Lectura de soportes con IA."),
                { title: _t("Lectura con IA desactivada"), type: "warning" }
            );
        }
    }

    async readWithAI() {
        this.state.busy = true;
        try {
            const data = this.record.data;
            const result = await this.orm.call("hr.expense", "ai_read_receipt_values", [], {
                attachment_ids: this.pendingIds,
                expense_id: this.record.resId || false,
                company_id: data.company_id?.id || false,
                current: {
                    total_amount_currency: data.total_amount_currency,
                    currency_id: data.currency_id?.id || false,
                    name: data.name || "",
                    partner_id: data.partner_id?.id || false,
                    invoice_ref: data.invoice_ref || false,
                },
            });
            if (result.error) {
                this.notification.add(result.error, { title: _t("No se pudo leer el soporte"), type: "warning", sticky: true });
                return;
            }
            const values = { ...result.values };
            // La categoría primero: su cambio recalcula cuenta e impuestos; luego total, fecha y demás
            if (values.product_id) {
                await this.record.update({ product_id: values.product_id });
                delete values.product_id;
            }
            if (values.date) {
                values.date = deserializeDate(values.date);
            }
            await this.record.update(values);
            this.notification.add(result.message, { title: _t("Soporte leído con IA"), type: "success" });
        } finally {
            this.state.busy = false;
        }
    }
}

export const expenseReceiptUpload = {
    component: ExpenseReceiptUpload,
    fieldDependencies: [
        { name: "ai_extract_mode", type: "selection" },
        { name: "nb_attachment", type: "integer" },
        { name: "company_id", type: "many2one", relation: "res.company" },
        { name: "currency_id", type: "many2one", relation: "res.currency" },
        { name: "total_amount_currency", type: "monetary" },
        { name: "partner_id", type: "many2one", relation: "res.partner" },
        { name: "invoice_ref", type: "char" },
        { name: "ai_extract_state", type: "selection" },
        { name: "ai_extract_error", type: "char" },
        { name: "ai_extract_summary", type: "html" },
    ],
};

registry.category("view_widgets").add("expense_receipt_upload", expenseReceiptUpload);
