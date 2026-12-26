/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, onWillUpdateProps, useRef, useState } from '@odoo/owl';
import { _t } from '@web/core/l10n/translation';

let geometryRequest;
function loadGeometry() {
    if (!geometryRequest) {
        geometryRequest = fetch('/odone_bi_dashboard/static/src/data/world_map.json')
            .then((response) => {
                if (!response.ok) { throw new Error(_t('No se pudo cargar el mapa.')); }
                return response.json();
            }).catch((error) => { geometryRequest = null; throw error; });
    }
    return geometryRequest;
}

export class WorldMap extends Component {
    static template = 'odone_bi_dashboard.WorldMap';
    static props = {
        widget: Object, formatValue: Function,
        interactive: { type: Boolean, optional: true },
        onSelect: { type: Function, optional: true },
        onDetail: { type: Function, optional: true },
        isSelected: { type: Function, optional: true },
        onLevelChange: { type: Function, optional: true },
    };

    setup() {
        this.svg = useRef('svg');
        this.geometry = [];
        this.state = useState({ error: '', zoom: 1, panX: 0, panY: 0, hover: null, citySearch: '', width: 960, height: 480 });
        onWillStart(() => this.load());
        onWillUpdateProps((props) => {
            if (props.widget.map_level !== this.props.widget.map_level) {
                this.reset(); this.state.hover = null; this.state.citySearch = '';
            }
        });
        onMounted(() => {
            this.observer = new ResizeObserver(([entry]) => {
                this.state.width = Math.max(1, entry.contentRect.width);
                this.state.height = Math.max(1, entry.contentRect.height);
            });
            if (this.svg.el) { this.observer.observe(this.svg.el); }
        });
        onWillUnmount(() => this.observer?.disconnect());
    }

    async load() {
        try {
            const data = await loadGeometry();
            this.geometry = data.countries;
            this.state.error = '';
        } catch (error) { this.state.error = error.message; }
    }

    get rows() { return this.props.widget.rows || []; }
    get cities() { return this.props.widget.map_level === 'cities'; }
    located(row) { return this.cities ? Number.isFinite(row.latitude) && Number.isFinite(row.longitude) : this.knownCodes.has(row.code); }
    get rowIndex() {
        if (this.cachedRows !== this.rows) {
            this.cachedRows = this.rows;
            this.cachedIndex = new Map(this.rows.filter((row) => row.code).map((row) => [row.code, row]));
        }
        return this.cachedIndex;
    }
    get knownCodes() {
        if (!this.cachedCodes || this.cachedGeometry !== this.geometry) {
            this.cachedGeometry = this.geometry;
            this.cachedCodes = new Set(this.geometry.map((country) => country.code));
        }
        return this.cachedCodes;
    }
    get unlocated() { return this.rows.filter((row) => !this.located(row)); }
    get points() {
        return this.cities ? this.rows.filter((row) => this.located(row)).map((row) => ({
            ...row, cx: (row.longitude + 180) * 960 / 360, cy: (90 - row.latitude) * 480 / 180,
        })) : this.geometry.filter((country) => this.rowIndex.has(country.code));
    }
    get maximum() { return Math.max(0, ...this.rows.filter((row) => this.located(row)).map((row) => Number(row.value) || 0)); }
    get minimum() { return Math.min(0, ...this.rows.filter((row) => this.located(row)).map((row) => Number(row.value) || 0)); }
    get magnitude() { return Math.max(Math.abs(this.minimum), this.maximum, 1); }
    get bubbles() { return this.cities || this.props.widget.world_map_style === 'bubbles'; }
    get baseFrame() { return this.cities ? this.props.widget.map_view_box || [233, 198, 100, 60] : [0, 0, 960, 480]; }
    get frame() {
        const [bx, by, bw, bh] = this.baseFrame;
        const width = bw / this.state.zoom;
        const height = bh / this.state.zoom;
        const x = Math.max(bx, Math.min(bx + bw - width, bx + (bw - width) / 2 + this.state.panX));
        const y = Math.max(by, Math.min(by + bh - height, by + (bh - height) / 2 + this.state.panY));
        return { x, y, width, height };
    }
    get viewBox() { const f = this.frame; return `${f.x} ${f.y} ${f.width} ${f.height}`; }
    get pixelUnit() { return Math.max(this.frame.width / this.state.width, this.frame.height / this.state.height); }
    get visibleCities() {
        const term = this.state.citySearch.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
        return this.points.filter((point) => !term || point.label.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().includes(term));
    }
    get cityLabels() {
        if (!this.cities) { return []; }
        const labels = [], occupied = [], frame = this.frame, unit = this.pixelUnit;
        for (const point of this.points) {
            if (point.cx < frame.x || point.cx > frame.x + frame.width || point.cy < frame.y || point.cy > frame.y + frame.height) { continue; }
            const text = point.city_name;
            const x = point.cx + this.radius(point) + 3 * unit, y = point.cy;
            const box = { x, y: y - 12 * unit, w: text.length * 6 * unit, h: 15 * unit };
            if (x + box.w > frame.x + frame.width || occupied.some((b) => b.x < box.x + box.w && b.x + b.w > box.x && b.y < box.y + box.h && b.y + b.h > box.y)) { continue; }
            occupied.push(box); labels.push({ ...point, labelX: x, labelY: y });
            if (labels.length >= (this.state.zoom > 1.5 ? 45 : 15)) { break; }
        }
        return labels;
    }

