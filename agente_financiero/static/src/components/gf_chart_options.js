/**
 * Builders of ECharts options used by the Agente Financiero.
 * All of them return plain option objects; GfChart only renders them.
 */
import { _t } from "@web/core/l10n/translation";
import {
    GRID_LINE,
    MUTED_TEXT,
    SERIES_COLORS,
    TOTAL_COLOR,
    ZONE_COLORS,
    fmtAxis,
    fmtValue,
    isNumber,
} from "./gf_format";

export const BASE_TEXT = {
    fontFamily: "inherit",
    fontSize: 12,
};

function escapeHtml(text) {
    return String(text ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

/** One tooltip row: colored marker + name + bold value. */
export function tooltipRow(color, name, valueText) {
    const marker = color
        ? `<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${color};margin-right:6px"></span>`
        : "";
    return `<div style="display:flex;justify-content:space-between;gap:16px"><span>${marker}${escapeHtml(
        name
    )}</span><b>${escapeHtml(valueText)}</b></div>`;
}

export function tooltipTitle(text) {
    return `<div style="font-weight:600;margin-bottom:4px">${escapeHtml(text)}</div>`;
}

/** Axis tooltip formatter showing every series formatted with the unit. */
export function axisTooltip(unit, symbol, { skip = [] } = {}) {
    return (params) => {
        const list = Array.isArray(params) ? params : [params];
        if (!list.length) {
            return "";
        }
        let html = tooltipTitle(list[0].axisValueLabel ?? list[0].name);
        for (const p of list) {
            if (skip.includes(p.seriesName)) {
                continue;
            }
            const raw = Array.isArray(p.value) ? p.value[p.value.length - 1] : p.value;
            if (!isNumber(raw)) {
                continue;
            }
            const color = typeof p.color === "string" ? p.color : null;
            html += tooltipRow(color, p.seriesName, fmtValue(raw, unit, symbol));
        }
        return html;
    };
}

export function valueAxis(unit, symbol, extra = {}) {
    return {
        type: "value",
        scale: unit === "ratio" || unit === "days",
        axisLabel: { color: MUTED_TEXT, formatter: (v) => fmtAxis(v, unit, symbol) },
        splitLine: { lineStyle: { color: GRID_LINE } },
        ...extra,
    };
}

export function categoryAxis(labels, extra = {}) {
    return {
        type: "category",
        data: labels,
        axisLabel: { color: MUTED_TEXT, hideOverlap: true },
        axisLine: { lineStyle: { color: GRID_LINE } },
        axisTick: { show: false },
        ...extra,
    };
}

function baseGrid(extra = {}) {
    return { left: 8, right: 16, top: 40, bottom: 8, containLabel: true, ...extra };
}

function legend(show) {
    return show ? { top: 0, left: "center", textStyle: { color: MUTED_TEXT }, itemGap: 16 } : { show: false };
}

// ── Simplified spec ────────────────────────────────────────────────────────

/**
 * spec = {chart_type, labels, series: [{name, data}], unit, ...}
 */
export function buildOptionFromSpec(spec, symbol = "$") {
    if (!spec) {
        return null;
    }
    const type = spec.chart_type || "line";
    const unit = spec.unit || "number";
    const labels = spec.labels || [];
    const series = (spec.series || []).filter((s) => s && Array.isArray(s.data));
    switch (type) {
        case "pie":
            return pieOption(labels, series[0], unit, symbol);
        case "waterfall":
            return waterfallFromSpec(labels, series[0], unit, symbol);
        case "heatmap":
            return heatmapFromSpec(spec, unit, symbol);
        case "scatter":
            return scatterFromSpec(spec, series, unit, symbol);
        case "gauge": {
            const value = series[0]?.data?.[0];
            return gaugeOption({
                value,
                min: spec.min ?? 0,
                max: spec.max ?? (isNumber(value) ? Math.max(100, value * 1.2) : 100),
                unit,
                symbol,
                title: series[0]?.name,
            });
        }
        case "radar":
            return radarFromSpec(labels, series, unit, symbol, spec.max);
        default:
            return cartesianOption(type, labels, series, unit, symbol);
    }
}

function cartesianOption(type, labels, series, unit, symbol) {
    const isArea = type === "area";
    const chartType = type === "bar" ? "bar" : "line";
    return {
        color: SERIES_COLORS,
        textStyle: BASE_TEXT,
        grid: baseGrid({ top: series.length > 1 ? 40 : 16 }),
        legend: legend(series.length > 1),
        tooltip: { trigger: "axis", formatter: axisTooltip(unit, symbol), confine: true },
        xAxis: categoryAxis(labels, chartType === "bar" ? {} : { boundaryGap: false }),
        yAxis: valueAxis(unit, symbol),
        series: series.map((s) => ({
            name: s.name || "",
            type: chartType,
            data: s.data,
            smooth: false,
            showSymbol: labels.length <= 24,
            symbolSize: 7,
            lineStyle: { width: 2 },
            barMaxWidth: 28,
            itemStyle: chartType === "bar" ? { borderRadius: [4, 4, 0, 0] } : undefined,
            areaStyle: isArea ? { opacity: 0.15 } : undefined,
            connectNulls: false,
        })),
    };
}

function pieOption(labels, serie, unit, symbol) {
    const data = labels
        .map((name, i) => ({ name, value: serie?.data?.[i] }))
        .filter((d) => isNumber(d.value) && d.value > 0);
    return {
        color: SERIES_COLORS,
        textStyle: BASE_TEXT,
        tooltip: {
            trigger: "item",
            confine: true,
            formatter: (p) =>
                tooltipTitle(p.name) +
                tooltipRow(p.color, serie?.name || "", `${fmtValue(p.value, unit, symbol)} (${fmtValue(p.percent, "pct")})`),
        },
        legend: { type: "scroll", bottom: 0, textStyle: { color: MUTED_TEXT } },
        series: [
            {
                name: serie?.name || "",
                type: "pie",
                radius: ["40%", "68%"],
                center: ["50%", "45%"],
                itemStyle: { borderColor: "#fff", borderWidth: 2 },
                label: { formatter: "{b}\n{d} %", color: MUTED_TEXT },
                data,
            },
        ],
    };
}

function waterfallFromSpec(labels, serie, unit, symbol) {
    const items = labels.map((name, i) => ({ name, value: serie?.data?.[i] || 0, kind: "delta" }));
    const total = items.reduce((acc, it) => acc + it.value, 0);
    items.push({ name: _t("Total"), value: total, kind: "total" });
    return waterfallOption(items, unit, symbol);
}

function heatmapFromSpec(spec, unit, symbol) {
    const data = spec.series?.[0]?.data || [];
    const values = data.map((d) => d[2]).filter(isNumber);
    return heatmapOption({
        xLabels: spec.labels || [],
        yLabels: spec.y_labels || [],
        data,
        min: values.length ? Math.min(...values) : 0,
        max: values.length ? Math.max(...values) : 1,
        unit,
        symbol,
    });
}

function scatterFromSpec(spec, series, unit, symbol) {
    return {
        color: SERIES_COLORS,
        textStyle: BASE_TEXT,
        grid: baseGrid({ top: series.length > 1 ? 40 : 16 }),
        legend: legend(series.length > 1),
        tooltip: {
            trigger: "item",
            confine: true,
            formatter: (p) => {
                const [x, y] = Array.isArray(p.value) ? p.value : [p.dataIndex, p.value];
                const label = spec.labels?.[p.dataIndex] || p.seriesName;
                return tooltipTitle(label) + tooltipRow(p.color, "x", fmtAxis(x, spec.x_unit || "number", symbol)) +
                    tooltipRow(null, "y", fmtValue(y, unit, symbol));
            },
        },
        xAxis: valueAxis(spec.x_unit || "number", symbol, { scale: true }),
        yAxis: valueAxis(unit, symbol, { scale: true }),
        series: series.map((s) => ({
            name: s.name || "",
            type: "scatter",
            symbolSize: 10,
            data: s.data.map((d, i) => (Array.isArray(d) ? d : [i, d])),
        })),
    };
}

function radarFromSpec(labels, series, unit, symbol, max) {
    const all = series.flatMap((s) => s.data).filter(isNumber);
    const top = max ?? (all.length ? Math.max(...all) * 1.1 : 100);
    return radarOption({
        indicators: labels.map((name) => ({ name, max: top || 1 })),
        series: series.map((s) => ({ name: s.name, value: s.data.map((v) => (isNumber(v) ? v : 0)) })),
        unit,
        symbol,
    });
}

// ── Specific builders ──────────────────────────────────────────────────────

/**
 * Gauge with colored zones.
 * zones: [[fractionUpTo, color], ...] in increasing order (ECharts axisLine format).
 */
export function gaugeOption({ value, min = 0, max = 100, zones, unit = "number", symbol = "$", title = "", decimals }) {
    const clamped = isNumber(value) ? Math.min(Math.max(value, min), max) : min;
    const display = isNumber(value)
        ? decimals !== undefined
            ? value.toFixed(decimals).replace(".", ",")
            : fmtValue(value, unit, symbol)
        : "—";
    return {
        textStyle: BASE_TEXT,
        series: [
            {
                type: "gauge",
                min,
                max,
                startAngle: 200,
                endAngle: -20,
                radius: "95%",
                center: ["50%", "60%"],
                splitNumber: 5,
                axisLine: {
                    lineStyle: {
                        width: 18,
                        color: zones || [[1, TOTAL_COLOR]],
                    },
                },
                pointer: { width: 5, length: "62%", itemStyle: { color: "#495057" } },
                anchor: { show: true, size: 12, itemStyle: { color: "#495057" } },
                axisTick: { show: false },
                splitLine: { length: 18, lineStyle: { color: "#fff", width: 2 } },
                axisLabel: {
                    distance: 24,
                    color: MUTED_TEXT,
                    fontSize: 11,
                    formatter: (v) => fmtAxis(v, unit, symbol),
                },
                title: { show: Boolean(title), offsetCenter: [0, "72%"], color: MUTED_TEXT, fontSize: 13 },
                detail: {
                    valueAnimation: false,
                    offsetCenter: [0, "38%"],
                    fontSize: 26,
                    fontWeight: 600,
                    color: "#343a40",
                    formatter: () => display,
                },
                data: [{ value: clamped, name: title || "" }],
            },
        ],
    };
}

/** Zones of a KPI gauge from its green/red thresholds and direction. */
export function kpiGaugeZones(kpi) {
    const values = [kpi.value, kpi.green, kpi.red, kpi.target].filter(isNumber);
    let min = Math.min(0, ...values);
    let max = Math.max(...values, 0);
    const span = max - min || Math.abs(max) || 1;
    if (min < 0) {
        min -= span * 0.15;
    }
    max += span * 0.35;
    min = roundNice(min);
    max = roundNice(max);
    if (max <= min) {
        max = min + 1;
    }
    const frac = (v) => Math.min(1, Math.max(0, (v - min) / (max - min)));
    const green = isNumber(kpi.green) ? frac(kpi.green) : null;
    const red = isNumber(kpi.red) ? frac(kpi.red) : null;
    let zones;
    if (green === null || red === null) {
        zones = [[1, TOTAL_COLOR]];
    } else if (kpi.direction === "lower") {
        zones = [
            [green, ZONE_COLORS.sana],
            [Math.max(green, red), ZONE_COLORS.atencion],
            [1, ZONE_COLORS.riesgo],
        ];
    } else {
        zones = [
            [red, ZONE_COLORS.riesgo],
            [Math.max(red, green), ZONE_COLORS.atencion],
            [1, ZONE_COLORS.sana],
        ];
    }
    return { min, max, zones };
}

function roundNice(v) {
    if (!v) {
        return 0;
    }
    const mag = Math.pow(10, Math.floor(Math.log10(Math.abs(v))) - 1);
    return Math.round(v / mag) * mag;
}

/** Health score gauge 0-100: 0-40 riesgo, 40-70 atención, 70-100 sana. */
export function healthGaugeOption(score) {
    return gaugeOption({
        value: score,
        min: 0,
        max: 100,
        unit: "number",
        decimals: 0,
        zones: [
            [0.4, ZONE_COLORS.riesgo],
            [0.7, ZONE_COLORS.atencion],
            [1, ZONE_COLORS.sana],
        ],
    });
}

/** 24 month line of a KPI: real, año anterior (dashed), presupuesto (dotted) and meta. */
export function kpiLineOption(kpi, symbol) {
    const s = kpi.series || {};
    const unit = kpi.unit;
    const hasData = (arr) => (arr || []).some(isNumber);
    const series = [
        {
            name: _t("Real"),
            type: kpi.chart_type === "bar" ? "bar" : "line",
            data: s.value || [],
            lineStyle: { width: 2.5 },
            symbolSize: 7,
            barMaxWidth: 22,
            itemStyle: { color: SERIES_COLORS[0], borderRadius: kpi.chart_type === "bar" ? [4, 4, 0, 0] : 0 },
            areaStyle: kpi.chart_type === "area" ? { opacity: 0.15 } : undefined,
        },
    ];
    if (hasData(s.ly)) {
        series.push({
            name: _t("Año anterior"),
            type: "line",
            data: s.ly,
            symbol: "none",
            lineStyle: { width: 2, type: "dashed" },
            itemStyle: { color: SERIES_COLORS[1] },
        });
    }
    if (hasData(s.budget)) {
        series.push({
            name: _t("Presupuesto"),
            type: "line",
            data: s.budget,
            symbol: "none",
            lineStyle: { width: 2, type: "dotted" },
            itemStyle: { color: SERIES_COLORS[2] },
        });
    }
    if (isNumber(s.target ?? kpi.target)) {
        const target = s.target ?? kpi.target;
        series[0].markLine = {
            silent: true,
            symbol: "none",
            lineStyle: { color: ZONE_COLORS.sana, type: "solid", width: 1.5 },
            label: { formatter: () => _t("Meta %s", fmtValue(target, unit, symbol)), position: "insideEndTop", color: MUTED_TEXT },
            data: [{ yAxis: target }],
        };
    }
    return {
        textStyle: BASE_TEXT,
        grid: baseGrid({ top: 40 }),
        legend: legend(series.length > 1),
        tooltip: { trigger: "axis", formatter: axisTooltip(unit, symbol), confine: true },
        xAxis: categoryAxis(s.labels || [], series[0].type === "bar" ? {} : { boundaryGap: false }),
        yAxis: valueAxis(unit, symbol),
        series,
    };
}

/**
 * Waterfall with the invisible stacked bar technique.
 * items: [{name, value, kind: 'total'|'delta'}]; totals are drawn from zero.
 * Bars crossing zero are split in a positive and a negative segment (samesign stacking).
 */
export function waterfallOption(items, unit = "currency", symbol = "$") {
    const placeholder = [];
    const positive = [];
    const negative = [];
    let running = 0;
    items.forEach((item) => {
        let low, high, color;
        if (item.kind === "total") {
            running = item.value;
            low = Math.min(0, item.value);
            high = Math.max(0, item.value);
            color = TOTAL_COLOR;
        } else {
            const before = running;
            running += item.value;
            low = Math.min(before, running);
            high = Math.max(before, running);
            color = item.value >= 0 ? ZONE_COLORS.sana : ZONE_COLORS.riesgo;
        }
        const style = { color, borderRadius: 3 };
        const labelUp = item.value >= 0;
        if (low >= 0) {
            placeholder.push(low);
            positive.push({ value: high - low, itemStyle: style, label: { show: true, position: labelUp ? "top" : "bottom" } });
            negative.push("-");
        } else if (high <= 0) {
            placeholder.push(high);
            positive.push("-");
            negative.push({ value: low - high, itemStyle: style, label: { show: true, position: labelUp ? "top" : "bottom" } });
        } else {
            placeholder.push(0);
            positive.push({ value: high, itemStyle: style, label: { show: labelUp, position: "top" } });
            negative.push({ value: low, itemStyle: style, label: { show: !labelUp, position: "bottom" } });
        }
    });
    const labelFormatter = (p) => fmtAxis(items[p.dataIndex].value, unit, symbol);
    const visible = (name, data) => ({
        name,
        type: "bar",
        stack: "wf",
        barMaxWidth: 46,
        data,
        label: { show: false, color: MUTED_TEXT, fontSize: 11, formatter: labelFormatter },
        emphasis: { focus: "none" },
    });
    return {
        textStyle: BASE_TEXT,
        grid: baseGrid({ top: 24, bottom: 8 }),
        tooltip: {
            trigger: "axis",
            axisPointer: { type: "shadow" },
            confine: true,
            formatter: (params) => {
                const index = (Array.isArray(params) ? params[0] : params).dataIndex;
                const item = items[index];
                const color = item.kind === "total" ? TOTAL_COLOR : item.value >= 0 ? ZONE_COLORS.sana : ZONE_COLORS.riesgo;
                const label = item.kind === "total" ? _t("Valor") : item.value >= 0 ? _t("Aumenta") : _t("Disminuye");
                return tooltipTitle(item.name) + tooltipRow(color, label, fmtValue(item.value, unit, symbol));
            },
        },
        xAxis: categoryAxis(
            items.map((i) => i.name),
            { axisLabel: { color: MUTED_TEXT, interval: 0, width: 96, overflow: "break", fontSize: 11, lineHeight: 15, margin: 10 } }
        ),
        yAxis: valueAxis(unit, symbol, { scale: false }),
        series: [
            {
                name: "placeholder",
                type: "bar",
                stack: "wf",
                silent: true,
                itemStyle: { color: "transparent", borderColor: "transparent" },
                emphasis: { disabled: true },
                tooltip: { show: false },
                data: placeholder,
            },
            visible("positive", positive),
            visible("negative", negative),
        ],
    };
}

/** Generic heatmap: data [[x, y, value]]; continuous or piecewise visualMap. */
export function heatmapOption({ xLabels, yLabels, data, min, max, unit, symbol, pieces, label, tooltip }) {
    const visualMap = pieces
        ? {
              type: "piecewise",
              pieces,
              orient: "horizontal",
              left: "center",
              bottom: 0,
              textStyle: { color: MUTED_TEXT },
          }
        : {
              min,
              max: max === min ? min + 1 : max,
              calculable: false,
              orient: "horizontal",
              left: "center",
              bottom: 0,
              itemHeight: 120,
              inRange: { color: ["#eef5fd", "#c3dbf7", "#8dbbef", "#5b9be2"] },
              textStyle: { color: MUTED_TEXT },
              formatter: (v) => fmtAxis(v, unit, symbol),
          };
    return {
        textStyle: BASE_TEXT,
        grid: baseGrid({ top: 16, bottom: 48 }),
        tooltip: {
            trigger: "item",
            confine: true,
            formatter:
                tooltip ||
                ((p) =>
                    tooltipTitle(`${yLabels[p.value[1]] ?? ""} · ${xLabels[p.value[0]] ?? ""}`) +
                    tooltipRow(p.color, "", fmtValue(p.value[2], unit, symbol))),
        },
        xAxis: categoryAxis(xLabels, { splitArea: { show: true }, position: "top" }),
        yAxis: categoryAxis(yLabels, {
            splitArea: { show: true },
            inverse: true,
            axisLabel: { color: MUTED_TEXT, width: 180, overflow: "truncate" },
        }),
        visualMap,
        series: [
            {
                type: "heatmap",
                data,
                label: label || { show: true, color: "#212529", formatter: (p) => fmtAxis(p.value[2], unit, symbol) },
                itemStyle: { borderColor: "#fff", borderWidth: 2, borderRadius: 3 },
                emphasis: { itemStyle: { shadowBlur: 6, shadowColor: "rgba(0,0,0,0.25)" } },
            },
        ],
    };
}

/** Radar. series: [{name, value: [], color?, dashed?}] */
export function radarOption({ indicators, series, unit = "number", symbol = "$" }) {
    return {
        color: SERIES_COLORS,
        textStyle: BASE_TEXT,
        legend: legend(series.length > 1),
        tooltip: {
            trigger: "item",
            confine: true,
            formatter: (p) => {
                let html = tooltipTitle(p.name);
                indicators.forEach((ind, i) => {
                    html += tooltipRow(null, ind.name, fmtValue(p.value[i], unit, symbol));
                });
                return html;
            },
        },
        radar: {
            indicator: indicators,
            radius: "65%",
            center: ["50%", "55%"],
            axisName: { color: MUTED_TEXT, fontSize: 12 },
            splitLine: { lineStyle: { color: GRID_LINE } },
            splitArea: { show: false },
        },
        series: [
            {
                type: "radar",
                data: series.map((s, i) => ({
                    name: s.name,
                    value: s.value,
                    symbolSize: 7,
                    lineStyle: { width: 2, type: s.dashed ? "dashed" : "solid", color: s.color || SERIES_COLORS[i] },
                    itemStyle: { color: s.color || SERIES_COLORS[i] },
                    areaStyle: s.dashed ? undefined : { opacity: 0.18 },
                })),
            },
        ],
    };
}
