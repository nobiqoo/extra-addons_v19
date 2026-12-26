/** @odoo-module **/

import { ganttView } from "@web_gantt/gantt_view";
import { registry } from "@web/core/registry";
import { TaskManagerGanttModel } from "./task_gantt_model";
import { TaskManagerGanttRenderer } from "./task_gantt_renderer";

const viewRegistry = registry.category("views");

export const TaskManagerGanttView = {
    ...ganttView,
    Model: TaskManagerGanttModel,
    Renderer: TaskManagerGanttRenderer
};

viewRegistry.add("task_gantt_manager", TaskManagerGanttView);