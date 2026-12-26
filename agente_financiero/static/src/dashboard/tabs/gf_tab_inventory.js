import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import { BASE_TEXT, heatmapOption, tooltipRow, tooltipTitle } from "../../components/gf_chart_options";
import {
    GRID_LINE,
    MUTED_TEXT,
    SERIES_COLORS,
    ZONE_COLORS,
    fmtAxis,
    fmtMoney,
    fmtNumber,
    isNumber,
} from "../../components/gf_format";
import { GfTabBase } from "./gf_tab_base";

const SIGNAL_STYLE = {
    comprar_ya: { icon: "fa-shopping-cart", cls: "o_gf_zone_riesgo", text: "text-danger" },
    comprar_justo: { icon: "fa-cart-arrow-down", cls: "o_gf_zone_atencion", text: "text-warning" },
    subir_precio: { icon: "fa-tag", cls: "o_gf_zone_atencion", text: "text-warning" },
    vender: { icon: "fa-tags", cls: "o_gf_zone_info", text: "text-primary" },
    mantener: { icon: "fa-check", cls: "o_gf_zone_sana", text: "text-success" },
};
const NO_SALES_DAYS = 999;

/** Inventory signals, ABC-XYZ matrix, coverage heatmap and TRM. */
export class GfTabInventory extends GfTabBase {
    static template = "agente_financiero.GfTabInventory";
    static components = { GfChart };

    build(props) {
        const inv = props.data.inventory;
        const symbol = props.data.company?.currency_symbol || "$";
        this.abcOption = null;
        this.heatOption = null;
        this.heatHeight = 320;
        this.trmOption = null;
        if (!inv || !inv.available) {
            return;
        }
        this.abcOption = this.buildAbc(inv.abc_xyz || [], symbol);
        const heat = inv.heatmap || {};
        if ((heat.values || []).length) {
            this.heatOption = this.buildHeat(heat);
            this.heatHeight = Math.max(260, (heat.products || []).length * 30 + 110);
        }
        if (inv.trm && (inv.trm.values || []).length) {
            this.trmOption = this.buildTrm(inv.trm, symbol);
        }
    }

    get inventory() {
        return this.data.inventory;
    }

    get lastRefresh() {
        const value = this.inventory && this.inventory.last_refresh;
        if (!value) {
            return "";
        }
        try {
            return formatDateTime(deserializeDateTime(value));
        } catch {
            return value;
        }
    }

    signalStyle(code) {
        return SIGNAL_STYLE[code] || { icon: "fa-circle", cls: "", text: "text-muted" };
    }

    openSignal(signal) {
        this.props.api.openInventorySignal(signal);
    }

