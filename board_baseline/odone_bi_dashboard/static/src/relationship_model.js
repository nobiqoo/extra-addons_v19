/** @odoo-module **/

import { Component, onMounted, onWillUnmount, onWillUpdateProps, useRef, useState } from '@odoo/owl';
import { browser } from '@web/core/browser/browser';
import { _t } from '@web/core/l10n/translation';
import { user } from '@web/core/user';
import { session } from '@web/session';

const CARD_WIDTH = 236;
const CARD_HEIGHT = 182;
const COLUMN_GAP = 90;
const ROW_GAP = 64;
const MARGIN = 32;
const FIELD_LIMIT = 5;
const MIN_ZOOM = 0.55;
const MAX_ZOOM = 1.6;
const MAX_COORDINATE = 16000;

function clamp(value, low, high) {
    return Math.min(high, Math.max(low, value));
}

function connectedOrder(sources, relationships) {
    const graph = new Map(sources.map(source => [source.id, []]));
    for (const rule of relationships) {
        const left = graph.get(rule.left_source_id);
        const right = graph.get(rule.right_source_id);
        if (left && right) {
            left.push(rule.right_source_id);
            right.push(rule.left_source_id);
        }
    }
    const sourcesById = new Map(sources.map(source => [source.id, source]));
    const ordered = [];
    const visited = new Set();
    const entries = [...sources].sort((left, right) => graph.get(right.id).length - graph.get(left.id).length);
    for (const source of entries) {
        if (visited.has(source.id)) {
            continue;
        }
        const queue = [source.id];
        visited.add(source.id);
        for (const id of queue) {
            ordered.push(sourcesById.get(id));
            for (const adjacent of graph.get(id)) {
                if (!visited.has(adjacent)) {
                    visited.add(adjacent);
                    queue.push(adjacent);
                }
            }
        }
    }
    return ordered;
}

function routeConnection(left, right) {
    const dx = right.x - left.x;
    const dy = right.y - left.y;
    if (Math.abs(dx) >= Math.abs(dy) && Math.abs(dx) >= CARD_WIDTH) {
        const start = { x: left.x + (dx > 0 ? CARD_WIDTH : 0), y: left.y + CARD_HEIGHT / 2 };
        const end = { x: right.x + (dx > 0 ? 0 : CARD_WIDTH), y: right.y + CARD_HEIGHT / 2 };
        const x = Math.round((start.x + end.x) / 2);
        // Pass between rows when the direct route would run through other cards.
        if (Math.abs(dy) < CARD_HEIGHT && Math.abs(dx) > CARD_WIDTH + COLUMN_GAP + 16) {
            const firstBend = start.x + Math.sign(dx) * 28;
            const lastBend = end.x - Math.sign(dx) * 28;
            const y = Math.min(left.y, right.y) - 16;
            return [start, { x: firstBend, y: start.y }, { x: firstBend, y },
                { x: lastBend, y }, { x: lastBend, y: end.y }, end];
        }
        return [start, { x, y: start.y }, { x, y: end.y }, end];
    }
    const start = { x: left.x + CARD_WIDTH / 2, y: left.y + (dy > 0 ? CARD_HEIGHT : 0) };
    const end = { x: right.x + CARD_WIDTH / 2, y: right.y + (dy > 0 ? 0 : CARD_HEIGHT) };
    const y = Math.round((start.y + end.y) / 2);
    return [start, { x: start.x, y }, { x: end.x, y }, end];
}

function geometry(points) {
    const segments = [];
    for (let index = 1; index < points.length; index += 1) {
        const start = points[index - 1];
        const end = points[index];
        const dx = end.x - start.x;
        const dy = end.y - start.y;
        const length = Math.abs(dx) + Math.abs(dy);
        if (length) {
            segments.push({ start, end, length, angle: Math.atan2(dy, dx) * 180 / Math.PI });
        }
    }
    const middle = segments.reduce((longest, segment) => !longest || segment.length > longest.length ? segment : longest, null);
    return { segments, middle };
}

export class BiRelationshipModel extends Component {
    static template = 'odone_bi_dashboard.RelationshipModel';
    static props = {
        dashboardId: Number,
        sources: Array,
        usedSourceIds: { type: Array, optional: true },
        relationships: Array,
        selectedUid: Number,
        onSelect: Function,
    };

