/** @odoo-module **/
import { Component, onMounted, onWillStart, onWillUnmount, useState } from '@odoo/owl';
import { Dialog } from '@web/core/dialog/dialog';
import { useService } from '@web/core/utils/hooks';
import { patch } from '@web/core/utils/patch';
import { BiDashboard } from './bi_dashboard';
import { BiEntityPicker } from './data_tools';

export class BiPageSettingsDialog extends Component {
    static template = 'odone_bi_dashboard.PageSettingsDialog';
    static components = { Dialog, BiEntityPicker };
    static props = { dashboardId: Number, pageId: Number, onChanged: Function, close: Function };
    setup() {
        this.orm = useService('orm');
        this.state = useState({ pages: [], form: null, originalLocked: false, busy: false, error: '', dirty: false, pickerKey: 0 });
        onWillStart(() => this.load());
    }
    async load() {
        this.state.busy = true;
        try {
            const data = await this.orm.call('bi.dashboard', 'get_page_configuration', [this.props.dashboardId]);
            this.state.pages = data.pages;
            this.select(data.pages.find((page) => page.id === this.props.pageId) || data.pages[0]);
        } catch (error) { this.state.error = error.data?.message || error.message; }
        finally { this.state.busy = false; }
    }
    select(page) {
        this.state.form = page ? { ...page, users: page.users.map((user) => ({ ...user })) } : null;
        this.state.originalLocked = !!page?.is_locked; this.state.dirty = false; this.state.error = '';
    }
    changePage(event) {
        if (this.state.dirty && !window.confirm('¿Descartar los cambios sin guardar de esta hoja?')) { event.target.value = this.state.form.id; return; }
        this.select(this.state.pages.find((page) => page.id === Number(event.target.value)));
    }
    changeVisibility(event) { this.state.form.visibility = event.target.value; this.state.dirty = true; }
    changeLock(event) { this.state.form.is_locked = event.target.checked; this.state.dirty = true; }
    addUser(id, name) {
        if (id && !this.state.form.users.some((user) => user.id === id)) { this.state.form.users.push({ id, name }); this.state.dirty = true; }
        this.state.pickerKey++;
    }
    removeUser(user) { this.state.form.users = this.state.form.users.filter((item) => item.id !== user.id); this.state.dirty = true; }
    get locked() { return this.state.originalLocked && this.state.form?.is_locked; }
    async save() {
        if (this.state.busy || !this.state.form) { return; }
        this.state.busy = true; this.state.error = '';
        try {
            const page = this.state.form;
            const data = await this.orm.call('bi.dashboard', 'save_page_configuration', [this.props.dashboardId, page.id,
                page.visibility, page.users.map((user) => user.id), page.is_locked]);
            this.state.pages = data.pages; this.select(data.pages.find((item) => item.id === page.id));
            await this.props.onChanged(data.pages);
        } catch (error) { this.state.error = error.data?.message || error.message; }
        finally { this.state.busy = false; }
    }
}

