/** @odoo-module **/
import { Component, onMounted, onWillStart, onWillUnmount, useState } from '@odoo/owl';
import { Dialog } from '@web/core/dialog/dialog';
import { _t } from '@web/core/l10n/translation';
import { useService } from '@web/core/utils/hooks';
import { patch } from '@web/core/utils/patch';
import { BiDashboard } from './bi_dashboard';
import './page_controls';

const emptyFilter = () => ({ connector: '&', conditions: [] });
const clone = (value) => JSON.parse(JSON.stringify(value));

export class BiVisualFilterDialog extends Component {
    static template = 'odone_bi_dashboard.VisualFilterDialog';
    static components = { Dialog };
    static props = {
        widget: Object, filters: Object, canSave: Boolean, onApply: Function, close: Function,
        fieldPath: { type: String, optional: true },
        tableQuery: { type: Boolean, optional: true },
        getFields: { type: Function, optional: true },
        getChoices: { type: Function, optional: true },
    };
    setup() {
        this.orm = useService('orm');
        this.sequence = 0; this.searchRequest = 0;
        const spec = clone(this.props.widget.visual_filter || emptyFilter());
        this.state = useState({ connector: spec.connector, conditions: spec.conditions.map((condition) => ({ ...condition, uid: ++this.sequence })),
            fields: [], definitions: {}, query: '', busy: false, loading: false, save: false, error: '' });
        onWillStart(async () => {
            await this.searchFields();
            for (const condition of this.state.conditions) {
                if (this.isRelation(condition)) { await this.loadChoices(condition); }
            }
            if (this.props.fieldPath) { this.add(this.props.fieldPath); }
        });
        this.choiceTimers = new Map();
        onWillUnmount(() => { clearTimeout(this.searchTimer); this.choiceTimers.forEach(clearTimeout); this.searchRequest++; this.closed = true; });
    }
    async searchFields() {
        const request = ++this.searchRequest;
        this.state.loading = true;
        try {
            const paths = this.state.conditions.map((condition) => condition.field);
            if (this.props.fieldPath) { paths.push(this.props.fieldPath); }
            const fields = await (this.props.getFields
                ? this.props.getFields(this.state.query, paths)
                : this.orm.call('bi.dashboard.widget', 'get_visual_filter_fields', [this.props.widget.id, this.state.query, paths]));
            if (request !== this.searchRequest) { return; }
            this.state.fields = fields;
            fields.forEach((field) => { this.state.definitions[field.path] = field; });
        } catch (error) { if (request === this.searchRequest) { this.state.error = error.data?.message || error.message; } }
        finally { if (request === this.searchRequest) { this.state.loading = false; } }
    }
    search(event) {
        this.state.query = event.target.value;
        clearTimeout(this.searchTimer); this.searchTimer = setTimeout(() => this.searchFields(), 250);
    }
    fieldsFor(condition) {
        return this.state.fields.some((field) => field.path === condition.field) || !this.definition(condition)
            ? this.state.fields : [this.definition(condition), ...this.state.fields];
    }
    definition(condition) { return this.state.definitions[condition.field]; }
    isRelation(condition) { return Boolean(this.definition(condition)?.relation); }
    add(path = '') {
        if (this.state.conditions.length >= 20) { return; }
        const condition = { uid: ++this.sequence, field: '', operator: '=', value: '', label: '' };
        this.state.conditions.push(condition);
        this.chooseField(condition, path || this.state.fields[0]?.path || '');
    }
    chooseField(condition, path) {
        condition.field = path; condition.operator = '='; condition.label = '';
        const field = this.definition(condition);
        condition.value = field?.type === 'boolean' ? true : field?.type === 'selection' ? field.selection[0]?.[0] || '' : '';
        if (this.isRelation(condition)) { this.loadChoices(condition); }
    }
    remove(condition) { this.state.conditions = this.state.conditions.filter((item) => item.uid !== condition.uid); }
    operators(condition) {
        const type = this.definition(condition)?.type;
        if (['one2many', 'many2many'].includes(type)) { return [['=', _t('Incluye')], ['!=', _t('No incluye')]]; }
        const items = [['=', 'Es igual a'], ['!=', 'Es distinto de']];
        if (['char', 'text'].includes(type)) { items.push(['ilike', 'Contiene'], ['not ilike', 'No contiene']); }
        if (['integer', 'float', 'monetary', 'date', 'datetime'].includes(type)) {
            items.push(['>', 'Mayor que'], ['>=', 'Mayor o igual'], ['<', 'Menor que'], ['<=', 'Menor o igual']);
        }
        return items;
    }
    inputType(condition) {
        const type = this.definition(condition)?.type;
        return type === 'date' ? 'date' : type === 'datetime' ? 'datetime-local' : ['integer', 'float', 'monetary'].includes(type) ? 'number' : 'text';
    }
    inputValue(condition) {
        if (this.definition(condition)?.type === 'datetime' && condition.value) {
            const date = new Date(condition.value.replace(' ', 'T') + 'Z');
            return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        }
        return condition.value;
    }
    changeValue(condition, event) {
        const type = this.definition(condition)?.type, value = event.target.value;
        condition.value = type === 'boolean' ? value === 'true' : ['integer', 'float', 'monetary'].includes(type)
            ? value === '' ? '' : Number(value) : type === 'datetime' && value ? new Date(value).toISOString().slice(0, 19).replace('T', ' ') : value;
    }
    async loadChoices(condition, more = false) {
        const path = condition.field, request = (condition.choiceRequest || 0) + 1;
        condition.choiceRequest = request; condition.choicesLoading = true;
        try {
            const query = condition.choiceQuery || '';
            const offset = more ? condition.choiceOffset || 0 : 0;
            const data = await (this.props.getChoices
                ? this.props.getChoices(path, query, offset)
                : this.orm.call('bi.dashboard.widget', 'get_visual_filter_choices', [this.props.widget.id,
                    path, this.props.filters, query, offset]));
            if (this.closed || condition.field !== path || condition.choiceRequest !== request) { return; }
            condition.choices = more ? [...(condition.choices || []), ...data.rows] : data.rows;
            condition.choiceMore = data.has_more; condition.choiceOffset = data.next_offset;
        } catch (error) { if (!this.closed) { this.state.error = error.data?.message || error.message; } }
        finally { if (!this.closed && condition.choiceRequest === request) { condition.choicesLoading = false; } }
    }
    searchChoices(condition, event) {
        condition.choiceQuery = event.target.value;
        clearTimeout(this.choiceTimers.get(condition.uid));
        this.choiceTimers.set(condition.uid, setTimeout(() => this.loadChoices(condition), 250));
    }
    chooseRelation(condition, event) {
        const value = event.target.value;
        condition.value = value === '' ? '' : value === 'false' ? false : Number(value);
        condition.label = condition.choices?.find((choice) => choice.value === condition.value)?.label || '';
    }
    relationChoices(condition) {
        const choices = condition.choices || [];
        return condition.value !== '' && condition.value !== undefined && condition.label && !choices.some((choice) => choice.value === condition.value)
            ? [{ value: condition.value, label: condition.label }, ...choices] : choices;
    }
    async apply(clear = false) {
        if (this.state.busy) { return; }
        this.state.busy = true; this.state.error = '';
        try {
            const conditions = clear ? [] : this.state.conditions.map(({ field, operator, value, label }) => ({ field, operator, value, label: label || '' }));
            if (conditions.some((condition) => !condition.field || condition.value === '')) { throw new Error('Complete los campos y valores del filtro.'); }
            await this.props.onApply({ connector: this.state.connector, conditions }, this.state.save);
            this.props.close();
        } catch (error) { this.state.error = error.data?.message || error.message; }
        finally { this.state.busy = false; }
    }
}