    setup() {
        this.viewport = useRef('viewport');
        this.state = useState({
            locations: this.restoreLayout(this.props.dashboardId),
            scale: 1,
            sourceId: 0,
            draggingId: 0,
        });
        this.fit = true;
        onMounted(() => {
            this.observer = new ResizeObserver(() => {
                if (this.fit) {
                    this.fitWidth();
                }
            });
            this.observer.observe(this.viewport.el);
            this.fitWidth();
        });
        onWillUpdateProps((next) => {
            if (next.dashboardId !== this.props.dashboardId) {
                this.drag = null;
                this.state.locations = this.restoreLayout(next.dashboardId);
                this.state.sourceId = 0;
                this.state.draggingId = 0;
                this.fit = true;
            }
        });
        onWillUnmount(() => this.observer?.disconnect());
    }

    storageKey(id) {
        return `odone_bi.relationshipModel.${session.db || ''}.${user.userId}.${id}`;
    }

    restoreLayout(id) {
        try {
            const saved = JSON.parse(browser.localStorage.getItem(this.storageKey(id)) || '{}');
            return Object.fromEntries(Object.entries(saved).filter(([key, point]) => (
                /^\d+$/.test(key) && Number.isFinite(point?.x) && Number.isFinite(point?.y)
                && point.x >= 0 && point.y >= 0
                && point.x <= MAX_COORDINATE && point.y <= MAX_COORDINATE
            )));
        } catch {
            return {};
        }
    }

    saveLayout() {
        try {
            browser.localStorage.setItem(this.storageKey(this.props.dashboardId), JSON.stringify(this.state.locations));
        } catch {
            // The model remains usable with browser storage disabled.
        }
    }

    get graph() {
        const visibleIds = new Set(this.props.usedSourceIds || []);
        const fieldLinks = new Map();
        for (const rule of this.props.relationships) {
            for (const side of ['left', 'right']) {
                const sourceId = rule[`${side}_source_id`];
                const fieldId = rule[`${side}_field_id`];
                if (sourceId) {
                    visibleIds.add(sourceId);
                }
                if (!fieldId) {
                    continue;
                }
                const fieldKey = `${sourceId}:${fieldId}`;
                const current = fieldLinks.get(fieldKey);
                if (!current || rule.uid === this.props.selectedUid) {
                    fieldLinks.set(fieldKey, rule.uid);
                }
            }
        }
        const sources = this.props.sources.filter(source => source.manual || source.used || visibleIds.has(source.id));
        const ordered = connectedOrder(sources, this.props.relationships);
        const columns = clamp(Math.ceil(Math.sqrt(ordered.length)), 1, 3);
        const cards = ordered.map((source, index) => {
            const position = this.state.locations[source.id] || {
                x: MARGIN + (index % columns) * (CARD_WIDTH + COLUMN_GAP),
                y: MARGIN + Math.floor(index / columns) * (CARD_HEIGHT + ROW_GAP),
            };
            const fields = (source.fields || []).map(field => ({
                ...field, link: fieldLinks.get(`${source.id}:${field.id}`) || 0,
            }));
            const selected = fields.some(field => field.link && field.link === this.props.selectedUid);
            const visibleFields = fields.filter(field => field.link)
                .sort((left, right) => Number(right.link === this.props.selectedUid) - Number(left.link === this.props.selectedUid))
                .concat(fields.filter(field => !field.link))
                .slice(0, FIELD_LIMIT);
            return { ...source, ...position, fields: visibleFields, selected, additionalFields: fields.length - visibleFields.length };
        });
        const byId = new Map(cards.map(card => [card.id, card]));
        const links = [];
        for (const rule of this.props.relationships) {
            const left = byId.get(rule.left_source_id);
            const right = byId.get(rule.right_source_id);
            if (!left || !right || left.id === right.id || !rule.left_field_id || !rule.right_field_id) {
                continue;
            }
            const { segments, middle } = geometry(routeConnection(left, right));
            if (!middle) {
                continue;
            }
            links.push({
                uid: rule.uid,
                segments,
                middle,
                selected: rule.uid === this.props.selectedUid,
                related: !this.state.sourceId || this.state.sourceId === left.id || this.state.sourceId === right.id,
                label: this.connectionLabel(rule, left, right),
                leftArrow: rule.direction !== 'left_to_right',
                rightArrow: rule.direction !== 'right_to_left',
            });
        }
        const width = Math.max(420, ...cards.map(card => card.x + CARD_WIDTH + MARGIN));
        const height = Math.max(330, ...cards.map(card => card.y + CARD_HEIGHT + MARGIN));
        return { cards, links, width, height };
    }

