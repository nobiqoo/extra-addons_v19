# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import UserError


class ProjectBaseline(models.Model):
    _name = 'project.baseline'
    _description = 'Línea base del cronograma'
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Referencia',
        required=True,
    )
    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyecto',
        required=True,
        index=True,
        ondelete='cascade',
    )
    date = fields.Datetime(
        string='Aprobada el',
        required=True,
        default=fields.Datetime.now,
    )
    user_id = fields.Many2one(
        comodel_name='res.users',
        string='Aprobada por',
        default=lambda self: self.env.user,
    )
    reason = fields.Text(
        string='Motivo',
    )
    is_current = fields.Boolean(
        string='Vigente',
        compute='_compute_is_current',
    )
    line_ids = fields.One2many(
        comodel_name='project.baseline.line',
        inverse_name='baseline_id',
        string='Fases',
    )
    total_hours = fields.Float(
        string='Horas planeadas',
        compute='_compute_total_hours',
    )

    def _compute_is_current(self):
        for baseline in self:
            baseline.is_current = baseline.project_id.baseline_id == baseline

    @api.depends('line_ids.allocated_hours')
    def _compute_total_hours(self):
        for baseline in self:
            baseline.total_hours = sum(baseline.line_ids.mapped('allocated_hours'))


class ProjectBaselineLine(models.Model):
    _name = 'project.baseline.line'
    _description = 'Fase en la línea base'
    _order = 'sequence, id'

    baseline_id = fields.Many2one(
        comodel_name='project.baseline',
        required=True,
        index=True,
        ondelete='cascade',
    )
    task_id = fields.Many2one(
        comodel_name='project.task',
        string='Fase',
        index=True,
        ondelete='set null',
    )
    project_phase_id = fields.Many2one(
        comodel_name='project.project.stage',
        string='Etapa',
    )
    sequence = fields.Integer()
    planned_date_begin = fields.Datetime(
        string='Inicio planeado',
    )
    date_deadline = fields.Datetime(
        string='Fin planeado',
    )
    allocated_hours = fields.Float(
        string='Horas planeadas',
    )

    def _planned_fraction(self, now):
        """Avance que la línea base esperaba a la fecha (lineal entre inicio y fin)."""
        self.ensure_one()
        if not self.date_deadline:
            return 0.0
        if now >= self.date_deadline:
            return 1.0
        start = self.planned_date_begin or self.date_deadline
        if now <= start:
            return 0.0
        return (now - start).total_seconds() / (self.date_deadline - start).total_seconds()


class ProjectBaselineWizard(models.TransientModel):
    _name = 'project.baseline.wizard'
    _description = 'Aprobar línea base'

    project_id = fields.Many2one(
        comodel_name='project.project',
        required=True,
    )
    has_baseline = fields.Boolean(
        compute='_compute_has_baseline',
    )
    reason = fields.Text(
        string='Motivo',
    )

    @api.depends('project_id')
    def _compute_has_baseline(self):
        for wizard in self:
            wizard.has_baseline = bool(wizard.project_id.baseline_id)

    def action_approve(self):
        self.ensure_one()
        if self.has_baseline and not self.reason:
            raise UserError(_('Indique el motivo de la nueva línea base.'))
        self.project_id._create_baseline(self.reason or _('Línea base inicial'))
        return self.project_id.action_view_baselines()
