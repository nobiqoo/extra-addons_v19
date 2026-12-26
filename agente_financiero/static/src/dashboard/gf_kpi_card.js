import { Component } from "@odoo/owl";

import { fmtDeltaPct, glossaryFor, isNumber, zoneIcon, zoneLabel } from "../components/gf_format";

/** Card of one indicator with value, traffic light and comparisons. */
export class GfKpiCard extends Component {
    static template = "agente_financiero.GfKpiCard";
    static props = {
        kpi: Object,
        expert: { type: Boolean, optional: true },
        glossary: { type: Object, optional: true },
        compact: { type: Boolean, optional: true },
        onOpen: { type: Function, optional: true },
    };
    static defaultProps = {
        expert: false,
        glossary: {},
        compact: false,
    };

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

    get delta() {
        const value = this.kpi.delta_prev_pct;
        if (!isNumber(value)) {
            return null;
        }
        // Good or bad depends on the desired direction of the indicator.
        const improves = this.kpi.direction === "lower" ? value < 0 : value > 0;
        return {
            text: fmtDeltaPct(value),
            icon: value > 0 ? "fa-arrow-up" : value < 0 ? "fa-arrow-down" : "fa-minus",
            cls: value === 0 ? "text-muted" : improves ? "text-success" : "text-danger",
        };
    }

    has(fmt) {
        return Boolean(fmt) && fmt !== "—";
    }

    get showAction() {
        return this.kpi.zone && !["sana", "sin_dato"].includes(this.kpi.zone) && this.kpi.action_text;
    }

    open() {
        if (this.props.onOpen) {
            this.props.onOpen(this.kpi);
        }
    }

    onKeydown(ev) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.open();
        }
    }
}
