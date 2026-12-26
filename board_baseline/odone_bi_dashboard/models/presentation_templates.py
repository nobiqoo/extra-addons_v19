"""Base templates for commercial indicators and accounting receivables."""
from odoo import _, api, models
from odoo.exceptions import AccessError, ValidationError

from .presentation_cartera import build_cartera, cartera_description, migrate_cartera_demo
from .presentation_commercial import build_commercial_demo
from .presentation_progress import build_pa_progress


def _build_commercial(dashboard):
    build_commercial_demo(dashboard)
    build_pa_progress(dashboard)


class BiPresentationTemplates(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def _load_presentation_demos(self):
        for company in self.env['res.company'].search([]):
            for kind in ('commercial', 'cartera'):
                dashboard = self.env.ref(
                    f'odone_bi_dashboard.presentation_{kind}_{company.id}', raise_if_not_found=False,
                )
                if dashboard and dashboard.company_id == company:
                    dashboard._update_presentation_template(kind)
        for kind in ('commercial', 'cartera'):
            self._get_presentation_demo(kind)

    def _update_presentation_template(self, kind):
        self.ensure_one()
        old_name = self.name
        labels = {
            _('Resultados comerciales · Demostración'): _('Resultados comerciales'),
            _('Cartera · Demostración'): _('Cartera'),
        }
        if old_name in labels:
            self.name = labels[old_name]
        if self.description == _(
            'Datos ficticios para la presentación. Puede editar las cifras en Datos manuales '
            'y usar Presentación para mostrar el tablero.'
        ):
            self.description = _('Administre los valores en Datos manuales y consulte los indicadores por período.')
        for table in self.reference_table_ids:
            generated_name = f'{old_name} / {table.name} [{table.code} #{table.id}]'
            original_source_name = table.source_id.name
            if table.code == 'cartera_presentacion' and table.name == _('Saldos de cartera por corte · Datos ficticios'):
                table.name = _('Saldos de cartera por corte')
            if original_source_name == generated_name:
                source_name = f'{self.name} / {table.name} [{table.code} #{table.id}]'
                if table.source_id.name != source_name:
                    table.source_id.name = source_name
            elif table.source_id.name != original_source_name:
                table.source_id.name = original_source_name
        if kind == 'commercial':
            banners = self.widget_ids.filtered(
                lambda widget: not widget.page_id.is_locked and widget.widget_type == 'text'
                and widget.text_content == _('Resultados comerciales 2026 · Datos ficticios')
            )
            banners.write({'text_content': _('Resultados comerciales 2026')})
            build_pa_progress(self)
        elif kind == 'cartera':
            migrate_cartera_demo(self)

    @api.model
    def _get_presentation_demo(self, kind):
        if not self.env.su and not self.env.user.has_group('odone_bi_dashboard.group_bi_manager'):
            raise AccessError(_('Se requiere el permiso de administrador de OdOne BI para abrir esta plantilla.'))
        templates = {
            'commercial': (_('Resultados comerciales'), _build_commercial),
            'cartera': (_('Cartera'), build_cartera),
        }
        if kind not in templates:
            raise ValidationError(_('Seleccione una plantilla de presentación válida.'))
        name, build = templates[kind]
        identifier = f'presentation_{kind}_{self.env.company.id}'
        xmlid = f'odone_bi_dashboard.{identifier}'
        dashboard = self.env.ref(xmlid, raise_if_not_found=False)
        if dashboard:
            return dashboard

        self.env.cr.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', [xmlid])
        dashboard = self.env.ref(xmlid, raise_if_not_found=False)
        if dashboard:
            return dashboard

        dashboard = self.create({
            'name': name,
            'description': (cartera_description() if kind == 'cartera' else
                            _('Administre los valores en Datos manuales y consulte los indicadores por período.')),
            'sequence': 80,
            'company_id': self.env.company.id,
            'user_id': self.env.ref('base.user_admin').id if self.env.su else self.env.uid,
            'is_published': False,
        })
        build(dashboard)
        self.env['ir.model.data'].sudo().create({
            'module': 'odone_bi_dashboard',
            'name': identifier,
            'model': dashboard._name,
            'res_id': dashboard.id,
            'noupdate': True,
        })
        return dashboard

    @api.model
    def action_open_presentation_demo(self, kind):
        return self._get_presentation_demo(kind).action_open_dashboard()
