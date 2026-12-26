# -*- coding: utf-8 -*-
import base64
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..lib.pila_xlsx import build_xlsx


class HrContributionForm(models.Model):
    _inherit = 'hr.contribution.form'

    pila_finding_ids = fields.One2many('hr.pila.review.finding', 'contribution_id', 'Hallazgos de revisión')
    pila_open_finding_ids = fields.One2many('hr.pila.review.finding', 'contribution_id', 'Hallazgos abiertos',
                                            domain=[('state', '=', 'open')])
    pila_query_ids = fields.One2many('hr.pila.ai.query', 'contribution_id', 'Consultas al asistente')
    pila_query_count = fields.Integer('Consultas', compute='_compute_pila_query_count')
    pila_ai_request = fields.Text('Última solicitud enviada a la IA', readonly=True, copy=False,
                                  groups='hr_payroll_co.manager_payslip')
    pila_review_date = fields.Datetime('Última revisión', readonly=True, copy=False)
    pila_review_user_id = fields.Many2one('res.users', 'Revisado por', readonly=True, copy=False)
    pila_review_unsupported = fields.Char('Reglas sin norma vigente', readonly=True, copy=False)
    pila_error_count = fields.Integer('Errores de revisión', compute='_compute_pila_counts')
    pila_warning_count = fields.Integer('Advertencias', compute='_compute_pila_counts')
    pila_info_count = fields.Integer('Informativos', compute='_compute_pila_counts')
    pila_ai_count = fields.Integer('Sugerencias IA', compute='_compute_pila_counts')
    pila_review_status = fields.Selection([
        ('not_reviewed', 'Sin revisar'), ('errors', 'Con errores'), ('warnings', 'Con advertencias'), ('ok', 'Revisada sin errores'),
    ], 'Estado de revisión', compute='_compute_pila_counts')
    pila_ai_summary = fields.Text('Conclusión del asistente IA', readonly=True, copy=False)
    pila_ai_provider = fields.Char('Proveedor IA', readonly=True, copy=False)
    pila_ai_model = fields.Char('Modelo IA', readonly=True, copy=False)
    pila_ai_date = fields.Datetime('Fecha análisis IA', readonly=True, copy=False)
    pila_review_file = fields.Binary('Excel de revisión', readonly=True, copy=False, attachment=True)
    pila_review_file_name = fields.Char(copy=False)

    @api.depends('pila_finding_ids.state', 'pila_finding_ids.severity', 'pila_review_date')
    def _compute_pila_counts(self):
        for rec in self:
            open_f = rec.pila_finding_ids.filtered(lambda f: f.state == 'open')
            rec.pila_error_count = len(open_f.filtered(lambda f: f.severity == 'error'))
            rec.pila_warning_count = len(open_f.filtered(lambda f: f.severity == 'warning'))
            rec.pila_info_count = len(open_f.filtered(lambda f: f.severity == 'info'))
            rec.pila_ai_count = len(open_f.filtered(lambda f: f.source == 'ai'))
            if not rec.pila_review_date:
                rec.pila_review_status = 'not_reviewed'
            elif rec.pila_error_count:
                rec.pila_review_status = 'errors'
            elif rec.pila_warning_count:
                rec.pila_review_status = 'warnings'
            else:
                rec.pila_review_status = 'ok'

    def _compute_pila_query_count(self):
        data = self.env['hr.pila.ai.query']._read_group([('contribution_id', 'in', self.ids)], ['contribution_id'], ['__count'])
        counts = {f.id: c for f, c in data}
        for rec in self:
            rec.pila_query_count = counts.get(rec.id, 0)

    # ------------------------------------------------------------------ #
    # Acciones
    # ------------------------------------------------------------------ #
    def _check_lines(self):
        for rec in self:
            if not rec.contribution_line_ids:
                raise UserError(_('Calcule la planilla %s antes de revisarla.') % rec.name)

    def action_pila_review(self):
        self._check_lines()
        engine = self.env['hr.pila.review.engine']
        for rec in self:
            ds, _findings, _calc = engine.run(rec)
            rec.write({
                'pila_review_date': fields.Datetime.now(),
                'pila_review_user_id': self.env.user.id,
                'pila_review_unsupported': ', '.join(ds.get('unsupported_rules') or []) or False,
            })
        return self._action_show_findings()

    def action_pila_review_xlsx(self):
        self.ensure_one()
        self._check_lines()
        engine = self.env['hr.pila.review.engine']
        # Siempre se re-ejecutan las reglas: el Excel refleja el estado actual (los hallazgos resueltos se conservan)
        ds, _rule_findings, calc = engine.run(self)
        self.write({'pila_review_date': fields.Datetime.now(), 'pila_review_user_id': self.env.user.id,
                    'pila_review_unsupported': ', '.join(ds.get('unsupported_rules') or []) or False})
        findings = engine.findings_for_excel(self)
        ai = {'summary': self.pila_ai_summary, 'provider': self.pila_ai_provider, 'model': self.pila_ai_model,
              'date': fields.Datetime.to_string(self.pila_ai_date) if self.pila_ai_date else ''}
        content = build_xlsx(ds, findings, calc, ai=ai)
        name = 'Revision_%s_%s.xlsx' % (self.name, re.sub(r'[^0-9A-Za-z]+', '-', ds['form']['period'] or ''))
        self.write({'pila_review_file': base64.b64encode(content), 'pila_review_file_name': name})
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/hr.contribution.form/%s/pila_review_file/%s?download=true' % (self.id, name),
            'target': 'self',
        }

    def action_pila_review_ai(self):
        self._check_lines()
        for rec in self:
            self.env['hr.pila.ai'].analyze_form(rec)
            rec.write({'pila_review_date': fields.Datetime.now(), 'pila_review_user_id': self.env.user.id})
        return self._action_show_findings()

    def _action_show_findings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Hallazgos de %s') % self.name,
            'res_model': 'hr.pila.review.finding',
            'view_mode': 'list,form',
            'domain': [('contribution_id', '=', self.id)],
            'context': {'search_default_open': 1, 'default_contribution_id': self.id},
        }

    def action_view_pila_findings(self):
        return self._action_show_findings()

    def action_pila_ask_ai(self):
        """Consulta libre al asistente sobre la planilla (errores, empleados, normas)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hr.pila.ai.query', 'view_mode': 'form', 'target': 'new',
            'name': _('Consultar al asistente'),
            'context': {'default_contribution_id': self.id, 'default_company_id': self.company_id.id},
        }

    def action_view_pila_queries(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hr.pila.ai.query', 'view_mode': 'list,form',
                'name': _('Consultas al asistente'), 'domain': [('contribution_id', '=', self.id)],
                'context': {'default_contribution_id': self.id, 'default_company_id': self.company_id.id}}

    # ------------------------------------------------------------------ #
    # Bloqueo opcional: no generar archivo ni causar con errores abiertos
    # ------------------------------------------------------------------ #
    def _pila_check_block(self):
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param('hr_pila_review.block_on_errors') in (False, None, '', 'False', '0'):
            return
        for rec in self:
            if rec.pila_review_status == 'not_reviewed':
                raise UserError(_('La planilla %s no ha sido revisada. Ejecute "Revisar PILA" antes de continuar.') % rec.name)
            if rec.pila_error_count:
                raise UserError(_('La planilla %s tiene %d errores abiertos en la revisión. Corríjalos, '
                                  'o descártelos con justificación, antes de continuar.') % (rec.name, rec.pila_error_count))

    def set_file_pila(self):
        self._pila_check_block()
        return super().set_file_pila()

    def to_paid(self):
        self._pila_check_block()
        return super().to_paid()

    def compute_pila(self):
        res = super().compute_pila()
        # Al recalcular, los hallazgos abiertos de reglas quedan desactualizados
        self.env['hr.pila.review.finding'].sudo().search([
            ('contribution_id', 'in', self.ids), ('state', '=', 'open')]).unlink()
        self.write({'pila_review_date': False})
        return res
