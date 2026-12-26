import { Component, onMounted, onWillStart, onWillUnmount, useEffect, useRef } from "@odoo/owl";
import { loadJS } from "@web/core/assets";

import { buildOptionFromSpec } from "./gf_chart_options";

const ECHARTS_URL = "/agente_financiero/static/lib/echarts/echarts.min.js";

/** Load ECharts once (loadJS caches the promise by url). */
export async function loadECharts() {
    if (!window.echarts) {
        await loadJS(ECHARTS_URL);
    }
    return window.echarts;
}

/**
 * ECharts wrapper.
 *
 * Give it either a full ECharts `option` or a simplified `spec`
 * ({chart_type, labels, series: [{name, data}], unit}). The chart is updated
 * when the option/spec object changes (by identity), resized with its
 * container and disposed on unmount. `onClick(params)` is called on click.
 */
export class GfChart extends Component {
    static template = "agente_financiero.GfChart";
    static props = {
        option: { optional: true },
        spec: { optional: true },
        height: { type: [Number, String], optional: true },
        symbol: { type: String, optional: true },
        onClick: { type: Function, optional: true },
        cssClass: { type: String, optional: true },
        ariaLabel: { type: String, optional: true },
    };
    static defaultProps = {
        height: 320,
        symbol: "$",
        cssClass: "",
    };

    setup() {
        this.chartRef = useRef("chart");
        this.chart = null;
        this.resizeFrame = null;
        this.onWindowResize = () => this.scheduleResize();

        onWillStart(loadECharts);

        onMounted(() => {
            this.chart = window.echarts.init(this.chartRef.el, null, { renderer: "canvas" });
            this.chart.on("click", (params) => {
                if (this.props.onClick) {
                    this.props.onClick(params);
                }
            });
            window.addEventListener("resize", this.onWindowResize);
            if (window.ResizeObserver) {
                this.resizeObserver = new ResizeObserver(() => this.scheduleResize());
                this.resizeObserver.observe(this.chartRef.el);
            }
        });

        useEffect(
            () => this.applyOption(),
            () => [this.props.option, this.props.spec, this.props.symbol]
        );
        useEffect(
            () => this.scheduleResize(),
            () => [this.props.height]
        );

        onWillUnmount(() => {
            window.removeEventListener("resize", this.onWindowResize);
            if (this.resizeObserver) {
                this.resizeObserver.disconnect();
            }
            if (this.resizeFrame) {
                cancelAnimationFrame(this.resizeFrame);
            }
            if (this.chart) {
                this.chart.dispose();
                this.chart = null;
            }
        });
    }

    get option() {
        if (this.props.option) {
            return this.props.option;
        }
        return this.props.spec ? buildOptionFromSpec(this.props.spec, this.props.symbol) : null;
    }

    get isEmpty() {
        const option = this.option;
        if (!option) {
            return true;
        }
        const series = Array.isArray(option.series) ? option.series : [option.series];
        const hasValue = (d) => d !== null && d !== undefined && d !== "-";
        return !series.some((s) => s && Array.isArray(s.data) && s.data.some(hasValue));
    }

    get style() {
        const h = this.props.height;
        return `height: ${typeof h === "number" ? `${h}px` : h};`;
    }

    applyOption() {
        if (!this.chart) {
            return;
        }
        const option = this.option;
        if (!option) {
            this.chart.clear();
            return;
        }
        this.chart.setOption(option, { notMerge: true, lazyUpdate: true });
    }

    scheduleResize() {
        if (this.resizeFrame) {
            cancelAnimationFrame(this.resizeFrame);
        }
        this.resizeFrame = requestAnimationFrame(() => {
            this.resizeFrame = null;
            if (this.chart && !this.chart.isDisposed()) {
                this.chart.resize();
            }
        });
    }
}
