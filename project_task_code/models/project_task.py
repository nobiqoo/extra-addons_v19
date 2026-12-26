# Copyright 2016 Tecnativa <vicent.cubells@tecnativa.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models


class ProjectTask(models.Model):
    _inherit = "project.task"

    code = fields.Char(
        string="Task Number",
        required=True,
        default="/",
        readonly=True,
    )

    _project_task_unique_code = models.Constraint(
        "UNIQUE (code)",
        "The code must be unique!",
    )

    @api.model_create_multi
    def create(self, vals_list):
        new_list = []
        for vals in vals_list:
            if vals.get("code", "/") == "/":
                new_vals = dict(
                    vals, code=self.env["ir.sequence"].next_by_code("project.task")
                )
            else:
                new_vals = vals
            new_list.append(new_vals)
        return super().create(new_list)

    def copy_data(self, default=None):
        # Odoo 18+: copy es por lote; la copia toma un código nuevo en create()
        vals_list = super().copy_data(default=default)
        if not (default and "code" in default):
            for vals in vals_list:
                vals["code"] = "/"
        return vals_list

    @api.depends('name', 'code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.code and '[%s] ' % record.code or '', record.name)
