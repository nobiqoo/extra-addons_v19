/** @odoo-module **/
import { Component, onWillStart, useRef, useState } from '@odoo/owl';
import { useService } from '@web/core/utils/hooks';
import { Dialog } from '@web/core/dialog/dialog';
import { Dropdown } from '@web/core/dropdown/dropdown';
import { DropdownItem } from '@web/core/dropdown/dropdown_item';
import { ConfirmationDialog } from '@web/core/confirmation_dialog/confirmation_dialog';
import { Many2XAutocomplete } from '@web/views/fields/relational_utils';
import { _t } from '@web/core/l10n/translation';
import { getDataURLFromFile } from '@web/core/utils/urls';
import { BiDashboard, compareBiTableValues, formatBiValue } from './bi_dashboard';
import { BiRelationshipModel } from './relationship_model';

const MAX_IMPORT_BYTES = 5 * 1024 * 1024;
const PA_TONNAGE_COLUMNS = [
    { key: 'mes', label: _t('Mes') },
    { key: 'meta', label: _t('Meta mensual (ton)') },
    { key: 'ejecucion', label: _t('Ejecución mensual (ton)') },
    { key: 'compliance', label: _t('Cumplimiento del mes') },
    { key: 'target', label: _t('Meta acumulada (ton)') },
    { key: 'actual', label: _t('Ejecución acumulada (ton)') },
    { key: 'accumulatedCompliance', label: _t('Cumplimiento acumulado') },
];

function addTonnage(total, amount) {
    return typeof amount === 'number' && Number.isFinite(amount) ? (total ?? 0) + amount : total;
}

function compliance(actual, target) {
    return actual != null && target ? actual / target : null;
}

export class BiEntityPicker extends Component {
    static template = 'odone_bi_dashboard.EntityPicker';
    static components = { Many2XAutocomplete };
    static props = { model: String, label: { type: String, optional: true }, update: Function };
    domain() { return this.props.model === 'res.users' ? [['share', '=', false]] : []; }
    update(records) {
        const record = records?.[0];
        this.props.update(record?.id || false, record?.display_name || record?.name || '');
    }
}

class BiDataToolsWindow extends Dialog {
    static props = { ...Dialog.props, canClose: Function };

    async dismiss() {
        if (await this.props.canClose()) { return super.dismiss(); }
    }
}

export class BiDataToolsDialog extends Component {
    static template = 'odone_bi_dashboard.DataToolsDialog';
    static components = { Dialog: BiDataToolsWindow, BiEntityPicker, BiRelationshipModel };
    static props = {
        dashboardId: Number, initialTab: String, onChanged: Function, close: Function,
        progressSourceId: { type: Number, optional: true },
    };

    setup() {
        this.orm = useService('orm'); this.dialog = useService('dialog');
        this.sequence = 0;
        this.importInput = useRef('importInput');
        this.importPreviews = new Map();
        this.state = useState({ tab: this.props.initialTab, loading: true, busy: false, error: '',
            tables: [], table: null, types: [], page: 0, labels: {}, tableDirty: false, scopeDirty: false, scopes: null,
            relationships: null, relationshipsDirty: false, selectedRelationshipUid: 0, relationshipSourceIds: [],
            fileImport: null, importStatus: '',
            paSort: { key: 'mes', direction: 'ascending' }, paEditOrder: null });
        onWillStart(async () => {
            await this.switchTab(this.state.tab);
            this.state.loading = false;
        });
    }

