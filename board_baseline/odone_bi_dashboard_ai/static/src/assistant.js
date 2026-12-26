/** @odoo-module **/
import { Component, onMounted, onPatched, onWillUnmount, onWillUpdateProps, useRef, useState } from '@odoo/owl';
import { useService } from '@web/core/utils/hooks';
import { patch } from '@web/core/utils/patch';
import {
    BiAgingVisual, BiDashboard, agingAmount, agingComparisonColor, agingPieColors, agingPieLabels,
    agingShare, formatBiValue, isAgingComparison, isAgingPie,
} from '@odone_bi_dashboard/bi_dashboard';
import { WorldMap } from '@odone_bi_dashboard/world_map';
import { FinancialStatement } from '@odone_bi_dashboard/financial_statement';
import { FilterSlicer } from '@odone_bi_dashboard/filter_slicer';

const LABELS = { kpi: 'Indicador', bar: 'Columnas', horizontal_bar: 'Barras', line: 'Líneas', area: 'Área',
    pie: 'Circular', doughnut: 'Anillo', radar: 'Radar', polar_area: 'Polar', table: 'Tabla', filter: 'Filtro', world_map: 'Mapa', financial_statement: 'Estado de resultados', measure_matrix: 'Tabla de mis indicadores' };

export class BiAiAssistant extends Component {
    static template = 'odone_bi_dashboard_ai.Assistant';
    static components = { WorldMap, FilterSlicer, FinancialStatement, BiAgingVisual };
    static props = { dashboardId: Number, pageId: Number, canEdit: Boolean, onApplied: Function,
        dateFrom: { type: String, optional: true }, dateTo: { type: String, optional: true } };

    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.previewRoot = useRef('preview');
        this.referenceInput = useRef('referenceInput');
        this.state = useState({ open: false, loading: false, busy: false, error: '', question: '',
            uploading: false, session: null, preview: null, catalog: null, catalogBusy: false, catalogQuery: '', profile: '' });
        this.catalogRequest = 0;
        this.charts = [];
        this.request = 0;
        onMounted(() => this.drawCharts());
        onPatched(() => this.drawCharts());
        onWillUpdateProps((props) => {
            if (props.dateFrom !== this.props.dateFrom || props.dateTo !== this.props.dateTo) {
                this.state.preview = null;
            }
            if (props.dashboardId !== this.props.dashboardId) {
                this.request++;
                this.catalogRequest++; this.state.catalog = null; this.state.catalogQuery = '';
                this.state.session = null; this.state.preview = null; this.state.error = '';
                this.state.busy = false; this.state.uploading = false; this.state.question = '';
                if (this.state.open && props.canEdit) { this.load(props.dashboardId); }
            }
        });
        onWillUnmount(() => { this.request++; this.catalogRequest++; clearTimeout(this.catalogTimer); this.destroyCharts(); });
    }

    label(type) { return LABELS[type] || type; }
    isAgingVisual(widget) { return isAgingPie(widget) || isAgingComparison(widget); }
    get ready() { return this.state.session?.enabled && this.state.session?.configured; }
    get modelGroups() {
        const groups = new Map();
        for (const model of this.state.session?.available_models || []) {
            if (!groups.has(model.provider)) { groups.set(model.provider, []); }
            groups.get(model.provider).push(model);
        }
        return Array.from(groups, ([provider, models]) => ({ provider, models }));
    }
    get modelCapabilities() {
        return ['Texto', ...(this.state.session?.supports_images ? ['Imágenes'] : []), ...(this.state.session?.supports_pdf ? ['PDF'] : [])].join(' · ');
    }
    get selectedModelAvailable() {
        return this.state.session?.available_models?.some((model) => model.id === this.state.session.model_id);
    }
    get referencesCompatible() {
        return !this.references.some((reference) => reference.mimetype === 'application/pdf'
            ? !this.state.session?.supports_pdf : !this.state.session?.supports_images);
    }
    async selectModel(event) {
        if (this.state.busy || this.state.uploading || !this.state.session) { return; }
        const previous = this.state.session.model_id || 0;
        const request = ++this.request;
        this.state.busy = true; this.state.error = '';
        try {
            const result = await this.orm.call('bi.ai.session', 'select_model', [[this.state.session.session_id], Number(event.target.value)]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null;
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; event.target.value = String(previous); }
        } finally { if (request === this.request) { this.state.busy = false; } }
    }
    get history() { return this.state.session?.history || []; }
    get choices() { return this.history.at(-1)?.choices || []; }
    get plan() { return this.state.session?.plan; }
    get references() { return this.state.session?.references || []; }
    get builder() { return this.state.session?.builder_options || { source_id: 0, field_ids: [], visual_ids: [], style: 'executive' }; }
    get hasBuilderSelection() { return !!(this.builder.source_id || this.builder.visual_ids.length); }
    get referenceLimits() { return this.state.session?.reference_limits || { count: 3, file_bytes: 10 * 1024 * 1024, total_bytes: 20 * 1024 * 1024, pdf_pages: 20 }; }
    fileSize(size) { return size >= 1024 * 1024 ? `${(size / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(size / 1024))} KB`; }
    get referenceHelp() { return `PNG, JPG, WEBP o PDF · hasta ${this.referenceLimits.count} archivos · ${this.fileSize(this.referenceLimits.file_bytes)} por archivo · PDF de hasta ${this.referenceLimits.pdf_pages} páginas`; }
    get layoutHeight() { return this.state.preview?.canvas_height || 400; }
    layoutTileStyle(widget) {
        const layout = widget.layout;
        if (!layout) { return 'display:none'; }
        return `left:${layout.x / 12}%;top:${layout.y / this.layoutHeight * 100}%;width:${layout.width / 12}%;height:${layout.height / this.layoutHeight * 100}%;background:${widget.background_color || '#e8edf5'};color:${widget.text_color || '#344054'}`;
    }
    number(value, widget = {}) {
        if (value === null || value === undefined) { return '—'; }
        if (widget.finance_metric === 'ar_aging') { return agingAmount(widget, value); }
        if (widget.value_unit && widget.value_unit !== 'none') {
            return formatBiValue(value, false, widget);
        }
        if (typeof value !== 'number') { return String(value ?? ''); }
        let unit = widget.number_units || 'none';
        if (unit === 'auto') {
            unit = Math.abs(value) >= 1e12 ? 'trillions' : Math.abs(value) >= 1e9 ? 'billions'
                : Math.abs(value) >= 1e6 ? 'millions' : Math.abs(value) >= 1e3 ? 'thousands' : 'none';
        }
        const [factor, suffix] = { none: [1, ''], thousands: [1e3, 'mil'], millions: [1e6, 'M'],
            billions: [1e9, 'mil M'], trillions: [1e12, 'bill.'] }[unit] || [1, ''];
        return new Intl.NumberFormat('es-CO', { maximumFractionDigits: widget.decimal_places ?? 2 }).format(value / factor) + (suffix ? ' ' + suffix : '');
    }
    cell(value, column, widget) {
        if (!column.numeric) { return String(value ?? ''); }
        return this.number(value, {
            ...widget,
            number_units: column.number_units && column.number_units !== 'inherit' ? column.number_units : widget.number_units,
            decimal_places: column.decimal_places >= 0 ? column.decimal_places : widget.decimal_places,
        });
    }

    async toggle() {
        this.state.open = !this.state.open;
        if (this.state.open && !this.state.session) { await this.load(); }
    }

    async load(dashboardId = this.props.dashboardId) {
        const request = ++this.request;
        this.state.loading = true;
        try {
            const session = await this.orm.call('bi.dashboard', 'get_ai_assistant', [dashboardId]);
            if (request === this.request) { this.state.session = session; this.state.error = ''; await this.loadCatalog(); }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.loading = false; }
        }
    }

    configure() { return this.action.doAction('odone_bi_dashboard_ai.action_settings'); }
    suggestion(text) { this.state.question = text; }
    async loadCatalog() {
        if (!this.state.session) { return; }
        const request = ++this.catalogRequest, sessionId = this.state.session.session_id;
        this.state.catalogBusy = true;
        try {
            const catalog = await this.orm.call('bi.ai.session', 'get_builder_catalog', [[sessionId], this.state.catalogQuery]);
            if (request === this.catalogRequest && this.state.session?.session_id === sessionId) { this.state.catalog = catalog; }
        } catch (error) {
            if (request === this.catalogRequest) { this.state.error = error.data?.message || error.message; }
        } finally { if (request === this.catalogRequest) { this.state.catalogBusy = false; } }
    }
    searchCatalog(event) {
        this.state.catalogQuery = event.target.value;
        clearTimeout(this.catalogTimer);
        this.catalogTimer = setTimeout(() => this.loadCatalog(), 250);
    }
    async saveBuilder(changes) {
        if (this.state.busy || this.state.uploading) { return; }
        this.catalogRequest++; clearTimeout(this.catalogTimer);
        const request = ++this.request;
        this.state.busy = true; this.state.error = '';
        try {
            const result = await this.orm.call('bi.ai.session', 'set_builder_options', [[this.state.session.session_id], { ...this.builder, ...changes }]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null;
                await this.loadCatalog();
            }
        } catch (error) { if (request === this.request) { this.state.error = error.data?.message || error.message; } }
        finally { if (request === this.request) { this.state.busy = false; } }
    }
    selectSource(event) { this.state.catalogQuery = ''; this.saveBuilder({ source_id: +event.target.value, field_ids: [], visual_ids: [] }); }
    selectStyle(event) { this.saveBuilder({ style: event.target.value }); }
    selectMeasure(field) {
        const ids = this.builder.field_ids.includes(field.id) ? this.builder.field_ids.filter((id) => id !== field.id) : [...this.builder.field_ids, field.id];
        this.saveBuilder({ field_ids: ids });
    }
    selectTemplate(visual) {
        const ids = this.builder.visual_ids.includes(visual.id) ? this.builder.visual_ids.filter((id) => id !== visual.id) : [...this.builder.visual_ids, visual.id];
        this.saveBuilder({ visual_ids: ids, ...(!this.builder.source_id ? { source_id: visual.source_id } : {}) });
    }
    async prepareData() {
        if (!this.state.profile || this.state.busy || this.state.uploading) { return; }
        this.catalogRequest++; clearTimeout(this.catalogTimer);
        const request = ++this.request;
        this.state.busy = true; this.state.error = '';
        try {
            const result = await this.orm.call('bi.ai.session', 'prepare_builder_source', [[this.state.session.session_id], this.state.profile]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.catalog = result.catalog;
                this.state.preview = null; this.state.catalogQuery = ''; this.state.profile = '';
            }
        } catch (error) { if (request === this.request) { this.state.error = error.data?.message || error.message; } }
        finally { if (request === this.request) { this.state.busy = false; } }
    }
    chooseReferences() { this.referenceInput.el?.click(); }

    async uploadReferences(event) {
        const files = Array.from(event.target.files || []);
        event.target.value = '';
        if (!files.length || this.state.busy || this.state.uploading || !this.state.session) { return; }
        const limits = this.referenceLimits;
        if (this.references.length + files.length > limits.count) {
            this.state.error = `Puedes adjuntar hasta ${limits.count} referencias por conversación.`; return;
        }
        if (files.some((file) => !file.size || file.size > limits.file_bytes)) {
            this.state.error = `Cada referencia debe tener contenido y pesar como máximo ${this.fileSize(limits.file_bytes)}.`; return;
        }
        if (files.reduce((size, file) => size + file.size, this.references.reduce((size, file) => size + file.size, 0)) > limits.total_bytes) {
            this.state.error = `Las referencias no pueden superar ${this.fileSize(limits.total_bytes)} en total.`; return;
        }
        const request = ++this.request;
        const sessionId = this.state.session.session_id;
        this.state.uploading = true; this.state.error = '';
        try {
            const payload = [];
            for (const file of files) {
                const data = await new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(reader.result.split(',')[1]);
                    reader.onerror = () => reject(new Error(`No se pudo leer ${file.name}.`));
                    reader.readAsDataURL(file);
                });
                if (request !== this.request) { return; }
                payload.push({ name: file.name, data });
            }
            const result = await this.orm.call('bi.ai.session', 'upload_references', [[sessionId], payload]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null;
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.uploading = false; }
        }
    }

    async removeReference(reference) {
        if (this.state.busy || this.state.uploading || !this.state.session) { return; }
        const request = ++this.request;
        this.state.uploading = true; this.state.error = '';
        try {
            const result = await this.orm.call('bi.ai.session', 'remove_reference', [[this.state.session.session_id], reference.id]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null;
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.uploading = false; }
        }
    }
    keydown(event) {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); this.ask(); }
    }

    async ask() {
        const question = this.state.question.trim();
        if ((!question && !this.references.length && !this.hasBuilderSelection) || this.state.busy || this.state.uploading || !this.ready || !this.referencesCompatible) { return; }
        const request = ++this.request;
        this.state.busy = true; this.state.error = ''; this.state.preview = null;
        try {
            const result = await this.orm.call('bi.ai.session', 'ask', [[this.state.session.session_id], question, this.props.pageId]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.question = '';
                if (result.sources_added) { await this.loadCatalog(); }
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.busy = false; }
        }
    }

    async preview() {
        if (this.state.busy || this.state.uploading || !this.plan) { return; }
        const request = ++this.request;
        this.state.busy = true; this.state.error = ''; this.state.preview = null;
        try {
            const period = { date_from: this.props.dateFrom || false, date_to: this.props.dateTo || false };
            const result = await this.orm.call('bi.ai.session', 'preview_plan', [[this.state.session.session_id], this.state.session.token, period]);
            if (request === this.request && period.date_from === (this.props.dateFrom || false)
                && period.date_to === (this.props.dateTo || false)) {
                this.state.preview = result;
                this.state.session.previewed = true;
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.busy = false; }
        }
    }

    async apply() {
        if (this.state.busy || this.state.uploading || !this.state.preview) { return; }
        const request = ++this.request;
        this.state.busy = true; this.state.error = '';
        try {
            const result = await this.orm.call('bi.ai.session', 'apply_plan',
                [[this.state.session.session_id], this.state.session.token, this.state.preview.period || {}]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null;
                await this.props.onApplied(result);
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.busy = false; }
        }
    }

    async clear() {
        if (this.state.busy || this.state.uploading || !this.state.session) { return; }
        const request = ++this.request;
        this.state.busy = true;
        try {
            const result = await this.orm.call('bi.ai.session', 'clear_history', [[this.state.session.session_id]]);
            if (request === this.request) {
                this.state.session = { ...this.state.session, ...result }; this.state.preview = null; this.state.error = '';
            }
        } catch (error) {
            if (request === this.request) { this.state.error = error.data?.message || error.message; }
        } finally {
            if (request === this.request) { this.state.busy = false; }
        }
    }

    destroyCharts() { this.charts.forEach((chart) => chart.destroy()); this.charts = []; }
    drawCharts() {
        const root = this.previewRoot.el;
        if (root === this.drawnRoot && this.state.preview === this.drawnPreview) { return; }
        this.destroyCharts(); this.drawnRoot = root; this.drawnPreview = this.state.preview;
        root?.scrollIntoView({ block: 'start' });
        if (!root || !window.Chart) { return; }
        for (const canvas of root.querySelectorAll('canvas[data-ai-preview]')) {
            const widget = this.state.preview.widgets[Number(canvas.dataset.aiPreview)];
            const type = { horizontal_bar: 'bar', area: 'line', polar_area: 'polarArea' }[widget.type] || widget.type;
            const circular = ['pie', 'doughnut', 'polarArea', 'radar'].includes(type);
            const aging = isAgingPie(widget);
            const agingComparison = isAgingComparison(widget);
            const colors = aging ? agingPieColors(widget) : agingComparison
                ? widget.datasets.map((_series, index) => agingComparisonColor(index))
                : [widget.color, '#f26430', '#00a878', '#7b61ff', '#f4b942', '#2a9d8f'];
            const datasets = widget.datasets?.length ? widget.datasets.map((series, index) => ({
                label: series.label, data: series.values.slice(0, 6), backgroundColor: colors[index % colors.length],
                borderColor: colors[index % colors.length],
                ...(widget.comparison ? { borderWidth: 2, borderDash: index ? [5, 3] : [], pointRadius: 3 } : {}),
            })) : [{ label: widget.name, data: widget.rows.map((row) => row.value),
                backgroundColor: circular ? colors : widget.color + '55', borderColor: aging ? widget.background_color : widget.color,
                borderWidth: 2, fill: widget.type === 'area' }];
            const stacked = !agingComparison && type === 'bar' && widget.bar_mode !== 'grouped';
            const axis = {
                grid: { display: widget.chart_grid, color: widget.grid_color },
                ticks: { color: widget.text_color, font: { size: widget.font_size } },
            };
            if (stacked && widget.bar_mode === 'percent') {
                widget.rows.forEach((row, index) => {
                    const total = datasets.reduce((sum, dataset) => sum + (dataset.data[index] || 0), 0);
                    datasets.forEach((dataset) => { dataset.data[index] = total ? dataset.data[index] / total * 100 : 0; });
                });
            }
            this.charts.push(new window.Chart(canvas, { type,
                ...(aging ? { plugins: [agingPieLabels(widget)] } : {}),
                data: { labels: widget.rows.map((row) => row.label), datasets },
                options: { responsive: true, maintainAspectRatio: false, animation: false, color: widget.text_color,
                    indexAxis: widget.type === 'horizontal_bar' ? 'y' : 'x',
                    plugins: {
                        legend: { display: !!widget.comparison, position: 'bottom', labels: { color: widget.text_color } },
                        ...(aging || agingComparison ? {
                            tooltip: { callbacks: { label: ({ raw, datasetIndex, dataset }) => {
                                const total = agingComparison ? widget.datasets[datasetIndex].total : widget.value;
                                const prefix = agingComparison ? dataset.label + ' · ' : '';
                                return `${prefix}${agingAmount(widget, raw)} · ${agingShare(widget, raw, total)}`;
                            } } },
                        } : widget.value_unit && widget.value_unit !== 'none' ? {
                            tooltip: { callbacks: { label: ({ dataset, raw }) => `${dataset.label}: ${this.number(raw, widget)}` } },
                        } : {}),
                    },
                    ...(!circular ? { scales: { x: { ...axis, stacked, ticks: { ...axis.ticks, maxRotation: 30 } }, y: { ...axis, stacked, beginAtZero: true } } } : {}),
                    ...(['radar', 'polarArea'].includes(type) ? {
                        scales: { r: { ...axis, pointLabels: { color: widget.text_color } } },
                    } : {}),
                },
            }));
        }
    }
}

BiDashboard.components = { ...BiDashboard.components, BiAiAssistant };
patch(BiDashboard.prototype, {
    async refreshAfterAi(result) {
        this.state.pageId = result.page_id;
        this.state.sourceFilters = []; this.state.mapLevels = {};
        await this.load(false);
        if (this.state.designerOpen) { await this.loadDesigner(); }
    },
});
