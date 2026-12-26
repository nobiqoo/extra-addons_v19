/** @odoo-module **/
import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { fmt, portfolioCards, productCards, refLinesPlugin } from "./demand_analysis_charts";

// Sequential blue ramp (steps 100 → 650) for the ABC/XYZ count matrix
const RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#104281"];

export class DemandAnalysis extends Component {
    static template = "mrp_demand_planning.DemandAnalysis";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.root = useRef("root");
        this.charts = [];
        this.fmt = fmt;
        this.state = useState({
            tab: "product",
            items: [],
            itemId: false,
            data: null,
            portfolio: null,
            cards: [],
            tables: {},
            loading: true,
        });
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            this.state.items = await this.orm.call("demand.planning.item", "get_analysis_items", []);
            const active = this.props.action?.context?.active_id;
            this.state.itemId = active || (this.state.items[0] && this.state.items[0].id) || false;
            await this.load();
        });
        onMounted(() => this.renderCharts());
        onPatched(() => this.renderCharts());
        onWillUnmount(() => this.destroyCharts());
    }

    async load() {
        this.state.loading = true;
        if (this.state.tab === "product" && this.state.itemId) {
            const data = await this.orm.call("demand.planning.item", "get_analysis_data", [[this.state.itemId]]);
            this.state.data = data;
            this.cardDefs = productCards(data);
        } else if (this.state.tab === "portfolio") {
            const data = await this.orm.call("demand.planning.item", "get_portfolio_data", []);
            this.state.portfolio = data;
            this.cardDefs = portfolioCards(data);
        } else {
            this.cardDefs = [];
        }
        // configs hold functions and canvases: keep them out of the reactive state
        this.state.cards = this.cardDefs.map(({ config, ...card }) => card);
        this.state.tables = {};
        this.state.loading = false;
    }

    destroyCharts() {
        for (const chart of this.charts) {
            chart.destroy();
        }
        this.charts = [];
    }

    renderCharts() {
        if (!this.root.el || this.state.loading) {
            return;
        }
        this.destroyCharts();
        for (const card of this.cardDefs || []) {
            const canvas = this.root.el.querySelector(`canvas[data-chart="${card.id}"]`);
            if (canvas && !this.state.tables[card.id]) {
                const type = card.config.type || card.config.data.datasets[0]?.type || "line";
                this.charts.push(new window.Chart(canvas, { type, ...card.config, plugins: [refLinesPlugin] }));
            }
        }
    }

    async onItemChange(ev) {
        this.state.itemId = parseInt(ev.target.value, 10);
        await this.load();
    }

    async setTab(tab) {
        this.state.tab = tab;
        await this.load();
    }

    toggleTable(id) {
        this.state.tables[id] = !this.state.tables[id];
    }

    downloadPng(id) {
        const chart = this.charts.find((c) => c.canvas.dataset.chart === id);
        if (!chart) {
            return;
        }
        const link = document.createElement("a");
        link.href = chart.toBase64Image("image/png", 1);
        link.download = `${id}.png`;
        link.click();
    }

    openItem() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "demand.planning.item",
            res_id: this.state.itemId,
            views: [[false, "form"]],
        });
    }

    matrixCell(abc, xyz) {
        const count = (this.state.portfolio?.matrix || {})[abc + xyz] || 0;
        const max = Math.max(1, ...Object.values(this.state.portfolio?.matrix || {}));
        const step = count ? Math.min(RAMP.length - 1, Math.floor((count / max) * (RAMP.length - 1))) : -1;
        return {
            count,
            style: step < 0 ? "" : `background:${RAMP[step]};color:${step >= 3 ? "#ffffff" : "#0b0b0b"}`,
        };
    }

    get kpis() {
        const h = this.state.data?.item;
        const L = this.state.data?.lead_demand || {};
        if (!h) {
            return [];
        }
        return [
            { label: "Demanda promedio", value: fmt(h.demand_mean), unit: `${h.uom} / ${h.period.toLowerCase()}` },
            { label: "Desviación σ", value: fmt(h.demand_std), unit: `CV ${fmt(h.cv)}` },
            { label: "Lead time usado", value: fmt(h.lt_used, 1), unit: "días" },
            { label: "Stock de seguridad", value: fmt(h.safety_stock), unit: `Z ${fmt(h.z)} · ${fmt(h.service_level, 1)} %` },
            { label: "Punto de reorden", value: fmt(h.reorder_point), unit: h.uom },
            { label: "Probabilidad de quiebre", value: `${fmt(L.stockout, 2)} %`, unit: "por ciclo" },
        ];
    }
}

registry.category("actions").add("mrp_demand_planning.analysis", DemandAnalysis);
