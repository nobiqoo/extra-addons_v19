/** @odoo-module **/
import { Component } from '@odoo/owl';

export class MeasureMatrixEditor extends Component {
    static template = 'odone_bi_dashboard.MeasureMatrixEditor';
    static props = { rows: Array, fields: Array, onChange: Function };
    get measures() { return this.props.fields.filter((field) => ['float', 'integer', 'monetary'].includes(field.type) && ['measure', 'both'].includes(field.role)); }
    get calculations() { return this.measures.filter((field) => field.calculation_kind !== 'field'); }
    add(kind = 'line') {
        if (this.props.rows.length >= 40) { return; }
        this.props.onChange([...this.props.rows, { label: kind === 'section' ? 'Nuevo grupo' : 'Nuevo indicador', kind, field_id: false, aggregation: 'value', sign: 1 }]);
    }
    change(index, key, value) {
        const rows = this.props.rows.map((row) => ({ ...row }));
        rows[index][key] = value;
        if (key === 'field_id') {
            const field = this.measures.find((field) => field.id === value);
            if (field) { rows[index].label = field.label; rows[index].aggregation = field.calculation_kind === 'measure' ? 'value' : 'sum'; }
        }
        this.props.onChange(rows);
    }
    move(index, direction) {
        const rows = [...this.props.rows], target = index + direction;
        if (target < 0 || target >= rows.length) { return; }
        [rows[index], rows[target]] = [rows[target], rows[index]];
        this.props.onChange(rows);
    }
    remove(index) { this.props.onChange(this.props.rows.filter((row, position) => position !== index)); }
    addCalculations() {
        const used = new Set(this.props.rows.map((row) => row.field_id));
        this.props.onChange([...this.props.rows, ...this.calculations.filter((field) => !used.has(field.id)).map((field) => ({ label: field.label, kind: 'line', field_id: field.id, aggregation: field.calculation_kind === 'measure' ? 'value' : 'sum', sign: 1 }))].slice(0, 40));
    }
}
