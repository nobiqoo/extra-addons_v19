/** Lista con un aviso informativo arriba (js_class="safra_lista_aviso").
 *
 * El texto sale de la clave `safra_aviso` del contexto de la acción. Se usa
 * en Precios › Orden de los descuentos para decir que el orden solo aplica
 * con «Por prioridad» en Ajustes › Cotizador Safra.
 */
import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";

export class SafraListaAvisoController extends ListController {
    static template = "website_quotes_safra.ListaAviso";

    get safraAviso() {
        return (this.props.context && this.props.context.safra_aviso) || "";
    }
}

registry.category("views").add("safra_lista_aviso", {
    ...listView,
    Controller: SafraListaAvisoController,
});
