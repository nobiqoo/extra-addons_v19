# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

FREQUENCY = [
    ('none', 'Sin programación'),
    ('weekly', 'Semanal'),
    ('monthly', 'Mensual'),
    ('quarterly', 'Trimestral'),
    ('semiannual', 'Semestral'),
    ('annual', 'Anual'),
]
FREQUENCY_DELTA = {
    'weekly': relativedelta(weeks=1),
    'monthly': relativedelta(months=1),
    'quarterly': relativedelta(months=3),
    'semiannual': relativedelta(months=6),
    'annual': relativedelta(years=1),
}


class SafetyInspectionTemplate(models.Model):
    _name = 'safety.inspection.template'
    _description = 'Plantilla de inspección'
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True)
    active = fields.Boolean(default=True, string='Activo')
    company_id = fields.Many2one('res.company', 'Compañía', default=lambda self: self.env.company)
    inspection_type = fields.Selection([
        ('general', 'Locativa / general'),
        ('fire', 'Extintores y red contra incendio'),
        ('first_aid', 'Botiquines'),
        ('electrical', 'Eléctrica'),
        ('machinery', 'Máquinas y herramientas'),
        ('ppe', 'Elementos de protección personal'),
        ('height', 'Equipos de trabajo en alturas'),
        ('vehicle', 'Vehículos'),
        ('chemical', 'Almacenamiento de químicos'),
        ('other', 'Otra'),
    ], string='Tipo', required=True, default='general')
    line_ids = fields.One2many('safety.inspection.template.line', 'template_id', 'Ítems', copy=True)
    frequency = fields.Selection(FREQUENCY, 'Frecuencia', default='none', required=True)
    next_date = fields.Date('Próxima inspección')
    responsible_id = fields.Many2one('res.users', 'Inspector responsable')
    # Sin check_company: las plantillas por defecto son compartidas entre compañías.
    location_id = fields.Many2one('safety.location', 'Sede / ubicación',
                                  domain="[('company_id', 'in', [company_id] if company_id else allowed_company_ids)]")

    @api.model
    def _cron_generate_inspections(self):
        """Crea las inspecciones programadas que ya vencieron y mueve la próxima fecha."""
        today = fields.Date.context_today(self)
        Inspection = self.env['safety.inspection']
        templates = self.search([('frequency', '!=', 'none'), ('next_date', '!=', False),
                                 ('next_date', '<=', today)])
        for tpl in templates:
            inspection = Inspection.create({
                'template_id': tpl.id,
                'date': tpl.next_date,
                'inspector_id': (tpl.responsible_id or self.env.user).id,
                'location_id': tpl.location_id.id,
                'company_id': (tpl.location_id.company_id or tpl.company_id or self.env.company).id,
            })
            inspection._load_template_items()
            next_date = tpl.next_date
            while next_date <= today:
                next_date += FREQUENCY_DELTA[tpl.frequency]
            tpl.next_date = next_date


class SafetyInspectionTemplateLine(models.Model):
    _name = 'safety.inspection.template.line'
    _description = 'Ítem de plantilla de inspección'
    _order = 'sequence, id'

    template_id = fields.Many2one('safety.inspection.template', required=True, ondelete='cascade', string='Plantilla')
    sequence = fields.Integer(default=10, string='Secuencia')
    name = fields.Char('Ítem a verificar', required=True)
    criteria = fields.Text('Criterio de cumplimiento')
    critical = fields.Boolean('Crítico', help='Si falla, genera acción con prioridad alta.')


