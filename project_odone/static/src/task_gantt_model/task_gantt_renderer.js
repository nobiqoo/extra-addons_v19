/** @odoo-module **/

import { UserManagerGanttRenderer } from "./user_gantt_renderer";
import { TaskManagerGanttRowProgressBar } from "./task_row_progress_bar";

export class TaskManagerGanttRenderer extends UserManagerGanttRenderer {
    onPillClicked(ev, pill) {
        this.model.mutex.exec(
            () => this.props.openDialog({ resId: pill.record.id })
        )
    }
}

TaskManagerGanttRenderer.components = {
    ...UserManagerGanttRenderer.components,
    GanttRowProgressBar: TaskManagerGanttRowProgressBar,
};
