import { useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import {
    BASE_TEXT,
    axisTooltip,
    categoryAxis,
    gaugeOption,
    valueAxis,
} from "../../components/gf_chart_options";
import { MUTED_TEXT, SERIES_COLORS, ZONE_COLORS, fmtNumber, fmtValue, isNumber } from "../../components/gf_format";
import { GfTabBase } from "./gf_tab_base";

/** DuPont, Altman Z-Score and EVA. Every section may be missing (analytic filter). */
export class GfTabDiagnosis extends GfTabBase {
    static template = "agente_financiero.GfTabDiagnosis";
    static components = { GfChart };

    setup() {
        super.setup();
        this.ui = useState({ factors: 3 });
    }

    build(props) {
        const symbol = props.data.company?.currency_symbol || "$";
        this.zGaugeOption = null;
        this.zHistoryOption = null;
        this.evaOption = null;
        const z = props.data.zscore;
        if (z) {
            this.zGaugeOption = this.buildZGauge(z);
            this.zHistoryOption = this.buildZHistory(z);
        }
        const eva = props.data.eva;
        if (eva && eva.series) {
            this.evaOption = this.buildEva(eva, symbol);
        }
    }

    // ── DuPont ─────────────────────────────────────────────────────────────

    get dupont() {
        return this.data.dupont;
    }

    get factors() {
        const d = this.dupont;
        if (!d) {
            return [];
        }
        return (this.ui.factors === 5 ? d.factors5 : d.factors3) || [];
    }

    setFactors(n) {
        this.ui.factors = n;
    }

    fmtFactor(value, unit) {
        return fmtValue(value, unit === "pct" ? "pct" : "ratio");
    }

    trend(value, previous) {
        if (!isNumber(value) || !isNumber(previous) || value === previous) {
            return { icon: "fa-minus", cls: "text-muted", label: _t("igual") };
        }
        return value > previous
            ? { icon: "fa-arrow-up", cls: "text-body", label: _t("subió") }
            : { icon: "fa-arrow-down", cls: "text-body", label: _t("bajó") };
    }

    get roeTrend() {
        const d = this.dupont;
        const t = this.trend(d?.roe, d?.roe_ly);
        if (t.icon !== "fa-minus") {
            t.cls = d.roe > d.roe_ly ? "text-success" : "text-danger";
        }
        return t;
    }

    // ── Z-Score ────────────────────────────────────────────────────────────

    get zscore() {
        return this.data.zscore;
    }

    zRange(z) {
        const values = [z.value, z.low, z.high, ...((z.series && z.series.values) || [])].filter(isNumber);
        const lo = Math.min(0, ...values);
        const hi = Math.max(...values, (z.high || 3) * 1.4);
        const pad = (hi - lo) * 0.08;
        return { min: Math.floor((lo - (lo < 0 ? pad : 0)) * 10) / 10, max: Math.ceil((hi + pad) * 10) / 10 };
    }

    buildZGauge(z) {
        const { min, max } = this.zRange(z);
        const frac = (v) => Math.min(1, Math.max(0, (v - min) / (max - min)));
        return gaugeOption({
            value: z.value,
            min,
            max,
            unit: "number",
            decimals: 2,
            zones: [
                [frac(z.low), ZONE_COLORS.riesgo],
                [frac(z.high), ZONE_COLORS.atencion],
                [1, ZONE_COLORS.sana],
            ],
        });
    }

    buildZHistory(z) {
        const { min, max } = this.zRange(z);
        const series = z.series || { labels: [], values: [] };
        const area = (from, to, color, name) => [
            { yAxis: from, itemStyle: { color, opacity: 0.1 }, name },
            { yAxis: to },
        ];
        return {
            textStyle: BASE_TEXT,
            grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
            tooltip: {
                trigger: "axis",
                confine: true,
                formatter: axisTooltip("number", "$"),
            },
            xAxis: categoryAxis(series.labels, { boundaryGap: false }),
            yAxis: valueAxis("number", "$", { min, max, scale: false }),
            series: [
                {
                    name: _t("Z-Score"),
                    type: "line",
                    data: series.values,
                    symbolSize: 6,
                    lineStyle: { width: 2.5 },
                    itemStyle: { color: SERIES_COLORS[0] },
                    markArea: {
                        silent: true,
                        label: { show: true, position: "insideTopLeft", color: MUTED_TEXT, fontSize: 11 },
                        data: [
                            area(min, z.low, ZONE_COLORS.riesgo, _t("Riesgo")),
                            area(z.low, z.high, ZONE_COLORS.atencion, _t("Zona gris")),
                            area(z.high, max, ZONE_COLORS.sana, _t("Segura")),
                        ],
                    },
                },
            ],
        };
    }

    get zValueText() {
        return isNumber(this.zscore?.value) ? fmtNumber(this.zscore.value, 2) : "—";
    }

    fmt2(value) {
        return fmtNumber(value, 2);
    }

    // ── EVA ────────────────────────────────────────────────────────────────

    get eva() {
        return this.data.eva;
    }

    get evaPositive() {
        return isNumber(this.eva?.eva_12m) && this.eva.eva_12m >= 0;
    }

    get byAnalytic() {
        return (this.eva && this.eva.by_analytic) || [];
    }

    buildEva(eva, symbol) {
        const s = eva.series;
        return {
            textStyle: BASE_TEXT,
            grid: { left: 8, right: 16, top: 40, bottom: 8, containLabel: true },
            legend: { top: 0, textStyle: { color: MUTED_TEXT } },
            tooltip: { trigger: "axis", confine: true, formatter: axisTooltip("currency", symbol) },
            xAxis: categoryAxis(s.labels),
            yAxis: valueAxis("currency", symbol),
            series: [
                {
                    name: _t("EVA (valor creado)"),
                    type: "bar",
                    barMaxWidth: 18,
                    itemStyle: { color: ZONE_COLORS.sana },
                    data: (s.eva || []).map((v) => ({
                        value: v,
                        itemStyle: {
                            color: isNumber(v) && v < 0 ? ZONE_COLORS.riesgo : ZONE_COLORS.sana,
                            borderRadius: isNumber(v) && v < 0 ? [0, 0, 3, 3] : [3, 3, 0, 0],
                        },
                    })),
                },
                {
                    name: _t("Utilidad operacional después de impuestos"),
                    type: "line",
                    data: s.uodi || [],
                    symbol: "none",
                    lineStyle: { width: 2 },
                    itemStyle: { color: SERIES_COLORS[0] },
                },
                {
                    name: _t("Costo del capital"),
                    type: "line",
                    data: s.capital_charge || [],
                    symbol: "none",
                    lineStyle: { width: 2, type: "dashed" },
                    itemStyle: { color: SERIES_COLORS[1] },
                },
            ],
        };
    }

    pct(value) {
        return fmtValue(value, "pct");
    }

    money(value) {
        return fmtValue(value, "currency", this.symbol);
    }
}
