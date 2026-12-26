/** @odoo-module **/

import { Avatar } from "@mail/views/web/fields/avatar/avatar";
import { GanttRenderer } from "@web_gantt/gantt_renderer";

export class UserManagerGanttRenderer extends GanttRenderer {
    computeDerivedParams() {
        this.rowsWithAvatar = {};
        super.computeDerivedParams();
    }

    getAvatarProps(row) {
        return this.rowsWithAvatar[row.id];
    }

    hasAvatar(row) {
        return row.id in this.rowsWithAvatar;
    }

    processRow(row) {
        const { groupedByField, name, resId } = row;
        if (groupedByField === "developer_user_id" && Boolean(resId)) {
            const { fields } = this.model.metaData;
            const resModel = 'res.users';
            this.rowsWithAvatar[row.id] = { resModel, resId, displayName: name };
        }
        if (groupedByField === "consultant_user_id" && Boolean(resId)) {
            const { fields } = this.model.metaData;
            const resModel = 'res.users';
            this.rowsWithAvatar[row.id] = { resModel, resId, displayName: name };
        }
        return super.processRow(...arguments);
    }
}
UserManagerGanttRenderer.rowHeaderTemplate = "UserManagerRenderer.RowHeader";
UserManagerGanttRenderer.components = { ...GanttRenderer.components, Avatar };