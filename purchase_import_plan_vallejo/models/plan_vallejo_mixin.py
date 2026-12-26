# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

TOLERANCE = 0.005


class PlanVallejoBlockMixin(models.AbstractModel):
    """Bloqueo por exceso de cupo y trazabilidad de la autorización.

    Lo heredan los documentos sobre los que se valida el cupo (orden de
    compra e importación).
    """
    _name = 'plan.vallejo.block.mixin'
    _description = 'Bloqueo por exceso de cupo Plan Vallejo'

    plan_vallejo_blocked = fields.Boolean(
        string='Bloqueada por Plan Vallejo', copy=False, readonly=True)
    plan_vallejo_block_message = fields.Text(
        string='Detalle del bloqueo Plan Vallejo', copy=False, readonly=True)
    plan_vallejo_pending_excess = fields.Json(copy=False, readonly=True)
    plan_vallejo_authorized_excess = fields.Json(copy=False, readonly=True)
    plan_vallejo_validated = fields.Json(
        copy=False, readonly=True,
        help='Valor por asignación que la operación ya tiene aceptado.')
    plan_vallejo_authorized_by = fields.Many2one(
        'res.users', string='Exceso autorizado por', copy=False, readonly=True)
    plan_vallejo_authorized_date = fields.Datetime(
        string='Fecha de autorización del exceso', copy=False, readonly=True)

    def _plan_vallejo_build_message(self, infos):
        """Mensaje con el detalle de cada asignación que se excede."""
        blocks = []
        for info in infos:
            if info['excess'] <= TOLERANCE:
                continue
            alloc = info['allocation']
            cur = alloc.currency_id

            def fmt(value, cur=cur):
                return formatLang(self.env, value, currency_obj=cur)

            blocks.append('\n'.join([
                _('Asignación: %s', alloc.display_name),
                _('Valor asignado: %s', fmt(info['assigned'])),
                _('Valor utilizado: %s', fmt(info['used'])),
                _('Valor comprometido: %s', fmt(info['committed'])),
                _('Saldo disponible: %s', fmt(info['available'])),
                _('Valor de la nueva operación: %s', fmt(info['new_amount'])),
                _('Valor del exceso: %s', fmt(info['excess'])),
            ]))
        return '\n\n'.join(blocks)

    def _plan_vallejo_evaluate(self, infos):
        """Bloquea o libera el documento según el exceso de cupo.

        :param infos: lista de dicts devueltos por
            ``plan.vallejo.allocation._plan_vallejo_info``
        :return: True si la operación puede continuar
        """
        self.ensure_one()
        authorized = self.plan_vallejo_authorized_excess or {}
        pending = [
            info for info in infos
            if info['excess'] > authorized.get(str(info['allocation'].id), 0.0) + TOLERANCE
        ]
        if pending:
            self.write({
                'plan_vallejo_blocked': True,
                'plan_vallejo_block_message': self._plan_vallejo_build_message(pending),
                'plan_vallejo_pending_excess': {
                    str(i['allocation'].id): i['excess'] for i in infos if i['excess'] > TOLERANCE},
            })
            return False
        vals = {'plan_vallejo_validated': {
            str(info['allocation'].id): info['new_amount'] for info in infos}}
        if self.plan_vallejo_blocked:
            vals.update({
                'plan_vallejo_blocked': False,
                'plan_vallejo_block_message': False,
                'plan_vallejo_pending_excess': False,
            })
        self.write(vals)
        return True

    def _plan_vallejo_blocked_notification(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Bloqueada por Plan Vallejo'),
                'message': self.plan_vallejo_block_message,
                'type': 'danger',
                'sticky': True,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_plan_vallejo_authorize(self):
        """Libera el bloqueo por exceso de cupo (solo grupo autorizado)."""
        if not self.env.user.has_group('purchase_import_plan_vallejo.group_plan_vallejo_authorize'):
            raise UserError(_(
                'Solo los usuarios del grupo "Autorizar exceso Plan Vallejo" '
                'pueden liberar una operación bloqueada por falta de cupo.'))
        for record in self:
            if not record.plan_vallejo_blocked:
                continue
            authorized = dict(record.plan_vallejo_authorized_excess or {})
            for key, excess in (record.plan_vallejo_pending_excess or {}).items():
                authorized[key] = max(authorized.get(key, 0.0), excess)
            message = record.plan_vallejo_block_message or ''
            record.write({
                'plan_vallejo_blocked': False,
                'plan_vallejo_authorized_excess': authorized,
                'plan_vallejo_authorized_by': self.env.user.id,
                'plan_vallejo_authorized_date': fields.Datetime.now(),
            })
            lines = [_(
                'Exceso de cupo Plan Vallejo autorizado por %(user)s en el documento %(doc)s.',
                user=self.env.user.name, doc=record.display_name)]
            lines += message.split('\n')
            record.message_post(body=Markup('<br/>').join(lines))
        return True
