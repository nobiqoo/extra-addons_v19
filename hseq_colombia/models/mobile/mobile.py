# -*- coding: utf-8 -*-
import hashlib
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

CODE_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
# En dispositivos compartidos no se permiten operaciones personales o reservadas del usuario responsable.
SHARED_BLOCKED_OPS = ('action_update', 'alcohol_test', 'permit_create')


def pin_hash(salt, pin):
    return hashlib.sha256(((salt or '') + (pin or '')).encode()).hexdigest()


def _check_shared_responsible(user):
    """El responsable de un dispositivo compartido presta su clave de API a la tablet de obra:
    no puede ser administrador y debe tener acceso a SST."""
    if user.has_group('base.group_system') or user.has_group('base.group_erp_manager'):
        raise UserError(user.env._('El responsable de un dispositivo compartido no puede ser administrador: '
                                   'use un usuario técnico que solo tenga acceso a SST.'))
    if not user.has_group('hseq_colombia.group_safety_user'):
        raise UserError(user.env._('El responsable del dispositivo debe tener acceso a SST.'))


class HseMobileDevice(models.Model):
    _name = 'hse.mobile.device'
    _description = 'Dispositivo de la app móvil SST'
    _order = 'last_seen desc'

    name = fields.Char('Dispositivo', required=True)
    platform = fields.Selection([('android', 'Android'), ('ios', 'iOS'), ('other', 'Otro')], 'Plataforma')
    app_version = fields.Char('Versión de la app')
    user_id = fields.Many2one('res.users', 'Usuario', required=True, index=True, ondelete='cascade')
    apikey_id = fields.Integer('Clave de API', readonly=True)
    expires_at = fields.Datetime('Vence', readonly=True)
    last_seen = fields.Datetime('Última sincronización', readonly=True)
    operation_count = fields.Integer('Operaciones recibidas', readonly=True)
    active = fields.Boolean('Activo', default=True)
    mode = fields.Selection([('personal', 'Personal (usuario de Odoo)'),
                             ('shared', 'Compartido (trabajadores con PIN)')],
                            string='Modo', default='personal', required=True,
                            help='Compartido: un celular o tablet de frente de obra donde cada trabajador se identifica '
                                 'con su PIN de la app SST, sin usuario de Odoo. Las operaciones se registran con el '
                                 'usuario responsable del dispositivo y quedan marcadas con el trabajador.')
    company_id = fields.Many2one(related='user_id.company_id', store=True)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo',
                                     help='Dispositivo compartido: solo descarga los trabajadores de este centro.')
    activation_code = fields.Char('Código de activación', readonly=True, copy=False,
                                  groups='hseq_colombia.group_safety_manager')
    activation_expiry = fields.Datetime('El código vence', readonly=True, copy=False,
                                        groups='hseq_colombia.group_safety_manager')
    server_url = fields.Char('Dirección del servidor', compute='_compute_server_url')

    def _compute_server_url(self):
        url = self.env['ir.config_parameter'].sudo().get_param('web.base.url')
        for rec in self:
            rec.server_url = url

    def action_generate_code(self):
        self.check_access('write')
        for rec in self:
            if rec.mode != 'shared':
                raise UserError(_('Los dispositivos personales se activan iniciando sesión en la app.'))
            # Quien genera el código obtiene una clave de API del responsable: solo un administrador
            # puede generarlo para otro usuario.
            if rec.user_id != self.env.user and not self.env.user.has_group('base.group_system'):
                raise UserError(_('Solo puede generar el código de un dispositivo a su nombre. Para otro '
                                  'responsable, pídale el código a un administrador.'))
            _check_shared_responsible(rec.user_id)
            if rec.apikey_id:
                self.env['res.users.apikeys'].sudo().browse(rec.apikey_id).exists()._remove()
            rec.sudo().write({
                'activation_code': ''.join(secrets.choice(CODE_ALPHABET) for _ in range(8)),
                'activation_expiry': fields.Datetime.now() + timedelta(hours=24),
                'apikey_id': False, 'expires_at': False, 'active': True,
            })

    def _field_workers(self):
        """Trabajadores habilitados para identificarse con PIN en este dispositivo compartido."""
        self.ensure_one()
        Employee = self.env['hr.employee'].sudo()
        domain = [('company_id', 'in', self.user_id.company_ids.ids), ('sst_app_enabled', '=', True),
                  ('sst_pin', '!=', False)]
        if self.work_center_id:
            domain.append(('hse_work_center_id', '=', self.work_center_id.id))
        workers = []
        for emp in Employee.search(domain, order='name'):
            if not emp.sst_pin_salt:
                emp.sst_pin_salt = secrets.token_hex(8)
            workers.append({'id': emp.id, 'name': emp.name, 'job': emp.job_id.name or '',
                            'salt': emp.sst_pin_salt, 'pin_hash': pin_hash(emp.sst_pin_salt, emp.sst_pin)})
        return workers

    def action_revoke(self):
        """Revoca la clave de API del dispositivo: la app tendrá que iniciar sesión de nuevo."""
        Key = self.env['res.users.apikeys'].sudo()
        for rec in self:
            if rec.apikey_id:
                Key.browse(rec.apikey_id).exists()._remove()
        self.write({'active': False, 'activation_code': False, 'apikey_id': False})


class HseMobileOperation(models.Model):
    """Bitácora idempotente de operaciones recibidas desde la app."""
    _name = 'hse.mobile.operation'
    _description = 'Operación recibida desde la app móvil'
    _order = 'id desc'

    uuid = fields.Char('UUID', required=True, index=True)
    user_id = fields.Many2one('res.users', 'Usuario', required=True, index=True)
    device_id = fields.Many2one('hse.mobile.device', 'Dispositivo')
    op_type = fields.Char('Tipo', required=True)
    res_model = fields.Char('Modelo')
    res_id = fields.Integer('Registro')
    state = fields.Selection([('done', 'Procesada'), ('error', 'Con error')], 'Estado', required=True)
    error = fields.Text('Error')
    client_date = fields.Datetime('Fecha en el dispositivo')
    field_employee_id = fields.Many2one('hr.employee', 'Trabajador en campo',
                                        help='Dispositivo compartido: trabajador que se identificó con su PIN.')

    _uuid_uniq = models.Constraint('unique(uuid, user_id)', 'La operación ya fue recibida.')


class SafetyIncident(models.Model):
    _inherit = 'safety.incident'

    hse_latitude = fields.Float('Latitud', digits=(10, 7))
    hse_longitude = fields.Float('Longitud', digits=(10, 7))
    hse_mobile_uuid = fields.Char('UUID de la app', copy=False, index=True)


class SafetyTrainingAttendance(models.Model):
    _inherit = 'safety.training.attendance'

    hse_signature = fields.Binary('Firma de asistencia', attachment=True)
    hse_signed_on = fields.Datetime('Firmó el')


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    sst_app_enabled = fields.Boolean('Usa la app SST en dispositivos compartidos', groups='hr.group_hr_user',
                                     help='El trabajador aparece en los dispositivos compartidos y se identifica '
                                          'con su PIN, sin usuario de Odoo.')
    # PIN propio de la app, distinto del PIN de empleado de Asistencias y TPV: su huella viaja
    # a los dispositivos compartidos para identificar al trabajador sin señal.
    sst_pin = fields.Char('PIN para la app SST', groups='hr.group_hr_user', copy=False)
    sst_pin_salt = fields.Char(groups='base.group_system', copy=False)

    def write(self, vals):
        res = super().write(vals)
        if 'sst_pin' in vals:
            for emp in self.sudo():
                emp.sst_pin_salt = secrets.token_hex(8)
        return res
