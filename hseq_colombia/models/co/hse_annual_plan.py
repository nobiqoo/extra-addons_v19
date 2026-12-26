# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class HseAnnualPlan(models.Model):
    _name = 'hse.annual.plan'
    _description = 'Plan anual de trabajo del SG-SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    objectives = fields.Html('Objetivos y metas')
    currency_id = fields.Many2one(related='company_id.currency_id', string='Moneda')
    budget = fields.Monetary('Recursos asignados')
    approved_by = fields.Char('Firmado por (empleador o representante)')
    approval_date = fields.Date('Fecha de firma')
    plan_activity_ids = fields.One2many('hse.annual.plan.activity', 'plan_id', 'Actividades')
    activity_count = fields.Integer('N.º de actividades', compute='_compute_progress', store=True)
    done_count = fields.Integer('Ejecutadas', compute='_compute_progress', store=True)
    compliance_rate = fields.Float('% cumplimiento a la fecha', compute='_compute_compliance_rate')
    state = fields.Selection([('draft', 'Borrador'), ('approved', 'Aprobado'), ('closed', 'Cerrado')],
                             default='draft', required=True, tracking=True, string='Estado')

    _year_uniq = models.Constraint('unique(company_id, year)', 'Ya existe el plan anual de ese año.')

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Plan anual de trabajo %s', rec.year)

    @api.depends('plan_activity_ids.state')
    def _compute_progress(self):
        for rec in self:
            acts = rec.plan_activity_ids.filtered(lambda a: a.state != 'cancelled')
            rec.activity_count = len(acts)
            rec.done_count = len(acts.filtered(lambda a: a.state == 'done'))

    @api.depends('plan_activity_ids.state', 'plan_activity_ids.planned_date')
    def _compute_compliance_rate(self):
        today = fields.Date.context_today(self)
        for rec in self:
            due = rec.plan_activity_ids.filtered(
                lambda a: a.state != 'cancelled' and a.planned_date and a.planned_date <= today)
            done_due = len(due.filtered(lambda a: a.state == 'done'))
            rec.compliance_rate = done_due / len(due) * 100 if due else 0.0

    def action_approve(self):
        for rec in self:
            if not rec.approved_by or not rec.approval_date:
                raise UserError(_('Registre quién firma el plan y la fecha de firma.'))
            if not rec.plan_activity_ids:
                raise UserError(_('El plan no tiene actividades.'))
        self.write({'state': 'approved'})

    def action_close(self):
        self.write({'state': 'closed'})

    def action_reset(self):
        self.write({'state': 'draft'})


class HseAnnualPlanActivity(models.Model):
    _name = 'hse.annual.plan.activity'
    _description = 'Actividad del plan anual'
    _order = 'planned_date, id'

    plan_id = fields.Many2one('hse.annual.plan', required=True, ondelete='cascade', index=True, string='Plan anual')
    company_id = fields.Many2one(related='plan_id.company_id', store=True, string='Compañía')
    name = fields.Char('Actividad', required=True)
    standard_id = fields.Many2one('hse.standard', 'Estándar relacionado')
    responsible_id = fields.Many2one('res.users', 'Responsable')
    planned_date = fields.Date('Fecha programada')
    done_date = fields.Date('Fecha de ejecución')
    resources = fields.Char('Recursos')
    evidence = fields.Text('Evidencia')
    attachment_ids = fields.Many2many('ir.attachment', string='Soportes')
    state = fields.Selection([('planned', 'Programada'), ('done', 'Ejecutada'), ('cancelled', 'Cancelada')],
                             default='planned', required=True, string='Estado')
    is_late = fields.Boolean('Atrasada', compute='_compute_is_late')

    def _compute_is_late(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_late = bool(rec.state == 'planned' and rec.planned_date and rec.planned_date < today)

    def action_done(self):
        self.write({'state': 'done', 'done_date': fields.Date.context_today(self)})
