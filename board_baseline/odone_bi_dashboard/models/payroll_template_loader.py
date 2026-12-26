"""Create an independent payroll dashboard for each company that uses it."""
from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

from .payroll_template import build_payroll_pages


DEMO_TABLE_CODES = {
    'nomina_area_mes', 'nomina_costo_concepto', 'nomina_empresa_mes',
    'nomina_costo_actual_ppto', 'nomina_rotacion_series', 'nomina_ejemplo_factor',
}


class BiPayrollTemplate(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def _archive_payroll_demo(self):
        menu = self.env.ref('odone_bi_dashboard.menu_payroll_demo_dashboard', raise_if_not_found=False)
        action = self.env.ref('odone_bi_dashboard.action_payroll_demo_dashboard', raise_if_not_found=False)
        if menu and action and menu.action == action and menu.active:
            menu.active = False

        dashboard = self.env.ref('odone_bi_dashboard.payroll_demo_dashboard', raise_if_not_found=False)
        if (
            dashboard and not dashboard.company_id
            and dashboard.user_id == self.env.ref('base.user_admin')
            and dashboard.name in {'Nómina · Indicadores de demostración', _('Nómina · Indicadores de demostración')}
            and set(dashboard.reference_table_ids.mapped('code')) == DEMO_TABLE_CODES
            and (dashboard.active or dashboard.is_published)
        ):
            dashboard.write({'active': False, 'is_published': False})

    @api.model
    def _load_payroll_template(self):
        if not self.env.su and not self.env.user.has_group('odone_bi_dashboard.group_bi_manager'):
            raise AccessError(_('Solo un administrador de OdOne BI puede preparar el tablero de nómina.'))
        if 'hr.employee' not in self.env:
            return False
        self.env['hr.employee'].check_access('read')
        employee_model = self.env['ir.model']._get('hr.employee')
        if not employee_model:
            return False

        company = self.env.company
        prefix = f'odone_bi_dashboard.payroll_base_{company.id}'
        identifier = f'{prefix}_dashboard'
        dashboard = self.env.ref(identifier, raise_if_not_found=False)
        if dashboard:
            return dashboard.id

        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s, %s)', [0x50415952, company.id])
        dashboard = self.env.ref(identifier, raise_if_not_found=False)
        if dashboard:
            return dashboard.id

        with self.env.cr.savepoint():
            source_identifier = f'{prefix}_employee_source'
            source = self.env.ref(source_identifier, raise_if_not_found=False)
            if not source:
                source = self.env['bi.data.source'].create({
                    'name': _('Nómina · Empleados (%(company)s, %(id)s)', company=company.name, id=company.id),
                    'model_id': employee_model.id,
                    'domain': repr([('company_id', '=', company.id)]),
                    'include_related_fields': False,
                })
            dashboard = self.create({
                'name': _('Nómina · Indicadores'),
                'company_id': company.id,
                'is_published': False,
                'description': _(
                    'Indicadores de personal y nómina con datos de Odoo. '
                    'Use el período del tablero para consultar las cinco hojas. '
                    'Las metas de rotación y los presupuestos se registran en Datos manuales.'
                ),
            })
            dashboard.save_reference_table(dashboard.id, {
                'name': _('Metas y presupuesto de nómina'),
                'code': 'metas_nomina',
                'date_key': 'mes',
                'columns': [
                    {'key': 'mes', 'label': _('Mes (primer día)'), 'type': 'date'},
                    {'key': 'departamento', 'label': _('Departamento'), 'type': 'char'},
                    {'key': 'meta_rotacion_pct', 'label': _('Meta de rotación (%)'), 'type': 'float'},
                    {'key': 'presupuesto', 'label': _('Presupuesto (%s)', company.currency_id.name), 'type': 'float'},
                ],
                'rows': [],
            })
            build_payroll_pages(dashboard, source)
            self.env['ir.model.data'].sudo()._update_xmlids([
                {'xml_id': identifier, 'record': dashboard, 'noupdate': True},
                {'xml_id': source_identifier, 'record': source, 'noupdate': True},
            ])
        return dashboard.id

    @api.model
    def action_open_payroll_template(self):
        dashboard_id = self._load_payroll_template()
        if not dashboard_id:
            raise UserError(_('Instale la aplicación Empleados para usar el tablero de nómina.'))
        return self.browse(dashboard_id).action_open_dashboard()

    @api.model
    def get_dashboard_data(self, dashboard_id, filters=None):
        demo = self.env.ref('odone_bi_dashboard.payroll_demo_dashboard', raise_if_not_found=False)
        if demo and demo.id == int(dashboard_id) and not demo.sudo().active:
            dashboard_id = self.action_open_payroll_template()['params']['dashboard_id']
            filters = {key: value for key, value in (filters or {}).items() if key in {'date_from', 'date_to'}}
        return super().get_dashboard_data(dashboard_id, filters)
