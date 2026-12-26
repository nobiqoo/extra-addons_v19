import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import { waterfallOption } from "../../components/gf_chart_options";
import { GfTabBase } from "./gf_tab_base";

/** P&L variables that action_drill can open (PL_COMPOSITION of the engine). */
const DRILLABLE = new Set([
    "ventas",
    "costo_ventas",
    "utilidad_bruta",
    "gastos_operacionales",
    "gastos_personal",
    "gastos_admin",
    "gastos_ventas",
    "depreciacion",
    "utilidad_operacional",
    "ebitda",
    "gastos_fin",
    "ingresos_no_operacionales",
    "gastos_no_operacionales",
    "utilidad_antes_impuestos",
    "utilidad_neta",
]);

/** Fallback when the waterfall steps do not bring their `concept`. */
const STEP_CONCEPTS = {
    ventas: "ventas",
    "costo de ventas": "costo_ventas",
    "gastos de personal": "gastos_personal",
    "gastos de administración": "gastos_admin",
    "gastos de ventas": "gastos_ventas",
    depreciaciones: "depreciacion",
    "otros gastos operacionales": "gastos_operacionales",
    "no operacionales": "gastos_no_operacionales",
};

export class GfTabResults extends GfTabBase {
    static template = "agente_financiero.GfTabResults";
    static components = { GfChart };

    setup() {
        super.setup();
        this.onWaterfallClick = (params) => this.waterfallDrill(params);
    }

    build(props) {
        const wf = props.data.waterfall;
        this.waterfallItems = [];
        this.waterfallOption = null;
        if (wf) {
            const symbol = props.data.company?.currency_symbol || "$";
            this.waterfallItems = [
                { name: _t("Utilidad neta %s", wf.from_label), value: wf.start, kind: "total", concept: null },
                ...(wf.steps || []).map((s) => ({
                    name: s.name,
                    value: s.value,
                    kind: "delta",
                    concept: s.concept || STEP_CONCEPTS[(s.name || "").toLowerCase()] || null,
                })),
                { name: _t("Utilidad neta %s", wf.to_label), value: wf.end, kind: "total", concept: "utilidad_neta" },
            ];
            this.waterfallOption = waterfallOption(this.waterfallItems, "currency", symbol);
        }
    }

    get waterfall() {
        return this.data.waterfall;
    }

    get plTable() {
        return this.data.pl_table;
    }

    rowClass(row) {
        return `o_gf_pl_${row.style || "normal"}`;
    }

    canDrill(row) {
        return DRILLABLE.has(row.key);
    }

    drillRow(row) {
        this.props.api.drill(row.key, 1);
    }

    waterfallDrill(params) {
        const item = this.waterfallItems[params.dataIndex];
        if (item && item.concept) {
            this.props.api.drill(item.concept, 1);
        }
    }
}