patch(BiDashboard.prototype, {
    setup() {
        super.setup();
        this.pageSettingsDialog = useService('dialog');
        Object.assign(this.state, { presenting: false, presentationPlaying: false, presentationDelay: 15 });
        this.presentationKeydown = (event) => this.handlePresentationKey(event);
        this.presentationFullscreen = () => {
            if (this.state.presenting && this.presentationHadFullscreen && document.fullscreenElement !== this.root.el) {
                this.exitPresentation();
            }
        };
        onMounted(() => {
            document.addEventListener('keydown', this.presentationKeydown);
            document.addEventListener('fullscreenchange', this.presentationFullscreen);
        });
        onWillUnmount(() => {
            this.stopPresentationRotation();
            document.removeEventListener('keydown', this.presentationKeydown);
            document.removeEventListener('fullscreenchange', this.presentationFullscreen);
            if (document.fullscreenElement === this.root.el) { document.exitFullscreen().catch(() => {}); }
        });
    },
    openPageSettings() {
        this.pageSettingsDialog.add(BiPageSettingsDialog, {
            dashboardId: this.state.dashboardId,
            pageId: this.state.pageId || 0,
            onChanged: (pages) => this.refreshAfterPageSettings(pages),
        });
    },
    get presentationPages() { return this.availablePages.filter((page) => page.viewer_visible !== false); },
    get presentationIndex() { return Math.max(0, this.presentationPages.findIndex((page) => page.id === this.state.pageId)); },
    get canvasHeight() {
        if (this.state.presenting) {
            return Math.max(160, ...(this.state.data?.widgets || []).map((widget) => (widget.layout?.y || 0) + (widget.layout?.height || 300) + 24));
        }
        return super.canvasHeight;
    },
    updateCanvasScale() {
        if (!this.state.presenting) { return super.updateCanvasScale(); }
        const viewport = this.reportViewport.el;
        if (!viewport) { return; }
        const scale = Math.max(0.01, Math.min(2, (viewport.clientWidth - 32) / 1200, (viewport.clientHeight - 32) / this.canvasHeight));
        if (Math.abs(scale - this.state.canvasScale) > 0.001) { this.state.canvasScale = scale; }
    },
    async refreshAfterPageSettings(pages) {
        const available = pages.filter((page) => this.state.designerOpen || page.visibility !== 'hidden');
        if (!available.some((page) => page.id === this.state.pageId)) { this.state.pageId = available[0]?.id || 0; }
        this.state.sourceFilters = []; this.newWidget();
        await this.load(false);
        if (this.state.designerOpen) { await this.loadDesigner(); }
    },
    async startPresentation() {
        if (this.state.presenting || !this.presentationPages.length) { return; }
        this.presentationBefore = { designerOpen: this.state.designerOpen, pageId: this.state.pageId, zoom: this.state.canvasZoom,
            sourceFilters: JSON.parse(JSON.stringify(this.state.sourceFilters)), mapLevels: { ...this.state.mapLevels } };
        const pages = this.presentationPages;
        this.state.presenting = true; this.state.designerOpen = false; this.state.canvasZoom = 'fit';
        this.presentationHadFullscreen = false;
        this.stopPointerInteraction();
        if (!pages.some((page) => page.id === this.state.pageId)) { this.state.pageId = pages[0].id; this.state.sourceFilters = []; }
        // Request while still in the click gesture. CSS provides the same view when the browser denies fullscreen.
        if (this.root.el.requestFullscreen) {
            this.root.el.requestFullscreen().then(() => {
                if (this.state.presenting) { this.presentationHadFullscreen = true; }
            }).catch(() => {});
        }
        this.root.el.focus({ preventScroll: true });
        await this.load(false);
    },
    async exitPresentation() {
        if (!this.state.presenting) { return; }
        this.stopPresentationRotation();
        this.state.presenting = false;
        const before = this.presentationBefore || {};
        this.state.designerOpen = !!before.designerOpen; this.state.canvasZoom = before.zoom || 'fit';
        this.state.pageId = before.pageId || 0; this.state.sourceFilters = before.sourceFilters || [];
        this.state.mapLevels = before.mapLevels || {}; this.presentationBefore = null;
        this.presentationHadFullscreen = false;
        if (document.fullscreenElement === this.root.el) { await document.exitFullscreen().catch(() => {}); }
        await this.load(false);
        if (this.state.designerOpen) { await this.loadDesigner(); }
    },
    async presentationStep(direction) {
        const pages = this.presentationPages;
        if (!pages.length || this.state.loading) { return; }
        const index = (this.presentationIndex + direction + pages.length) % pages.length;
        await this.changePage(pages[index].id);
    },
    async selectPresentationPage(event) { await this.changePage(Number(event.target.value)); },
    stopPresentationRotation() {
        clearInterval(this.presentationTimer); this.presentationTimer = null; this.state.presentationPlaying = false;
    },
    togglePresentationRotation() {
        if (this.state.presentationPlaying) { this.stopPresentationRotation(); return; }
        if (this.presentationPages.length < 2) { return; }
        this.state.presentationPlaying = true;
        this.presentationTimer = setInterval(() => {
            if (this.state.presenting && !document.hidden && !this.state.loading) { this.presentationStep(1); }
        }, Number(this.state.presentationDelay) * 1000);
    },
    changePresentationDelay(event) {
        const playing = this.state.presentationPlaying;
        this.stopPresentationRotation(); this.state.presentationDelay = Number(event.target.value);
        if (playing) { this.togglePresentationRotation(); }
    },
    handlePresentationKey(event) {
        if (!this.state.presenting || event.ctrlKey || event.metaKey || event.altKey) { return; }
        const target = event.target instanceof Element ? event.target : document.body;
        if (target.closest('input, textarea, select, [contenteditable="true"]')) { return; }
        if (event.key === 'Escape') { event.preventDefault(); this.exitPresentation(); }
        else if (['ArrowRight', 'PageDown'].includes(event.key) || event.key === ' ' && !target.closest('button')) {
            event.preventDefault(); this.presentationStep(1);
        } else if (['ArrowLeft', 'PageUp'].includes(event.key)) { event.preventDefault(); this.presentationStep(-1); }
        else if (event.key === 'Home' && this.presentationPages.length) { event.preventDefault(); this.changePage(this.presentationPages[0].id); }
        else if (event.key === 'End' && this.presentationPages.length) { event.preventDefault(); this.changePage(this.presentationPages.at(-1).id); }
    },
});
