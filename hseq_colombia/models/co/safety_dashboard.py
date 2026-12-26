# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class SafetyDashboard(models.AbstractModel):
    _inherit = 'safety.dashboard'

    @api.model
    def _get_extra_kpis(self):
        kpis = super()._get_extra_kpis()
        Incident = self.env['safety.incident']
        assessment = self.env['hse.self.assessment'].search([], order='year desc', limit=1)
        kpis.append({
            'key': 'hse_score', 'label': _('Estándares mínimos %s', assessment.year) if assessment
            else _('Estándares mínimos'),
            'value': ('%.1f %%' % assessment.score) if assessment else '—',
            'tone': {'critical': 'danger', 'moderate': 'warning', 'acceptable': 'success'}.get(
                assessment.valuation, 'info'),
            'model': 'hse.self.assessment' if assessment else False,
            'domain': [('id', '=', assessment.id)] if assessment else [],
        })
        kpis.append({
            'key': 'hse_report_overdue', 'label': _('AT/EL sin reportar a la ARL (vencidos)'),
            'value': Incident.search_count([('hse_report_overdue', '=', True)]),
            'tone': 'danger', 'model': 'safety.incident', 'domain': [('hse_report_overdue', '=', True)],
        })
        kpis.append({
            'key': 'hse_cert_expired', 'label': _('Certificaciones vencidas'),
            'value': self.env['hse.employee.certification'].search_count([('status', '=', 'expired')]),
            'tone': 'warning', 'model': 'hse.employee.certification', 'domain': [('status', '=', 'expired')],
        })
        year = fields.Date.context_today(self).year
        # Solo la auditoría del SG-SST (o integrada): las de Calidad y Ambiental tienen su propio tablero
        audit_domain = [('year', '=', year), ('management_system', 'in', ('sst', 'integrated'))]
        audit = self.env['hse.audit'].search(audit_domain + [('state', '!=', 'cancelled')], limit=1,
                                             order='id desc')
        labels = dict(audit._fields['state']._description_selection(self.env))
        kpis.append({
            'key': 'hse_audit', 'label': _('Auditoría anual %s', year),
            'value': labels.get(audit.state) if audit else _('Sin planificar'),
            'tone': 'success' if audit.state == 'closed' else 'warning' if audit else 'danger',
            'model': 'hse.audit', 'domain': audit_domain,
        })
        return kpis

    @api.model
    def _get_extra_sections(self):
        sections = super()._get_extra_sections()
        period = self.env['hse.indicator.period'].search([('computed_on', '!=', False)],
                                                          order='year desc, month_int desc', limit=1)
        if period:
            sections.append({
                'title': _('Indicadores Res. 0312 – %s', period.display_name),
                'rows': [
                    {'label': _('Frecuencia de accidentalidad'), 'value': '%.2f' % period.frequency},
                    {'label': _('Severidad de accidentalidad'), 'value': '%.2f' % period.severity},
                    {'label': _('Proporción de AT mortales'), 'value': '%.2f %%' % period.mortality},
                    {'label': _('Prevalencia de EL (x 100.000)'), 'value': '%.1f' % period.prevalence},
                    {'label': _('Incidencia de EL (x 100.000)'), 'value': '%.1f' % period.incidence},
                    {'label': _('Ausentismo por causa médica'), 'value': '%.2f %%' % period.absenteeism},
                ],
            })
        return sections
