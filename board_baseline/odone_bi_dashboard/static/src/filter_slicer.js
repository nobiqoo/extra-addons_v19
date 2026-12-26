/** @odoo-module **/

import { Component, onWillUnmount, onWillUpdateProps, useRef, useState } from '@odoo/owl';
import { hasTouch } from '@web/core/browser/feature_detection';
import { Dropdown } from '@web/core/dropdown/dropdown';
import { useDropdownState } from '@web/core/dropdown/dropdown_hooks';
import { _t } from '@web/core/l10n/translation';

export function choiceKey(row) { return JSON.stringify(row.domain); }

export class FilterSlicer extends Component {
    static template = 'odone_bi_dashboard.FilterSlicer';
    static components = { Dropdown };
    static props = {
        widget: Object,
        selected: { type: Array, optional: true },
        onChange: { type: Function, optional: true },
        getOptions: { type: Function, optional: true },
    };

    setup() {
        this.dropdown = useDropdownState();
        this.searchInput = useRef('slicerSearch');
        this.state = useState({
            search: '', loading: false, error: '',
            rows: this.props.widget.rows || [], hasMore: this.props.widget.has_more || false,
            offset: this.props.widget.next_offset || 0, choices: this.props.selected || [],
        });
        this.request = 0;
        onWillUpdateProps((props) => {
            if (props.selected) { this.state.choices = props.selected; }
            if (props.widget !== this.props.widget) {
                this.request++;
                if (this.state.search && props.getOptions) {
                    this.loadOptions(false, props.getOptions);
                } else {
                    this.state.loading = false;
                    this.state.rows = props.widget.rows || [];
                    this.state.hasMore = props.widget.has_more || false;
                    this.state.offset = props.widget.next_offset || 0;
                }
            }
        });
        onWillUnmount(() => { clearTimeout(this.searchTimer); this.request++; });
    }

    get style() { return this.props.widget.filter_style || 'chips'; }
    get multiple() { return this.props.widget.filter_multi !== false; }
    get summary() {
        return !this.state.choices.length ? _t('Todos') : this.state.choices.length === 1
            ? this.state.choices[0].label : _t('%s seleccionados', this.state.choices.length);
    }
    get rows() {
        if (this.props.getOptions || !this.state.search) { return this.state.rows; }
        const normalize = (text) => String(text).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
        return this.state.rows.filter((row) => normalize(row.label).includes(normalize(this.state.search)));
    }
    isSelected(row) { return this.state.choices.some((item) => choiceKey(item) === choiceKey(row)); }

    focusSearch() {
        if (!(this.env.isSmall && hasTouch())) {
            this.searchInput.el?.focus({ preventScroll: true });
        }
    }

    choose(row) {
        const selected = this.isSelected(row);
        let choices = this.multiple ? this.state.choices.filter((item) => choiceKey(item) !== choiceKey(row)) : [];
        if (!selected) { choices = [...choices, { label: row.label, domain: row.domain }]; }
        this.state.choices = choices;
        if (!this.multiple) { this.dropdown.close(); }
        this.props.onChange?.(choices);
    }

    clear() {
        this.state.choices = [];
        this.props.onChange?.([]);
    }

    search(event) {
        this.state.search = event.target.value;
        clearTimeout(this.searchTimer);
        this.request++;
        if (this.props.getOptions) {
            this.searchTimer = setTimeout(() => this.loadOptions(), 250);
        }
    }

    async loadOptions(append = false, getOptions = this.props.getOptions) {
        if (!getOptions) { return; }
        const request = ++this.request;
        this.state.loading = true;
        this.state.error = '';
        try {
            const data = await getOptions(this.state.search, append ? this.state.offset : 0);
            if (request !== this.request) { return; }
            this.state.rows = append ? [...this.state.rows, ...data.rows] : data.rows;
            this.state.hasMore = data.has_more;
            this.state.offset = data.next_offset;
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.loading = false; }
        }
    }
}
