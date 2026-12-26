/** Valor por defecto de un campo del cotizador (hallazgo R-044).
 *
 * En los campos de lista y de Referencias se elige de una lista desplegable
 * con sus opciones (cada etiqueta una vez), que calcula el servidor en
 * `valor_defecto_opciones`. En los demás campos queda la casilla de texto.
 * Un valor guardado que no es una de las opciones se sigue mostrando, para
 * que se vea y se pueda cambiar.
 */
import { registry } from "@web/core/registry";
import { Component } from "@odoo/owl";
import { CharField, charField } from "@web/views/fields/char/char_field";

export class SafraValorDefectoField extends Component {
    static template = "website_quotes_safra.ValorDefectoField";
    static components = { CharField };
    static props = { ...CharField.props };

    get opciones() {
        const opciones = this.props.record.data.valor_defecto_opciones;
        return Array.isArray(opciones) ? opciones : [];
    }

    get conLista() {
        return this.opciones.length > 0;
    }

    get valor() {
        return this.props.record.data[this.props.name] || "";
    }

    get etiqueta() {
        const opcion = this.opciones.find((o) => o[0] === this.valor);
        return opcion ? opcion[1] : this.valor;
    }

    get fueraDeLista() {
        return Boolean(this.valor) && !this.opciones.some((o) => o[0] === this.valor);
    }

    onChange(ev) {
        this.props.record.update({ [this.props.name]: ev.target.value || false });
    }
}

registry.category("fields").add("safra_valor_defecto", {
    ...charField,
    component: SafraValorDefectoField,
    supportedTypes: ["char"],
});
