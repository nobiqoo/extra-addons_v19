"""Use visible outgoing chatter records as evidence of contact."""
from bisect import bisect_left
from collections import defaultdict

from odoo import fields, _
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain


MESSAGE_FIELDS = ['res_id', 'author_id', 'date']
NOTIFICATION_FIELDS = ['mail_message_id', 'res_partner_id']
MAX_CONTACT_ROWS = 100_000


def supports_first_sent_email(source):
    if source.model_name not in source.env:
        return False
    Model = source.env[source.model_name]
    relation = Model._fields.get('message_ids')
    return bool(relation and relation.type == 'one2many' and relation.comodel_name == 'mail.message')


def can_read_first_sent_email(source):
    if not supports_first_sent_email(source):
        return False
    checks = {
        source.model_name: ['id'],
        'mail.message': MESSAGE_FIELDS + ['model', 'message_type', 'is_internal', 'subtype_id', 'mail_activity_type_id'],
        'mail.message.subtype': ['internal'],
        'mail.notification': NOTIFICATION_FIELDS + ['notification_type', 'notification_status'],
        'res.partner': ['id'],
    }
    for name, paths in checks.items():
        Model = source.env[name]
        if not Model.has_access('read') or not all(
            (field := Model._fields.get(path)) and Model._has_field_access(field, 'read') for path in paths
        ):
            return False
    return True


def _read_contact_rows(Model, domain, paths):
    records = Model.search_fetch(domain, paths, limit=MAX_CONTACT_ROWS + 1)
    if len(records) > MAX_CONTACT_ROWS:
        raise ValidationError(_('Acote el período para consultar hasta 100.000 registros de contacto.'))
    return records


class SentEmailDates:
    """Index only the visible timestamps with native successful-send evidence."""

    def __init__(self, source, records):
        if not can_read_first_sent_email(source):
            raise AccessError(_('No tiene permiso para consultar los mensajes de esta fuente.'))
        self.dates = defaultdict(list)
        if not records:
            return
        if len(records) > MAX_CONTACT_ROWS:
            raise ValidationError(_('Acote el período para consultar hasta 100.000 registros de contacto.'))
        env = source.env
        messages = _read_contact_rows(env['mail.message'], [
            ('model', '=', source.model_name), ('res_id', 'in', records.ids), ('date', '!=', False),
            ('message_type', '=', 'comment'), ('is_internal', '=', False),
            ('subtype_id', 'any', [('internal', '=', False)]), ('mail_activity_type_id', '=', False),
            ('author_id', '!=', False),
        ], MESSAGE_FIELDS)
        if not messages:
            return
        notifications = _read_contact_rows(env['mail.notification'], [
            ('mail_message_id', 'in', messages.ids), ('res_partner_id', '!=', False),
            ('notification_type', '=', 'email'), ('notification_status', '=', 'sent'),
        ], NOTIFICATION_FIELDS)
        # Restrict the evidence to contacts the reader can see. Do not fetch
        # message bodies, subjects, or email addresses.
        partners = env['res.partner'].with_context(active_test=False).search(
            Domain('id', 'in', (notifications.res_partner_id | messages.author_id).ids))
        allowed = set(partners.ids)
        by_message = {message.id: message for message in messages}
        for notification in notifications:
            message = by_message[notification.mail_message_id.id]
            author, recipient = message.author_id.id, notification.res_partner_id.id
            if author != recipient and author in allowed and recipient in allowed:
                self.dates[message.res_id, author, recipient].append(message.date)
        for values in self.dates.values():
            values.sort()

    def first(self, record_id, recipient, author, since):
        dates = self.dates.get((record_id, author, recipient))
        if not dates:
            return None
        index = bisect_left(dates, since)
        return dates[index] if index < len(dates) else None