    async run(callback) {
        if (this.state.busy) { return; }
        this.state.busy = true; this.state.error = '';
        try { await callback(); } catch (error) { this.state.error = error.data?.message || error.message; }
        finally { this.state.busy = false; }
    }
    async loadTables(tableId = false) {
        const data = await this.orm.call('bi.dashboard', 'get_reference_tables', [this.props.dashboardId, tableId]);
        this.assignTables(data);
    }
    assignTables(data) {
        this.state.tables = data.tables; this.state.types = data.types;
        this.state.table = data.table || null; this.state.labels = data.table?.labels || {};
        this.state.page = 0; this.state.tableDirty = false;
        this.state.paSort = { key: 'mes', direction: 'ascending' };
        this.state.paEditOrder = null;
    }
    chooseImportFile() { this.importInput.el?.click(); }
    cancelFileImport() {
        this.state.fileImport = null;
        this.state.error = '';
        this.importData = '';
        this.importPreviews.clear();
    }
    async inspectFile() {
        const draft = this.state.fileImport;
        const sheet = draft.sheet;
        let preview = this.importPreviews.get(sheet);
        if (!preview) {
            preview = await this.orm.call('bi.dashboard', 'inspect_reference_file', [
                this.props.dashboardId, this.importData, draft.filename, sheet,
            ]);
            if (!preview.error) { this.importPreviews.set(preview.sheet, preview); }
        }
        draft.sheets = preview.sheets;
        draft.sheet = preview.sheet;
        if (preview.error) {
            this.state.error = preview.error;
            draft.preview = null;
            return;
        }
        draft.preview = preview;
        if (!draft.nameEdited) { draft.name = preview.name; }
    }
    async loadImportFile(event) {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (!file || this.state.busy) { return; }
        if (!/\.(xlsx|csv)$/i.test(file.name) || !file.size || file.size > MAX_IMPORT_BYTES) {
            this.state.error = 'Selecciona un archivo .xlsx o .csv con contenido y de hasta 5 MB.';
            return;
        }
        this.cancelFileImport();
        this.state.fileImport = { filename: file.name, sheets: [], sheet: false, preview: null, name: '', nameEdited: false };
        await this.run(async () => {
            this.state.importStatus = 'Leyendo archivo…';
            try {
                let dataURL;
                try {
                    dataURL = await getDataURLFromFile(file);
                } catch {
                    throw new Error('No fue posible leer el archivo seleccionado.');
                }
                this.importData = dataURL.split(',')[1];
                await this.inspectFile();
            } finally {
                this.state.importStatus = '';
            }
        });
    }
    async chooseImportSheet(event) {
        const draft = this.state.fileImport;
        if (this.state.busy || !draft.sheets.includes(event.target.value)) { return; }
        draft.sheet = event.target.value;
        draft.preview = null;
        await this.run(async () => {
            this.state.importStatus = 'Leyendo hoja…';
            try { await this.inspectFile(); }
            finally { this.state.importStatus = ''; }
        });
    }
    changeImportName(event) {
        this.state.fileImport.name = event.target.value;
        this.state.fileImport.nameEdited = true;
    }
    importTypeLabel(type) { return this.state.types.find(([key]) => key === type)?.[1] || type; }
    importCell(value) {
        return value === null || value === undefined ? '—' : typeof value === 'boolean' ? value ? 'Sí' : 'No' : String(value);
    }
    async importTable() {
        const draft = this.state.fileImport;
        if (this.state.busy || !draft?.preview || !draft.name.trim()) { return; }
        if (this.state.tableDirty && !await this.confirm('Se descartarán los cambios sin guardar de esta tabla.')) { return; }
        if (this.state.fileImport !== draft) { return; }
        await this.run(async () => {
            this.state.importStatus = 'Importando tabla…';
            try {
                const result = await this.orm.call('bi.dashboard', 'import_reference_file', [
                    this.props.dashboardId, this.importData, draft.filename, draft.sheet, draft.name.trim(),
                ]);
                this.assignTables(result);
                this.cancelFileImport();
                this.invalidateSourceLists();
                await this.props.onChanged();
            } finally {
                this.state.importStatus = '';
            }
        });
    }
    async loadScopes() {
        const data = await this.orm.call('bi.dashboard', 'get_scope_configuration', [this.props.dashboardId]);
        data.rules.forEach((rule) => { rule.uid = ++this.sequence; });
        this.state.scopes = data; this.state.scopeDirty = false;
    }
    assignRelationships(data) {
        const selected = this.selectedRelationship;
        this.state.relationships = {
            sources: data.sources,
            revision: data.revision,
            rules: data.relationships.map((rule) => ({ ...rule, uid: ++this.sequence, leftSearch: '', rightSearch: '' })),
        };
        this.state.selectedRelationshipUid = this.state.relationships.rules.find((rule) =>
            selected && rule.left_source_id === selected.left_source_id && rule.right_source_id === selected.right_source_id
        )?.uid || 0;
        this.state.relationshipsDirty = false;
    }
    async switchTab(tab) {
        this.state.tab = tab;
        this.state.error = '';
        if (tab === 'tables' && !this.state.types.length) {
            await this.run(async () => {
                await this.loadTables();
                const paTable = this.state.tables.find((table) =>
                    table.source_id === this.props.progressSourceId && table.code === 'pa_vinculados_toneladas'
                );
                if (paTable) {
                    await this.loadTables(paTable.id);
                }
            });
        } else if (tab === 'scopes' && !this.state.scopes) {
            await this.run(() => this.loadScopes());
        } else if (tab === 'relationships' && !this.state.relationships) {
            await this.run(async () => {
                const [data, widgets] = await Promise.all([
                    this.orm.call('bi.dashboard', 'get_manual_relationships', [this.props.dashboardId]),
                    this.orm.searchRead('bi.dashboard.widget', [['dashboard_id', '=', this.props.dashboardId]],
                        ['data_source_id', 'comparison_spec']),
                ]);
                this.state.relationshipSourceIds = [...new Set(widgets.flatMap((widget) =>
                    [widget.data_source_id?.[0], widget.comparison_spec?.source_id]).filter(Boolean))];
                this.assignRelationships(data);
            });
        }
    }
    confirm(body) {
        return new Promise((resolve) => this.dialog.add(ConfirmationDialog, {
            body, confirmLabel: 'Continuar', confirm: () => resolve(true), cancel: () => resolve(false), close: () => resolve(false),
        }));
    }
    canClose() {
        return !this.state.busy && (!this.hasChanges || this.confirm('Hay cambios sin guardar. ¿Quieres descartarlos y cerrar?'));
    }
    async close() { if (await this.canClose()) { this.props.close(); } }
    get hasChanges() { return this.state.tableDirty || this.state.scopeDirty || this.state.relationshipsDirty; }
    async chooseTable(event) {
        if (this.state.tableDirty && !await this.confirm('Se descartarán los cambios sin guardar de esta tabla.')) {
            event.target.value = this.state.table?.id || '';
            return;
        }
        await this.run(() => this.loadTables(Number(event.target.value) || false));
    }
    async newTable(preset) {
        if (this.state.tableDirty && !await this.confirm('Se descartarán los cambios sin guardar de esta tabla.')) { return; }
        const base = preset ? 'metas' : 'referencia';
        let code = base, index = 2;
        while (this.state.tables.some((table) => table.code === code)) { code = `${base}_${index++}`; }
        this.state.table = { id: false, name: preset ? 'Metas por asesor' : 'Nueva tabla', code, date_key: preset ? 'mes' : '',
            columns: preset ? [{ key: 'asesor', label: 'Asesor', type: 'user' }, { key: 'mes', label: 'Mes', type: 'date' },
                { key: 'meta', label: 'Meta', type: 'float' }] : [{ key: 'columna_1', label: 'Columna 1', type: 'char' }],
            rows: [{}], revision: false };
        this.state.labels = {}; this.state.page = 0; this.state.tableDirty = true;
    }
    changeTable(key, event) { this.state.table[key] = event.target.value; this.state.tableDirty = true; }
    changeColumn(column, key, event) {
        column[key] = event.target.value;
        if (key === 'type' && column.type !== 'date' && this.state.table.date_key === column.key) { this.state.table.date_key = ''; }
        this.state.tableDirty = true;
    }
    addColumn() {
        if (this.state.table.columns.length >= 20) { return; }
        let index = 1;
        while (this.state.table.columns.some((col) => col.key === `columna_${index}`)) { index++; }
        this.state.table.columns.push({ key: `columna_${index}`, label: `Columna ${index}`, type: 'char' }); this.state.tableDirty = true;
    }
    removeColumn(column) {
        this.state.table.columns = this.state.table.columns.filter((col) => col.key !== column.key);
        this.state.table.rows.forEach((row) => { delete row[column.key]; });
        if (this.state.table.date_key === column.key) { this.state.table.date_key = ''; }
        this.state.tableDirty = true;
    }
    addRow() {
        if (this.state.table.rows.length >= 2000) { return; }
        this.state.table.rows.push({}); this.state.page = Math.floor((this.state.table.rows.length - 1) / 25); this.state.tableDirty = true;
    }
    removeRow(index) {
        this.state.table.rows.splice(index, 1);
        this.state.page = Math.min(this.state.page, this.pages - 1);
        this.state.tableDirty = true;
        this.state.paEditOrder = null;
    }
    get pages() { return Math.max(1, Math.ceil((this.state.table?.rows.length || 0) / 25)); }
    get visibleRows() { return (this.state.table?.rows || []).slice(this.state.page * 25, this.state.page * 25 + 25); }
    get isPaTonnageTable() { return this.state.table?.code === 'pa_vinculados_toneladas'; }
    get paTonnageColumns() { return PA_TONNAGE_COLUMNS; }
    paSortDirection(key) { return this.state.paSort.key === key ? this.state.paSort.direction : undefined; }
    sortPaColumn(key) {
        const direction = this.paSortDirection(key) === 'ascending' ? 'descending' : 'ascending';
        this.state.paSort = { key, direction };
        this.state.paEditOrder = null;
        this.state.page = 0;
    }
    beginPaCellEdit(event) {
        if (event.target.tagName === 'INPUT' && !this.state.paEditOrder) {
            this.state.paEditOrder = this.paTonnageSummary.rows.map((entry) => entry.index);
        }
    }
    endPaCellEdit(event) {
        if (this.state.paEditOrder && !event.currentTarget.contains(event.relatedTarget)) {
            this.state.paEditOrder = null;
        }
    }
    get paTonnageSummary() {
        const entries = this.state.table.rows.map((row, index) => ({ row, index }));
        entries.sort((a, b) => compareBiTableValues(a.row.mes, b.row.mes, 'ascending'));

        let target = null;
        let actual = null;
        let targetThroughLastActual = null;
        const rows = entries.map(({ row, index }) => {
            const hasActual = row.ejecucion != null;
            if (row.mes) {
                target = addTonnage(target, row.meta);
                actual = addTonnage(actual, row.ejecucion);
                if (hasActual) {
                    targetThroughLastActual = target;
                }
            }
            return {
                row,
                index,
                compliance: row.mes ? compliance(row.ejecucion, row.meta) : null,
                target: row.mes ? target : null,
                actual: row.mes && hasActual ? actual : null,
                accumulatedCompliance: row.mes && hasActual ? compliance(actual, target) : null,
            };
        });
        // Keep the calculation in month order even when the visible rows are sorted by another column.
        const { key, direction } = this.state.paSort;
        rows.sort((a, b) => compareBiTableValues(a.row[key] ?? a[key], b.row[key] ?? b[key], direction));
        const start = this.state.page * 25;
        let visibleRows = rows.slice(start, start + 25);
        if (this.state.paEditOrder) {
            const byIndex = new Map(rows.map((entry) => [entry.index, entry]));
            visibleRows = this.state.paEditOrder.map((index) => byIndex.get(index)).filter(Boolean);
        }
        return {
            rows: visibleRows,
            total: {
                target,
                actual,
                compliance: compliance(actual, target),
                targetThroughLastActual,
                accumulatedCompliance: compliance(actual, targetThroughLastActual),
            },
        };
    }
    paValue(value, percent = false) {
        return formatBiValue(value, false, { decimal_places: 2, value_unit: percent ? 'ratio_percent' : 'none' });
    }
    changePaMonth(row, event) {
        const input = event.target;
        const month = input.value;
        if (month && !/^\d{4}-(0[1-9]|1[0-2])$/.test(month)) {
            input.setCustomValidity('Usa el formato AAAA-MM.');
            input.reportValidity();
            return;
        }
        input.setCustomValidity('');
        row.mes = month ? `${month}-01` : null;
        this.state.tableDirty = true;
    }
    get numericColumn() { return this.state.table?.columns.find((column) => ['float', 'integer'].includes(column.type)); }
    relation(type) { return { user: 'res.users', partner: 'res.partner' }[type] || ''; }
    entityLabel(type, value) { return value ? this.state.labels[`${this.relation(type)}:${value}`] || `#${value}` : ''; }
    setEntity(row, column, id, name) {
        row[column.key] = id || null; if (id) { this.state.labels[`${this.relation(column.type)}:${id}`] = name; } this.state.tableDirty = true;
    }
    changeCell(row, column, event) {
        const input = event.target;
        row[column.key] = column.type === 'boolean' ? input.checked : input.value === '' ? null
            : ['float', 'integer'].includes(column.type) ? Number(input.value) : input.value;
        this.state.tableDirty = true;
    }
    async saveTable() {
        await this.run(async () => {
            const table = this.state.table;
            const values = Object.fromEntries(['name', 'code', 'columns', 'date_key', 'rows'].map((key) => [key, table[key]]));
            const result = await this.orm.call('bi.dashboard', 'save_reference_table', [this.props.dashboardId, values, table.id, table.revision]);
            this.state.table = result.table; this.state.tables = result.tables; this.state.labels = result.table.labels;
            this.state.tableDirty = false;
            this.invalidateSourceLists();
            await this.props.onChanged();
        });
    }
    async deleteTable() {
        if (!await this.confirm('Se eliminará la tabla manual y sus filas. Los visuales que la usen deben quitarse primero.')) { return; }
        await this.run(async () => {
            const result = await this.orm.call('bi.dashboard', 'delete_reference_table', [this.props.dashboardId, this.state.table.id]);
            this.state.table = null; this.state.tables = result.tables; this.state.tableDirty = false;
            this.invalidateSourceLists();
            await this.props.onChanged();
        });
    }
    invalidateSourceLists() {
        if (!this.state.scopeDirty) { this.state.scopes = null; }
        if (!this.state.relationshipsDirty) { this.state.relationships = null; }
    }
    get relationshipSources() { return this.state.relationships?.sources || []; }
    get selectedRelationship() {
        return this.state.relationships?.rules.find((rule) => rule.uid === this.state.selectedRelationshipUid);
    }
    selectRelationship(uid) { this.state.selectedRelationshipUid = uid; }
    relationshipName(rule) {
        const left = this.relationshipSources.find((source) => source.id === rule.left_source_id);
        const right = this.relationshipSources.find((source) => source.id === rule.right_source_id);
        if (!left || !right) { return _t('Relación nueva'); }
        const arrow = { left_to_right: '→', right_to_left: '←', both: '↔' }[rule.direction];
        return `${left.name} ${arrow} ${right.name}`;
    }
    relationshipField(rule, side) {
        const source = this.relationshipSources.find((item) => item.id === rule[side + '_source_id']);
        return source?.fields.find((field) => field.id === rule[side + '_field_id']);
    }
    compatibleSources(rule) {
        const left = this.relationshipField(rule, 'left');
        return left ? this.relationshipSources.filter((source) => source.id !== rule.left_source_id &&
            source.fields.some((field) => field.key === left.key)) : [];
    }
    get canAddRelationship() {
        const seenKeys = new Set();
        for (const source of this.relationshipSources) {
            const keys = new Set(source.fields.map((field) => field.key));
            if ([...keys].some((key) => seenKeys.has(key))) { return true; }
            for (const key of keys) { seenKeys.add(key); }
        }
        return false;
    }
    relationshipFields(rule, side) {
        const source = this.relationshipSources.find((item) => item.id === rule[side + '_source_id']);
        const left = this.relationshipField(rule, 'left');
        const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
        const query = normalize(rule[side + 'Search'].trim());
        return (source?.fields || []).filter((field) => (side === 'left' || field.key === left?.key) &&
            (field.id === rule[side + '_field_id'] || !query || normalize(field.label + ' ' + field.path).includes(query)));
    }
    addRelationship() {
        const uid = ++this.sequence;
        this.state.relationships.rules.push({
            uid, id: false, left_source_id: 0, left_field_id: 0,
            right_source_id: 0, right_field_id: 0, direction: 'left_to_right', leftSearch: '', rightSearch: '',
        });
        this.selectRelationship(uid);
        this.state.relationshipsDirty = true;
    }
    removeRelationship(rule) {
        this.state.relationships.rules = this.state.relationships.rules.filter((item) => item.uid !== rule.uid);
        this.selectRelationship(0);
        this.state.relationshipsDirty = true;
    }
    changeRelationship(rule, key, event) {
        rule[key] = key === 'direction' ? event.target.value : Number(event.target.value);
        if (key === 'left_source_id' || key === 'right_source_id') {
            const side = key === 'left_source_id' ? 'left' : 'right';
            rule[side + '_field_id'] = 0;
            rule[side + 'Search'] = '';
        }
        if (key === 'left_source_id' || key === 'left_field_id') {
            const compatible = this.compatibleSources(rule).some((source) => source.id === rule.right_source_id);
            if (!compatible) {
                rule.right_source_id = 0;
                rule.rightSearch = '';
            }
            if (!compatible || this.relationshipField(rule, 'left')?.key !== this.relationshipField(rule, 'right')?.key) {
                rule.right_field_id = 0;
            }
        }
        this.state.relationshipsDirty = true;
    }
    get canSaveRelationships() {
        return this.state.relationships?.rules.every((rule) => {
            const left = this.relationshipField(rule, 'left');
            const right = this.relationshipField(rule, 'right');
            return left && right && left.key === right.key && rule.left_source_id !== rule.right_source_id;
        });
    }
    async saveRelationships() {
        if (!this.canSaveRelationships) { return; }
        await this.run(async () => {
            const relationships = this.state.relationships.rules.map((rule) => ({
                id: rule.id, left_source_id: rule.left_source_id, left_field_id: rule.left_field_id,
                right_source_id: rule.right_source_id, right_field_id: rule.right_field_id, direction: rule.direction,
            }));
            this.assignRelationships(await this.orm.call('bi.dashboard', 'save_manual_relationships',
                [this.props.dashboardId, relationships, this.state.relationships.revision]));
            await this.props.onChanged();
        });
    }
    scopeFields(rule) { return this.state.scopes?.sources.find((source) => source.id === rule.source_id)?.fields || []; }
    scopeField(rule) { return this.scopeFields(rule).find((field) => field.id === rule.field_id); }
    addRule() {
        const source = this.state.scopes.sources.find((source) => source.used) || this.state.scopes.sources[0];
        const rule = { uid: ++this.sequence, source_id: source?.id || 0, field_id: 0, user_id: false, user_name: '', mode: 'current_user', value: null, value_name: '' };
        this.selectRuleField(rule); this.state.scopes.rules.push(rule); this.state.scopeDirty = true;
    }
    selectRuleField(rule) {
        const fields = this.scopeFields(rule);
        rule.field_id = (fields.find((field) => field.comodel === 'res.users') || fields[0])?.id || 0;
        rule.mode = this.scopeField(rule)?.comodel === 'res.users' ? 'current_user' : 'fixed'; rule.value = null; rule.value_name = '';
    }
    changeRuleSource(rule, event) { rule.source_id = Number(event.target.value); this.selectRuleField(rule); this.state.scopeDirty = true; }
    changeRuleField(rule, event) {
        rule.field_id = Number(event.target.value); rule.value = null; rule.value_name = '';
        rule.mode = this.scopeField(rule)?.comodel === 'res.users' ? 'current_user' : 'fixed'; this.state.scopeDirty = true;
    }
    changeRuleMode(rule, event) { rule.mode = event.target.value; this.state.scopeDirty = true; }
    setRuleUser(rule, id, name) { rule.user_id = id || false; rule.user_name = name; this.state.scopeDirty = true; }
    setRuleEntity(rule, id, name) { rule.value = id || null; rule.value_name = name; this.state.scopeDirty = true; }
    changeRuleValue(rule, event) {
        const kind = this.scopeField(rule)?.type;
        rule.value = kind === 'boolean' ? event.target.checked : ['float', 'integer', 'monetary'].includes(kind) ? Number(event.target.value) : event.target.value;
        this.state.scopeDirty = true;
    }
    removeRule(rule) { this.state.scopes.rules = this.state.scopes.rules.filter((item) => item.uid !== rule.uid); this.state.scopeDirty = true; }
    autoRules() {
        for (const source of this.state.scopes.sources.filter((source) => source.used)) {
            if (this.state.scopes.rules.some((rule) => rule.source_id === source.id && !rule.user_id)) { continue; }
            const field = source.fields.find((field) => field.comodel === 'res.users' && ['user_id', 'invoice_user_id', 'values.asesor'].includes(field.path))
                || source.fields.find((field) => field.comodel === 'res.users');
            if (field) { this.state.scopes.rules.push({ uid: ++this.sequence, source_id: source.id, field_id: field.id, user_id: false, user_name: '', mode: 'current_user', value: null, value_name: '' }); }
        }
        this.state.scopes.enabled = true; this.state.scopeDirty = true;
    }
    get uncoveredSources() {
        return this.state.scopes?.sources.filter((source) => source.used && !this.state.scopes.rules.some((rule) => rule.source_id === source.id && !rule.user_id)) || [];
    }
    async saveScopes() {
        await this.run(async () => {
            const scopes = this.state.scopes;
            const rules = scopes.rules.map((rule) => ({ source_id: rule.source_id, field_id: rule.field_id,
                user_id: rule.user_id, mode: rule.mode, value: rule.value }));
            const result = await this.orm.call('bi.dashboard', 'save_scope_configuration', [this.props.dashboardId, scopes.enabled, scopes.published, rules]);
            result.rules.forEach((rule) => { rule.uid = ++this.sequence; }); this.state.scopes = result; this.state.scopeDirty = false;
            await this.props.onChanged();
        });
    }
}

export class BiDataTools extends Component {
    static template = 'odone_bi_dashboard.DataTools';
    static components = { Dropdown, DropdownItem };
    static props = {
        dashboardId: Number, onChanged: Function, onPages: Function, progressSourceId: { type: Number, optional: true },
    };
    setup() { this.dialog = useService('dialog'); }
    open(tab) {
        this.dialog.add(BiDataToolsDialog, {
            dashboardId: this.props.dashboardId, initialTab: tab, onChanged: this.props.onChanged,
            progressSourceId: this.props.progressSourceId,
        });
    }
}
BiDashboard.components = { ...BiDashboard.components, BiDataTools };
