import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import datetime as safe_datetime, safe_eval

_logger = logging.getLogger(__name__)


class HseqRule(models.Model):
    """Regla del motor HSEQ: plazos legales, alertas, escalamiento y bloqueos.

    Los plazos y bloqueos se guardan como datos para que el cliente los ajuste
    y Od.One actualice normas sin desarrollo:

    * Plazo: a los registros que cumplen el dominio se les calcula el
      vencimiento (fecha de referencia + N días hábiles o calendario). Al
      llegar la fecha de aviso se crea una actividad o un mensaje al
      responsable y, pasados los días de escalamiento, otra al jefe.
    * Bloqueo: los módulos llaman a `_hseq_check_blocks(records, event)` antes
      de una operación; si un registro cumple el dominio, se impide.
    """
    _name = 'hseq.rule'
    _description = 'Regla del motor HSEQ'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Regla', required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', index=True,
        help='Vacío: aplica a todas las compañías.')
    norm_id = fields.Many2one('hseq.norm', string='Norma que la exige')
    rule_type = fields.Selection([
        ('deadline', 'Plazo y alerta'),
        ('block', 'Bloqueo'),
    ], string='Tipo', required=True, default='deadline')
    model_id = fields.Many2one('ir.model', string='Modelo', required=True, ondelete='cascade')
    model_name = fields.Char(related='model_id.model', string='Nombre técnico del modelo')
    domain = fields.Char(
        string='Condición', default='[]', required=True,
        help='Registros a los que aplica la regla. En un plazo, debe describir los '
             'registros aún pendientes (p. ej. estado distinto de cerrado).')

    # Plazos
    date_field_id = fields.Many2one(
        'ir.model.fields', string='Fecha de referencia', ondelete='cascade',
        domain="[('model_id', '=', model_id), ('ttype', 'in', ('date', 'datetime'))]")
    days = fields.Integer(string='Plazo (días)')
    day_type = fields.Selection([
        ('business', 'Hábiles'),
        ('calendar', 'Calendario'),
    ], string='Tipo de días', default='business', required=True)
    alert_before = fields.Integer(
        string='Avisar con (días) de anticipación', default=0,
        help='Se cuentan en el mismo tipo de días del plazo.')
    user_field_id = fields.Many2one(
        'ir.model.fields', string='Campo del responsable', ondelete='cascade',
        domain="[('model_id', '=', model_id), ('ttype', '=', 'many2one'), ('relation', '=', 'res.users')]")
    fallback_user_id = fields.Many2one(
        'res.users', string='Responsable por defecto', domain=[('share', '=', False)],
        help='Si el registro no tiene responsable.')
    notify_kind = fields.Selection([
        ('activity', 'Actividad'),
        ('message', 'Mensaje en el registro'),
    ], string='Aviso', default='activity', required=True)
    activity_type_id = fields.Many2one('mail.activity.type', string='Tipo de actividad')
    summary = fields.Char(string='Resumen del aviso')
    note = fields.Html(string='Detalle del aviso')
    escalation_days = fields.Integer(
        string='Escalar al jefe después de (días)',
        help='Días (del mismo tipo) después del vencimiento. 0: no escala.')

    # Bloqueos
    event_code = fields.Char(
        string='Evento', help='Código que usa el módulo al consultar el bloqueo. Las acciones '
                              'HSEQ consultan «hseq.action.open», «hseq.action.submit» y '
                              '«hseq.action.close»; los demás módulos agregan los suyos.')
    block_message = fields.Text(string='Mensaje de bloqueo')

    log_ids = fields.One2many('hseq.rule.log', 'rule_id', string='Ejecuciones')

    @api.constrains('rule_type', 'date_field_id', 'event_code')
    def _check_type_fields(self):
        for rule in self:
            if rule.rule_type == 'deadline' and not rule.date_field_id:
                raise ValidationError(_('La regla de plazo «%s» necesita una fecha de referencia.', rule.name))
            if rule.rule_type == 'block' and not rule.event_code:
                raise ValidationError(_('La regla de bloqueo «%s» necesita el código del evento.', rule.name))

    @api.constrains('domain', 'model_id')
    def _check_domain(self):
        for rule in self:
            try:
                self.env[rule.model_name].search_count(rule._get_domain(), limit=1)
            except Exception as error:  # noqa: BLE001 - se reporta al usuario
                raise ValidationError(_('La condición de la regla «%(rule)s» no es válida: %(error)s',
                                        rule=rule.name, error=error)) from error

    # ------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------
    def _get_domain(self):
        self.ensure_one()
        context = {
            'datetime': safe_datetime,
            'relativedelta': relativedelta,
            'context_today': lambda: fields.Date.context_today(self),
            'uid': self.env.uid,
            'user': self.env.user,
        }
        return safe_eval(self.domain or '[]', context)

    def _company_domain(self, model):
        if self.company_id and 'company_id' in model._fields:
            return [('company_id', '=', self.company_id.id)]
        return []

    def _get_responsible(self, record):
        user = self.env['res.users']
        if self.user_field_id:
            user = record[self.user_field_id.name]
        return user or self.fallback_user_id or record.create_uid

    def _get_manager(self, user):
        employee = user.employee_ids[:1]
        return employee.parent_id.user_id

    def _notify(self, record, user, deadline, escalation=False):
        self.ensure_one()
        summary = self.summary or self.name
        if escalation:
            summary = _('Escalamiento: %s', summary)
        if self.notify_kind == 'activity' and hasattr(record, 'activity_schedule'):
            activity_type = self.activity_type_id or self.env.ref(
                'mail.mail_activity_data_todo', raise_if_not_found=False)
            record.activity_schedule(
                activity_type_id=activity_type.id if activity_type else False,
                summary=summary, note=self.note, user_id=user.id, date_deadline=deadline)
        elif hasattr(record, 'message_post'):
            record.message_post(
                body=self.note or summary, subject=summary,
                partner_ids=user.partner_id.ids, subtype_xmlid='mail.mt_note')

    # ------------------------------------------------------------------
    # Plazos
    # ------------------------------------------------------------------
    @api.model
    def _cron_evaluate(self):
        for rule in self.search([('rule_type', '=', 'deadline')]):
            try:
                with self.env.cr.savepoint():
                    rule._evaluate_deadline()
            except Exception:  # noqa: BLE001 - una regla mala no detiene las demás
                _logger.exception('Error al evaluar la regla HSEQ %s', rule.id)

    def _evaluate_deadline(self, today=None):
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        Holiday = self.env['hseq.holiday']
        Model = self.env[self.model_name].sudo()
        date_field = self.date_field_id.name
        limit = today
        if self.date_field_id.ttype == 'datetime':
            limit = fields.Datetime.end_of(fields.Datetime.to_datetime(today), 'day')
        domain = self._get_domain() + self._company_domain(Model) + [
            (date_field, '!=', False), (date_field, '<=', limit)]
        logs = {log.res_id: log for log in self.log_ids}
        done_ids = [res_id for res_id, log in logs.items()
                    if log.escalated or not self.escalation_days]
        if done_ids:
            domain.append(('id', 'not in', done_ids))
        Log = self.env['hseq.rule.log'].sudo()
        for record in Model.search(domain):
            reference = fields.Date.to_date(record[date_field])
            deadline = Holiday.add_days(reference, self.days, self.day_type)
            log = logs.get(record.id)
            if not log:
                notify_on = Holiday.add_days(deadline, -self.alert_before, self.day_type)
                if today >= notify_on:
                    user = self._get_responsible(record)
                    self._notify(record, user, deadline)
                    Log.create({'rule_id': self.id, 'res_model': self.model_name,
                                'res_id': record.id, 'deadline': deadline})
            elif self.escalation_days and not log.escalated:
                escalate_on = Holiday.add_days(deadline, self.escalation_days, self.day_type)
                if today >= escalate_on:
                    user = self._get_responsible(record)
                    manager = self._get_manager(user) or self.fallback_user_id or user
                    self._notify(record, manager, today, escalation=True)
                    log.write({'escalated': True, 'escalation_date': today})

    # ------------------------------------------------------------------
    # Bloqueos
    # ------------------------------------------------------------------
    @api.model
    def _hseq_check_blocks(self, records, event_code):
        """Lanza UserError si algún registro cumple una regla de bloqueo del evento."""
        if not records:
            return
        rules = self.sudo().search([
            ('rule_type', '=', 'block'), ('event_code', '=', event_code),
            ('model_id.model', '=', records._name),
        ])
        for rule in rules:
            domain = rule._get_domain() + rule._company_domain(records) + [('id', 'in', records.ids)]
            blocked = records.sudo().search(domain)
            if blocked:
                raise UserError(rule.block_message or _(
                    'Operación bloqueada por la regla HSEQ «%(rule)s»: %(records)s',
                    rule=rule.name, records=', '.join(blocked.mapped('display_name'))))

    def action_run_now(self):
        for rule in self.filtered(lambda r: r.rule_type == 'deadline'):
            rule._evaluate_deadline()
        return True


class HseqRuleLog(models.Model):
    _name = 'hseq.rule.log'
    _description = 'Ejecución de regla HSEQ'
    _order = 'id desc'

    rule_id = fields.Many2one('hseq.rule', string='Regla', required=True, ondelete='cascade', index=True)
    res_model = fields.Char(string='Modelo', required=True)
    res_id = fields.Many2oneReference(string='Registro', model_field='res_model', required=True, index=True)
    deadline = fields.Date(string='Vencimiento')
    escalated = fields.Boolean(string='Escalada')
    escalation_date = fields.Date(string='Fecha de escalamiento')

    _rule_record_unique = models.Constraint(
        'unique(rule_id, res_id)',
        'La regla ya se aplicó a ese registro.',
    )
