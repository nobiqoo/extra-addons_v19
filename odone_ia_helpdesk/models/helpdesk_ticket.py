# -*- coding: utf-8 -*-
import base64
import logging

import requests
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

_logger = logging.getLogger(__name__)

# Adjuntos: tope por archivo y total del payload para no exceder el runner
MAX_ATTACHMENT_SIZE = 8 * 1024 * 1024      # 8 MB por adjunto
MAX_PAYLOAD_ATTACHMENTS = 20 * 1024 * 1024  # 20 MB en total


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    ia_diag_state = fields.Selection(
        [
            ('none', 'Sin diagnóstico'),
            ('waiting', 'Esperando diagnóstico'),
            ('done', 'Diagnóstico recibido'),
            ('error', 'Error'),
        ],
        string='Estado diagnóstico IA', default='none', copy=False,
        tracking=True)
    ia_diag_result = fields.Html(
        string='Resultado del análisis', readonly=True, copy=False,
        sanitize_attributes=False)
    ia_job_id = fields.Char(string='Job IA', readonly=True, copy=False)
    ia_branch = fields.Char(string='Rama', readonly=True, copy=False)
    ia_pr_url = fields.Char(string='Pull Request', readonly=True, copy=False)
    ia_has_code_fix = fields.Boolean(
        string='Fix de código', readonly=True, copy=False)
    ia_diag_request_date = fields.Datetime(
        string='Diagnóstico solicitado el', readonly=True, copy=False)
    ia_diag_user_id = fields.Many2one(
        'res.users', string='Solicitado por', readonly=True, copy=False)
    ia_diag_error = fields.Text(
        string='Detalle del error', readonly=True, copy=False)
    ia_is_payroll = fields.Boolean(
        string='Es de nómina', compute='_compute_ia_is_payroll',
        help='Verdadero si el ticket tiene la etiqueta "Nomina"; habilita el '
             'diagnóstico con IA.')

    @api.depends('tag_ids', 'tag_ids.name')
    def _compute_ia_is_payroll(self):
        for ticket in self:
            names = {(tag.name or '').strip().lower()
                     for tag in ticket.tag_ids}
            ticket.ia_is_payroll = bool(names & {'nomina', 'nómina'})

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _ia_get_company(self):
        self.ensure_one()
        return self.company_id or self.env.company

    def _ia_check_config(self):
        company = self._ia_get_company()
        if not company.ia_runner_host or not company.ia_runner_api_key:
            raise UserError(_(
                'El servidor IA no está configurado. Un administrador debe '
                'diligenciar el host y la API key en la compañía %s '
                '(pestaña "Servidor IA").') % company.name)
        return company

    def _ia_headers(self, company):
        return {
            'X-API-Key': company.ia_runner_api_key,
            'Content-Type': 'application/json',
        }

    def _ia_collect_attachments(self):
        """Adjuntos del ticket, en base64, con topes de tamaño."""
        self.ensure_one()
        attachments = self.env['ir.attachment'].search([
            ('res_model', '=', 'helpdesk.ticket'),
            ('res_id', '=', self.id),
        ], order='id')
        result, total, skipped = [], 0, []
        for att in attachments:
            size = att.file_size or 0
            if not att.datas:
                continue
            if size > MAX_ATTACHMENT_SIZE or total + size > MAX_PAYLOAD_ATTACHMENTS:
                skipped.append(att.name)
                continue
            total += size
            result.append({
                'name': att.name or 'adjunto',
                'mimetype': att.mimetype or '',
                'content_b64': att.datas.decode(),
            })
        if skipped:
            _logger.info(
                'Ticket %s: adjuntos omitidos por tamaño: %s',
                self.id, ', '.join(skipped))
        return result

    def _ia_collect_messages(self):
        """Hilo del chatter (comentarios/correos) en orden cronológico.

        Permite a la IA seguir la evolución del caso: en tickets viejos los
        problemas más recientes suelen estar reportados en los comentarios,
        no en la descripción original.
        """
        self.ensure_one()
        messages = self.env['mail.message'].search([
            ('model', '=', 'helpdesk.ticket'),
            ('res_id', '=', self.id),
            ('message_type', 'in', ('comment', 'email', 'auto_comment')),
        ], order='date asc')
        result = []
        for msg in messages:
            text = html2plaintext(msg.body or '').strip()
            if not text:
                continue
            # omitir los mensajes generados por el propio diagnóstico IA
            if text.startswith(('🤖', '✅', 'ℹ️', '❌')):
                continue
            result.append({
                'date': fields.Datetime.to_string(msg.date),
                'author': msg.author_id.name or msg.email_from or 'Desconocido',
                'body': text[:8000],
            })
        return result

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------
    def _ia_check_can_send(self):
        self.ensure_one()
        if not self.env.user.has_group('odone_ia_helpdesk.group_ia_user'):
            raise UserError(_(
                'No tiene permisos para solicitar diagnósticos con IA.'))
        if self.ia_diag_state == 'waiting':
            raise UserError(_(
                'Este ticket ya fue enviado a revisión y está esperando '
                'diagnóstico. No es posible enviarlo de nuevo.'))
        return self._ia_check_config()

    def action_ia_send_diagnosis(self):
        """Abre el wizard para confirmar versión/SSH antes de enviar."""
        self.ensure_one()
        self._ia_check_can_send()
        partner = self.partner_id
        return {
            'type': 'ir.actions.act_window',
            'name': _('Enviar a diagnóstico IA'),
            'res_model': 'odone.ia.send.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_ticket_id': self.id,
                'default_odoo_version': (
                    partner.ia_odoo_version
                    or partner.commercial_partner_id.ia_odoo_version
                    or False),
                'default_ssh_connection': (
                    partner.ssh_connection
                    or partner.commercial_partner_id.ssh_connection
                    or False),
            },
        }

    def _ia_send(self, odoo_version, ssh_connection):
        """Envío efectivo al runner (lo invoca el wizard)."""
        self.ensure_one()
        company = self._ia_check_can_send()

        payload = {
            'ticket_id': self.id,
            'subject': self.name or '',
            'description_text': html2plaintext(self.description or ''),
            'module': 'hr_payroll_co',
            'odoo_version': odoo_version,
            'ssh_connection': ssh_connection,
            'attachments': self._ia_collect_attachments(),
            'messages': self._ia_collect_messages(),
            'ticket_create_date': fields.Datetime.to_string(self.create_date),
        }
        url = company._ia_runner_base_url() + '/api/v1/jobs'
        try:
            response = requests.post(
                url, json=payload, headers=self._ia_headers(company),
                timeout=60)
            data = response.json() if response.content else {}
        except Exception as exc:
            raise UserError(_(
                'No fue posible contactar el servidor IA (%s): %s')
                % (url, exc)) from exc
        if response.status_code != 200 or data.get('status') != 'ok':
            raise UserError(_(
                'El servidor IA rechazó la solicitud: %s')
                % (data.get('message') or response.text[:500]))

        self.write({
            'ia_diag_state': 'waiting',
            'ia_job_id': data['job_id'],
            'ia_branch': 'T%s' % self.id,
            'ia_pr_url': False,
            'ia_has_code_fix': False,
            'ia_diag_error': False,
            'ia_diag_request_date': fields.Datetime.now(),
            'ia_diag_user_id': self.env.user.id,
        })
        self.message_post(body=_(
            '🤖 Ticket enviado a diagnóstico con IA (job %s, versión Odoo %s). '
            'Esperando diagnóstico…') % (data['job_id'], odoo_version))
        return True

    def action_ia_refresh(self):
        """Consulta inmediata del estado del job (botón 'Esperando…')."""
        self.ensure_one()
        if self.ia_diag_state == 'waiting' and self.ia_job_id:
            self._ia_poll_job()
        return True

    def action_ia_open_pr(self):
        self.ensure_one()
        if not self.ia_pr_url:
            raise UserError(_('Este ticket no tiene un Pull Request asociado.'))
        return {
            'type': 'ir.actions.act_url',
            'url': self.ia_pr_url,
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Polling (cron)
    # ------------------------------------------------------------------
    def _cron_ia_poll_jobs(self):
        tickets = self.search([
            ('ia_diag_state', '=', 'waiting'),
            ('ia_job_id', '!=', False),
        ])
        for ticket in tickets:
            try:
                ticket._ia_poll_job()
                self.env.cr.commit()
            except Exception:
                _logger.exception(
                    'Error consultando el job IA del ticket %s', ticket.id)
                self.env.cr.rollback()

    def _ia_poll_job(self):
        self.ensure_one()
        company = self._ia_get_company()
        if not company.ia_runner_host or not company.ia_runner_api_key:
            return
        url = '%s/api/v1/jobs/%s' % (
            company._ia_runner_base_url(), self.ia_job_id)
        try:
            response = requests.get(
                url, headers=self._ia_headers(company), timeout=30)
        except Exception as exc:
            _logger.warning(
                'Ticket %s: runner IA no disponible (%s)', self.id, exc)
            return
        if response.status_code == 404:
            self.write({
                'ia_diag_state': 'error',
                'ia_diag_error': _(
                    'El job %s ya no existe en el servidor IA.') % self.ia_job_id,
            })
            return
        data = response.json() if response.content else {}
        job = (data or {}).get('job') or {}
        state = job.get('state')
        if state in ('pending', 'running'):
            return
        if state == 'done':
            self.write({
                'ia_diag_state': 'done',
                'ia_diag_result': job.get('result_html') or '',
                'ia_pr_url': job.get('pr_url') or False,
                'ia_has_code_fix': job.get('has_code_fix') or False,
                'ia_diag_error': False,
            })
            if job.get('has_code_fix') and job.get('pr_url'):
                body = Markup(_(
                    '✅ Diagnóstico IA recibido. Se aplicó una corrección de '
                    'código en la rama <b>%s</b> y se creó el Pull Request '
                    'para aprobación: <a href="%s" target="_blank">'
                    'Ver Pull Request</a>. Revise la pestaña '
                    '"Diagnóstico IA" del ticket.'
                )) % (job.get('branch') or self.ia_branch, job['pr_url'])
            else:
                body = _(
                    'ℹ️ Diagnóstico IA recibido: no se aplicaron cambios de '
                    'código. Revise la pestaña "Diagnóstico IA" del ticket '
                    'para ver el análisis y los pasos recomendados.')
            partner_ids = self.ia_diag_user_id.partner_id.ids
            self.message_post(body=body, partner_ids=partner_ids)
        elif state == 'error':
            self.write({
                'ia_diag_state': 'error',
                'ia_diag_error': job.get('error') or _('Error desconocido'),
            })
            self.message_post(body=_(
                '❌ El diagnóstico IA terminó con error: %s')
                % (job.get('error') or _('Error desconocido'))[:1000])
