/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart, useState } from "@odoo/owl";

export class CapacityHeatmap extends Component {
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            dateFrom: "",
            weeks: 12,
            processId: "",
            seniority: "",
            loading: false,
            data: { weeks: [], rows: [], legend: [], processes: [] },
        });
        this.weekOptions = [4, 8, 12, 16, 26];
        this.seniorityOptions = [
            { value: "1", label: "Junior" },
            { value: "2", label: "Semi-senior" },
            { value: "3", label: "Senior" },
        ];
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        const data = await this.orm.call("project.capacity.week", "get_heatmap_data", [], {
            date_from: this.state.dateFrom || false,
            weeks: this.state.weeks,
            process_id: this.state.processId || false,
            seniority: this.state.seniority || false,
        });
        this.state.data = data;
        this.state.dateFrom = data.date_from;
        this.state.loading = false;
    }

    onDateChange(ev) {
        this.state.dateFrom = ev.target.value;
        this.load();
    }

    onWeeksChange(ev) {
        this.state.weeks = parseInt(ev.target.value);
        this.load();
    }

    onProcessChange(ev) {
        this.state.processId = ev.target.value;
        this.load();
    }

    onSeniorityChange(ev) {
        this.state.seniority = ev.target.value;
        this.load();
    }

    async onRecompute() {
        this.state.loading = true;
        await this.orm.call("project.capacity.week", "action_refresh", []);
        await this.load();
    }

    async openCell(cell) {
        const action = await this.orm.call("project.capacity.week", "action_open_slots", [[cell.id]]);
        this.action.doAction(action);
    }

    cellTitle(cell) {
        return `${cell.planned} h planificadas de ${cell.net} h de capacidad neta · ${cell.free} h libres`;
    }
}

CapacityHeatmap.template = "project_odone.CapacityHeatmap";
CapacityHeatmap.props = ["*"];

registry.category("actions").add("project_odone.capacity_heatmap", CapacityHeatmap);
