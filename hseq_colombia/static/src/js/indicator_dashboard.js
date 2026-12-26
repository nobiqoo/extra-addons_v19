/** @odoo-module **/

import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const PALETTE = ["#5B3F7A", "#1F9E89", "#F0A202", "#D1495B", "#3A86FF", "#8AC926", "#FF7F51", "#6A4C93", "#00A6A6", "#B5838D"];

function formatNumber(value, decimals) {
    return Number(value || 0).toLocaleString("es-CO", { maximumFractionDigits: decimals ?? 2 });
}

export class IndicatorChart extends Component {
    static template = "hseq_colombia.IndicatorChart";
    static props = {
        chart: Object,
        canEdit: Boolean,
        onOpen: Function,
        onEdit: Function,
        onMove: Function,
        onHide: Function,
    };

    setup() {
        this.canvasRef = useRef("canvas");
        onMounted(() => this.renderChart());
        onPatched(() => this.renderChart());
        onWillUnmount(() => this.destroyChart());
    }

    get hasData() {
        const c = this.props.chart;
        return c.type === "kpi" || (c.labels && c.labels.length);
    }

    get kpiText() {
        return formatNumber(this.props.chart.value, this.props.chart.decimals);
    }

    get kpiOk() {
        const c = this.props.chart;
        if (!c.target) {
            return true;
        }
        return c.target_mode === "min" ? c.value >= c.target : c.value <= c.target;
    }

    formatNumber(value) {
        return formatNumber(value, this.props.chart.decimals);
    }

    destroyChart() {
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }
    }

    renderChart() {
        this.destroyChart();
        const c = this.props.chart;
        if (c.type === "kpi" || c.error || !this.canvasRef.el || !this.hasData) {
            return;
        }
        const round = ["pie", "doughnut"].includes(c.type);
        const datasets = c.datasets.map((ds, i) => {
            const color = PALETTE[i % PALETTE.length];
            return {
                label: ds.label,
                data: ds.data,
                backgroundColor: round ? c.labels.map((_, j) => PALETTE[j % PALETTE.length]) : color,
                borderColor: round ? "#ffffff" : color,
                borderWidth: c.type === "line" ? 2 : 1,
                fill: false,
                tension: 0.25,
            };
        });
        if (c.target && !round) {
            datasets.push({
                type: "line",
                label: c.target_label,
                data: c.labels.map(() => c.target),
                borderColor: "#D1495B",
                borderDash: [6, 4],
                borderWidth: 2,
                pointRadius: 0,
                fill: false,
            });
        }
        const self = this;
        const config = {
            type: c.type,
            data: { labels: c.labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: round || c.datasets.length > 1 || Boolean(c.target), position: "bottom" },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => `${ctx.dataset.label}: ${formatNumber(ctx.parsed.y ?? ctx.parsed, c.decimals)} ${c.unit}`,
                        },
                    },
                },
                onClick(evt, elements) {
                    if (!elements.length) {
                        return;
                    }
                    const el = elements[0];
                    const ds = c.datasets[el.datasetIndex];
                    if (!ds) {
                        return; // línea de meta
                    }
                    self.props.onOpen(c, c.domain.concat(ds.domains[el.index]), c.labels[el.index]);
                },
            },
        };
        if (!round) {
            config.options.scales = {
                x: { stacked: c.stacked },
                y: { stacked: c.stacked, beginAtZero: true },
            };
        }
        this.chart = new window.Chart(this.canvasRef.el, config);
    }
}

export class IndicatorDashboard extends Component {
    static template = "hseq_colombia.IndicatorDashboard";
    static components = { IndicatorChart };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ boards: [], boardId: null, charts: [], loading: true, canEdit: false, version: 0 });
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            this.system = (this.props.action && this.props.action.context &&
                this.props.action.context.hseq_management_system) || false;
            this.state.canEdit = await user.hasGroup(
                this.system === "quality" ? "hseq_colombia.group_qms_manager" : "hseq_colombia.group_safety_manager");
            await this.loadBoards();
        });
    }

    async loadBoards() {
        this.state.boards = await this.orm.call("safety.dashboard.board", "get_boards", [], {
            context: { hseq_management_system: this.system },
        });
        if (!this.state.boards.find((b) => b.id === this.state.boardId)) {
            this.state.boardId = this.state.boards.length ? this.state.boards[0].id : null;
        }
        await this.loadCharts();
    }

    async loadCharts() {
        this.state.loading = true;
        this.state.charts = this.state.boardId
            ? await this.orm.call("safety.dashboard.board", "get_board_data", [[this.state.boardId]])
            : [];
        this.state.version++;
        this.state.loading = false;
    }

    async selectBoard(id) {
        this.state.boardId = id;
        await this.loadCharts();
    }

    openRecords(chart, domain, label) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: label ? `${chart.name}: ${label}` : chart.name,
            res_model: chart.model,
            domain,
            views: [[false, "list"], [false, "form"]],
            target: "current",
        });
    }

    openForm(resModel, resId, context = {}, onClose = () => this.loadCharts()) {
        this.action.doAction(
            {
                type: "ir.actions.act_window",
                res_model: resModel,
                res_id: resId || false,
                views: [[false, "form"]],
                target: "new",
                context,
            },
            { onClose }
        );
    }

    editChart(chart) {
        this.openForm("safety.dashboard.chart", chart.id);
    }

    addChart() {
        this.openForm("safety.dashboard.chart", false, { default_board_id: this.state.boardId });
    }

    newBoard() {
        this.openForm("safety.dashboard.board", false,
            { default_management_system: this.system || "sst" }, () => this.loadBoards());
    }

    async move(chart, direction) {
        await this.orm.call("safety.dashboard.chart", "action_move", [[chart.id], direction]);
        await this.loadCharts();
    }

    async hide(chart) {
        await this.orm.write("safety.dashboard.chart", [chart.id], { active: false });
        await this.loadCharts();
    }
}

registry.category("actions").add("hseq_colombia.indicator_dashboard", IndicatorDashboard);
