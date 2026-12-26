/** @odoo-module **/
import { Component, useState } from '@odoo/owl';

export class FinancialStatement extends Component {
    static template = 'odone_bi_dashboard.FinancialStatement';
    static props = { widget: Object, formatValue: Function, onDetail: { type: Function, optional: true } };
    setup() { this.state = useState({ expanded: {} }); }
    get rows() {
        const result = [];
        const visit = (rows, depth) => {
            for (const row of rows) {
                const key = `${this.props.widget.id}:${row.id}`;
                const expanded = this.state.expanded[key] ?? !!row.expanded;
                result.push({ ...row, depth, key, expanded, expandable: !!row.children?.length });
                if (expanded && row.children) { visit(row.children, depth + 1); }
            }
        };
        visit(this.props.widget.rows || [], 0);
        return result;
    }
    toggle(row) { if (row.expandable) { this.state.expanded[row.key] = !row.expanded; } }
    detail(row, column) { if (row.domain?.length || row.drillable) { this.props.onDetail?.(row, column); } }
}
