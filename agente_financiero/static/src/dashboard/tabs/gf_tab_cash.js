import { _t } from "@web/core/l10n/translation";

import { GfChart } from "../../components/gf_chart";
import { BASE_TEXT, categoryAxis, tooltipRow, tooltipTitle, valueAxis } from "../../components/gf_chart_options";
import { MUTED_TEXT, ZONE_COLORS, fmtMoney, isNumber } from "../../components/gf_format";
import { GfTabBase } from "./gf_tab_base";

/** Fixed color per cash category (color follows the entity, never its rank). */
const CATEGORY_COLORS = {
    cartera: "#1baf7a",
    pedidos_venta: "#2a78d6",
    ventas_proyectadas: "#86b6ef",
    otros_ingresos: "#008300",
    proveedores: "#eb6834",
    pedidos_compra: "#eda100",
    compras_proyectadas: "#f3c46b",
    gastos_generales: "#e87ba4",
    nomina: "#4a3aa7",
    prestaciones: "#9085e9",
    impuestos: "#e34948",
    creditos: "#8c564b",
    otros_egresos: "#7f7f7f",
    inversion: "#17becf",
};
const BALANCE_COLOR = "#212529";

/** 13 week cash flow: chart, weekly table and headline figures. */
export class GfTabCash extends GfTabBase {
    static template = "agente_financiero.GfTabCash";
    static components = { GfChart };

    short(value) {
        return fmtMoney(value, this.props.data.company?.currency_symbol || "$", true);
    }

    build(props) {
        const cash = props.data.cashflow;
        this.rows = [];
        this.option = null;
        if (!cash || !cash.weeks) {
            return;
        }
        const symbol = props.data.company?.currency_symbol || "$";
        const weeks = cash.weeks;
        const active = (cash.categories || []).filter((c) =>
            weeks.some((w) => Math.abs((w.detail || {})[c.code] || 0) >= 0.5)
        );
        this.activeCategories = active;
        this.rows = active.map((c) => ({
            code: c.code,
            name: c.name,
            estimated: c.estimated,
            direction: c.direction,
            values: weeks.map((w) => (w.detail || {})[c.code] || 0),
            total: (cash.totals || {})[c.code] ?? weeks.reduce((acc, w) => acc + ((w.detail || {})[c.code] || 0), 0),
        }));
        this.hasEstimated = active.some((c) => c.estimated);
        this.option = this.buildOption(cash, active, symbol);
    }

    buildOption(cash, categories, symbol) {
        const weeks = cash.weeks;
        const labels = weeks.map((w) => w.label);
        const barSeries = categories.map((c) => ({
            name: c.name,
            type: "bar",
            stack: "cash",
            barMaxWidth: 34,
            itemStyle: {
                color: CATEGORY_COLORS[c.code] || "#999999",
                borderColor: "#fff",
                borderWidth: 1,
                decal: c.estimated
                    ? { symbol: "rect", dashArrayX: [1, 0], dashArrayY: [3, 5], rotation: Math.PI / 4, color: "rgba(255,255,255,0.55)" }
                    : undefined,
            },
            emphasis: { focus: "series" },
            data: weeks.map((w) => {
                const v = (w.detail || {})[c.code] || 0;
                return Math.abs(v) >= 0.5 ? v : "-";
            }),
        }));
        const closing = {
            name: _t("Saldo final de caja"),
            type: "line",
            z: 10,
            symbolSize: 8,
            lineStyle: { width: 2.5, color: BALANCE_COLOR },
            itemStyle: { color: BALANCE_COLOR },
            data: weeks.map((w) => ({
                value: w.closing,
                itemStyle: { color: w.below_min ? ZONE_COLORS.riesgo : BALANCE_COLOR, borderColor: "#fff", borderWidth: 2 },
                symbolSize: w.below_min ? 11 : 8,
            })),
            markLine: isNumber(cash.min_cash) && cash.min_cash
                ? {
                      silent: true,
                      symbol: "none",
                      lineStyle: { color: ZONE_COLORS.riesgo, type: "dashed", width: 1.5 },
                      label: {
                          formatter: () => _t("Caja mínima %s", fmtMoney(cash.min_cash, symbol)),
                          position: "insideEndTop",
                          color: ZONE_COLORS.riesgo,
                      },
                      data: [{ yAxis: cash.min_cash }],
                  }
                : undefined,
        };
        return {
            textStyle: BASE_TEXT,
            grid: { left: 8, right: 16, top: 70, bottom: 8, containLabel: true },
            legend: { type: "scroll", top: 0, textStyle: { color: MUTED_TEXT } },
            tooltip: {
                trigger: "axis",
                axisPointer: { type: "shadow" },
                confine: true,
                formatter: (params) => {
                    const list = Array.isArray(params) ? params : [params];
                    const week = weeks[list[0]?.dataIndex];
                    if (!week) {
                        return "";
                    }
                    let html = tooltipTitle(week.label);
                    html += tooltipRow(null, _t("Saldo inicial"), fmtMoney(week.opening, symbol));
                    for (const p of list) {
                        const raw = typeof p.value === "object" && p.value !== null ? p.value.value : p.value;
                        if (p.seriesType === "bar" && isNumber(raw)) {
                            html += tooltipRow(p.color, p.seriesName, fmtMoney(raw, symbol));
                        }
                    }
                    html += tooltipRow(week.below_min ? ZONE_COLORS.riesgo : BALANCE_COLOR, _t("Saldo final"), fmtMoney(week.closing, symbol));
                    if (week.below_min) {
                        html += `<div style="color:${ZONE_COLORS.riesgo};margin-top:4px">${_t("Por debajo de la caja mínima")}</div>`;
                    }
                    return html;
                },
            },
            xAxis: categoryAxis(labels, {
                axisLabel: {
                    // Weeks below the minimum cash in red (plus red points on the balance line).
                    color: (value, index) => (weeks[index] && weeks[index].below_min ? ZONE_COLORS.riesgo : MUTED_TEXT),
                    interval: 0,
                    fontSize: 11,
                    rotate: weeks.length > 8 ? 30 : 0,
                },
            }),
            yAxis: valueAxis("currency", symbol, { scale: false }),
            series: [...barSeries, closing],
        };
    }

    get cash() {
        return this.data.cashflow;
    }

    get weeks() {
        return (this.cash && this.cash.weeks) || [];
    }

    money(value) {
        if (!isNumber(value) || Math.abs(value) < 0.5) {
            return "";
        }
        return fmtMoney(value, this.symbol, true);
    }

    moneyAlways(value) {
        return fmtMoney(value, this.symbol, true);
    }

    sum(key) {
        return this.weeks.reduce((acc, w) => acc + (w[key] || 0), 0);
    }

    colorStyle(code) {
        return `background-color: ${CATEGORY_COLORS[code] || "#999999"};`;
    }
}
