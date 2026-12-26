/** @odoo-module **/

import {
    Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState,
} from '@odoo/owl';
import { loadJS } from '@web/core/assets';
import { cookie } from '@web/core/browser/cookie';
import { registry } from '@web/core/registry';
import { _t } from '@web/core/l10n/translation';
import { useService } from '@web/core/utils/hooks';
import { WorldMap } from './world_map';
import { FilterSlicer } from './filter_slicer';
import { FinancialStatement } from './financial_statement';
import { MeasureMatrixEditor } from './measure_matrix_editor';
import { Domain } from '@web/core/domain';

const VISUAL_FAMILIES = [
    { id: 'bars', label: 'Barras y columnas', icon: 'fa-bar-chart', visuals: [
        ['bar', 'grouped', 'Columnas agrupadas', 'fa-bar-chart'],
        ['bar', 'stacked', 'Columnas apiladas', 'fa-bar-chart'],
        ['bar', 'percent', 'Columnas 100 % apiladas', 'fa-bar-chart'],
        ['horizontal_bar', 'grouped', 'Barras agrupadas', 'fa-align-left'],
        ['horizontal_bar', 'stacked', 'Barras apiladas', 'fa-align-left'],
        ['horizontal_bar', 'percent', 'Barras 100 % apiladas', 'fa-align-left'],
    ] },
    { id: 'lines', label: 'Líneas y áreas', icon: 'fa-line-chart', visuals: [
        ['line', 'grouped', 'Líneas', 'fa-line-chart'], ['area', 'grouped', 'Área', 'fa-area-chart'],
    ] },
    { id: 'statistics', label: 'Estadística', icon: 'fa-line-chart', visuals: [
        ['scatter', 'grouped', 'Dispersión', 'fa-braille'],
        ['gaussian', 'grouped', 'Distribución gaussiana', 'fa-area-chart'],
    ] },
    { id: 'circular', label: 'Circulares', icon: 'fa-pie-chart', visuals: [
        ['pie', 'grouped', 'Circular', 'fa-pie-chart'], ['doughnut', 'grouped', 'Anillo', 'fa-circle-o-notch'],
        ['radar', 'grouped', 'Radar', 'fa-connectdevelop'], ['polar_area', 'grouped', 'Área polar', 'fa-bullseye'],
    ] },
    { id: 'maps', label: 'Mapas', icon: 'fa-globe', visuals: [
        ['world_map', 'filled', 'Mapa por países', 'fa-globe'],
        ['world_map', 'bubbles', 'Mapa de burbujas', 'fa-map-marker'],
        ['world_map', 'cities', 'Ciudades de Colombia', 'fa-map-marker'],
    ] },
    { id: 'filters', label: 'Filtros', icon: 'fa-filter', visuals: [
        ['filter', 'chips', 'Botones', 'fa-th-large'],
        ['filter', 'dropdown', 'Selector desplegable', 'fa-caret-square-o-down'],
        ['filter', 'list', 'Lista con casillas', 'fa-check-square-o'],
    ] },
    { id: 'elements', label: 'Elementos del informe', icon: 'fa-th-large', visuals: [
        ['kpi', 'grouped', 'KPI', 'fa-tachometer'], ['table', 'grouped', 'Tabla', 'fa-table'],
        ['financial_statement', 'grouped', 'Estado de resultados', 'fa-list-alt'],
        ['measure_matrix', 'grouped', 'Tabla de mis indicadores', 'fa-list-ol'],
        ['button', 'grouped', 'Botón', 'fa-square'],
        ['text', 'grouped', 'Texto', 'fa-font'],
        ['divider', 'grouped', 'Línea / separador', 'fa-minus'],
    ] },
];
const SERIES_TYPES = ['bar', 'horizontal_bar', 'line', 'area'];
const STATISTICAL_TYPES = ['scatter', 'gaussian'];
const CHART_TYPES = [...SERIES_TYPES, 'pie', 'doughnut', 'radar', 'polar_area', ...STATISTICAL_TYPES];
const STATISTICAL_SERIES_TYPES = ['boolean', 'char', 'many2one', 'selection'];
const CONTENT_TYPES = ['button', 'text', 'divider'];
const APPEARANCE_DEFAULTS = {
    background_color: '#ffffff', text_color: '#172033', border_color: '#d8dee8',
    border_width: 1, border_radius: 9, font_size: 14, text_align: 'left', show_title: true,
    chart_grid: true, grid_color: '#e5e9f0', line_width: 2, line_style: 'solid',
    smooth_line: true, button_text_color: '#ffffff', button_icon: 'none', line_orientation: 'horizontal',
    number_units: 'none', value_unit: 'none', decimal_places: 2, table_fit_width: true, table_wrap_text: true,
    table_font_size: 12, table_cell_padding: 4,
    world_map_style: 'filled', map_level: 'countries',
    filter_style: 'chips', filter_multi: true, filter_search: true, filter_scope: 'related',
};
const NUMBER_UNITS = [
    ['none', 'Sin abreviar', 1, ''], ['auto', 'Automático', 1, ''],
    ['thousands', 'Miles', 1e3, 'mil'], ['millions', 'Millones', 1e6, 'M'],
    ['billions', 'Miles de millones', 1e9, 'mil M'], ['trillions', 'Billones (10¹²)', 1e12, 'bill.'],
];
const VALUE_UNITS = [
    ['none', 'Número o moneda', 1, ''],
    ['percent', 'Porcentaje (35 → 35 %)', 1, '%'],
    ['ratio_percent', 'Proporción a porcentaje (0,35 → 35 %)', 100, '%'],
    ['hours', 'Horas', 1, 'h'], ['days', 'Días', 1, 'días'], ['times', 'Veces', 1, 'veces'],
];
const AGING_COLORS = ['#0b826f', '#83b444', '#159bbd', '#194b74', '#bf5b1a', '#e5a223'];
const AGING_COMPARISON_COLORS = ['#17657a', '#c36623'];
const AGING_COMPARISON_TYPES = ['bar', 'horizontal_bar'];

function financeVisualTypes(metric, comparison) {
    if (metric === 'ar_aging') {
        return comparison === 'two_cutoffs' ? AGING_COMPARISON_TYPES : ['pie', 'doughnut', 'horizontal_bar', 'bar', 'kpi'];
    }
    if (metric === 'ar_detail') { return ['table']; }
    if (metric === 'ar_aging_trend') { return ['line', 'bar', 'horizontal_bar', 'area']; }
    if (['ar_cutoff', 'ar_current', 'ar_age_1_30', 'ar_age_31_60', 'ar_age_61_90', 'ar_age_91_plus'].includes(metric)) {
        return ['kpi'];
    }
    return ['kpi', 'line', 'bar', 'horizontal_bar', 'area'];
}

export function isAgingPie(widget) {
    return widget?.finance_metric === 'ar_aging' && ['pie', 'doughnut'].includes(widget.type);
}

export function isAgingComparison(widget) {
    return widget?.finance_metric === 'ar_aging' && widget.finance_compare === 'two_cutoffs';
}

export function agingComparisonColor(index) {
    return AGING_COMPARISON_COLORS[index];
}

export function agingPieColors(widget) {
    return widget.rows.map((_row, index) => AGING_COLORS[index % AGING_COLORS.length]);
}

export function agingShare(widget, value, total = widget.value) {
    return formatBiValue(total > 0 ? value / total : 0, false, {
        value_unit: 'ratio_percent', decimal_places: 1,
    });
}

function agingNumberUnit(widget) {
    if (widget.number_units !== 'auto') { return widget.number_units; }
    return autoNumberUnit(Math.max(widget.value, ...(widget.datasets || []).map((dataset) => dataset.total)));
}

export function agingAmount(widget, value, currency = widget.currency) {
    return formatBiValue(value, currency, { ...widget, number_units: agingNumberUnit(widget), value_unit: 'none' });
}

function agingLabelMetrics(chart, widget) {
    const fontSize = Math.min(14, Math.max(11, widget.font_size || 12));
    const font = `500 ${fontSize}px sans-serif`;
    const ctx = chart.ctx;
    ctx.save();
    ctx.font = font;
    const textWidth = Math.max(0, ...widget.rows.map((row) => ctx.measureText(agingAmount(widget, row.value, false)).width));
    ctx.restore();
    const padding = Math.ceil(textWidth) + 26;
    return { font, fontSize, padding, external: chart.width - 2 * padding >= 175 && chart.height >= 150 };
}

function placeAgingLabels(labels, top, bottom, spacing) {
    labels.sort((left, right) => left.y - right.y);
    let y = top - spacing;
    for (const label of labels) {
        label.y = Math.max(label.y, y + spacing);
        y = label.y;
    }
    y = bottom + spacing;
    for (const label of [...labels].reverse()) {
        label.y = Math.min(label.y, y - spacing);
        y = label.y;
    }
}

export function agingPieLabels(widget) {
    let metrics;
    return {
        id: 'odoneBiAgingLabels',
        beforeLayout(chart) {
            metrics = agingLabelMetrics(chart, widget);
            const padding = metrics.external ? metrics.padding : 5;
            chart.options.layout.padding = { left: padding, right: padding, top: 7, bottom: 7 };
        },
        afterDatasetsDraw(chart) {
            if (!widget.value || !metrics) { return; }
            const ctx = chart.ctx;
            ctx.save();
            ctx.textBaseline = 'middle';
            ctx.lineJoin = 'round';
            const markers = [[], []];
            const arcs = chart.getDatasetMeta(0).data;
            for (const [index, arc] of arcs.entries()) {
                const value = widget.rows[index].value;
                if (!value || !chart.getDataVisibility(index)) { continue; }
                if (metrics.external) {
                    const angle = (arc.startAngle + arc.endAngle) / 2;
                    const offsetX = Math.cos(angle);
                    const offsetY = Math.sin(angle);
                    markers[offsetX >= 0 ? 1 : 0].push({
                        x: arc.x + offsetX * (arc.outerRadius + 1),
                        y: arc.y + offsetY * (arc.outerRadius + 1),
                        value,
                    });
                } else if (value / widget.value >= 0.08) {
                    const { x, y } = arc.getCenterPoint();
                    const label = agingShare(widget, value);
                    ctx.font = `600 ${Math.min(14, Math.max(10, arc.outerRadius / 6))}px sans-serif`;
                    if (ctx.measureText(label).width > arc.outerRadius - arc.innerRadius) { continue; }
                    ctx.textAlign = 'center';
                    ctx.lineWidth = 2;
                    ctx.strokeStyle = '#172033';
                    ctx.fillStyle = '#ffffff';
                    ctx.strokeText(label, x, y);
                    ctx.fillText(label, x, y);
                }
            }
            ctx.font = metrics.font;
            ctx.fillStyle = widget.text_color || '#172033';
            ctx.strokeStyle = ctx.fillStyle;
            ctx.lineWidth = 1;
            markers.forEach((side, index) => {
                if (!side.length) { return; }
                const right = index === 1;
                const { x: centerX, outerRadius } = arcs[0];
                ctx.textAlign = right ? 'left' : 'right';
                const x = right ? Math.min(chart.width - metrics.padding + 18, centerX + outerRadius + 25)
                    : Math.max(metrics.padding - 18, centerX - outerRadius - 25);
                const labelHalfHeight = metrics.fontSize / 2 + 8;
                const anchors = side.map((marker) => ({ ...marker, anchorY: marker.y }));
                placeAgingLabels(anchors, labelHalfHeight, chart.height - labelHalfHeight, metrics.fontSize + 16);
                anchors.forEach((marker) => {
                    const lineEnd = x + (right ? -4 : 4);
                    ctx.globalAlpha = 0.45;
                    ctx.beginPath();
                    ctx.moveTo(marker.x, marker.anchorY);
                    ctx.lineTo(lineEnd + (right ? -8 : 8), marker.y);
                    ctx.lineTo(lineEnd, marker.y);
                    ctx.stroke();
                    ctx.globalAlpha = 1;
                    ctx.fillText(agingAmount(widget, marker.value, false), x, marker.y - 6);
                    ctx.fillText(agingShare(widget, marker.value), x, marker.y + 7);
                });
            });
            ctx.restore();
        },
    };
}

