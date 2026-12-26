/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart, useState } from "@odoo/owl";

export class PmoDashboard extends Component {
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.onlySellable = this.props.action?.params?.section === "sellable";
        this.state = useState({ managerId: "", loading: false, data: null });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        if (this.onlySellable) {
            this.state.data = { sellable: await this.orm.call("project.capacity.week", "get_sellable_capacity", []) };
        } else {
            this.state.data = await this.orm.call("project.capacity.week", "get_pmo_dashboard", [], {
                manager_id: this.state.managerId || false,
            });
        }
        this.state.loading = false;
    }

    onManagerChange(ev) {
        this.state.managerId = ev.target.value;
        this.load();
    }

    async onRecompute() {
        this.state.loading = true;
        await this.orm.call("project.capacity.week", "action_refresh", []);
        await this.load();
    }

    openWindow(spec) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: spec.name,
            res_model: spec.res_model,
            domain: spec.domain,
            views: [[spec.view_id || false, "list"], [false, "form"]],
            target: "current",
        });
    }

    openRecord(model, id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    openSellable(row, cell) {
        this.openWindow({
            name: `${row.name} · ${cell.horizon} semanas`,
            res_model: "project.capacity.week",
            domain: [
                ["employee_id", "in", row.employee_ids],
                ["week_start", ">=", cell.week_from],
                ["week_start", "<=", cell.week_to],
            ],
        });
    }
}

PmoDashboard.template = "project_odone.PmoDashboard";
PmoDashboard.props = ["*"];

registry.category("actions").add("project_odone.pmo_dashboard", PmoDashboard);