class SafetyInspection(models.Model):
    _name = 'safety.inspection'
    _description = 'Inspección de SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    template_id = fields.Many2one('safety.inspection.template', 'Plantilla', check_company=True)
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today, tracking=True)
    inspector_id = fields.Many2one('res.users', 'Inspector', required=True,
                                   default=lambda self: self.env.user, tracking=True)
    participant_ids = fields.Many2many('hr.employee', string='Participantes',
                                       help='Por ejemplo, integrantes del COPASST o vigía.')
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True)
    area = fields.Char('Área inspeccionada')
    item_ids = fields.One2many('safety.inspection.item', 'inspection_id', 'Ítems', copy=True)
    action_ids = fields.One2many('safety.action', 'inspection_id', 'Acciones')
    notes = fields.Html('Observaciones generales')

    total_items = fields.Integer('N.º de ítems', compute='_compute_stats', store=True)
    passed_items = fields.Integer('Cumplen', compute='_compute_stats', store=True)
    failed_items = fields.Integer('No cumplen', compute='_compute_stats', store=True)
    pending_items = fields.Integer('Sin evaluar', compute='_compute_stats', store=True)
    compliance_rate = fields.Float('% cumplimiento', compute='_compute_stats', store=True,
                                   aggregator='avg')

    state = fields.Selection([
        ('draft', 'Programada'),
        ('in_progress', 'En curso'),
        ('done', 'Terminada'),
        ('cancelled', 'Cancelada'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    @api.depends('item_ids.result')
    def _compute_stats(self):
        for rec in self:
            items = rec.item_ids
            passed = len(items.filtered(lambda i: i.result == 'pass'))
            failed = len(items.filtered(lambda i: i.result == 'fail'))
            rec.total_items = len(items)
            rec.passed_items = passed
            rec.failed_items = failed
            rec.pending_items = len(items.filtered(lambda i: not i.result))
            evaluated = passed + failed
            rec.compliance_rate = (passed / evaluated * 100.0) if evaluated else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safety.inspection') or '/'
        return super().create(vals_list)

    @api.onchange('template_id')
    def _onchange_template_id(self):
        if self.template_id and not self.item_ids:
            self.item_ids = [(0, 0, vals) for vals in self._template_item_vals()]
        if self.template_id and not self.location_id:
            self.location_id = self.template_id.location_id

    def _template_item_vals(self):
        return [{
            'sequence': line.sequence,
            'name': line.name,
            'criteria': line.criteria,
            'critical': line.critical,
        } for line in self.template_id.line_ids]

    def _load_template_items(self):
        for rec in self.filtered(lambda r: r.template_id and not r.item_ids):
            rec.write({'item_ids': [(0, 0, vals) for vals in rec._template_item_vals()]})

    def action_start(self):
        self.filtered(lambda r: r.state == 'draft').write({'state': 'in_progress'})

    def action_done(self):
        for rec in self:
            if not rec.item_ids:
                raise UserError(_('La inspección %s no tiene ítems.', rec.name))
            if rec.pending_items:
                raise UserError(_('Hay %s ítems sin evaluar en %s.', rec.pending_items, rec.name))
        self.write({'state': 'done'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft'})

    def action_generate_actions(self):
        """Crea una acción correctiva por cada ítem que no cumple y aún no tiene acción."""
        Action = self.env['safety.action']
        created = Action
        for rec in self:
            for item in rec.item_ids.filtered(lambda i: i.result == 'fail' and not i.action_id):
                action = Action.create({
                    'name': _('Corregir: %s', item.name),
                    'action_type': 'corrective',
                    'priority': '2' if item.critical else '1',
                    'inspection_id': rec.id,
                    'company_id': rec.company_id.id,
                    'notes': item.observation,
                })
                item.action_id = action
                created |= action
        if not created:
            raise UserError(_('No hay ítems que no cumplan sin acción asociada.'))
        return {
            'name': _('Acciones generadas'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.action',
            'view_mode': 'list,form',
            'domain': [('id', 'in', created.ids)],
        }


class SafetyInspectionItem(models.Model):
    _name = 'safety.inspection.item'
    _description = 'Ítem de inspección'
    _order = 'sequence, id'

    inspection_id = fields.Many2one('safety.inspection', 'Inspección', required=True,
                                    ondelete='cascade', index=True)
    sequence = fields.Integer(default=10, string='Secuencia')
    name = fields.Char('Ítem', required=True)
    criteria = fields.Text('Criterio')
    critical = fields.Boolean('Crítico')
    result = fields.Selection([
        ('pass', 'Cumple'), ('fail', 'No cumple'), ('na', 'No aplica'),
    ], string='Resultado')
    observation = fields.Text('Observación')
    photo = fields.Image('Foto', max_width=1280, max_height=1280)
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True, copy=False)
