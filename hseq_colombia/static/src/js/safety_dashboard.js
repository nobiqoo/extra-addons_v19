/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

export class SafetyDashboard extends Component {
    static template = "hseq_colombia.SafetyDashboard";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null, loading: true });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.data = await this.orm.call("safety.dashboard", "get_dashboard_data", []);
        this.state.loading = false;
    }

    maxValue(series) {
        return Math.max(1, ...series.map((s) => s.value));
    }

    barWidth(item, series) {
        return `${Math.round((item.value / this.maxValue(series)) * 100)}%`;
    }

    openKpi(kpi) {
        if (!kpi.model) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: kpi.label,
            res_model: kpi.model,
            domain: kpi.domain || [],
            views: [[false, "list"], [false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("hseq_colombia.dashboard", SafetyDashboard);