    onSignalKeydown(ev, signal) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.openSignal(signal);
        }
    }

    signalTitle(signal) {
        return _t("Ver los productos: %s", signal.name);
    }

    fmtTrm(value) {
        return isNumber(value) ? fmtMoney(value, this.symbol, false) : "—";
    }

    // ── ABC-XYZ ────────────────────────────────────────────────────────────

    buildAbc(matrix, symbol) {
        const xLabels = ["X", "Y", "Z"];
        const yLabels = ["A", "B", "C"];
        const data = matrix.map(([xyz, abc, count, value]) => [xLabels.indexOf(xyz), yLabels.indexOf(abc), count, value]);
        const counts = data.map((d) => d[2]);
        const xNames = {
            X: _t("X · demanda estable"),
            Y: _t("Y · demanda variable"),
            Z: _t("Z · demanda irregular"),
        };
        const yNames = {
            A: _t("A · 80 % de las ventas"),
            B: _t("B · siguiente 15 %"),
            C: _t("C · último 5 %"),
        };
        const option = heatmapOption({
            xLabels: xLabels.map((x) => xNames[x]),
            yLabels: yLabels.map((y) => yNames[y]),
            data,
            min: 0,
            max: Math.max(1, ...counts),
            unit: "number",
            symbol,
            label: {
                show: true,
                color: "#212529",
                fontSize: 12,
                formatter: (p) => `${fmtNumber(p.value[2], 0)}\n${fmtMoney(p.value[3], symbol, true)}`,
            },
            tooltip: (p) =>
                tooltipTitle(`${yNames[yLabels[p.value[1]]]} · ${xNames[xLabels[p.value[0]]]}`) +
                tooltipRow(null, _t("Productos"), fmtNumber(p.value[2], 0)) +
                tooltipRow(null, _t("Valor en inventario"), fmtMoney(p.value[3], symbol, true)),
        });
        option.visualMap.show = false;
        option.grid.bottom = 8;
        option.series[0].label.lineHeight = 18;
        return option;
    }

    // ── Coverage heatmap ───────────────────────────────────────────────────

    buildHeat(heat) {
        const products = heat.products || [];
        const warehouses = heat.warehouses || [];
        return heatmapOption({
            xLabels: warehouses,
            yLabels: products,
            data: heat.values,
            unit: "days",
            pieces: [
                { lt: 15, color: ZONE_COLORS.riesgo, label: _t("Menos de 15 días") },
                { gte: 15, lt: 30, color: ZONE_COLORS.atencion, label: _t("15 a 30 días") },
                { gte: 30, lt: 90, color: ZONE_COLORS.sana, label: _t("30 a 90 días") },
                { gte: 90, lt: 180, color: "#86b6ef", label: _t("90 a 180 días") },
                { gte: 180, lt: NO_SALES_DAYS, color: "#5598e7", label: _t("Más de 180 días") },
                { gte: NO_SALES_DAYS, color: "#ced4da", label: _t("Sin ventas") },
            ],
            label: {
                show: true,
                color: "#212529",
                fontSize: 11,
                formatter: (p) => (p.value[2] >= NO_SALES_DAYS ? "∞" : fmtNumber(p.value[2], 0)),
            },
            tooltip: (p) => {
                const days = p.value[2];
                const text = days >= NO_SALES_DAYS ? _t("Sin salidas en 90 días") : _t("%s días de cobertura", fmtNumber(days, 0));
                return tooltipTitle(products[p.value[1]] || "") + tooltipRow(p.color, warehouses[p.value[0]] || "", text);
            },
        });
    }

    // ── TRM ────────────────────────────────────────────────────────────────

    buildTrm(trm, symbol) {
        const labels = trm.labels || [];
        const markData = [];
        if (isNumber(trm.avg90)) {
            markData.push({
                yAxis: trm.avg90,
                lineStyle: { color: SERIES_COLORS[1], type: "dashed" },
                label: { formatter: () => _t("Promedio 90 días %s", fmtMoney(trm.avg90, symbol, false)), position: "insideStartTop", color: MUTED_TEXT },
            });
        }
        if (isNumber(trm.budget)) {
            markData.push({
                yAxis: trm.budget,
                lineStyle: { color: SERIES_COLORS[2], type: "dotted" },
                label: { formatter: () => _t("Presupuesto %s", fmtMoney(trm.budget, symbol, false)), position: "insideEndTop", color: MUTED_TEXT },
            });
        }
        const hasReplacement = (trm.replacement || []).some((v) => isNumber(v) && v);
        const axisLabel = (unit) => ({ color: MUTED_TEXT, formatter: (v) => fmtAxis(v, unit, symbol) });
        // Two stacked panels sharing the time axis (no dual y axis).
        const grids = hasReplacement
            ? [
                  { left: 8, right: 16, top: 30, height: "38%", containLabel: true },
                  { left: 8, right: 16, top: "60%", bottom: 8, containLabel: true },
              ]
            : [{ left: 8, right: 16, top: 30, bottom: 8, containLabel: true }];
        const xAxes = grids.map((g, i) => ({
            type: "category",
            gridIndex: i,
            data: labels,
            boundaryGap: false,
            axisLabel: { color: MUTED_TEXT, hideOverlap: true, show: i === grids.length - 1 },
            axisLine: { lineStyle: { color: GRID_LINE } },
            axisTick: { show: false },
        }));
        const yAxes = grids.map((g, i) => ({
            type: "value",
            gridIndex: i,
            scale: true,
            name: i === 0 ? _t("TRM (%s)", trm.currency || "USD") : _t("Valor del inventario importado"),
            nameTextStyle: { color: MUTED_TEXT, align: "left" },
            axisLabel: axisLabel("currency"),
            splitLine: { lineStyle: { color: GRID_LINE } },
        }));
        const series = [
            {
                name: _t("TRM"),
                type: "line",
                xAxisIndex: 0,
                yAxisIndex: 0,
                data: trm.values,
                symbol: "none",
                lineStyle: { width: 2 },
                itemStyle: { color: SERIES_COLORS[0] },
                markLine: markData.length ? { silent: true, symbol: "none", data: markData } : undefined,
            },
        ];
        if (hasReplacement) {
            series.push(
                {
                    name: _t("Costo de reponerlo con esa TRM"),
                    type: "line",
                    xAxisIndex: 1,
                    yAxisIndex: 1,
                    data: trm.replacement,
                    symbol: "none",
                    lineStyle: { width: 2 },
                    itemStyle: { color: SERIES_COLORS[6] },
                },
                {
                    name: _t("Costo en libros"),
                    type: "line",
                    xAxisIndex: 1,
                    yAxisIndex: 1,
                    data: labels.map(() => trm.book_value),
                    symbol: "none",
                    lineStyle: { width: 2, type: "dashed" },
                    itemStyle: { color: MUTED_TEXT },
                }
            );
        }
        return {
            textStyle: BASE_TEXT,
            legend: { top: 0, textStyle: { color: MUTED_TEXT } },
            axisPointer: { link: [{ xAxisIndex: "all" }] },
            tooltip: {
                trigger: "axis",
                confine: true,
                formatter: (params) => {
                    const list = Array.isArray(params) ? params : [params];
                    const index = list[0]?.dataIndex;
                    let html = tooltipTitle(labels[index] || "");
                    html += tooltipRow(SERIES_COLORS[0], _t("TRM"), fmtMoney(trm.values[index], symbol, false));
                    if (hasReplacement) {
                        html += tooltipRow(SERIES_COLORS[6], _t("Costo de reposición"), fmtMoney(trm.replacement[index], symbol, true));
                        html += tooltipRow(MUTED_TEXT, _t("Costo en libros"), fmtMoney(trm.book_value, symbol, true));
                    }
                    return html;
                },
            },
            grid: grids,
            xAxis: xAxes,
            yAxis: yAxes,
            series,
        };
    }
}
