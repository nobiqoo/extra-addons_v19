# -*- coding: utf-8 -*-
from odoo import _, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    personnel_requisition_ids = fields.One2many(
        'hr.personnel.requisition', 'project_id', string='Requisiciones de personal')
    personnel_requisition_count = fields.Integer(
        string='Cantidad de requisiciones de personal', compute='_compute_personnel_requisition_count')

    def _compute_personnel_requisition_count(self):
        counts = dict(self.env['hr.personnel.requisition'].sudo()._read_group(
            [('project_id', 'in', self.ids)], ['project_id'], ['__count']))
        for project in self:
            project.personnel_requisition_count = counts.get(project, 0)

    def action_open_personnel_requisitions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'hr_payroll_co_recruitment.action_hr_personnel_requisition')
        action.update({
            'display_name': _('%s - Requisiciones de personal', self.name),
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'kanban,list,form',
            'views': [(False, 'kanban'), (False, 'list'), (False, 'form')],
        })
        return action

    def _get_stat_buttons(self):
        buttons = super()._get_stat_buttons()
        if self.env.user.has_group('hr_payroll_co_recruitment.group_requisition_user'):
            buttons.append({
                'icon': 'users',
                'text': _('Requisiciones de personal'),
                'number': self.personnel_requisition_count,
                'action_type': 'object',
                'action': 'action_open_personnel_requisitions',
                'show': True,
                'sequence': 12,
            })
        return buttons
