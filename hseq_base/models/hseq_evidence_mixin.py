import hashlib
import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HseqEvidenceMixin(models.AbstractModel):
    """Evidencia con valor probatorio.

    Al cerrar un registro se llama a `_hseq_lock()`: se guarda la huella
    SHA-256 de sus campos y adjuntos y, desde ese momento, el registro no se
    puede modificar ni borrar. La corrección se hace por anulación, con el
    contexto `hseq_lock_bypass` desde el método que la controla.
    """
    _name = 'hseq.evidence.mixin'
    _description = 'Mixin de evidencia HSEQ'

    hseq_locked = fields.Boolean(string='Bloqueado', readonly=True, copy=False)
    hseq_hash = fields.Char(string='Huella SHA-256', readonly=True, copy=False)
    hseq_locked_date = fields.Datetime(string='Fecha de bloqueo', readonly=True, copy=False)
    hseq_locked_by_id = fields.Many2one(
        'res.users', string='Bloqueado por', readonly=True, copy=False)
    hseq_attachment_count = fields.Integer(
        string='Evidencias', compute='_compute_hseq_attachment_count')

    def _compute_hseq_attachment_count(self):
        data = self.env['ir.attachment']._read_group(
            [('res_model', '=', self._name), ('res_id', 'in', self.ids)],
            ['res_id'], ['__count'])
        counts = dict(data)
        for record in self:
            record.hseq_attachment_count = counts.get(record.id, 0)

    # ------------------------------------------------------------------
    # Huella
    # ------------------------------------------------------------------
    def _hseq_hash_fields(self):
        """Campos que entran en la huella. Los modelos pueden ajustarlo."""
        excluded = set(self._hseq_unlocked_fields()) | {
            'id', 'create_uid', 'create_date', 'write_uid', 'write_date',
            'display_name', 'hseq_attachment_count',
        }
        return sorted(
            name for name, field in self._fields.items()
            if field.store and field.type not in ('one2many', 'binary')
            and name not in excluded
        )

    def _hseq_unlocked_fields(self):
        """Campos que se pueden escribir aunque el registro esté bloqueado."""
        return [
            'hseq_locked', 'hseq_hash', 'hseq_locked_date', 'hseq_locked_by_id',
            'message_main_attachment_id', 'message_follower_ids', 'message_ids',
            'activity_ids', 'website_message_ids',
        ]

    def _hseq_compute_hash(self):
        self.ensure_one()
        payload = {}
        for name in self._hseq_hash_fields():
            value = self[name]
            field = self._fields[name]
            if field.type == 'many2one':
                value = value.id
            elif field.type == 'many2many':
                value = sorted(value.ids)
            elif field.type in ('date', 'datetime'):
                value = fields.Datetime.to_string(value) if value else False
            payload[name] = value
        attachments = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_id', '=', self.id),
        ], order='id')
        payload['__attachments__'] = [
            [att.name, att.checksum] for att in attachments
        ]
        data = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(data.encode('utf-8')).hexdigest()

    def _hseq_lock(self):
        for record in self:
            record.with_context(hseq_lock_bypass=True).write({
                'hseq_hash': record._hseq_compute_hash(),
                'hseq_locked': True,
                'hseq_locked_date': fields.Datetime.now(),
                'hseq_locked_by_id': self.env.user.id,
            })

    def _hseq_unlock(self):
        self.with_context(hseq_lock_bypass=True).write({
            'hseq_locked': False,
            'hseq_hash': False,
            'hseq_locked_date': False,
            'hseq_locked_by_id': False,
        })

    def action_hseq_check_integrity(self):
        self.ensure_one()
        if not self.hseq_locked:
            raise UserError(_('El registro no está bloqueado: no tiene huella que verificar.'))
        if self._hseq_compute_hash() == self.hseq_hash:
            message, kind = _('La evidencia está íntegra: la huella coincide.'), 'success'
        else:
            message, kind = _('La evidencia fue alterada después del cierre: la huella no coincide.'), 'danger'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'message': message, 'type': kind, 'sticky': kind == 'danger'},
        }

    # ------------------------------------------------------------------
    # Bloqueo de escritura y borrado
    # ------------------------------------------------------------------
    def write(self, vals):
        if not self.env.context.get('hseq_lock_bypass'):
            protected = set(vals) - set(self._hseq_unlocked_fields())
            if protected and any(self.mapped('hseq_locked')):
                raise UserError(_(
                    'El registro está cerrado y bloqueado como evidencia; no se puede modificar. '
                    'Si hay un error, anúlelo y cree uno nuevo.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_hseq_locked(self):
        if any(self.mapped('hseq_locked')):
            raise UserError(_('No se puede borrar un registro bloqueado como evidencia.'))