export class BiAgingVisual extends Component {
    static template = 'odone_bi_dashboard.AgingVisual';
    static props = { widget: Object, onDetail: { type: Function, optional: true }, slots: { type: Object, optional: true } };
    get colors() { return agingPieColors(this.props.widget); }
    get comparison() { return isAgingComparison(this.props.widget); }
    get unitLabel() {
        return { thousands: _t('Cifras en miles'), millions: _t('Cifras en millones'),
            billions: _t('Cifras en miles de millones'), trillions: _t('Cifras en billones') }[agingNumberUnit(this.props.widget)];
    }
    comparisonColor(index) { return agingComparisonColor(index); }
    amount(value) { return agingAmount(this.props.widget, value); }
    share(value) { return agingShare(this.props.widget, value); }
}

function autoNumberUnit(value) {
    return NUMBER_UNITS.slice(2).reverse().find((unit) => Math.abs(value) >= unit[2])?.[0] || 'none';
}

const TABLE_TEXT_COLLATOR = new Intl.Collator('es', { numeric: true, sensitivity: 'base' });

export function compareBiTableValues(left, right, direction) {
    const leftBlank = left == null || left === '';
    const rightBlank = right == null || right === '';
    if (leftBlank || rightBlank) {
        return Number(leftBlank) - Number(rightBlank);
    }
    const comparison = typeof left === 'number' && typeof right === 'number'
        ? left - right : TABLE_TEXT_COLLATOR.compare(String(left), String(right));
    return direction === 'descending' ? -comparison : comparison;
}

export function formatBiValue(value, currency = false, format = {}) {
    if (value === null || value === undefined) { return '—'; }
    if (typeof value === 'string') { return value; }
    if (typeof value === 'boolean') { return value ? _t('Sí') : _t('No'); }
    const valueUnit = VALUE_UNITS.find((unit) => unit[0] !== 'none' && unit[0] === format.value_unit);
    const unitId = format.number_units === 'auto' ? autoNumberUnit(value) : format.number_units;
    const unit = NUMBER_UNITS.find((item) => item[0] === unitId) || NUMBER_UNITS[0];
    const showCurrency = currency && !valueUnit;
    const decimals = Math.min(6, Math.max(0, format.decimal_places ?? (showCurrency && unitId === 'none' ? 0 : 2)));
    const options = { minimumFractionDigits: 0, maximumFractionDigits: decimals };
    const number = valueUnit ? (value || 0) * valueUnit[2] : (value || 0) / unit[2];
    let result;
    try {
        result = new Intl.NumberFormat('es-CO', showCurrency ? { ...options, style: 'currency', currency } : options).format(number);
    } catch {
        result = new Intl.NumberFormat('es-CO', options).format(number);
    }
    const suffix = (valueUnit || unit)[3];
    return suffix ? `${result} ${suffix}` : result;
}

export class BiDashboard extends Component {
    static template = 'odone_bi_dashboard.Dashboard';
    static props = ['*'];
    static components = { WorldMap, FilterSlicer, FinancialStatement, MeasureMatrixEditor, BiAgingVisual };

    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.notification = useService('notification');
        this.root = useRef('root');
        this.reportViewport = useRef('reportViewport');
        this.formulaInput = useRef('formulaInput');
        this.charts = new Map();
        this.timer = null;
        this.previewTimer = null;
        this.previewRequest = 0;
        this.dashboardRequest = 0;
        this.tableColumnSeq = 0;
        this.state = useState({
            dashboards: [],
            dashboardId: Number(this.props.action.params?.dashboard_id || 0),
            pageId: 0,
            pageSaving: false,
            dateFrom: '',
            dateTo: '',
            sourceFilters: [],
            tablePages: {},
            tableSorts: {},
            mapLevels: {},
            data: null,
            loading: true,
            error: '',
            designerOpen: false,
            designer: null,
            fieldSearch: '',
            tableFieldId: 0,
            showAdvancedFields: false,
            showTechnicalFields: false,
            selectedSourceId: 0,
            saving: false,
            preview: null,
            previewLoading: false,
            previewError: '',
            widgetForm: this.emptyWidgetForm(),
            visualFamily: 'bars',
            canvasScale: 1,
            canvasZoom: 'fit',
            layoutSaving: false,
            calculationOpen: false,
            calculationBusy: false,
            calculationError: '',
            calculationResult: null,
            calculationForm: {},
        });

