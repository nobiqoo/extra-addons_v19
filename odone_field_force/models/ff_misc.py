# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models

from .ff_tools import get_param


class FfReason(models.Model):
    _name = 'ff.reason'
    _description = 'Motivo configurable'
    _order = 'kind, sequence, id'

    name = fields.Char(string='Motivo', required=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection([
        ('not_done', 'Visita no realizada'),
        ('discard', 'Descarte de orden de surtido'),
    ], string='Uso', required=True, default='not_done')
    active = fields.Boolean(default=True)


class FfConsent(models.Model):
    _name = 'ff.consent'
    _description = 'Autorización de tratamiento de datos'
    _order = 'accepted_at desc, id desc'

    field_user_id = fields.Many2one(
        'ff.field.user', string='Usuario de campo', required=True, ondelete='cascade', index=True)
    policy_version = fields.Char(string='Versión de la política', required=True)
    accepted_at = fields.Datetime(string='Aceptada el', required=True)
    received_at = fields.Datetime(string='Recibida en Odoo', default=fields.Datetime.now)
    uuid = fields.Char(string='UUID', copy=False, index=True)


class FfWorkday(models.Model):
    _name = 'ff.workday'
    _description = 'Jornada'
    _order = 'date desc, id desc'

    field_user_id = fields.Many2one(
        'ff.field.user', string='Usuario de campo', required=True, ondelete='cascade', index=True)
    date = fields.Date(string='Fecha', required=True, index=True)
    start_time = fields.Datetime(string='Inicio', required=True)
    start_lat = fields.Float(string='Latitud inicio', digits=(10, 7))
    start_lng = fields.Float(string='Longitud inicio', digits=(10, 7))
    end_time = fields.Datetime(string='Fin')
    end_lat = fields.Float(string='Latitud fin', digits=(10, 7))
    end_lng = fields.Float(string='Longitud fin', digits=(10, 7))
    auto_closed = fields.Boolean(string='Cierre automático', readonly=True)
    duration_h = fields.Float(string='Duración (h)', compute='_compute_duration_h', store=True)
    uuid = fields.Char(string='UUID', copy=False, index=True)
    company_id = fields.Many2one(related='field_user_id.company_id', store=True)

    _uuid_uniq = models.Constraint('unique(uuid)', 'La jornada ya fue recibida.')

    @api.depends('start_time', 'end_time')
    def _compute_duration_h(self):
        for workday in self:
            if workday.start_time and workday.end_time:
                workday.duration_h = max(0.0, (workday.end_time - workday.start_time).total_seconds() / 3600.0)
            else:
                workday.duration_h = 0.0

    @api.model
    def _cron_auto_close(self):
        """Cierra las jornadas que quedaron abiertas después de la hora configurada."""
        close_hour = min(23, max(0, get_param(self.env, 'workday_close_hour')))
        tz = pytz.timezone(self.env.user.tz or 'America/Bogota')
        now_local = datetime.now(tz)
        for workday in self.search([('end_time', '=', False)]):
            close_local = tz.localize(datetime.combine(workday.date, time(close_hour, 0)))
            if now_local >= close_local:
                close_utc = close_local.astimezone(pytz.utc).replace(tzinfo=None)
                workday.write({
                    'end_time': max(close_utc, workday.start_time + timedelta(minutes=1)),
                    'auto_closed': True,
                })