    formatted(value, exact = false) {
        let format = this.props.widget;
        if (exact) { format = { ...format, number_units: 'none', decimal_places: 6 }; }
        else if (format.number_units === 'auto') {
            const magnitude = this.magnitude;
            format = { ...format, number_units: magnitude >= 1e12 ? 'trillions' : magnitude >= 1e9 ? 'billions'
                : magnitude >= 1e6 ? 'millions' : magnitude >= 1e3 ? 'thousands' : 'none' };
        }
        return this.props.formatValue(value, this.props.widget.currency, format);
    }

    title(country) {
        const row = this.rowIndex.get(country.code);
        if (this.cities && !row) { return country.name; }
        return row ? `${row.label}: ${this.formatted(row.value)} · ${this.formatted(row.value, true)}`
            : `${country.name}: ${_t('Sin datos')}`;
    }

    fill(country) {
        if (this.cities) { return country.code === 'CO' ? '#dceefa' : '#edf0f3'; }
        const row = this.rowIndex.get(country.code);
        if (!row || row.value === null || this.bubbles) { return '#dce4ed'; }
        const color = row.value < 0 ? '#e56a31' : this.props.widget.color || '#075fc2';
        const weight = 0.18 + 0.82 * Math.sqrt(Math.abs(row.value) / this.magnitude);
        const rgb = [1, 3, 5].map((index) => Math.round(244 * (1 - weight) + parseInt(color.slice(index, index + 2), 16) * weight));
        return `rgb(${rgb.join(',')})`;
    }

    isSelected(country) {
        const row = this.rowIndex.get(country.code);
        return Boolean(row && this.props.isSelected?.(row));
    }

    radius(country) {
        const value = this.rowIndex.get(country.code)?.value || 0;
        return ((this.cities ? 3 : 4) + (this.cities ? 17 : 22) * Math.sqrt(Math.abs(value) / this.magnitude)) * this.pixelUnit;
    }

    bubbleColor(country) {
        return (this.rowIndex.get(country.code)?.value || 0) < 0 ? '#e56a31' : this.props.widget.color || '#075fc2';
    }

    hover(country) {
        const row = this.rowIndex.get(country.code);
        if (this.cities && !row) { this.state.hover = null; return; }
        this.state.hover = row || { label: country.name, value: null };
    }

    select(country) {
        if (this.panned) { return; }
        this.hover(country);
        const row = this.rowIndex.get(country.code);
        if (row && this.props.interactive) {
            if (!this.cities && row.code === 'CO' && this.props.widget.map_can_show_cities && this.props.onLevelChange) {
                this.props.onLevelChange('cities');
            } else { this.props.onSelect?.(row); }
        }
    }

    selectCity(point) {
        this.panned = false;
        this.select(point);
        this.state.zoom = Math.max(2, this.state.zoom);
        const [bx, by, bw, bh] = this.baseFrame;
        this.state.panX = point.cx - bx - bw / 2;
        this.state.panY = point.cy - by - bh / 2;
    }

    selectUnlocated(row) { this.state.hover = row; this.props.onSelect?.(row); }

    keySelect(event, country) {
        if (['Enter', ' '].includes(event.key)) {
            event.preventDefault();
            this.panned = false;
            this.select(country);
        }
    }

    zoom(factor) { this.state.zoom = Math.min(8, Math.max(1, this.state.zoom * factor)); }
    reset() { Object.assign(this.state, { zoom: 1, panX: 0, panY: 0 }); }

    pointerDown(event) {
        if (event.button !== 0) { return; }
        this.panned = false;
        this.drag = { x: event.clientX, y: event.clientY, panX: this.state.panX, panY: this.state.panY };
    }

    pointerMove(event) {
        if (!this.drag) { return; }
        const dx = event.clientX - this.drag.x;
        const dy = event.clientY - this.drag.y;
        if (Math.abs(dx) + Math.abs(dy) <= 4) { return; }
        this.panned = true;
        if (this.state.zoom > 1) {
            event.preventDefault();
            const rect = this.svg.el.getBoundingClientRect();
            const [, , bw, bh] = this.baseFrame;
            const scale = Math.max(bw / rect.width, bh / rect.height) / this.state.zoom;
            const xRange = (bw - bw / this.state.zoom) / 2;
            const yRange = (bh - bh / this.state.zoom) / 2;
            this.state.panX = Math.min(xRange, Math.max(-xRange, this.drag.panX - dx * scale));
            this.state.panY = Math.min(yRange, Math.max(-yRange, this.drag.panY - dy * scale));
        }
    }

    pointerUp() { this.drag = null; }
}