    connectionLabel(rule, left, right) {
        const sourceById = new Map(this.props.sources.map(source => [source.id, source]));
        const fieldLabel = (sourceId, fieldId) => sourceById.get(sourceId)?.fields.find(field => field.id === fieldId)?.label || '';
        const leftName = `${left.name} · ${fieldLabel(left.id, rule.left_field_id)}`;
        const rightName = `${right.name} · ${fieldLabel(right.id, rule.right_field_id)}`;
        if (rule.direction === 'both') {
            return _t('%s filtra %s en ambas direcciones', leftName, rightName);
        }
        return rule.direction === 'right_to_left'
            ? _t('%s filtra %s', rightName, leftName)
            : _t('%s filtra %s', leftName, rightName);
    }

    get zoomLabel() {
        return `${Math.round(this.state.scale * 100)} %`;
    }

    fitWidth() {
        const viewport = this.viewport.el;
        if (viewport?.clientWidth) {
            this.fit = true;
            this.state.scale = clamp(viewport.clientWidth / this.graph.width, MIN_ZOOM, 1);
        }
    }

    zoomBy(delta) {
        this.fit = false;
        this.state.scale = clamp(Math.round((this.state.scale + delta) * 100) / 100, MIN_ZOOM, MAX_ZOOM);
    }

    organize() {
        this.state.locations = {};
        this.saveLayout();
        this.fitWidth();
        this.viewport.el.scrollTo(0, 0);
    }

    stageStyle(graph) {
        return `width:${graph.width * this.state.scale}px;height:${graph.height * this.state.scale}px`;
    }

    canvasStyle(graph) {
        return `width:${graph.width}px;height:${graph.height}px;transform:scale(${this.state.scale})`;
    }

    cardStyle(card) {
        return `left:${card.x}px;top:${card.y}px;width:${CARD_WIDTH}px;height:${CARD_HEIGHT}px`;
    }

    segmentStyle(segment) {
        return `left:${segment.start.x}px;top:${segment.start.y}px;width:${segment.length}px;transform:rotate(${segment.angle}deg)`;
    }

    connectionStyle(segment) {
        const x = (segment.start.x + segment.end.x) / 2;
        const y = (segment.start.y + segment.end.y) / 2;
        return `left:${x}px;top:${y}px`;
    }

    arrowStyle(segment, beginning) {
        const point = beginning ? segment.start : segment.end;
        const direction = beginning ? segment.angle + 180 : segment.angle;
        return `left:${point.x}px;top:${point.y}px;transform:rotate(${direction}deg)`;
    }

    toggleSource(sourceId) {
        this.state.sourceId = this.state.sourceId === sourceId ? 0 : sourceId;
    }

    startDrag(event, card) {
        if (event.button !== 0) {
            return;
        }
        event.currentTarget.setPointerCapture(event.pointerId);
        const viewport = this.viewport.el;
        this.drag = {
            id: card.id, pointerId: event.pointerId, x: card.x, y: card.y,
            startX: event.clientX, startY: event.clientY,
            scrollLeft: viewport.scrollLeft, scrollTop: viewport.scrollTop,
            moved: false,
        };
    }

    moveDrag(event) {
        const drag = this.drag;
        if (!drag || event.pointerId !== drag.pointerId) {
            return;
        }
        const viewport = this.viewport.el;
        const dx = event.clientX - drag.startX + viewport.scrollLeft - drag.scrollLeft;
        const dy = event.clientY - drag.startY + viewport.scrollTop - drag.scrollTop;
        if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 4) {
            return;
        }
        drag.moved = true;
        this.state.draggingId = drag.id;
        this.positionCard(drag.id, drag.x + dx / this.state.scale, drag.y + dy / this.state.scale);
    }

    endDrag(event) {
        if (this.drag?.pointerId !== event.pointerId) {
            return;
        }
        if (this.drag.moved) {
            this.saveLayout();
        } else if (event.type === 'pointerup') {
            this.toggleSource(this.drag.id);
        }
        this.drag = null;
        this.state.draggingId = 0;
    }

    positionCard(id, x, y) {
        this.state.locations[id] = {
            x: clamp(Math.round(x), 0, MAX_COORDINATE),
            y: clamp(Math.round(y), 0, MAX_COORDINATE),
        };
    }

    moveCardWithKeys(event, card) {
        const offsets = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] };
        const delta = offsets[event.key];
        if (!delta) {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        this.positionCard(card.id, card.x + delta[0], card.y + delta[1]);
        this.saveLayout();
    }

    activateCard(event, id) {
        if (event.detail === 0) {
            this.toggleSource(id);
        }
    }

    selectLink(uid) {
        this.state.sourceId = 0;
        this.props.onSelect(uid);
    }
}
