# -*- coding: utf-8 -*-
from collections import Counter

from odoo import _, api, fields, models

MAX_ISSUES = 3000


class MagMediaRun(models.Model):
    _name = 'mag.media.run'
    _description = 'Ejecución de medios magnéticos'
    _order = 'create_date desc, id desc'

    name = fields.Char(compute='_compute_name', store=True, string='Ejecución')
    format_id = fields.Many2one('mag.media', 'Formato', required=True, ondelete='cascade', index=True)
    format_code = fields.Char(related='format_id.code', store=True, string='Código')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    tax_year = fields.Integer('Año gravable', aggregator=None)
    date_from = fields.Date('Desde')
    date_to = fields.Date('Hasta')
    user_id = fields.Many2one('res.users', 'Usuario', default=lambda self: self.env.user)
    engine = fields.Selection([('sql', 'Consulta SQL'), ('spec', 'Especificación de columnas')], string='Motor')
    kind = fields.Selection([('export', 'Exportación'), ('validation', 'Solo validación')], string='Tipo',
                            default='export')
    row_count = fields.Integer('Filas')
    minor_count = fields.Integer('Filas de cuantías menores')
    alert_count = fields.Integer('Alertas de datos')
    validation_count = fields.Integer('Hallazgos de validación')
    comparison_count = fields.Integer('Diferencias entre motores')
    attachment_id = fields.Many2one('ir.attachment', 'Archivo', ondelete='set null')
    totals = fields.Text('Totales por columna')
    issue_ids = fields.One2many('mag.media.run.issue', 'run_id', string='Hallazgos')
    note = fields.Text('Nota')

    @api.depends('format_id', 'date_to', 'create_date')
    def _compute_name(self):
        for run in self:
            run.name = '%s · %s · %s' % (
                run.format_id.code or '', run.tax_year or '',
                fields.Datetime.to_string(run.create_date or fields.Datetime.now())[:16])

    @api.model
    def _create_from_export(self, report, date_from, date_to, rows, alerts, validation, attachment,
                            comparison=None):
        amount_cols = [c.name for c in report.column_ids if c.source == 'amount' or c.col_type == 'amount']
        totals = {}
        for row in rows:
            for name in amount_cols:
                value = row.get(name)
                if isinstance(value, (int, float)):
                    totals[name] = totals.get(name, 0.0) + value
        id_col = next((c.name for c in report.column_ids if c.source == 'vat' or c.col_type == 'id'), None)
        issues = []
        for alert in alerts[:MAX_ISSUES]:
            issues.append((0, 0, {
                'kind': 'alert', 'severity': 'warning', 'row': str(alert.get('fila') or ''),
                'column': alert.get('columna') or '', 'value': str(alert.get('valor') or '')[:200],
                'message': alert.get('problema') or ''}))
        for item in validation.get('issues', [])[:MAX_ISSUES]:
            issues.append((0, 0, {
                'kind': 'validation', 'severity': item.get('severidad') or 'warning',
                'category': item.get('tipo') or '', 'account': item.get('cuenta') or '',
                'value': str(item.get('valor') or '')[:200], 'message': item.get('problema') or ''}))
        for item in validation.get('balance', []):
            if item.get('diferencia'):
                issues.append((0, 0, {
                    'kind': 'balance', 'severity': 'info', 'category': 'cuadre',
                    'account': '%s %s' % (item['grupo'], item['nombre'] or ''),
                    'value': str(item['diferencia']),
                    'message': _('Balanza %(b)s, reportado %(r)s, diferencia %(d)s. Sin relacionar: %(s)s',
                                 b=item['balanza'], r=item['reportado'], d=item['diferencia'],
                                 s=item['cuentas sin relacionar'] or '-')}))
        run = self.create({
            'format_id': report.id,
            'tax_year': report.tax_year or date_to.year,
            'date_from': date_from,
            'date_to': date_to,
            'engine': report.engine,
            'kind': 'export' if attachment else 'validation',
            'row_count': len(rows),
            'minor_count': len([r for r in rows if id_col and str(r.get(id_col) or '') == '222222222']),
            'alert_count': len(alerts),
            'validation_count': len(validation.get('issues', [])),
            'comparison_count': len(comparison or []),
            'attachment_id': attachment.id or False,
            'totals': '\n'.join('%s: %s' % (k, round(v, 2)) for k, v in totals.items()),
            'issue_ids': issues,
        })
        return run

    def _open_form(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mag.media.run',
            'res_id': self.id,
            'views': [[False, 'form']],
            'target': 'current',
        }

    def action_download(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % self.attachment_id.id,
                'target': 'self'}

    def _summary(self, limit=15):
        """Resumen sin datos de terceros: problemas agrupados y cantidades."""
        self.ensure_one()
        counter = Counter((i.kind, i.category or i.column or '', i.message) for i in self.issue_ids)
        return {
            'formato': self.format_id.display_name,
            'año': self.tax_year,
            'periodo': '%s a %s' % (self.date_from, self.date_to),
            'motor': self.engine,
            'filas': self.row_count,
            'cuantias_menores': self.minor_count,
            'alertas': self.alert_count,
            'hallazgos': self.validation_count,
            'totales': self.totals,
            'problemas_frecuentes': [
                {'tipo': k[0], 'columna_o_categoria': k[1], 'problema': k[2], 'veces': n}
                for k, n in counter.most_common(limit)],
        }


class MagMediaRunIssue(models.Model):
    _name = 'mag.media.run.issue'
    _description = 'Hallazgo de una ejecución de medios magnéticos'
    _order = 'run_id, id'

    run_id = fields.Many2one('mag.media.run', required=True, ondelete='cascade', index=True)
    kind = fields.Selection([('alert', 'Alerta de datos'), ('validation', 'Validación'), ('balance', 'Cuadre')],
                            string='Tipo', required=True)
    severity = fields.Selection([('info', 'Información'), ('warning', 'Advertencia'), ('error', 'Error')],
                                string='Severidad', default='warning')
    category = fields.Char('Categoría')
    row = fields.Char('Fila')
    column = fields.Char('Columna')
    account = fields.Char('Cuenta')
    value = fields.Char('Valor')
    message = fields.Char('Problema')

    def action_create_lesson(self):
        """Convierte el hallazgo en una lección para el equipo y el asistente."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mag.media.lesson',
            'views': [[False, 'form']],
            'target': 'new',
            'context': {
                'default_name': (self.message or '')[:80],
                'default_kind': 'calc',
                'default_origin': 'run',
                'default_format_code': self.run_id.format_code,
                'default_account_prefix': (self.account or '').split(' ')[0] if self.account else False,
                'default_content': _('Hallazgo de la ejecución %(run)s: %(msg)s (%(acc)s). '
                                     'Qué hacer: ', run=self.run_id.name, msg=self.message,
                                     acc=self.account or self.column or ''),
            },
        }
