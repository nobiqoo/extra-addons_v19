/* Ajuste y ampliación de Reportes Académicos: agrega el botón "Generar
 * Class List" a la pantalla de Hoja de calificaciones (OWL puro de
 * wk_school_management, sin vista XML ni modelo transient detrás), que
 * abre el wizard wk.school.colombo.class.list.wizard con la Clase ofertada
 * ya seleccionada en esa misma pantalla. */
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { GradesheetPage } from "@wk_school_management/js/gradesheet";

patch(GradesheetPage.prototype, {
    setup() {
        super.setup();
        this.action = useService("action");
    },

    async _wk_generate_class_list() {
        // Sesión 3 Colombo, punto 2: ya no se exige elegir una clase; se abre
        // la consulta con filtros (docente, sede, programa, población,
        // horario, periodo, nivel) y, si hay una clase elegida en esta
        // pantalla, se precarga.
        const classDropdown = document.querySelector('#class_selection');
        const populateClassId = classDropdown ? parseInt(classDropdown.value) : -1;
        const context = {};
        if (populateClassId && populateClassId !== -1) {
            context.default_populate_class_id = populateClassId;
        }
        await this.action.doAction("wk_school_colombo.class_search_wizard_action", {
            additionalContext: context,
        });
    },
});
