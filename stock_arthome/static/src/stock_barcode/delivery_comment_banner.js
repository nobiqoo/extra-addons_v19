import MainComponent from "@stock_barcode/components/main";
import { patch } from "@web/core/utils/patch";
import { Component, useEffect, useRef, useState } from "@odoo/owl";

/** Recuadro de solo lectura con la nota/instrucción de despacho; recorta a 3 líneas con "Ver más". */
export class DeliveryCommentBanner extends Component {
    static template = "stock_arthome.DeliveryCommentBanner";
    static props = { comment: String };

    setup() {
        this.textRef = useRef("text");
        this.state = useState({ expanded: false, overflows: false });
        useEffect(
            () => {
                this.state.expanded = false;
            },
            () => [this.props.comment]
        );
        useEffect(() => {
            const text = this.textRef.el;
            if (text && !this.state.expanded) {
                this.state.overflows = text.scrollHeight > text.clientHeight + 1;
            }
        });
    }

    toggle() {
        this.state.expanded = !this.state.expanded;
    }
}

MainComponent.components = { ...MainComponent.components, DeliveryCommentBanner };

patch(MainComponent.prototype, {
    get deliveryCommentArthome() {
        const model = this.env.model;
        if (model.resModel !== "stock.picking" || !model.record.order_info_applicable) {
            return "";
        }
        return (model.record.delivery_comment || "").trim();
    },
});
