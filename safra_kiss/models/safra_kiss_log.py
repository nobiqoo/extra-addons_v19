# -*- coding: utf-8 -*-
import json
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


class SafraKissLog(models.Model):
    """Bitácora de la integración Odoo ↔ KISS.

    * Entrada (KISS → Odoo): cada llamada de escritura a safra.kiss.api queda registrada con su request_id.
      Un reintento con el mismo (método, request_id) devuelve la respuesta guardada sin repetir la transacción.
    * Salida (Odoo → KISS): avisos pendientes (p. ej. rollo en mesa) que un cron reintenta si KISS no responde.
    """
    _name = 'safra.kiss.log'
    _description = 'Bitácora de integración KISS'
    _order = 'id desc'
    _rec_name = 'metodo'

    direccion = fields.Selection([('entrada', 'KISS → Odoo'), ('salida', 'Odoo → KISS')], string='Dirección',
                                 required=True, default='entrada', readonly=True)
    metodo = fields.Char(string='Método', required=True, index=True, readonly=True)
    request_id = fields.Char(string='Request ID', index=True, readonly=True)
    estado = fields.Selection([('ok', 'OK'), ('error', 'Error'), ('pendiente', 'Pendiente')], required=True,
                              default='ok', index=True, readonly=True)
    payload = fields.Text(string='Petición', readonly=True)
    respuesta = fields.Text(readonly=True)
    error = fields.Text(readonly=True)
    intentos = fields.Integer(default=0, readonly=True)
    proximo_intento = fields.Datetime(string='Próximo intento', readonly=True)
    res_model = fields.Char(string='Modelo del documento', readonly=True)
    res_id = fields.Integer(string='Id del documento', readonly=True)
    usuario_id = fields.Many2one('res.users', string='Usuario', default=lambda self: self.env.user, readonly=True)
    documento = fields.Reference(selection='_selection_documento', compute='_compute_documento',
                                 help='Documento de Odoo al que se refiere el aviso (p. ej. el traslado validado).')
    error_resumen = fields.Char(string='Error (resumen)', compute='_compute_error_resumen')
    payload_legible = fields.Text(string='Petición (legible)', compute='_compute_legible')
    respuesta_legible = fields.Text(string='Respuesta (legible)', compute='_compute_legible')

    # La bitácora es un registro de auditoría: solo cambian los datos del envío de un aviso a KISS.
    CAMPOS_DEL_ENVIO = {'estado', 'respuesta', 'error', 'intentos', 'proximo_intento'}

    _unico_ok = models.UniqueIndex(
        "(metodo, request_id) WHERE (estado = 'ok' AND request_id IS NOT NULL AND direccion = 'entrada')",
        'Esta operación ya fue registrada con ese request_id.',
    )

    @api.model
    def _selection_documento(self):
        return [(m.model, m.name) for m in self.env['ir.model'].sudo().search([])]

    @api.depends('res_model', 'res_id')
    def _compute_documento(self):
        for log in self:
            ok = log.res_model and log.res_id and log.res_model in self.env
            log.documento = '%s,%s' % (log.res_model, log.res_id) if ok else False

    @api.depends('error')
    def _compute_error_resumen(self):
        for log in self:
            texto = (log.error or '').strip()
            destino = re.search(r"host='([^']+)', port=(\d+)", texto)
            if destino and ('Max retries exceeded' in texto or 'Connection refused' in texto):
                texto = _('No se pudo conectar con KISS (%(host)s:%(port)s).', host=destino[1], port=destino[2])
            elif destino and 'timed out' in texto:
                texto = _('KISS no respondió a tiempo (%(host)s:%(port)s).', host=destino[1], port=destino[2])
            texto = texto.splitlines()[0] if texto else ''
            log.error_resumen = texto[:160] + ('…' if len(texto) > 160 else '')

    @api.depends('payload', 'respuesta')
    def _compute_legible(self):
        for log in self:
            log.payload_legible = self._legible(log.payload)
            log.respuesta_legible = self._legible(log.respuesta)

    @api.model
    def _legible(self, texto):
        if not texto:
            return False
        try:
            return json.dumps(json.loads(texto), indent=2, ensure_ascii=False)
        except ValueError:
            return texto

    def write(self, vals):
        if vals and (not self.env.su or set(vals) - self.CAMPOS_DEL_ENVIO):
            raise UserError(_('La bitácora de KISS no se puede modificar: es el registro de auditoría de la integración.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_nunca(self):
        raise UserError(_('La bitácora de KISS no se puede borrar: es el registro de auditoría de la integración.'))

    @api.model
    def _dump(self, valor):
        try:
            return json.dumps(valor, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(valor)

    @api.model
    def _registrar_error(self, metodo, request_id, payload, error):
        """Guarda el error en una transacción aparte: la de la petición se revierte."""
        try:
            with self.env.registry.cursor() as cr:
                env = api.Environment(cr, self.env.uid, self.env.context)
                env['safra.kiss.log'].sudo().create({
                    'metodo': metodo, 'request_id': request_id, 'estado': 'error',
                    'payload': self._dump(payload), 'error': str(error),
                })
        except Exception:  # noqa: BLE001 - la bitácora nunca debe tapar el error original
            _logger.exception('No se pudo registrar el error de integración KISS')

    def action_reintentar(self):
        """Reintenta avisos de salida (Odoo → KISS)."""
        if not self.env.user.has_group('safra_kiss.group_safra_kiss_admin'):
            raise AccessError(_('Solo el Administrador de la integración KISS puede reintentar avisos.'))
        for log in self.filtered(lambda l: l.direccion == 'salida' and l.estado != 'ok'):
            log._enviar_salida()

    def _enviar_salida(self):
        self.ensure_one()
        log = self.sudo()
        client = self.env['safra.kiss.api']._kiss_client()
        datos = json.loads(log.payload or '{}')
        intentos = log.intentos + 1
        try:
            respuesta = client(datos['metodo_http'], datos['ruta'], params=datos.get('params'), json_body=datos.get('json'))
            log.write({'estado': 'ok', 'respuesta': self._dump(respuesta), 'error': False, 'proximo_intento': False,
                       'intentos': intentos})
        except Exception as e:  # noqa: BLE001
            espera = min(2 ** intentos, 60)
            log.write({'estado': 'pendiente', 'error': str(e), 'intentos': intentos,
                       'proximo_intento': fields.Datetime.now() + timedelta(minutes=espera)})

    @api.model
    def _cron_reintentar_salidas(self):
        pendientes = self.search([('direccion', '=', 'salida'), ('estado', '=', 'pendiente'), ('intentos', '<', 10),
                                  '|', ('proximo_intento', '=', False), ('proximo_intento', '<=', fields.Datetime.now())],
                                 limit=200)
        for log in pendientes.sudo():
            log._enviar_salida()
