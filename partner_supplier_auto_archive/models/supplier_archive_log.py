# -*- coding: utf-8 -*-
from odoo import api, fields, models


class SupplierArchiveLog(models.Model):
    _name = 'supplier.archive.log'
    _description = 'Ejecución de archivado de proveedores inactivos'
    _order = 'date desc, id desc'

    name = fields.Char(string='Ejecución', compute='_compute_name')
    date = fields.Datetime(string='Fecha', default=fields.Datetime.now, required=True, readonly=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Ejecutado por', readonly=True)
    trigger = fields.Selection(
        [('cron', 'Acción planificada'), ('manual', 'Manual')],
        string='Origen', required=True, readonly=True)
    mode = fields.Selection(
        [('real', 'Archivado'), ('simulation', 'Simulación')],
        string='Modo', required=True, readonly=True)
    period_label = fields.Char(string='Periodo', readonly=True)
    period_start = fields.Date(string='Sin facturas desde', readonly=True)
    evaluated_count = fields.Integer(string='Evaluados', readonly=True)
    candidate_count = fields.Integer(string='Candidatos', readonly=True)
    archived_count = fields.Integer(string='Archivados', readonly=True,
                                    help='Contactos comerciales archivados (sin contar sus contactos hijos).')
    archived_child_count = fields.Integer(string='Contactos hijos archivados', readonly=True)
    error_count = fields.Integer(string='Errores', readonly=True)
    error_message = fields.Text(string='Detalle de errores', readonly=True)
    line_ids = fields.One2many('supplier.archive.log.line', 'log_id', string='Detalle', readonly=True)

    @api.depends('date', 'mode')
    def _compute_name(self):
        modes = dict(self._fields['mode'].selection)
        for log in self:
            date = fields.Datetime.context_timestamp(log, log.date).strftime('%d/%m/%Y %H:%M') if log.date else ''
            log.name = '%s - %s' % (modes.get(log.mode, ''), date)

    def _action_open_form(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'supplier.archive.log',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Candidatos a archivar (%s)', self.period_label),
            'res_model': 'supplier.archive.log.line',
            'view_mode': 'list,form',
            'domain': [('log_id', '=', self.id)],
            'context': {'active_test': False},
            'target': 'current',
        }

    def action_view_lines(self):
        return self._action_open_lines()


class SupplierArchiveLogLine(models.Model):
    _name = 'supplier.archive.log.line'
    _description = 'Detalle de archivado de proveedores inactivos'
    _order = 'log_id desc, last_bill_date asc, id'

    log_id = fields.Many2one('supplier.archive.log', string='Ejecución', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='log_id.company_id', store=True)
    mode = fields.Selection(related='log_id.mode')
    partner_id = fields.Many2one('res.partner', string='Contacto', required=True, ondelete='cascade',
                                 context={'active_test': False})
    partner_vat = fields.Char(related='partner_id.vat', string='NIT')
    partner_create_date = fields.Datetime(related='partner_id.create_date', string='Creado el')
    last_bill_id = fields.Many2one('account.move', string='Última factura de proveedor')
    last_bill_date = fields.Date(string='Fecha última factura')
    child_count = fields.Integer(string='Contactos hijos')
    state = fields.Selection(
        [('candidate', 'Candidato'), ('archived', 'Archivado'), ('error', 'Error')],
        string='Estado', required=True, default='candidate')
    message = fields.Char(string='Mensaje')