patch(BiDashboard.prototype, {
    setup() {
        super.setup();
        this.visualFilterDialog = useService('dialog');
        this.phoneMedia = window.matchMedia('(max-width: 767px), (max-width: 1024px) and (pointer: coarse)');
        Object.assign(this.state, { visualFilters: {}, smallScreen: this.phoneMedia.matches, phoneCards: true, phoneOptions: false });
        this.phoneResize = () => { this.state.smallScreen = this.phoneMedia.matches; this.updateCanvasScale(); };
        onMounted(() => this.phoneMedia.addEventListener('change', this.phoneResize));
        onWillUnmount(() => this.phoneMedia.removeEventListener('change', this.phoneResize));
    },
    get filters() { return { ...super.filters, visual_filters: this.state.visualFilters }; },
    get phoneReading() { return this.state.smallScreen && this.state.phoneCards && !this.state.designerOpen; },
    get viewerWidgets() {
        const widgets = this.state.data?.widgets || [];
        return this.phoneReading ? [...widgets].sort((a, b) => (a.layout?.y || 0) - (b.layout?.y || 0) || (a.layout?.x || 0) - (b.layout?.x || 0)) : widgets;
    },
    get canvasStageStyle() { return this.phoneReading ? 'width:100%;height:auto' : super.canvasStageStyle; },
    get canvasStyle() {
        return this.phoneReading ? `width:100%;height:auto;transform:none;background-color:${this.activePage?.background_color || '#f9fafc'}` : super.canvasStyle;
    },
    widgetStyle(widget) {
        if (!this.phoneReading) { return super.widgetStyle(widget); }
        const height = widget.type === 'kpi' ? 170 : ['financial_statement', 'measure_matrix'].includes(widget.type) ? 780 : widget.type === 'table' ? 440 : widget.type === 'button' ? 104
            : widget.type === 'divider' ? 64 : widget.type === 'text' ? Math.max(120, Math.min(400, widget.layout?.height || 180)) : 340;
        return `position:relative;left:auto;top:auto;width:100%;height:${height}px;${this.appearanceStyle(widget)}`;
    },
    tableStyle(widget) {
        const style = super.tableStyle(widget);
        return this.phoneReading ? `${style};min-width:${Math.max(280, (widget.columns?.length || 1) * 120)}px;--bi-table-font-size:${Math.max(12, widget.table_font_size || 12)}px` : style;
    },
    createChart(canvas, widget, interactive) {
        return super.createChart(canvas, this.phoneReading ? { ...widget, font_size: Math.max(12, widget.font_size || 14) } : widget, interactive);
    },
    updateCanvasScale() {
        if (this.phoneReading) { this.state.canvasScale = 1; return; }
        return super.updateCanvasScale();
    },
    togglePhoneLayout() { this.state.phoneCards = !this.state.phoneCards; this.updateCanvasScale(); },
    startPresentation() {
        const filters = clone(this.state.visualFilters);
        const result = super.startPresentation();
        if (this.presentationBefore && !this.presentationBefore.visualFilters) { this.presentationBefore.visualFilters = filters; }
        return result;
    },
    exitPresentation() {
        if (this.state.presenting && this.presentationBefore?.visualFilters) { this.state.visualFilters = this.presentationBefore.visualFilters; }
        return super.exitPresentation();
    },
    async openVisualFilter(widget, fieldPath = '') {
        this.visualFilterDialog.add(BiVisualFilterDialog, {
            widget, fieldPath, filters: clone(this.filters), canSave: !!this.state.data.can_edit && !this.pageLocked,
            onApply: async (spec, save) => {
                // Validate first. A rejected filter must not replace the visible data.
                await this.orm.call('bi.dashboard.widget', 'validate_visual_filter', [widget.id, spec]);
                if (save) { await this.orm.call('bi.dashboard.widget', 'save_visual_filter', [widget.id, spec]); }
                this.state.visualFilters[String(widget.id)] = spec;
                this.state.tablePages = {};
                await this.load(false);
            },
        });
    },
    openTableQueryFilter() {
        const { dashboardId, selectedSourceId, widgetForm } = this.state;
        if (!selectedSourceId) { return; }
        const filters = clone(this.filters);
        this.visualFilterDialog.add(BiVisualFilterDialog, {
            widget: { name: widgetForm.name, visual_filter: widgetForm.tableQueryFilter },
            filters, canSave: false, tableQuery: true,
            getFields: (search, paths) => this.orm.call('bi.dashboard', 'get_table_query_fields',
                [dashboardId, selectedSourceId, search, paths]),
            getChoices: (path, search, offset) => this.orm.call('bi.dashboard', 'get_table_query_choices',
                [dashboardId, selectedSourceId, path, filters, search, offset]),
            onApply: (filter) => {
                if (this.state.widgetForm !== widgetForm || this.state.selectedSourceId !== selectedSourceId) { return; }
                widgetForm.tableQueryFilter = filter.conditions.length ? filter : false;
                this.schedulePreview();
            },
        });
    },
    async clearVisualFilter(widget) {
        this.state.visualFilters[String(widget.id)] = emptyFilter();
        await this.load(false);
    },
    async removeSourceFilter(widgetId) {
        this.state.sourceFilters = this.state.sourceFilters.filter((filter) => filter.widget_id !== widgetId);
        await this.load(false);
    },
    rowFilter(widget, row) { return { ...row, domain: row.filter_domain || row.domain }; },
    async selectTableRow(widget, row) { return this.toggleFilter(widget, this.rowFilter(widget, row)); },
    tableRowKeydown(event, widget, row) {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); this.selectTableRow(widget, row); }
    },
    async changeDashboard(event) {
        this.state.visualFilters = {}; this.state.tablePages = {};
        return super.changeDashboard(event);
    },
});
