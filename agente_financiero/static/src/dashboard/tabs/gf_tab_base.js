import { Component, onWillUpdateProps } from "@odoo/owl";

import { zoneColor, zoneIcon, zoneLabel } from "../../components/gf_format";

const EMPTY = Object.freeze({});

/**
 * Base of the dashboard tabs. Chart options are built once per dashboard
 * payload in `build(props)` (not on every render), so the charts only redraw
 * when the data changes.
 */
export class GfTabBase extends Component {
    static props = {
        data: Object,
        expert: { type: Boolean, optional: true },
        api: Object,
        refreshing: { type: Boolean, optional: true },
    };

    setup() {
        this.build(this.props);
        onWillUpdateProps((next) => {
            if (next.data !== this.props.data) {
                this.build(next);
            }
        });
    }

    /** Override: compute chart options from props.data. */
    build(props) {}

    get data() {
        return this.props.data;
    }

    get glossary() {
        return this.props.data?.glossary || EMPTY;
    }

    get symbol() {
        return this.props.data?.company?.currency_symbol || "$";
    }

    zoneLabel(zone) {
        return zoneLabel(zone);
    }

    zoneIcon(zone) {
        return zoneIcon(zone);
    }

    zoneColor(zone) {
        return zoneColor(zone);
    }
}
