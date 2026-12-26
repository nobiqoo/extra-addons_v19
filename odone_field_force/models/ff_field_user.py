# -*- coding: utf-8 -*-
import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, UserError, ValidationError

from .ff_tools import get_param

PIN_ITERATIONS = 120_000

ROLES = [
    ('merchandiser', 'Mercaderista'),
    ('promoter', 'Impulsador'),
    ('supervisor', 'Supervisor'),
]
# Visitas por día que trae cada rol por defecto (el supervisor es configurable).
DEFAULT_MAX_VISITS = {'merchandiser': 1, 'promoter': 1, 'supervisor': 5}


class FfLoginError(AccessDenied):
    """Error de acceso de la app con un código que la app sabe interpretar."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.app_message = message


class FfFieldUser(models.Model):
    _name = 'ff.field.user'
    _description = 'Usuario de campo'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    document = fields.Char(
        string='Documento', required=True, copy=False, tracking=True,
        help="Número de documento con el que la persona entra a la app.")
    employee_id = fields.Many2one('hr.employee', string='Empleado', ondelete='set null')
    role = fields.Selection(ROLES, string='Rol', required=True, default='merchandiser', tracking=True)
    supervisor_id = fields.Many2one(
        'ff.field.user', string='Supervisor', domain="[('role', '=', 'supervisor')]",
        ondelete='set null', tracking=True)
    team_ids = fields.One2many('ff.field.user', 'supervisor_id', string='Equipo')
    executive_id = fields.Many2one(
        'res.users', string='Ejecutivo comercial', ondelete='set null',
        help="Ejecutivo al que reporta la persona. El ejecutivo que atiende cada orden de surtido "
             "es el del cliente del punto de venta.")
    max_visits_per_day = fields.Integer(
        string='Máximo de visitas por día', compute='_compute_max_visits_per_day',
        store=True, readonly=False,
        help="Mercaderistas e impulsadores están en un punto fijo (1). Para supervisores es configurable.")
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)

    pin_hash = fields.Char(copy=False, groups='odone_field_force.group_ff_admin')
    new_pin = fields.Char(
        string='PIN nuevo', compute='_compute_new_pin', inverse='_inverse_new_pin',
        groups='odone_field_force.group_ff_admin',
        help="Escriba un PIN de 4 a 8 dígitos para asignarlo. No se puede consultar el PIN actual.")
    has_pin = fields.Boolean(string='Tiene PIN', compute='_compute_has_pin', compute_sudo=True)
    failed_attempts = fields.Integer(string='Intentos fallidos', copy=False, readonly=True)
    locked_until = fields.Datetime(string='Bloqueado hasta', copy=False, readonly=True)
    token_ids = fields.One2many('ff.token', 'field_user_id', string='Dispositivos')
    last_sync = fields.Datetime(string='Última sincronización', copy=False, readonly=True)
    consent_version = fields.Char(string='Versión de política aceptada', copy=False, readonly=True)
    consent_date = fields.Datetime(string='Fecha de autorización', copy=False, readonly=True)

    _document_uniq = models.Constraint(
        'unique(document)', 'Ya existe un usuario de campo con ese documento.')

    @api.depends('role')
    def _compute_max_visits_per_day(self):
        for user in self:
            user.max_visits_per_day = DEFAULT_MAX_VISITS.get(user.role, 1)

    def _compute_new_pin(self):
        for user in self:
            user.new_pin = False

    def _inverse_new_pin(self):
        for user in self:
            if user.new_pin:
                user._set_pin(user.new_pin)

    @api.depends('pin_hash')
    def _compute_has_pin(self):
        for user in self:
            user.has_pin = bool(user.pin_hash)

    @api.constrains('document')
    def _check_document(self):
        for user in self:
            if not (user.document or '').strip().isalnum():
                raise ValidationError(_("El documento solo puede tener letras y números, sin espacios ni puntos."))

    @api.constrains('max_visits_per_day')
    def _check_max_visits(self):
        for user in self:
            if user.max_visits_per_day < 1:
                raise ValidationError(_("El máximo de visitas por día debe ser al menos 1."))
            if user.role != 'supervisor' and user.max_visits_per_day != 1:
                raise ValidationError(_(
                    "%s trabaja en un punto fijo: su máximo de visitas por día es 1.", user.name))

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            self.name = self.name or self.employee_id.name
            self.document = self.document or self.employee_id.identification_id

    def write(self, vals):
        res = super().write(vals)
        if vals.get('active') is False:
            # Inactivar a la persona le cierra la sesión en todos sus dispositivos.
            self.sudo().token_ids.write({'active': False})
        return res

    # ------------------------------------------------------------------
    # PIN y tokens
    # ------------------------------------------------------------------
    @api.model
    def _hash_pin(self, pin, salt=None):
        salt = salt or secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac('sha256', pin.encode(), bytes.fromhex(salt), PIN_ITERATIONS)
        return '%s$%s' % (salt, digest.hex())

    def _set_pin(self, pin):
        self.ensure_one()
        pin = (pin or '').strip()
        if not pin.isdigit() or not 4 <= len(pin) <= 8:
            raise ValidationError(_("El PIN debe tener entre 4 y 8 dígitos."))
        self.sudo().write({
            'pin_hash': self._hash_pin(pin),
            'failed_attempts': 0,
            'locked_until': False,
        })
        # Un PIN nuevo invalida las sesiones abiertas con el anterior.
        self.sudo().token_ids.write({'active': False})

    def _check_pin(self, pin):
        self.ensure_one()
        stored = self.sudo().pin_hash
        if not stored or '$' not in stored:
            return False
        salt = stored.split('$', 1)[0]
        return hmac.compare_digest(stored, self._hash_pin(pin or '', salt))

    @api.model
    def _ff_login(self, document, pin, device=None):
        """Valida documento y PIN. Devuelve (usuario de campo, token en claro)."""
        document = (document or '').strip()
        user = self.sudo().with_context(active_test=False).search([('document', '=', document)], limit=1)
        if not user:
            raise FfLoginError('invalid_credentials', _("Documento o PIN incorrecto."))
        if not user.active:
            raise FfLoginError('user_inactive', _(
                "Su usuario está inactivo. Comuníquese con su supervisor o con Mercadeo."))
        now = fields.Datetime.now()
        if user.locked_until and user.locked_until > now:
            minutes = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
            raise FfLoginError('user_locked', _(
                "Usuario bloqueado por intentos fallidos. Intente de nuevo en %s minutos.", minutes))
        if not user._check_pin(pin):
            attempts = user.failed_attempts + 1
            vals = {'failed_attempts': attempts}
            if attempts >= get_param(self.env, 'max_login_attempts'):
                vals.update({
                    'failed_attempts': 0,
                    'locked_until': now + timedelta(minutes=get_param(self.env, 'lock_minutes')),
                })
            # El controlador convierte el error en una respuesta normal, así que el
            # contador queda guardado al cerrar la petición.
            user.write(vals)
            if vals.get('locked_until'):
                raise FfLoginError('user_locked', _(
                    "Usuario bloqueado por intentos fallidos. Intente de nuevo en %s minutos.",
                    get_param(self.env, 'lock_minutes')))
            raise FfLoginError('invalid_credentials', _("Documento o PIN incorrecto."))
        user.write({'failed_attempts': 0, 'locked_until': False})
        token = self.env['ff.token'].sudo()._issue(user, device)
        return user, token

    def action_revoke_tokens(self):
        self.sudo().token_ids.write({'active': False})
        return True

    def action_unlock(self):
        self.sudo().write({'failed_attempts': 0, 'locked_until': False})
        return True

    def action_view_visits(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('odone_field_force.action_ff_visit')
        action['domain'] = [('field_user_id', '=', self.id)]
        action['context'] = {'default_field_user_id': self.id}
        return action

    @api.model
    def action_create_from_employees(self):
        """Crea usuarios de campo a partir de los empleados seleccionados (acción de servidor)."""
        employees = self.env['hr.employee'].browse(self.env.context.get('active_ids', []))
        existing = set(self.with_context(active_test=False).search([]).mapped('document'))
        created = self.browse()
        skipped = []
        for employee in employees:
            document = (employee.identification_id or '').strip()
            if not document or not document.isalnum() or document in existing:
                skipped.append(employee.name)
                continue
            created |= self.create({
                'name': employee.name,
                'document': document,
                'employee_id': employee.id,
                'company_id': employee.company_id.id or self.env.company.id,
            })
            existing.add(document)
        if not created:
            raise UserError(_(
                "No se creó ningún usuario de campo. Revise que los empleados tengan número de "
                "identificación y que no estén creados ya: %s", ', '.join(skipped)))
        action = self.env['ir.actions.act_window']._for_xml_id('odone_field_force.action_ff_field_user')
        action['domain'] = [('id', 'in', created.ids)]
        return action


class FfToken(models.Model):
    _name = 'ff.token'
    _description = 'Sesión de la app por dispositivo'
    _order = 'id desc'

    field_user_id = fields.Many2one('ff.field.user', string='Usuario de campo', required=True, ondelete='cascade')
    token_hash = fields.Char(required=True, index=True, copy=False)
    device = fields.Char(string='Dispositivo')
    last_used = fields.Datetime(string='Último uso')
    expires_at = fields.Datetime(string='Vence', required=True)
    active = fields.Boolean(default=True)

    @api.model
    def _hash(self, token):
        return hashlib.sha256((token or '').encode()).hexdigest()

    @api.model
    def _issue(self, field_user, device=None):
        token = secrets.token_urlsafe(32)
        self.create({
            'field_user_id': field_user.id,
            'token_hash': self._hash(token),
            'device': (device or '')[:120],
            'last_used': fields.Datetime.now(),
            'expires_at': fields.Datetime.now() + timedelta(days=get_param(self.env, 'token_days')),
        })
        return token

    @api.model
    def _authenticate(self, token):
        """Devuelve el registro del token o lanza FfLoginError."""
        record = self.sudo().with_context(active_test=False).search(
            [('token_hash', '=', self._hash(token))], limit=1) if token else self.browse()
        if not record:
            raise FfLoginError('invalid_token', _("La sesión no es válida. Inicie sesión de nuevo."))
        # Primero el usuario: al inactivarlo se cierran sus sesiones y debe saber por qué.
        if not record.field_user_id.active:
            raise FfLoginError('user_inactive', _(
                "Su usuario está inactivo. Comuníquese con su supervisor o con Mercadeo."))
        if not record.active:
            raise FfLoginError('invalid_token', _("La sesión no es válida. Inicie sesión de nuevo."))
        now = fields.Datetime.now()
        if record.expires_at < now:
            raise FfLoginError('invalid_token', _("La sesión venció. Inicie sesión de nuevo."))
        # Se renueva con el uso, a lo sumo una vez por hora para no escribir en cada petición.
        if not record.last_used or (now - record.last_used) > timedelta(hours=1):
            record.write({
                'last_used': now,
                'expires_at': now + timedelta(days=get_param(self.env, 'token_days')),
            })
        return record

    @api.autovacuum
    def _gc_tokens(self):
        limit = fields.Datetime.now() - timedelta(days=30)
        self.sudo().with_context(active_test=False).search([('expires_at', '<', limit)]).unlink()
