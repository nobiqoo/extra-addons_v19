import { Component } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

import { GfChart } from "../components/gf_chart";
import { gaugeOption, kpiGaugeZones, kpiLineOption } from "../components/gf_chart_options";
import { fmtDeltaPct, fmtValue, glossaryFor, isNumber, zoneIcon, zoneLabel } from "../components/gf_format";

/** Detail of an indicator: chart (gauge or 24 months), comparisons, explanation and actions. */
export class GfKpiDetailDialog extends Component {
    static template = "agente_financiero.GfKpiDetailDialog";
    static components = { Dialog, GfChart };
    static props = {
        kpi: Object,
        expert: { type: Boolean, optional: true },
        symbol: { type: String, optional: true },
        periodLabel: { type: String, optional: true },
        glossary: { type: Object, optional: true },
        onDrill: Function,
        onAsk: Function,
        close: Function,
    };
    static defaultProps = {
        expert: false,
        symbol: "$",
        periodLabel: "",
        glossary: {},
    };

    setup() {
        const kpi = this.props.kpi;
        this.isGauge = kpi.chart_type === "gauge";
        if (this.isGauge) {
            const { min, max, zones } = kpiGaugeZones(kpi);
            this.gaugeOption = gaugeOption({
                value: kpi.value,
                min,
                max,
                zones,
                unit: kpi.unit,
                symbol: this.props.symbol,
            });
        }
        this.lineOption = kpiLineOption(kpi, this.props.symbol);
    }

    get kpi() {
        return this.props.kpi;
    }

    get zoneLabel() {
        return zoneLabel(this.kpi.zone);
    }

    get zoneIcon() {
        return zoneIcon(this.kpi.zone);
    }

    get glossaryText() {
        return glossaryFor(this.kpi.name, this.props.glossary);
    }

    get deltaText() {
        return isNumber(this.kpi.delta_prev_pct) ? fmtDeltaPct(this.kpi.delta_prev_pct) : "";
    }

    get thresholds() {
        const k = this.kpi;
        return {
            green: fmtValue(k.green, k.unit, this.props.symbol),
            red: fmtValue(k.red, k.unit, this.props.symbol),
            lower: k.direction === "lower",
        };
    }

    async drill() {
        this.props.close();
        await this.props.onDrill();
    }

    async ask() {
        this.props.close();
        await this.props.onAsk();
    }
}
