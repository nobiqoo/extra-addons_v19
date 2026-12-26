# -*- coding: utf-8 -*-
from datetime import datetime, time

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _


class SafetyDashboard(models.AbstractModel):
    """Datos del tablero de SST.

    Todas las consultas pasan por el ORM, así que aplican las reglas de
    registro y las compañías del usuario.
    """
    _name = 'safety.dashboard'
    _description = 'Tablero de SST'

    @api.model
    def get_dashboard_data(self):
        today = fields.Date.context_today(self)
        year_start = today.replace(month=1, day=1)
        Incident = self.env['safety.incident']
        Action = self.env['safety.action']
        Inspection = self.env['safety.inspection']
        Permit = self.env['permit.to.work']
        PPE = self.env['safety.ppe']
        Assignment = self.env['safety.ppe.assignment']

        last_incident = Incident.search(
            [('incident_type', 'in', ('lost_time', 'fatality')), ('state', '!=', 'cancelled')],
            order='date desc', limit=1)
        days_without = (today - last_incident.date.date()).days if last_incident else None

        kpis = [
            {'key': 'days_without', 'label': _('Días sin accidentes con incapacidad'),
             'value': days_without if days_without is not None else '—', 'tone': 'success'},
            {'key': 'open_incidents', 'label': _('Eventos abiertos'),
             'value': Incident.search_count([('state', 'in', ('draft', 'investigating', 'action'))]),
             'tone': 'warning', 'model': 'safety.incident',
             'domain': [('state', 'in', ('draft', 'investigating', 'action'))]},
            {'key': 'overdue_actions', 'label': _('Acciones vencidas'),
             'value': Action.search_count([('is_overdue', '=', True)]),
             'tone': 'danger', 'model': 'safety.action', 'domain': [('is_overdue', '=', True)]},
            {'key': 'pending_inspections', 'label': _('Inspecciones pendientes'),
             'value': Inspection.search_count([('state', 'in', ('draft', 'in_progress'))]),
             'tone': 'info', 'model': 'safety.inspection',
             'domain': [('state', 'in', ('draft', 'in_progress'))]},
            {'key': 'active_permits', 'label': _('Permisos activos'),
             'value': Permit.search_count([('state', 'in', ('approved', 'in_progress'))]),
             'tone': 'info', 'model': 'permit.to.work',
             'domain': [('state', 'in', ('approved', 'in_progress'))]},
            {'key': 'ppe_low', 'label': _('EPP bajo el mínimo'),
             'value': PPE.search_count([('low_stock', '=', True)]),
             'tone': 'warning', 'model': 'safety.ppe', 'domain': [('low_stock', '=', True)]},
            {'key': 'ppe_replacement', 'label': _('EPP por reponer (30 días)'),
             'value': Assignment.search_count([
                 ('state', '=', 'assigned'), ('replacement_date', '!=', False),
                 ('replacement_date', '<=', today + relativedelta(days=30))]),
             'tone': 'warning', 'model': 'safety.ppe.assignment',
             'domain': [('state', '=', 'assigned'), ('replacement_date', '!=', False),
                        ('replacement_date', '<=', str(today + relativedelta(days=30)))]},
        ]
        kpis += self._get_extra_kpis()

        # Eventos por mes (últimos 12 meses) y por tipo en el año
        months = []
        start = (today.replace(day=1) - relativedelta(months=11))
        for i in range(12):
            m_start = start + relativedelta(months=i)
            m_end = m_start + relativedelta(months=1)
            count = Incident.search_count([
                ('state', '!=', 'cancelled'),
                ('date', '>=', datetime.combine(m_start, time.min)),
                ('date', '<', datetime.combine(m_end, time.min)),
            ])
            months.append({'label': m_start.strftime('%m/%Y'), 'value': count})

        type_labels = dict(Incident._fields['incident_type']._description_selection(self.env))
        by_type = Incident._read_group(
            [('state', '!=', 'cancelled'), ('date', '>=', datetime.combine(year_start, time.min))],
            ['incident_type'], ['__count'])
        by_type = [{'label': type_labels.get(t, t), 'value': c} for t, c in by_type]

        action_states = dict(Action._fields['state']._description_selection(self.env))
        by_action_state = Action._read_group([], ['state'], ['__count'])
        by_action_state = [{'label': action_states.get(s, s), 'value': c} for s, c in by_action_state]

        return {
            'kpis': kpis,
            'incidents_by_month': months,
            'incidents_by_type': by_type,
            'actions_by_state': by_action_state,
            'extra_sections': self._get_extra_sections(),
        }

    @api.model
    def _get_extra_kpis(self):
        """Gancho para que otros módulos agreguen indicadores."""
        return []

    @api.model
    def _get_extra_sections(self):
        """Gancho para tablas adicionales: [{'title': str, 'rows': [{'label', 'value'}]}]."""
        return []