        onWillStart(async () => {
            await loadJS('/web/static/lib/Chart/Chart.js');
            this.state.dashboards = await this.orm.call(
                'bi.dashboard', 'get_available_dashboards', []
            );
            if (!this.state.dashboardId && this.state.dashboards.length) {
                this.state.dashboardId = this.state.dashboards[0].id;
            }
            await this.load();
        });
        onMounted(() => { this.observeCanvas(); this.renderCharts(); });
        onPatched(() => { this.observeCanvas(); this.renderCharts(); });
        onWillUnmount(() => {
            this.clearTimer();
            clearTimeout(this.previewTimer);
            this.stopPointerInteraction();
            this.canvasObserver?.disconnect();
            this.destroyCharts();
        });
    }

    get filters() {
        return {
            date_from: this.state.dateFrom || false,
            date_to: this.state.dateTo || false,
            source_filters: this.state.sourceFilters,
            map_levels: this.state.mapLevels,
            page_id: this.state.pageId || false,
            designer_mode: this.state.designerOpen,
        };
    }

    emptyWidgetForm() {
        return {
            id: 0,
            name: _t('Nueva visualización'),
            type: 'bar',
            dimensionId: 0,
            measureId: 0,
            seriesId: 0,
            mapCityFieldId: 0,
            barMode: 'grouped',
            aggregation: 'count',
            dateInterval: 'month',
            limit: 10,
            span: '6',
            color: '#075fc2',
            currency: '',
            textContent: '',
            buttonAction: 'refresh',
            targetPageId: 0,
            buttonUrl: '',
            appearance: { ...APPEARANCE_DEFAULTS },
            tableMode: 'grouped',
            tableColumns: [],
            tableQueryFilter: false,
            tableSortKey: 0,
            tableSortDirection: 'asc',
            financeMetric: '',
            payrollMetric: '',
            presentationProgress: false,
            financeCutoffDate: '',
            financeSecondCutoffDate: '',
            financeCompare: 'previous_year',
            matrixRows: [],
            matrixDateId: 0,
        };
    }

    get selectedSource() {
        return this.state.designer?.sources.find(
            (source) => source.id === Number(this.state.selectedSourceId)
        ) || null;
    }

    get activePage() {
        return this.state.data?.pages?.find((page) => page.id === this.state.pageId) || null;
    }

    isContentType(type) { return CONTENT_TYPES.includes(type); }
    isAgingVisual(widget) { return isAgingPie(widget) || isAgingComparison(widget); }

    get comparingAgingCutoffs() {
        const form = this.state.widgetForm;
        return form.financeMetric === 'ar_aging' && form.financeCompare === 'two_cutoffs';
    }

    get agingCutoffsReady() {
        const { financeCutoffDate, financeSecondCutoffDate } = this.state.widgetForm;
        return !this.comparingAgingCutoffs || Boolean(financeCutoffDate && financeCutoffDate < financeSecondCutoffDate);
    }

    get availablePages() { return this.state.data?.pages || []; }
    get pageLocked() { return !!this.activePage?.is_locked; }
    get numberUnitOptions() { return NUMBER_UNITS; }
    get valueUnitOptions() { return VALUE_UNITS; }
    get financeMetricOptions() {
        return [
            ['credit_sales', _t('Ventas netas a crédito')], ['ar_opening', _t('Cartera inicial')],
            ['ar_closing', _t('Cartera final')], ['ar_average', _t('Cartera promedio')],
            ['ar_turnover', _t('Rotación (veces)')], ['ar_days', _t('Días de cartera')],
            ['ar_current', _t('Cartera vigente al corte')], ['ar_overdue', _t('Cartera vencida')],
            ['ar_cutoff', _t('Fecha de corte')], ['ar_age_1_30', _t('Mora de 1 a 30 días')],
            ['ar_age_31_60', _t('Mora de 31 a 60 días')], ['ar_age_61_90', _t('Mora de 61 a 90 días')],
            ['ar_age_91_plus', _t('Mora de más de 90 días')], ['ar_aging', _t('Cartera por edades')],
            ['ar_aging_trend', _t('Evolución mensual de cartera')], ['ar_detail', _t('Pendientes al corte')],
        ];
    }
    get financeHasFixedUnit() { return ['ar_turnover', 'ar_days'].includes(this.state.widgetForm.financeMetric); }
    get usesValueUnit() { return this.financeHasFixedUnit || this.state.widgetForm.appearance.value_unit !== 'none'; }

    get previewWidget() {
        const preview = this.state.preview;
        const style = this.state.widgetForm.appearance;
        return { ...preview, ...style, color: this.state.widgetForm.color,
            value_unit: this.financeHasFixedUnit && preview?.value_unit ? preview.value_unit : style.value_unit };
    }

    tablePage(widget, scope = 'viewer') {
        return Math.min(this.state.tablePages[`${scope}:${widget.id || 'preview'}`] || 0,
            Math.max(0, Math.ceil((widget.rows?.length || 0) / 100) - 1));
    }

    tableRows(widget, scope = 'viewer') {
        const start = this.tablePage(widget, scope) * 100;
        const rows = widget.rows || [];
        const sort = this.tableSort(widget, scope);
        if (!sort || (widget.pa_tonnage && sort.column === 0 && sort.direction === 'ascending')) {
            return rows.slice(start, start + 100);
        }
        const { column, direction } = sort;
        const isPaMonth = widget.pa_tonnage && column === 0;
        return rows.map((row, index) => {
            const value = row.sort_values && Object.hasOwn(row.sort_values, column)
                ? row.sort_values[column] : row.cells[column];
            return { row, value: isPaMonth ? index : value };
        })
            .sort((left, right) =>
                Number(Boolean(left.row.is_total)) - Number(Boolean(right.row.is_total))
                || compareBiTableValues(left.value, right.value, direction)
            )
            .slice(start, start + 100)
            .map(({ row }) => row);
    }

    tableSort(widget, scope) {
        const sort = this.state.tableSorts[`${scope}:${widget.id || 'preview'}`];
        if (sort && widget.columns?.[sort.column]) {
            return sort;
        }
        return widget.pa_tonnage ? { column: 0, direction: 'ascending' } : null;
    }

    tableSortDirection(widget, column, scope) {
        const sort = this.tableSort(widget, scope);
        return sort?.column === column ? sort.direction : undefined;
    }

    sortTable(widget, column, scope) {
        const key = `${scope}:${widget.id || 'preview'}`;
        const previous = this.tableSortDirection(widget, column, scope);
        const defaultDirection = !widget.pa_tonnage && widget.columns[column].numeric ? 'descending' : 'ascending';
        const direction = previous ? (previous === 'ascending' ? 'descending' : 'ascending') : defaultDirection;
        this.state.tableSorts[key] = { column, direction };
        this.state.tablePages[key] = 0;
    }

    changeTablePage(widget, direction, scope = 'viewer') {
        const last = Math.max(0, Math.ceil(widget.rows.length / 100) - 1);
        this.state.tablePages[`${scope}:${widget.id || 'preview'}`] = Math.max(0, Math.min(last, this.tablePage(widget, scope) + direction));
    }

    get visualFamilies() {
        return this.comparingAgingCutoffs ? VISUAL_FAMILIES.filter((family) => family.id === 'bars') : VISUAL_FAMILIES;
    }

    get visualVariants() {
        const visuals = VISUAL_FAMILIES.find((family) => family.id === this.state.visualFamily).visuals;
        return this.comparingAgingCutoffs ? visuals.filter((visual) => visual[1] === 'grouped') : visuals;
    }

    get supportsSeries() { return SERIES_TYPES.includes(this.state.widgetForm.type); }

    isStatisticalChart(type) { return STATISTICAL_TYPES.includes(type); }

    isStatisticalAxis(field) {
        return field && field.calculation_kind !== 'measure' && ['integer', 'float', 'monetary'].includes(field.type);
    }

    isStatisticalSeries(field) {
        return field && field.calculation_kind !== 'measure' && STATISTICAL_SERIES_TYPES.includes(field.type);
    }

    get statisticalAxisFields() {
        const form = this.state.widgetForm;
        const visible = new Set(this.filteredFields.map((field) => field.id));
        return (this.selectedSource?.fields || []).filter((field) => this.isStatisticalAxis(field)
            && (visible.has(field.id) || field.id === form.dimensionId || field.id === form.measureId));
    }

    get statisticalSeriesFields() {
        const visible = new Set(this.filteredFields.map((field) => field.id));
        return (this.selectedSource?.fields || []).filter((field) => this.isStatisticalSeries(field)
            && (visible.has(field.id) || field.id === this.state.widgetForm.seriesId));
    }

    get selectedLayoutWidget() {
        return this.state.designer?.widgets.find((widget) => widget.id === this.state.widgetForm.id);
    }

    get canvasHeight() {
        const widgets = this.state.designerOpen ? this.state.designer?.widgets : this.state.data?.widgets;
        return Math.max(800, ...(widgets || []).map((widget) => (widget.layout?.y || 0) + (widget.layout?.height || 300) + 100));
    }

    get canvasStageStyle() {
        return `width:${1200 * this.state.canvasScale}px;height:${this.canvasHeight * this.state.canvasScale}px`;
    }

    get canvasStyle() {
        const page = this.activePage;
        const grid = page?.show_grid ? `radial-gradient(${page.grid_color} 1px, transparent 1px)` : 'none';
        return `width:1200px;height:${this.canvasHeight}px;transform:scale(${this.state.canvasScale});background-color:${page?.background_color || '#f9fafc'};background-image:${grid}`;
    }

    layoutStyle(widget) {
        const layout = widget.layout || { x: 0, y: 0, width: 584, height: 300 };
        return `left:${layout.x}px;top:${layout.y}px;width:${layout.width}px;height:${layout.height}px`;
    }

    appearanceStyle(widget) {
        const style = { ...APPEARANCE_DEFAULTS, ...widget };
        if (widget.pa_tonnage && cookie.get('color_scheme') === 'dark') {
            style.background_color = 'var(--body-bg, #242733)';
            style.text_color = 'var(--body-color, #f2f5f9)';
            style.border_color = 'var(--border-color, #536178)';
        }
        return `background-color:${style.background_color};color:${style.text_color};border:${style.border_width}px solid ${style.border_color};border-radius:${style.border_radius}px;--bi-background-color:${style.background_color};--bi-text-color:${style.text_color};--bi-font-size:${style.font_size}px;text-align:${style.text_align};font-size:${style.font_size}px`;
    }

    widgetStyle(widget) { return `${this.layoutStyle(widget)};${this.appearanceStyle(widget)}`; }

    buttonStyle(widget) {
        const style = { ...APPEARANCE_DEFAULTS, ...widget };
        return `background:${widget.color};color:${style.button_text_color};border:${style.border_width}px solid ${style.border_color};border-radius:${style.border_radius}px;font-size:${style.font_size}px`;
    }

    dividerStyle(widget) {
        const style = { ...APPEARANCE_DEFAULTS, ...widget };
        return style.line_orientation === 'vertical'
            ? `height:100%;border-left:${style.line_width}px ${style.line_style} ${widget.color}`
            : `width:100%;border-top:${style.line_width}px ${style.line_style} ${widget.color}`;
    }

    observeCanvas() {
        const viewport = this.reportViewport.el;
        if (viewport !== this.observedViewport) {
            this.canvasObserver?.disconnect();
            this.observedViewport = viewport;
            if (viewport) {
                this.canvasObserver = new ResizeObserver(() => this.updateCanvasScale());
                this.canvasObserver.observe(viewport);
            }
        }
        this.updateCanvasScale();
    }

    updateCanvasScale() {
        if (!this.reportViewport.el) { return; }
        const scale = this.state.canvasZoom === 'fit'
            ? Math.min(1, Math.max(0.25, (this.reportViewport.el.clientWidth - 32) / 1200))
            : Number(this.state.canvasZoom) / 100;
        if (Math.abs(scale - this.state.canvasScale) > 0.001) { this.state.canvasScale = scale; }
    }

    changeCanvasZoom(event) {
        this.state.canvasZoom = event.target.value;
        this.updateCanvasScale();
    }

    selectFamily(familyId) { this.state.visualFamily = familyId; }

    selectVariant(visual) {
        if (visual[0] === 'world_map') {
            this.state.widgetForm.appearance.map_level = visual[1] === 'cities' ? 'cities' : 'countries';
            this.state.widgetForm.appearance.world_map_style = visual[1] === 'cities' ? 'bubbles' : visual[1];
        }
        else if (visual[0] === 'filter') { this.state.widgetForm.appearance.filter_style = visual[1]; }
        else { this.state.widgetForm.barMode = visual[1]; }
        this.selectVisual(visual[0]);
    }

    isVisualSelected(visual) {
        const form = this.state.widgetForm;
        if (form.type !== visual[0]) { return false; }
        if (visual[0] === 'filter') { return form.appearance.filter_style === visual[1]; }
        if (visual[0] === 'world_map') {
            return form.appearance.map_level === 'cities' ? visual[1] === 'cities'
                : form.appearance.world_map_style === visual[1];
        }
        return !['bar', 'horizontal_bar'].includes(visual[0]) || form.barMode === visual[1];
    }

    barVariantRects(visual) {
        const horizontal = visual[0] === 'horizontal_bar';
        const grouped = visual[1] === 'grouped';
        const percent = visual[1] === 'percent';
        const colors = ['#075fc2', '#56a6e9', '#f4a261'];
        const rects = [];
        for (let category = 0; category < 3; category++) {
            let offset = 0;
            for (let series = 0; series < 3; series++) {
                const length = grouped ? 10 + (category * 7 + series * 5) % 21
                    : (percent ? [11, 9, 14][series] : 6 + (category * 3 + series * 4) % 9);
                const cross = grouped ? 6 + category * 19 + series * 5 : 7 + category * 19;
                const rect = { key: `${category}-${series}`, fill: colors[series] };
                if (horizontal) {
                    Object.assign(rect, { x: grouped ? 2 : 2 + offset * 1.5, y: cross * 0.6, width: length * 1.5, height: grouped ? 2.7 : 7 });
                } else {
                    Object.assign(rect, { x: cross, y: 38 - length - offset, width: grouped ? 4 : 13, height: length });
                }
                rects.push(rect);
                if (!grouped) { offset += length; }
            }
        }
        return rects;
    }

    get filteredFields() {
        const search = this.state.fieldSearch.trim().toLowerCase();
        const fields = (this.selectedSource?.fields || []).filter(
            (field) => (this.state.showTechnicalFields || !field.technical)
                && (this.state.showAdvancedFields || search || !field.advanced)
        );
        return search
            ? fields.filter((field) => `${field.label} ${field.path}`.toLowerCase().includes(search))
            : fields;
    }

    get dimensionFields() {
        const form = this.state.widgetForm;
        return this.filteredFields.filter((field) => ['dimension', 'both'].includes(field.role)
            && (!field.collection || !this.state.calculationOpen && (form.type === 'filter' || form.type === 'table' && form.tableMode === 'records'))
            && (form.type !== 'world_map' || field.geographic || field.city_geographic || ['char', 'text'].includes(field.type)));
    }

    get tableFields() {
        return this.filteredFields.filter((field) => !field.collection || this.state.widgetForm.tableMode === 'records');
    }

    get mapCityFields() {
        return this.filteredFields.filter((field) => ['dimension', 'both'].includes(field.role)
            && !field.collection && (field.city_geographic || ['char', 'text'].includes(field.type)));
    }

    get measureFields() {
        return this.filteredFields.filter((field) => ['measure', 'both'].includes(field.role)
            && (this.allowsDateMeasure || !this.isDateMeasure(field)));
    }

    get allowsDateMeasure() { return ['table', 'kpi'].includes(this.state.widgetForm.type); }

    isDateMeasure(field) {
        return field.calculation_kind === 'measure' && ['date', 'datetime'].includes(field.type);
    }

    get panelDimensionFields() {
        return this.dimensionFields.slice(0, 250);
    }

    get panelMeasureFields() {
        const fields = this.state.calculationOpen
            ? this.filteredFields.filter((field) => ['measure', 'both'].includes(field.role)) : this.measureFields;
        return fields.slice(0, 250);
    }

    get hiddenTechnicalFieldCount() {
        return (this.selectedSource?.fields || []).filter((field) => field.technical).length;
    }

    get hiddenAdvancedFieldCount() {
        return (this.selectedSource?.fields || []).filter(
            (field) => field.advanced && !field.technical
        ).length;
    }

    get usesNativeMetric() {
        const form = this.state.widgetForm;
        return Boolean(form.financeMetric || form.payrollMetric || form.presentationProgress);
    }

    get isPreviewReady() {
        const form = this.state.widgetForm;
        if (this.isStatisticalChart(form.type)) {
            return Boolean(this.state.selectedSourceId && form.dimensionId
                && (form.type === 'gaussian' || form.measureId && form.measureId !== form.dimensionId));
        }
        if (form.type === 'measure_matrix') { return Boolean(this.state.selectedSourceId && form.matrixRows.some((row) => row.kind !== 'section' && (row.field_id || row.aggregation === 'count'))); }
        if (form.type === 'financial_statement' || this.usesNativeMetric) { return Boolean(this.state.selectedSourceId && this.agingCutoffsReady); }
        if (form.type === 'table') { return Boolean(this.state.selectedSourceId && form.tableColumns.length); }
        return Boolean(
            this.state.selectedSourceId
            && (form.type === 'kpi' || this.isContentType(form.type) || form.dimensionId)
            && (this.isContentType(form.type) || form.aggregation === 'count' || form.measureId)
        );
    }

    fieldLabel(fieldId) {
        return this.selectedSource?.fields.find((field) => field.id === Number(fieldId))?.label
            || _t('Arrastre o seleccione un campo');
    }

    clearTimer() {
        if (this.timer) {
            clearInterval(this.timer);
            this.timer = null;
        }
    }

    configureTimer() {
        this.clearTimer();
        const seconds = this.state.data?.refresh_interval || 0;
        if (seconds) {
            this.timer = setInterval(() => {
                if (!document.hidden) {
                    this.load(false);
                }
            }, seconds * 1000);
        }
    }

    async load(showSpinner = true) {
        const request = ++this.dashboardRequest;
        if (!this.state.dashboardId) {
            this.state.data = null;
            this.state.loading = false;
            return;
        }
        if (showSpinner) {
            this.state.loading = true;
        }
        try {
            let data = await this.orm.call(
                'bi.dashboard', 'get_dashboard_data',
                [this.state.dashboardId, this.filters]
            );
            if (request !== this.dashboardRequest) { return; }
            if (data.id !== this.state.dashboardId) {
                this.state.dashboardId = data.id;
                this.state.pageId = data.page_id;
                this.state.sourceFilters = [];
                if (!this.state.dashboards.some((dashboard) => dashboard.id === data.id)) {
                    this.state.dashboards.push({ id: data.id, name: data.name, can_edit: data.can_edit });
                }
            }
            const cityMaps = data.widgets.filter((widget) => widget.type === 'world_map'
                && widget.map_level === 'cities' && widget.map_scope_domain
                && !this.state.sourceFilters.some((filter) => filter.widget_id === widget.id));
            if (cityMaps.length) {
                cityMaps.forEach((widget) => this.addMapScope(widget));
                data = await this.orm.call('bi.dashboard', 'get_dashboard_data', [this.state.dashboardId, this.filters]);
                if (request !== this.dashboardRequest) { return; }
            }
            this.state.data = data;
            this.state.tablePages = {};
            this.state.pageId = this.state.data.page_id;
            this.state.error = '';
            this.configureTimer();
        } catch (error) {
            if (request === this.dashboardRequest) {
                this.state.error = error.data?.message || _t('No se pudo cargar el tablero.');
                if (error.data?.name === 'odoo.exceptions.AccessError') {
                    this.state.data = null; this.state.designer = null; this.clearTimer();
                    this.stopPresentationRotation?.();
                }
            }
        } finally {
            if (request === this.dashboardRequest) { this.state.loading = false; }
        }
    }

    async changeDashboard(event) {
        this.clearTimer();
        this.state.data = null;
        this.state.designer = null;
        this.state.tableSorts = {};
        this.state.mapLevels = {};
        this.state.dashboardId = Number(event.target.value || 0);
        this.state.pageId = 0;
        this.state.sourceFilters = [];
        this.newWidget();
        await this.load();
        if (this.state.designerOpen) { await this.loadDesigner(); }
    }

    async changePage(pageId) {
        this.state.mapLevels = {};
        this.state.pageId = Number(pageId);
        this.state.sourceFilters = [];
        this.newWidget();
        await this.load();
        if (this.state.designerOpen) { await this.loadDesigner(); }
    }

    async createPage() {
        try {
            const id = await this.orm.call('bi.dashboard', 'save_report_page', [
                this.state.dashboardId, { name: `${_t('Hoja')} ${this.availablePages.length + 1}` },
            ]);
            await this.changePage(id);
        } catch (error) {
            this.notification.add(error.data?.message || _t('No se pudo crear la hoja.'), { type: 'danger' });
        }
    }

    async changePageStyle(event) {
        const field = event.target.name;
        const value = event.target.type === 'checkbox' ? event.target.checked : event.target.value;
        const page = this.activePage;
        const oldValue = page[field];
        page[field] = value;
        this.state.pageSaving = true;
        try {
            await this.orm.call('bi.dashboard', 'save_report_page', [this.state.dashboardId, { [field]: value }, page.id]);
        } catch (error) {
            page[field] = oldValue;
            this.notification.add(error.data?.message || _t('No se pudo guardar la hoja.'), { type: 'danger' });
        } finally { this.state.pageSaving = false; }
    }

    async duplicatePage() {
        const id = await this.orm.call('bi.dashboard', 'duplicate_report_page', [this.state.dashboardId, this.state.pageId]);
        await this.changePage(id);
    }

    async deletePage() {
        if (!window.confirm(_t('¿Eliminar esta hoja y todos sus visuales? Esta acción no se puede deshacer.'))) { return; }
        try {
            await this.orm.call('bi.dashboard', 'delete_report_page', [this.state.dashboardId, this.state.pageId]);
            this.state.pageId = 0;
            this.state.sourceFilters = [];
            this.newWidget();
            await this.load();
            await this.loadDesigner();
        } catch (error) {
            this.notification.add(error.data?.message || _t('No se pudo eliminar la hoja.'), { type: 'danger' });
        }
    }

    async changeFilter(event) {
        this.state[event.target.name] = event.target.value;
        await this.load();
        if (this.state.designerOpen) {
            this.schedulePreview();
        }
    }

    async clearFilters() {
        this.state.dateFrom = '';
        this.state.dateTo = '';
        await this.load();
        if (this.state.designerOpen) {
            this.schedulePreview();
        }
    }

    async editDashboard() {
        this.state.designerOpen = !this.state.designerOpen;
        if (!this.state.designerOpen && !this.activePage?.viewer_visible) {
            this.state.pageId = this.availablePages.find((page) => page.viewer_visible)?.id || 0;
            this.state.sourceFilters = [];
        }
        await this.load(false);
        if (this.state.designerOpen) { await this.loadDesigner(); }
    }

    async loadDesigner() {
        this.state.designer = await this.orm.call(
            'bi.dashboard', 'get_designer_data', [this.state.dashboardId, this.state.pageId]
        );
        if (!this.state.selectedSourceId && this.state.designer.sources.length) {
            this.state.selectedSourceId = this.state.designer.sources[0].id;
        }
        this.schedulePreview();
    }

    async openAdvancedDesigner() {
        await this.action.doAction({
            type: 'ir.actions.act_window',
            name: _t('Configuración avanzada'),
            res_model: 'bi.dashboard',
            res_id: this.state.dashboardId,
            views: [[false, 'form']],
            target: 'current',
        });
    }

    async openSources() {
        await this.action.doAction({
            type: 'ir.actions.act_window',
            name: _t('Fuentes de datos'),
            res_model: 'bi.data.source',
            views: [[false, 'list'], [false, 'form']],
            target: 'current',
        });
    }

    changeDesignerSource(event) {
        if (this.state.widgetForm.payrollMetric || this.state.widgetForm.presentationProgress) { return; }
        this.state.widgetForm.mapCityFieldId = 0;
        this.state.calculationOpen = false;
        this.state.selectedSourceId = Number(event.target.value || 0);
        this.state.widgetForm.dimensionId = 0;
        this.state.widgetForm.measureId = 0;
        this.state.widgetForm.seriesId = 0;
        this.state.widgetForm.tableColumns = [];
        this.state.widgetForm.tableQueryFilter = false;
        this.state.widgetForm.tableSortKey = 0;
        this.state.widgetForm.tableSortDirection = 'asc';
        this.state.widgetForm.matrixRows = [];
        this.state.widgetForm.matrixDateId = 0;
        this.state.widgetForm.financeMetric = '';
        this.state.widgetForm.financeCutoffDate = '';
        this.state.widgetForm.financeSecondCutoffDate = '';
        if (this.state.widgetForm.financeCompare === 'two_cutoffs') { this.state.widgetForm.financeCompare = 'none'; }
        if (this.state.widgetForm.type === 'measure_matrix') { this.state.widgetForm.financeCompare = 'none'; }
        this.state.tableFieldId = 0;
        this.schedulePreview();
    }

    changeDesignerValue(event) {
        const key = event.target.name;
        const form = this.state.widgetForm;
        if (key === 'tableMode') {
            if (event.target.value === 'grouped') {
                if (form.tableColumns.some((column) => this.selectedSource?.fields.some(
                    (field) => field.id === column.fieldId && field.collection
                ))) {
                    event.target.value = form.tableMode;
                    this.notification.add(_t('Quite las columnas de relación para usar una tabla agrupada.'), { type: 'warning' });
                    return;
                }
                for (const column of form.tableColumns) {
                    const options = this.tableAggregationOptions(column);
                    if (!options.some(([aggregation]) => aggregation === column.aggregation)) {
                        column.aggregation = options[0][0];
                    }
                }
            }
            this.state.tableFieldId = 0;
        }
        this.state.widgetForm[key] = ['limit', 'dimensionId', 'measureId', 'seriesId', 'targetPageId', 'mapCityFieldId', 'matrixDateId', 'tableSortKey'].includes(key)
            ? Number(event.target.value || 0)
            : event.target.value;
        if (key === 'tableMode' && !this.tableOrderColumns.some((column) => column.key === form.tableSortKey)) {
            form.tableSortKey = 0;
        }
        if (['tableMode', 'tableSortKey', 'tableSortDirection'].includes(key)) {
            // A sort selected in a preview header mustn't hide the query order.
            delete this.state.tableSorts['preview:preview'];
            delete this.state.tablePages['preview:preview'];
        }
        if (key === 'measureId') {
            const field = this.selectedSource?.fields.find((item) => item.id === this.state.widgetForm.measureId);
            this.state.widgetForm.aggregation = field?.calculation_kind === 'measure' ? 'value'
                : this.state.widgetForm.aggregation === 'value' ? 'sum' : this.state.widgetForm.aggregation;
        }
        this.schedulePreview();
    }

    get calculationFunctions() {
        return ['SUM([campo])', 'DISTINCTCOUNT([campo])', 'COUNTROWS()', 'DIVIDE([ventas], [meta], 0)',
            'SUMIF([importe], [estado] = "sale")', 'COUNTIF([estado] = "sale")', 'AVERAGEIF([importe], [estado] = "sale")',
            'MEDIAN([importe])', 'WEIGHTEDAVERAGE([precio], [cantidad])', 'MIN([fecha])',
            'IF([campo] > 0, "Sí", "No")', 'CALCULATE(SUM([importe]), [estado] = "sale")',
            'ROUND([campo], 2)', 'DATEDIFF([fecha], TODAY(), DAY)', 'TOTAL([ventas])',
            'REFSUM("metas", "meta")', 'REFSUM("metas", "meta", "asesor", SELECTEDVALUE([user_id]))'];
    }

    async refreshAfterDataTools() {
        this.state.sourceFilters = []; this.state.tablePages = {}; this.state.mapLevels = {};
        await this.load(false);
        if (this.state.designerOpen) { await this.loadDesigner(); }
    }

    openCalculation(field = null) {
        this.state.calculationForm = {
            id: field?.id || 0, label: field?.label || '', path: field?.path || '',
            calculation_kind: field?.calculation_kind || 'measure',
            result_type: field?.result_type || 'float', formula: field?.formula || '',
        };
        this.state.calculationResult = null;
        this.state.calculationError = '';
        this.state.calculationOpen = true;
    }

    changeCalculation(event) {
        const form = this.state.calculationForm;
        form[event.target.name] = event.target.value;
        if (event.target.name === 'label' && !form.id) {
            form.path = 'calc_' + form.label.normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                .toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 70);
        }
        this.state.calculationResult = null;
        this.state.calculationError = '';
    }

    insertFormula(text) {
        const input = this.formulaInput.el;
        const formula = this.state.calculationForm.formula;
        const start = input?.selectionStart ?? formula.length;
        const end = input?.selectionEnd ?? formula.length;
        this.state.calculationForm.formula = formula.slice(0, start) + text + formula.slice(end);
        this.state.calculationResult = null;
        if (input) {
            input.value = this.state.calculationForm.formula;
            input.focus();
            input.setSelectionRange(start + text.length, start + text.length);
        }
    }

    async previewCalculation() {
        this.state.calculationBusy = true;
        this.state.calculationError = '';
        this.state.calculationResult = null;
        try {
            const form = this.state.calculationForm;
            this.state.calculationResult = await this.orm.call('bi.dashboard', 'preview_calculated_field', [
                this.state.dashboardId, this.state.selectedSourceId, { ...form }, this.filters, form.id || false,
            ]);
            return true;
        } catch (error) {
            this.state.calculationError = error.data?.message || error.message;
            return false;
        } finally { this.state.calculationBusy = false; }
    }

    async saveCalculation() {
        if (!await this.previewCalculation()) { return; }
        this.state.calculationBusy = true;
        try {
            const form = this.state.calculationForm;
            const id = await this.orm.call('bi.dashboard', 'save_calculated_field', [
                this.state.dashboardId, this.state.selectedSourceId, { ...form }, form.id || false,
            ]);
            this.state.calculationOpen = false;
            await this.loadDesigner();
            const field = this.selectedSource?.fields.find((item) => item.id === id);
            const widget = this.state.widgetForm;
            if (field && (widget.type === 'table'
                ? !widget.tableColumns.some((column) => column.fieldId === id) : this.allowsDateMeasure || !this.isDateMeasure(field))) {
                this.chooseField(field, field.role === 'measure' ? 'measure' : 'dimension');
            }
            await this.load(false);
            this.notification.add(_t('Cálculo guardado. Disponible en esta fuente.'), { type: 'success' });
        } catch (error) { this.state.calculationError = error.data?.message || error.message; }
        finally { this.state.calculationBusy = false; }
    }

    changeAppearance(event) {
        const field = event.target.name;
        const value = event.target.type === 'checkbox' ? event.target.checked
            : event.target.type === 'number' ? Number(event.target.value) : event.target.value;
        this.state.widgetForm.appearance[field] = value;
        this.schedulePreview();
    }

    changeFieldSearch(event) {
        this.state.fieldSearch = event.target.value;
    }

    toggleTechnicalFields(event) {
        this.state.showTechnicalFields = event.target.checked;
    }

    toggleAdvancedFields(event) {
        this.state.showAdvancedFields = event.target.checked;
    }

    selectVisual(type) {
        const form = this.state.widgetForm;
        if ((form.payrollMetric || form.presentationProgress) && type !== form.type) { return; }
        const currentDimension = this.selectedSource?.fields.find((field) => field.id === form.dimensionId);
        if (type !== 'filter' && currentDimension?.collection) {
            form.dimensionId = 0;
        }
        if (type === 'measure_matrix') { this.state.widgetForm.financeMetric = ''; this.state.widgetForm.financeCompare = 'none'; }
        if (this.comparingAgingCutoffs && !AGING_COMPARISON_TYPES.includes(type)) { return; }
        if (form.financeMetric && !financeVisualTypes(form.financeMetric, form.financeCompare).includes(type)) {
            this.state.widgetForm.financeMetric = '';
        }
        if (this.isStatisticalChart(type)) {
            const currentMeasure = this.selectedSource?.fields.find((field) => field.id === form.measureId);
            const currentSeries = this.selectedSource?.fields.find((field) => field.id === form.seriesId);
            if (!this.isStatisticalAxis(currentDimension)) {
                form.dimensionId = type === 'gaussian' && this.isStatisticalAxis(currentMeasure) ? currentMeasure.id : 0;
            }
            if (type === 'gaussian' || !this.isStatisticalAxis(currentMeasure) || form.dimensionId === form.measureId) {
                form.measureId = 0;
            }
            if (type === 'gaussian' || !this.isStatisticalSeries(currentSeries)) { form.seriesId = 0; }
            if (!this.isStatisticalChart(form.type)) { form.limit = 1000; }
            form.aggregation = 'count';
        }
        if (type === 'filter') {
            Object.assign(this.state.widgetForm, { aggregation: 'count', measureId: 0, seriesId: 0 });
        }
        if (type === 'world_map') {
            this.state.widgetForm.seriesId = 0;
            const countries = (this.selectedSource?.fields || []).filter((field) => field.geographic && field.type === 'many2one');
            if (!this.state.widgetForm.dimensionId) {
                this.state.widgetForm.dimensionId = (countries.find((field) => field.path === 'country_id')
                    || countries.find((field) => field.path === 'partner_id.country_id') || countries[0])?.id || 0;
            }
        }
        if (type === 'table' && !this.state.widgetForm.tableColumns.length) {
            const dimension = this.selectedSource?.fields.find((field) => field.id === form.dimensionId);
            const measure = this.selectedSource?.fields.find((field) => field.id === form.measureId);
            if (dimension) {
                form.tableColumns.push(this.makeTableColumn(dimension, 'group'));
                if (form.aggregation === 'count') { form.tableColumns.push(this.makeTableColumn(null, 'count')); }
                else if (measure) { form.tableColumns.push(this.makeTableColumn(measure, form.aggregation)); }
            }
        }
        this.state.widgetForm.type = type;
        if (type === 'kpi' || this.isContentType(type)) {
            this.state.widgetForm.dimensionId = 0;
        }
        this.schedulePreview();
    }

    chooseField(field, target = null) {
        const form = this.state.widgetForm;
        if (field.collection && (this.state.calculationOpen || !(form.type === 'filter' || form.type === 'table' && form.tableMode === 'records'))) {
            this.notification.add(_t('Use esta relación en un filtro o una tabla de registros.'), { type: 'warning' });
            return;
        }
        if (this.state.calculationOpen) { this.insertFormula(`[${field.path}]`); return; }
        if (this.isStatisticalChart(form.type)) {
            if (form.type === 'scatter' && (target === 'series' || !target && this.isStatisticalSeries(field))) {
                if (!this.isStatisticalSeries(field)) {
                    this.notification.add(_t('Seleccione un campo categórico para distinguir los grupos.'), { type: 'warning' });
                    return;
                }
                form.seriesId = field.id;
            } else {
                if (!this.isStatisticalAxis(field)) {
                    this.notification.add(_t('Seleccione un campo o columna calculada numérica.'), { type: 'warning' });
                    return;
                }
                const axis = form.type === 'scatter' && (target === 'measure' || !target && form.dimensionId)
                    ? 'measureId' : 'dimensionId';
                form[axis] = field.id;
            }
            this.schedulePreview();
            return;
        }
        if (!this.allowsDateMeasure && this.isDateMeasure(field)) { return; }
        if (this.state.widgetForm.type === 'world_map' && field.city_geographic) {
            this.state.widgetForm.mapCityFieldId = field.id; this.schedulePreview(); return;
        }
        if (this.state.widgetForm.type === 'table') { this.addTableColumn(field); return; }
        const numeric = ['integer', 'float', 'monetary'].includes(field.type);
        if (target === 'series') {
            this.state.widgetForm.seriesId = field.id;
        } else if (target === 'measure' || (!target && numeric && this.state.widgetForm.dimensionId)) {
            this.state.widgetForm.measureId = field.id;
            this.state.widgetForm.aggregation = field.calculation_kind === 'measure' ? 'value' : 'sum';
        } else if (target === 'dimension' || this.state.widgetForm.type !== 'kpi') {
            this.state.widgetForm.dimensionId = field.id;
        } else if (numeric) {
            this.state.widgetForm.measureId = field.id;
            this.state.widgetForm.aggregation = 'sum';
        }
        this.schedulePreview();
    }

    makeTableColumn(field, aggregation = null) {
        return {
            key: ++this.tableColumnSeq,
            fieldId: field?.id || 0,
            label: field?.label || _t('Cantidad'),
            aggregation: field?.calculation_kind === 'measure' ? 'value'
                : aggregation || (['integer', 'float', 'monetary'].includes(field?.type) ? 'sum' : 'group'),
            width: 0, numberUnits: 'inherit', decimalPlaces: -1,
        };
    }

    addTableColumn(field) {
        if (this.state.widgetForm.tableColumns.length >= 20) {
            this.notification.add(_t('La tabla admite hasta 20 columnas.'), { type: 'warning' });
            return;
        }
        this.state.widgetForm.tableColumns.push(this.makeTableColumn(field, field ? null : 'count'));
        this.schedulePreview();
    }

    selectTableField(event) { this.state.tableFieldId = Number(event.target.value); }

    addSelectedTableColumn() {
        if (!this.state.tableFieldId) { return; }
        const field = this.tableFields.find((item) => item.id === this.state.tableFieldId);
        if (field || this.state.tableFieldId === -1) { this.addTableColumn(field || null); }
    }

    tableAggregationOptions(column) {
        if (!column.fieldId) { return [['count', _t('Cantidad')]]; }
        const field = this.selectedSource?.fields.find((item) => item.id === column.fieldId);
        const temporal = ['date', 'datetime'].includes(field?.type);
        if (field?.calculation_kind === 'measure') { return [['value', temporal ? _t('Fecha calculada') : _t('Valor de medida')]]; }
        const options = [['group', _t('Agrupar')], ['count', _t('Cantidad')]];
        if (['integer', 'float', 'monetary'].includes(field?.type)) {
            options.push(['sum', _t('Suma')], ['avg', _t('Promedio')], ['min', _t('Mínimo')], ['max', _t('Máximo')]);
        }
        if (temporal) { options.push(['min', _t('Fecha más antigua')], ['max', _t('Fecha más reciente')]); }
        return options;
    }

    isNumericTableColumn(column) {
        const field = this.selectedSource?.fields.find((item) => item.id === column.fieldId);
        return !column.fieldId || ['integer', 'float', 'monetary'].includes(field?.type)
            || (this.state.widgetForm.tableMode === 'grouped' && column.aggregation === 'count');
    }

    changeTableColumn(event, column) {
        column[event.target.name] = ['width', 'decimalPlaces'].includes(event.target.name)
            ? Math.round(Number(event.target.value || 0)) : event.target.value;
        this.schedulePreview();
    }

    fitTableColumns() {
        this.state.widgetForm.appearance.table_fit_width = true;
        this.state.widgetForm.tableColumns.forEach((column) => { column.width = 0; });
        this.schedulePreview();
    }

    tableStyle(widget) {
        const widths = (widget.columns || []).map((column) => column.width || 160);
        const width = widget.table_fit_width !== false ? '100%' : `${Math.max(1, widths.reduce((a, b) => a + b, 0))}px`;
        return `width:${width};table-layout:fixed;--bi-table-font-size:${widget.table_font_size ?? 12}px;--bi-table-padding:${widget.table_cell_padding ?? 4}px`;
    }

    tableClass(widget) {
        return `o_bi_data_table ${widget.table_wrap_text !== false ? 'o_bi_wrap_cells' : ''} ${widget.pa_tonnage ? 'o_bi_pa_table' : ''}`;
    }

    tableColumnStyle(widget, column) {
        if (widget.table_fit_width === false) { return `width:${column.width || 160}px`; }
        const total = widget.columns.reduce((sum, item) => sum + (item.width || 160), 0);
        return `width:${100 * (column.width || 160) / total}%`;
    }

    startColumnResize(event, widget, index, preview = false) {
        if (event.button !== 0 || this.state.saving) { return; }
        event.preventDefault();
        event.stopPropagation();
        this.stopPointerInteraction();
        const table = event.currentTarget.closest('table');
        const scale = table.getBoundingClientRect().width / table.offsetWidth || 1;
        const widths = Array.from(table.querySelectorAll('thead th'), (header) =>
            Math.max(40, Math.min(2400, Math.round(header.getBoundingClientRect().width / scale))));
        const initial = [...widths];
        const start = event.clientX;
        const neighbor = index === widths.length - 1 ? index - 1 : index + 1;
        let changed = false;
        const move = (ev) => {
            const delta = Math.round((ev.clientX - start) / scale);
            const maximum = widget.table_fit_width !== false && neighbor >= 0 ? initial[index] + initial[neighbor] - 40 : 2400;
            widths[index] = Math.max(40, Math.min(maximum, initial[index] + delta));
            if (widget.table_fit_width !== false && neighbor >= 0) {
                widths[neighbor] = initial[neighbor] - (widths[index] - initial[index]);
            }
            const total = widths.reduce((a, b) => a + b, 0);
            table.querySelectorAll('col').forEach((col, position) => {
                col.style.width = widget.table_fit_width !== false ? `${100 * widths[position] / total}%` : `${widths[position]}px`;
            });
            if (widget.table_fit_width === false) { table.style.width = `${total}px`; }
            changed = widths.some((width, position) => width !== initial[position]);
        };
        const end = async () => {
            this.stopPointerInteraction();
            if (!changed) { return; }
            if (!preview) {
                const saved = this.state.designer.widgets.find((item) => item.id === widget.id);
                this.editWidget(saved);
            }
            this.state.widgetForm.tableColumns.forEach((column, position) => { column.width = widths[position]; });
            this.schedulePreview();
            if (!preview) {
                this.state.saving = true;
                try {
                    await this.orm.call('bi.dashboard.widget', 'resize_table_columns', [widget.id, widths]);
                    await Promise.all([this.load(false), this.loadDesigner()]);
                } catch (error) {
                    this.notification.add(error.data?.message || _t('No se pudo guardar el ancho.'), { type: 'danger' });
                } finally { this.state.saving = false; }
            }
        };
        const cancel = () => { this.stopPointerInteraction(); this.schedulePreview(); this.load(false); };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', end, { once: true });
        window.addEventListener('pointercancel', cancel, { once: true });
        this.pointerCleanup = () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', end);
            window.removeEventListener('pointercancel', cancel);
        };
    }

    moveTableColumn(index, delta) {
        const columns = this.state.widgetForm.tableColumns;
        const target = index + delta;
        if (target < 0 || target >= columns.length) { return; }
        const [column] = columns.splice(index, 1);
        columns.splice(target, 0, column);
        this.schedulePreview();
    }

    removeTableColumn(index) {
        const form = this.state.widgetForm;
        const [column] = form.tableColumns.splice(index, 1);
        if (column?.key === form.tableSortKey) { form.tableSortKey = 0; }
        this.schedulePreview();
    }

    get tableOrderColumns() {
        const form = this.state.widgetForm;
        if (form.tableMode === 'grouped') { return form.tableColumns; }
        const orderable = new Set((this.selectedSource?.fields || []).filter((field) => field.orderable).map((field) => field.id));
        return form.tableColumns.filter((column) => orderable.has(column.fieldId));
    }

    tableQueryValues() {
        const form = this.state.widgetForm;
        const column = form.tableColumns.findIndex((item) => item.key === form.tableSortKey);
        const filter = form.tableQueryFilter;
        if (!filter && column < 0) { return false; }
        return {
            ...(filter ? { filter } : {}),
            ...(column >= 0 ? { sort: { column, direction: form.tableSortDirection } } : {}),
        };
    }

    formatTableCell(value, column, widget = {}) {
        const format = {
            ...widget,
            value_unit: column.value_unit ?? widget.value_unit,
            number_units: column.number_units && column.number_units !== 'inherit' ? column.number_units : widget.number_units,
            decimal_places: column.decimal_places >= 0 ? column.decimal_places : widget.decimal_places,
        };
        if (format.number_units === 'auto') {
            const index = Number(column.key.slice(1));
            format.number_units = this.unitForValue(Math.max(0, ...(widget.rows || []).map((row) => Math.abs(Number(row.cells[index]) || 0))));
        }
        return column.numeric ? this.formatValue(value, column.currency, format) : String(value ?? '');
    }

    dragField(event, field) {
        event.dataTransfer.setData('text/bi-field-id', String(field.id));
        event.dataTransfer.effectAllowed = 'copy';
    }

    dropField(event, target) {
        event.preventDefault();
        const fieldId = Number(event.dataTransfer.getData('text/bi-field-id'));
        const field = this.selectedSource?.fields.find((item) => item.id === fieldId);
        if (field) {
            this.chooseField(field, target);
        }
    }

    allowDrop(event) {
        event.preventDefault();
        event.dataTransfer.dropEffect = 'copy';
    }

    newWidget() {
        this.previewRequest++;
        clearTimeout(this.previewTimer);
        this.state.widgetForm = this.emptyWidgetForm();
        this.state.tableFieldId = 0;
        this.state.visualFamily = 'bars';
        this.state.preview = null;
        this.state.previewLoading = false;
        this.state.previewError = '';
    }

    editWidget(widget) {
        this.state.selectedSourceId = widget.source_id;
        this.state.tableFieldId = 0;
        const tableColumns = (widget.table_columns || []).map((column) => ({
            key: ++this.tableColumnSeq, fieldId: column.field_id || 0,
            label: column.label, aggregation: column.aggregation || 'group',
            width: column.width || 0, numberUnits: column.number_units || 'inherit', decimalPlaces: column.decimal_places ?? -1,
        }));
        const tableSort = widget.table_query?.sort;
        this.state.widgetForm = {
            id: widget.id,
            name: widget.name,
            type: widget.type,
            dimensionId: widget.dimension_id || 0,
            measureId: widget.measure_id || 0,
            aggregation: widget.aggregation,
            dateInterval: widget.date_interval,
            limit: widget.limit,
            span: widget.span,
            color: widget.color,
            currency: widget.currency,
            textContent: widget.text_content || '',
            buttonAction: widget.button_action || 'refresh',
            seriesId: widget.series_id || 0,
            mapCityFieldId: widget.map_city_field_id || 0,
            barMode: widget.bar_mode || 'grouped',
            targetPageId: widget.target_page_id || 0,
            buttonUrl: widget.button_url || '',
            appearance: Object.fromEntries(Object.entries(APPEARANCE_DEFAULTS).map(([key, value]) => [key, widget[key] ?? value])),
            tableMode: widget.table_mode || 'grouped',
            tableQueryFilter: widget.table_query?.filter || false,
            tableSortKey: tableColumns[tableSort?.column]?.key || 0,
            tableSortDirection: tableSort?.direction || 'asc',
            financeMetric: widget.finance_metric || '',
            payrollMetric: widget.payroll_metric || '',
            presentationProgress: Boolean(widget.presentation_progress),
            financeCutoffDate: widget.finance_cutoff_date || '',
            financeSecondCutoffDate: widget.finance_second_cutoff_date || '',
            financeCompare: widget.finance_compare || 'previous_year',
            matrixRows: (widget.matrix_rows || []).map((row) => ({ ...row })),
            matrixDateId: widget.matrix_date_field_id || 0,
            tableColumns,
        };
        this.state.visualFamily = VISUAL_FAMILIES.find((family) => family.visuals.some((visual) => visual[0] === widget.type)).id;
        this.schedulePreview();
    }

    designerWidgetValues() {
        const form = this.state.widgetForm;
        const statistical = this.isStatisticalChart(form.type);
        return {
            name: form.name,
            data_source_id: this.state.selectedSourceId,
            widget_type: form.type,
            dimension_field_id: form.type === 'kpi' || this.isContentType(form.type) ? false : form.dimensionId,
            measure_field_id: form.type === 'gaussian' ? false : form.measureId || false,
            aggregation: statistical ? 'count' : form.aggregation,
            date_interval: form.dateInterval,
            limit: form.limit,
            span: form.span,
            color: form.color,
            currency_field: form.currency,
            text_content: form.textContent,
            button_action: form.buttonAction,
            bar_mode: this.comparingAgingCutoffs ? 'grouped' : form.barMode,
            series_field_id: this.supportsSeries || form.type === 'scatter' ? form.seriesId || false : false,
            map_city_field_id: form.mapCityFieldId || false,
            page_id: this.state.pageId,
            target_page_id: form.targetPageId || false,
            button_url: form.buttonUrl,
            ...form.appearance,
            table_mode: form.tableMode,
            finance_metric: form.financeMetric || false,
            payroll_metric: form.payrollMetric || false,
            presentation_progress: form.presentationProgress,
            finance_cutoff_date: form.financeMetric === 'ar_aging' ? form.financeCutoffDate || false : false,
            finance_second_cutoff_date: this.comparingAgingCutoffs ? form.financeSecondCutoffDate || false : false,
            finance_compare: form.financeCompare,
            matrix_rows: form.matrixRows,
            matrix_date_field_id: form.matrixDateId || false,
            table_columns: form.type === 'table' && !this.usesNativeMetric ? form.tableColumns.map((column) => ({
                field_id: column.fieldId || false, label: column.label, aggregation: column.aggregation,
                width: column.width || 0, number_units: column.numberUnits, decimal_places: column.decimalPlaces,
            })) : false,
            ...(form.type === 'table' && !this.usesNativeMetric ? { table_query: this.tableQueryValues() } : {}),
        };
    }

    schedulePreview() {
        clearTimeout(this.previewTimer);
        this.previewRequest++;
        if (!this.isPreviewReady) {
            this.state.preview = null;
            this.state.previewError = '';
            this.state.previewLoading = false;
            return;
        }
        this.previewTimer = setTimeout(() => this.loadPreview(), 250);
    }

    async loadPreview() {
        const request = ++this.previewRequest;
        this.state.previewLoading = true;
        this.state.previewError = '';
        try {
            const filters = { ...this.filters };
            if (this.state.widgetForm.type === 'world_map' && this.state.widgetForm.id) {
                filters.source_filters = filters.source_filters.filter((filter) => filter.widget_id !== this.state.widgetForm.id);
            }
            const preview = await this.orm.call('bi.dashboard', 'get_designer_preview', [
                this.state.dashboardId, this.designerWidgetValues(), filters,
            ]);
            if (request === this.previewRequest) {
                this.state.preview = preview.ready ? preview : null;
            }
        } catch (error) {
            if (request === this.previewRequest) {
                this.state.preview = null;
                this.state.previewError = error.data?.message || _t('No fue posible generar la vista previa.');
            }
        } finally {
            if (request === this.previewRequest) {
                this.state.previewLoading = false;
            }
        }
    }

    async saveWidget() {
        const form = this.state.widgetForm;
        const specialized = this.usesNativeMetric || ['financial_statement', 'measure_matrix'].includes(form.type)
            || this.isStatisticalChart(form.type);
        if (!this.state.selectedSourceId) {
            return this.notification.add(_t('Seleccione una fuente de datos.'), { type: 'warning' });
        }
        if (!this.agingCutoffsReady) {
            return this.notification.add(_t('Seleccione un segundo corte posterior al primero.'), { type: 'warning' });
        }
        if (this.isStatisticalChart(form.type) && !this.isPreviewReady) {
            return this.notification.add(form.type === 'scatter'
                ? _t('Seleccione dos campos numéricos diferentes para los ejes.')
                : _t('Seleccione el campo numérico para la distribución.'), { type: 'warning' });
        }
        if (form.type === 'table' && !specialized && !form.tableColumns.length) {
            return this.notification.add(_t('Agregue al menos una columna a la tabla.'), { type: 'warning' });
        }
        if (!specialized && !['kpi', 'table'].includes(form.type) && !this.isContentType(form.type) && !form.dimensionId) {
            return this.notification.add(_t('Seleccione una dimensión.'), { type: 'warning' });
        }
        if (!specialized && form.type !== 'table' && !this.isContentType(form.type) && form.aggregation !== 'count' && !form.measureId) {
            return this.notification.add(_t('Seleccione una medida.'), { type: 'warning' });
        }
        this.state.saving = true;
        try {
            await this.orm.call('bi.dashboard', 'save_designer_widget', [
                this.state.dashboardId,
                {
                    ...this.designerWidgetValues(),
                },
                form.id || false,
            ]);
            if (form.type === 'world_map' && form.id && (this.selectedLayoutWidget?.map_level !== form.appearance.map_level
                || (this.selectedLayoutWidget?.map_city_field_id || 0) !== form.mapCityFieldId)) {
                delete this.state.mapLevels[String(form.id)];
                this.state.sourceFilters = this.state.sourceFilters.filter((filter) => filter.widget_id !== form.id);
            }
            await Promise.all([this.load(false), this.loadDesigner()]);
            this.newWidget();
            this.notification.add(_t('Visualización guardada.'), { type: 'success' });
        } catch (error) {
            this.notification.add(error.data?.message || _t('No fue posible guardar.'), { type: 'danger' });
        } finally {
            this.state.saving = false;
        }
    }

    async deleteWidget(widget) {
        if (!window.confirm(_t('¿Eliminar esta visualización?'))) {
            return;
        }
        await this.orm.call('bi.dashboard', 'delete_designer_widget', [
            this.state.dashboardId, widget.id,
        ]);
        await Promise.all([this.load(false), this.loadDesigner()]);
        if (this.state.widgetForm.id === widget.id) {
            this.newWidget();
        }
    }

    designerWidgetData(widgetId) {
        return this.state.data?.widgets.find((widget) => widget.id === Number(widgetId)) || null;
    }

    startPointerInteraction(event, widget, mode) {
        if (event.button !== 0 || this.state.layoutSaving || event.target.closest('button')) { return; }
        event.preventDefault();
        this.stopPointerInteraction();
        this.editWidget(widget);
        const element = event.currentTarget.closest('[data-layout-id]');
        const initial = { ...widget.layout };
        const startX = event.clientX;
        const startY = event.clientY;
        const scale = this.state.canvasScale;
        let layout = { ...initial };
        element.classList.add('o_bi_manipulating');
        const move = (moveEvent) => {
            const dx = Math.round((moveEvent.clientX - startX) / scale);
            const dy = Math.round((moveEvent.clientY - startY) / scale);
            layout = mode === 'move' ? {
                ...initial,
                x: Math.max(0, Math.min(1200 - initial.width, initial.x + dx)),
                y: Math.max(0, Math.min(20000, initial.y + dy)),
            } : {
                ...initial,
                width: Math.max(this.isContentType(widget.type) ? 60 : widget.type === 'kpi' ? 120 : 180, Math.min(1200 - initial.x, initial.width + dx)),
                height: Math.max(this.isContentType(widget.type) ? 24 : widget.type === 'kpi' ? 80 : 120, Math.min(1600, initial.height + dy)),
            };
            element.style.cssText = this.widgetStyle({ ...widget, layout });
            if (mode === 'resize') {
                for (const canvas of element.querySelectorAll('canvas')) {
                    window.Chart.getChart(canvas)?.resize();
                }
            }
        };
        const end = async () => {
            this.stopPointerInteraction();
            element.classList.remove('o_bi_manipulating');
            if (JSON.stringify(layout) !== JSON.stringify(initial)) {
                await this.persistLayout(widget, layout);
            }
        };
        const cancel = () => {
            this.stopPointerInteraction();
            element.classList.remove('o_bi_manipulating');
            element.style.cssText = this.widgetStyle({ ...widget, layout: initial });
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', end, { once: true });
        window.addEventListener('pointercancel', cancel, { once: true });
        this.pointerCleanup = () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', end);
            window.removeEventListener('pointercancel', cancel);
        };
    }

    stopPointerInteraction() {
        this.pointerCleanup?.();
        this.pointerCleanup = null;
    }

    async persistLayout(widget, layout) {
        this.state.layoutSaving = true;
        try {
            await this.orm.call('bi.dashboard', 'save_widget_layout', [
                this.state.dashboardId, widget.id, layout,
            ]);
            widget.layout = { ...layout };
            const data = this.designerWidgetData(widget.id);
            if (data) { data.layout = { ...layout }; }
        } catch (error) {
            this.notification.add(error.data?.message || _t('No se pudo guardar la posición.'), { type: 'danger' });
            await Promise.all([this.load(false), this.loadDesigner()]);
        } finally {
            this.state.layoutSaving = false;
        }
    }

    async changeLayoutValue(event) {
        const widget = this.selectedLayoutWidget;
        if (!widget) { return; }
        const layout = { ...widget.layout, [event.target.name]: Math.round(Number(event.target.value)) };
        await this.persistLayout(widget, layout);
    }

    isFilterActive(widget, row) {
        return this.state.sourceFilters.some(
            (item) => !item.map_scope && item.widget_id === widget.id
                && (item.choices || [item]).some((choice) => JSON.stringify(choice.domain) === JSON.stringify(row.domain))
        );
    }

    filterChoices(widget) {
        const filter = this.state.sourceFilters.find((item) => item.widget_id === widget.id && !item.map_scope);
        return filter ? filter.choices || [{ label: filter.label, domain: filter.domain }] : [];
    }

    async setFilterChoices(widget, choices) {
        this.state.sourceFilters = this.state.sourceFilters.filter((item) => item.widget_id !== widget.id);
        if (choices.length) {
            this.state.sourceFilters.push({ widget_id: widget.id, source_id: widget.source_id,
                domain: Domain.or(choices.map((choice) => choice.domain)).toList(), choices,
                label: choices.map((choice) => choice.label).join(', ') });
        }
        await this.load(false);
    }

    fetchFilterOptions(widget, search, offset) {
        return this.orm.call('bi.dashboard.widget', 'get_filter_options', [widget.id, this.filters, search, offset]);
    }

    async toggleFilter(widget, row) {
        const active = this.isFilterActive(widget, row);
        this.state.sourceFilters = this.state.sourceFilters.filter(
            (item) => item.widget_id !== widget.id
        );
        if (!active) {
            this.state.sourceFilters.push({
                widget_id: widget.id,
                source_id: widget.source_id,
                domain: row.domain,
                label: row.label,
            });
        } else if (widget.type === 'world_map' && widget.map_level === 'cities') {
            this.addMapScope(widget);
        }
        await this.load(false);
    }

    addMapScope(widget) {
        if (widget.map_scope_domain) {
            this.state.sourceFilters.push({ widget_id: widget.id, source_id: widget.source_id,
                domain: widget.map_scope_domain, label: _t('Colombia'), map_scope: true });
        }
    }

    async setMapLevel(widget, level) {
        this.state.sourceFilters = this.state.sourceFilters.filter((filter) => filter.widget_id !== widget.id);
        this.state.mapLevels[String(widget.id)] = level;
        await this.load(false);
    }

    async clearInteractiveFilters() {
        this.state.sourceFilters = [];
        await this.load(false);
    }

    async handleButton(widget) {
        if (widget.navigation_unavailable) {
            this.notification.add(_t('La hoja de destino no está disponible para tu usuario.'), { type: 'warning' }); return;
        }
        if (widget.button_action === 'go_to_page') {
            if (widget.target_page_id) { await this.changePage(widget.target_page_id); }
            else { this.notification.add(_t('Configure la hoja de destino del botón.'), { type: 'warning' }); }
        } else if (widget.button_action === 'open_url') {
            if (/^https?:\/\//i.test(widget.button_url || '')) { window.open(widget.button_url, '_blank', 'noopener,noreferrer'); }
        } else if (widget.button_action === 'clear_filters') {
            await this.clearInteractiveFilters();
        } else if (widget.button_action === 'open_records') {
            await this.openDetail(widget);
        } else {
            await this.load();
        }
    }

    unitForValue(value) { return autoNumberUnit(value); }

    visualNumberFormat(widget) {
        if (widget.value_unit && widget.value_unit !== 'none') { return { ...widget, number_units: 'none' }; }
        if (widget.number_units !== 'auto') { return widget; }
        const values = [widget.type === 'kpi' ? widget.value : 0, ...(widget.rows || []).flatMap((row) => row.values || [row.value]),
            ...(widget.rows || []).flatMap((row) => (row.children || []).flatMap((child) => child.values || [])),
            ...(widget.datasets || []).flatMap((dataset) => dataset.values)];
        return { ...widget, number_units: this.unitForValue(Math.max(0, ...values.map((value) => Math.abs(Number(value) || 0)))) };
    }

    formatValue(value, currency = false, format = {}) {
        return formatBiValue(value, currency, format);
    }

    kpiValue(widget, full = false) {
        const format = full ? { ...widget, number_units: 'none' } : this.visualNumberFormat(widget);
        return this.formatValue(widget.value, widget.currency, format);
    }

    isStaticKpi(widget) {
        return widget.payroll_metric || widget.finance_metric === 'ar_cutoff';
    }

    changeFinanceMetric(event) {
        const form = this.state.widgetForm;
        form.financeMetric = event.target.value;
        if (form.financeMetric === 'ar_aging' || form.financeCompare === 'two_cutoffs') {
            form.financeCompare = 'none';
            form.financeSecondCutoffDate = '';
        }
        if (form.financeMetric) {
            const allowed = financeVisualTypes(form.financeMetric, form.financeCompare);
            if (form.financeMetric === 'ar_aging' && !form.id && form.name === _t('Nueva visualización')) {
                form.name = _t('Cartera por edades');
                if (!['pie', 'doughnut'].includes(form.type)) { form.type = 'pie'; }
                if (form.appearance.number_units === 'none') { form.appearance.number_units = 'thousands'; }
            }
            if (!allowed.includes(form.type)) { form.type = allowed[0]; }
            form.dimensionId = 0; form.measureId = 0; form.seriesId = 0; form.aggregation = 'count';
            this.state.visualFamily = VISUAL_FAMILIES.find((family) => family.visuals.some((visual) => visual[0] === form.type)).id;
        }
        this.schedulePreview();
    }

    changeFinanceComparison(event) {
        const form = this.state.widgetForm;
        form.financeCompare = event.target.value;
        if (this.comparingAgingCutoffs) {
            if (!AGING_COMPARISON_TYPES.includes(form.type)) { form.type = 'horizontal_bar'; }
            form.barMode = 'grouped';
            this.state.visualFamily = 'bars';
        } else {
            form.financeSecondCutoffDate = '';
        }
        this.schedulePreview();
    }

    changeMatrixRows(rows) { this.state.widgetForm.matrixRows = rows; this.schedulePreview(); }

    async openFinancialDetail(widget, row, column) {
        try {
            const filters = { ...this.filters, date_from: column.date_from, date_to: column.date_to };
            const action = await this.orm.call('bi.dashboard.widget', 'get_detail_action', [widget.id, row.domain || [], filters]);
            await this.action.doAction(action);
        } catch (error) { this.notification.add(error.data?.message || error.message, { type: 'danger' }); }
    }

    kpiValueStyle(widget) {
        const length = Math.max(4, this.kpiValue(widget).length * 0.72);
        const configuredSize = 'calc(var(--bi-font-size, 14px) * 2.3)';
        return `color:${widget.color};font-size:min(${configuredSize}, var(--bi-kpi-height-limit, ${configuredSize}), max(8px, calc((100cqw - 24px) / ${length})))`;
    }

    palette(widget) {
        const colors = [
            widget.color, '#f26430', '#00a878', '#7b61ff', '#f4b942',
            '#2a9d8f', '#e76f51', '#4361ee', '#8f5d5d', '#4d908e',
        ];
        return widget.rows.map((_row, index) => colors[index % colors.length]);
    }

    destroyCharts() {
        for (const chart of this.charts.values()) {
            chart.destroy();
        }
        this.charts.clear();
    }

    renderCharts() {
        this.destroyCharts();
        if (!this.root.el || !window.Chart) {
            return;
        }
        for (const widget of this.state.data?.widgets || []) {
            if (!CHART_TYPES.includes(widget.type)) {
                continue;
            }
            const canvases = this.root.el.querySelectorAll(
                `canvas[data-widget-id="${widget.id}"], canvas[data-designer-widget-id="${widget.id}"]`
            );
            let canvasIndex = 0;
            for (const canvas of canvases) {
                this.charts.set(
                    `${widget.id}-${canvasIndex++}`,
                    this.createChart(canvas, widget, canvas.hasAttribute('data-widget-id'))
                );
            }
        }
        const preview = this.state.preview;
        const previewCanvas = this.root.el.querySelector('canvas[data-bi-preview="true"]');
        if (previewCanvas && preview && CHART_TYPES.includes(preview.type)) {
            this.charts.set('preview', this.createChart(previewCanvas, preview, false));
        }
    }

    createChart(canvas, widget, interactive) {
        widget = { ...APPEARANCE_DEFAULTS, ...widget };
        if (this.isStatisticalChart(widget.type)) {
            return this.createStatisticalChart(canvas, widget, interactive);
        }
        const aging = isAgingPie(widget);
        const agingComparison = isAgingComparison(widget);
        const circular = ['pie', 'doughnut', 'polar_area'].includes(widget.type);
        const horizontal = widget.type === 'horizontal_bar';
        const stacked = !agingComparison && ['stacked', 'percent'].includes(widget.bar_mode) && ['bar', 'horizontal_bar'].includes(widget.type);
        const percent = stacked && widget.bar_mode === 'percent';
        const chartType = {
            horizontal_bar: 'bar', area: 'line', polar_area: 'polarArea',
        }[widget.type] || widget.type;
        const series = widget.datasets || [{ label: widget.name, values: widget.rows.map((row) => row.value) }];
        const totals = percent ? widget.rows.map((row, position) => series.reduce(
            (sum, dataset) => sum + Math.abs(dataset.values[position] || 0), 0
        )) : [];
        const colors = [widget.color, '#f26430', '#00a878', '#7b61ff', '#f4b942', '#2a9d8f', '#e76f51', '#4361ee'];
        const datasets = series.map((dataset, index) => {
            const comparisonSeries = widget.comparison && dataset.side === 'comparison';
            const color = agingComparison ? agingComparisonColor(index)
                : (widget.finance_metric === 'ar_aging_trend' && dataset.color) ? dataset.color
                : comparisonSeries && colors[index % colors.length].toLowerCase() === colors[0].toLowerCase()
                ? colors[2] : colors[index % colors.length];
            return {
                label: dataset.label,
                data: dataset.values.map((value, position) => {
                    const total = totals[position];
                    return percent ? (total ? value * 100 / total : 0) : value;
                }),
                backgroundColor: aging ? agingPieColors(widget) : circular ? this.palette(widget) : `${color}b3`,
                borderColor: circular ? widget.background_color : color,
                borderWidth: widget.line_width,
                borderDash: comparisonSeries ? [6, 4] : widget.line_style === 'dashed' ? [8, 5] : widget.line_style === 'dotted' ? [2, 4] : [],
                tension: ['line', 'area'].includes(widget.type) && widget.smooth_line ? 0.25 : 0,
                fill: widget.type === 'area',
            };
        });
        const axisStyle = { grid: { display: widget.chart_grid, color: widget.grid_color }, ticks: { color: widget.text_color, font: { size: widget.font_size } } };
        const numberFormat = this.visualNumberFormat(widget);
        const valueAxis = { ...axisStyle, beginAtZero: true, stacked, ticks: { ...axisStyle.ticks,
            callback: (value) => percent ? `${value}%` : this.formatValue(value, false, numberFormat),
        }, ...(percent ? { max: 100 } : {}) };
        const categoryAxis = { ...axisStyle, stacked };
        return new window.Chart(canvas, {
            type: chartType,
            ...(aging ? { plugins: [agingPieLabels(widget)] } : {}),
            data: {
                labels: widget.rows.map((row) => row.label),
                datasets,
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: this.state.designerOpen ? false : { duration: 250 },
                color: widget.text_color,
                font: { size: widget.font_size },
                plugins: {
                    legend: { display: !aging && !agingComparison && (widget.comparison || (widget.show_legend !== false && series.length <= 30)), position: 'bottom', labels: { color: widget.text_color, font: { size: widget.font_size } } },
                    tooltip: {
                        callbacks: {
                            label: (context) => aging ? `${agingAmount(widget, context.raw)} · ${agingShare(widget, context.raw)}` : percent
                                ? `${context.dataset.label}: ${context.raw.toFixed(1)}% (${this.formatValue(series[context.datasetIndex].values[context.dataIndex], widget.currency)})`
                                : agingComparison ? `${context.dataset.label}: ${agingAmount(widget, context.raw)} · ${agingShare(widget, context.raw, series[context.datasetIndex].total)}`
                                : `${context.dataset.label}: ${this.formatValue(context.raw, widget.currency, numberFormat)}`
                                    + (numberFormat.number_units !== 'none' ? ` (${this.formatValue(context.raw, widget.currency)})` : ''),
                        },
                    },
                },
                indexAxis: horizontal ? 'y' : 'x',
                scales: widget.type === 'radar' || widget.type === 'polar_area' ? {
                    r: { ...axisStyle, ticks: valueAxis.ticks, angleLines: { display: widget.chart_grid, color: widget.grid_color }, pointLabels: { color: widget.text_color, font: { size: widget.font_size } } },
                } : circular ? {} : {
                    y: horizontal ? categoryAxis : valueAxis,
                    x: horizontal ? valueAxis : categoryAxis,
                },
                onClick: interactive && !widget.payroll_metric ? (_event, elements) => {
                    if (elements.length) {
                        const { index, datasetIndex } = elements[0];
                        if (aging) {
                            const row = widget.rows[index];
                            if (row?.value > 0) { this.openDetail(widget, row); }
                            return;
                        }
                        if (agingComparison) {
                            const dataset = series[datasetIndex];
                            if (dataset.values[index] > 0) {
                                this.openDetail(widget, { domain: dataset.domains[index] }, dataset.cutoff_date);
                            }
                            return;
                        }
                        if (widget.comparison) {
                            const period = widget.rows[index]?.period;
                            if (period) { this.openComparisonDetail(widget, series[datasetIndex]?.side, period); }
                            return;
                        }
                        if (widget.finance_metric === 'ar_aging_trend') {
                            const period = widget.rows[index]?.period;
                            const band = series[datasetIndex]?.band;
                            if (period && band) { this.openDetail(widget, null, period, band); }
                            return;
                        }
                        const row = widget.datasets
                            ? { domain: widget.datasets[datasetIndex].domains[index], label: `${widget.rows[index].label} · ${widget.datasets[datasetIndex].label}` }
                            : widget.rows[index];
                        this.toggleFilter(widget, row);
                    }
                } : undefined,
            },
        });
    }

    statisticalValue(widget, value, extent = value) {
        const units = widget.number_units === 'auto' ? this.unitForValue(extent) : widget.number_units;
        return this.formatValue(value, false, { ...widget, number_units: units });
    }

    createStatisticalChart(canvas, widget, interactive) {
        const stats = widget.statistical;
        const scatter = widget.type === 'scatter';
        const colors = [widget.color, '#d95024', '#008c67', '#754ad0', '#1784a2', '#b57a10',
            '#ba2c70', '#486096', '#426d20', '#8d523e', '#467b6d', '#747982'];
        const datasets = scatter ? stats.groups.map((group, index) => ({
            label: group.label, data: group.points, backgroundColor: `${colors[index]}cc`,
            borderColor: colors[index], pointRadius: 3, pointHoverRadius: 6,
        })) : [{
            label: _t('Frecuencia observada'), type: 'bar', data: stats.bins,
            backgroundColor: `${widget.color}80`, borderColor: widget.color,
            borderWidth: 1, barThickness: 'flex', maxBarThickness: stats.bins.length === 1 ? 80 : undefined,
            barPercentage: 1, categoryPercentage: 1, order: 1,
        }];
        if (!scatter && stats.curve.length) {
            datasets.push({
                label: _t('Ajuste normal'), type: 'line', data: stats.curve,
                borderColor: '#bd4c1e', borderWidth: widget.line_width, pointRadius: 0, pointHoverRadius: 4,
                borderDash: widget.line_style === 'dashed' ? [8, 5] : widget.line_style === 'dotted' ? [2, 4] : [],
            });
        }
        const maxAbs = (axis) => datasets.reduce((maximum, dataset) => dataset.data.reduce(
            (current, point) => Math.max(current, Math.abs(point[axis])), maximum), 0);
        const xExtent = maxAbs('x');
        const yExtent = scatter ? maxAbs('y') : 0;
        const axis = (title, ticks) => ({
            type: 'linear',
            grid: { display: widget.chart_grid, color: widget.grid_color },
            ticks: { color: widget.text_color, ...ticks },
            title: { display: true, text: title, color: widget.text_color },
        });
        const formatX = (value) => this.statisticalValue(widget, value, xExtent);
        const formatY = (value) => this.statisticalValue(widget, value, yExtent);
        const formatFrequency = (value, places) => this.formatValue(value, false, { decimal_places: places });
        return new window.Chart(canvas, {
            type: scatter ? 'scatter' : 'bar',
            data: { datasets },
            options: {
                responsive: true, maintainAspectRatio: false, animation: false,
                font: { size: Math.min(12, widget.font_size) },
                scales: {
                    x: axis(stats.x_label, { callback: formatX, maxTicksLimit: 7 }),
                    y: {
                        ...axis(scatter ? stats.y_label : _t('Frecuencia'), scatter
                            ? { callback: formatY } : { precision: 0 }),
                        beginAtZero: !scatter,
                    },
                },
                plugins: {
                    legend: { display: widget.show_legend !== false && datasets.length > 1, position: 'bottom',
                        labels: { color: widget.text_color } },
                    tooltip: {
                        callbacks: {
                            title: (items) => scatter ? _t('Registro #%s', items[0].raw.record_id) : '',
                            label: ({ raw, dataset }) => {
                                if (scatter) {
                                    return [dataset.label, `${stats.x_label}: ${formatX(raw.x)}`, `${stats.y_label}: ${formatY(raw.y)}`];
                                }
                                return dataset.type === 'bar'
                                    ? `${formatX(raw.lower)} – ${formatX(raw.upper)}: ${formatFrequency(raw.y, 0)}`
                                    : `${_t('Frecuencia esperada')}: ${formatFrequency(raw.y, 2)}`;
                            },
                        },
                    },
                },
                onClick: interactive && scatter ? (_event, elements) => {
                    const point = elements[0];
                    if (point) {
                        const recordId = datasets[point.datasetIndex].data[point.index].record_id;
                        this.openDetail(widget, { domain: [['id', '=', recordId]] });
                    }
                } : undefined,
            },
        });
    }

    async openComparisonDetail(widget, side, period = false) {
        if (this.state.presenting || !['base', 'comparison'].includes(side)) { return; }
        try {
            const action = await this.orm.call('bi.dashboard.widget', 'get_comparison_detail_action',
                [widget.id, side, period, this.filters]);
            await this.action.doAction(action);
        } catch (error) {
            this.notification.add(error.data?.message || _t('No fue posible abrir los registros de esta serie.'), { type: 'danger' });
        }
    }

    async openDetail(widget, row = null, agingCutoff = null, ageBand = null) {
        if (this.isStaticKpi(widget)) { return; }
        if (this.state.presenting) { return; }
        try {
            const filters = agingCutoff ? { ...this.filters, finance_cutoff_date: agingCutoff } : this.filters;
            if (agingCutoff && ageBand) { filters.finance_age_band = ageBand; }
            const action = await this.orm.call(
                'bi.dashboard.widget', 'get_detail_action',
                [widget.id, row?.domain || false, filters]
            );
            await this.action.doAction(action);
        } catch (error) {
            this.notification.add(
                error.data?.message || _t('No fue posible abrir el detalle.'),
                { type: 'danger' }
            );
        }
    }
}

registry.category('actions').add('odone_bi_dashboard.dashboard', BiDashboard);
