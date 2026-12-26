import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

import { GfChart } from "../components/gf_chart";

/**
 * Renders a chart from a Json (or Text with JSON) field holding a simplified
 * spec: {chart_type, labels, series: [{name, data}], unit}.
 */
export class GfChartField extends Component {
    static template = "agente_financiero.GfChartField";
    static components = { GfChart };
    static props = {
        ...standardFieldProps,
        height: { type: [Number, String], optional: true },
    };
    static defaultProps = {
        height: 360,
    };

    setup() {
        this._lastRaw = undefined;
        this._lastSpec = null;
    }

    /** Parsed spec, memoized by raw value so the chart only redraws on change. */
    get spec() {
        const raw = this.props.record.data[this.props.name];
        if (raw === this._lastRaw) {
            return this._lastSpec;
        }
        this._lastRaw = raw;
        let spec = raw;
        if (typeof raw === "string") {
            try {
                spec = raw.trim() ? JSON.parse(raw) : null;
            } catch {
                spec = null;
            }
        }
        const valid =
            spec &&
            typeof spec === "object" &&
            Array.isArray(spec.series) &&
            spec.series.some((s) => s && Array.isArray(s.data) && s.data.length);
        this._lastSpec = valid ? spec : null;
        return this._lastSpec;
    }

    get emptyStyle() {
        const h = this.props.height;
        return `height: ${typeof h === "number" ? `${h}px` : h};`;
    }

    get symbol() {
        const spec = this.spec;
        return (spec && spec.currency_symbol) || "$";
    }
}

export const gfChartField = {
    component: GfChartField,
    displayName: _t("Gráfico (Agente Financiero)"),
    supportedTypes: ["json", "text"],
    extractProps: ({ options }) => (options.height ? { height: options.height } : {}),
};

registry.category("fields").add("gf_chart", gfChartField);
