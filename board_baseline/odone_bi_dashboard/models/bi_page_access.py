"""Page audiences and explicit design locks, enforced independently of the UI."""
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class BiReportPageAccess(models.Model):
    _inherit = 'bi.dashboard.page'

    visibility = fields.Selection([
        ('all', 'Todos los lectores del tablero'),
        ('selected', 'Solo usuarios seleccionados'),
        ('hidden', 'Oculta en la visualización y presentación'),
    ], default='all', required=True, string='Visibilidad')
    allowed_user_ids = fields.Many2many('res.users', 'bi_page_allowed_user_rel', 'page_id', 'user_id',
                                       string='Usuarios permitidos', copy=True)
    is_locked = fields.Boolean(string='Bloquear diseño', default=False)

    @api.constrains('visibility', 'allowed_user_ids')
    def _check_audience(self):
        for page in self:
            if page.visibility == 'selected' and not page.allowed_user_ids:
                raise ValidationError(_('Seleccione al menos un usuario para la hoja «%s».', page.name))

    def _check_design_unlocked(self):
        for page in self:
            page.dashboard_id._check_can_edit()
            if page.is_locked:
                raise UserError(_('La hoja «%s» está bloqueada. Desbloquéela en Administrar hojas antes de editarla.', page.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self.env['bi.dashboard'].browse(vals.get('dashboard_id'))._check_can_edit()
        return super().create(vals_list)

    def write(self, vals):
        for page in self:
            page.dashboard_id._check_can_edit()
            if page.is_locked and set(vals) - {'is_locked'}:
                page._check_design_unlocked()
            if 'dashboard_id' in vals and vals['dashboard_id'] != page.dashboard_id.id:
                raise ValidationError(_('No se puede trasladar una hoja a otro informe.'))
        if 'is_locked' in vals and type(vals['is_locked']) is not bool:
            raise ValidationError(_('El bloqueo de hoja debe ser Sí o No.'))
        return super().write(vals)

    def unlink(self):
        self._check_design_unlocked()
        return super().unlink()

    def copy(self, default=None):
        self.ensure_one()
        self.dashboard_id._check_can_edit()
        return super().copy({'is_locked': False, **(default or {})})


class BiReportAccess(models.Model):
    _inherit = 'bi.dashboard'

    def _visible_pages(self, designer=False):
        self.ensure_one()
        self.check_access('read')
        pages = self.env['bi.dashboard.page'].search([('dashboard_id', '=', self.id)], order='sequence, id')
        if designer:
            self._check_can_edit()
            return pages
        editor = self._is_scope_editor()
        return pages.filtered(lambda page: page.visibility != 'hidden' and
            (page.visibility == 'all' or editor or self.env.user in page.allowed_user_ids)).sorted(key=lambda page: (page.sequence, page.id))

    def _pages_payload(self, designer=False):
        viewer_ids = set(self._visible_pages().ids)
        return [{'id': page.id, 'name': page.name, 'background_color': page.background_color,
                 'show_grid': page.show_grid, 'grid_color': page.grid_color,
                 'is_locked': page.is_locked, 'visibility': page.visibility,
                 'viewer_visible': page.id in viewer_ids}
                for page in self._visible_pages(designer)]

    @api.model
    def get_page_configuration(self, dashboard_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El informe no existe.'))
        dashboard._check_can_edit()
        return {'pages': [{'id': page.id, 'name': page.name, 'visibility': page.visibility, 'is_locked': page.is_locked,
                           'users': [{'id': user.id, 'name': user.display_name} for user in page.allowed_user_ids]}
                          for page in dashboard.page_ids.sorted(key=lambda page: (page.sequence, page.id))]}

    @api.model
    def save_page_configuration(self, dashboard_id, page_id, visibility, user_ids, is_locked):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        page = dashboard._get_page(page_id)
        if visibility not in {'all', 'selected', 'hidden'} or type(is_locked) is not bool:
            raise ValidationError(_('Revise la visibilidad y el bloqueo de la hoja.'))
        if not isinstance(user_ids, list) or len(user_ids) > 500 or any(type(uid) is not int or uid <= 0 for uid in user_ids):
            raise ValidationError(_('Seleccione usuarios válidos para la hoja.'))
        users = self.env['res.users'].browse(user_ids).exists()
        if len(users) != len(set(user_ids)):
            raise ValidationError(_('Alguno de los usuarios seleccionados no existe.'))
        users.check_access('read')
        with self.env.cr.savepoint():
            if page.is_locked and not is_locked:
                page.write({'is_locked': False})
            changes = {}
            if page.visibility != visibility:
                changes['visibility'] = visibility
            if set(page.allowed_user_ids.ids) != set(user_ids):
                changes['allowed_user_ids'] = [fields.Command.set(user_ids)]
            if changes:
                page.write(changes)
            if page.is_locked != is_locked:
                page.write({'is_locked': is_locked})
        return dashboard.get_page_configuration(dashboard.id)


class BiReportWidgetAccess(models.Model):
    _inherit = 'bi.dashboard.widget'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            dashboard = self.env['bi.dashboard'].browse(vals.get('dashboard_id'))
            dashboard._check_can_edit()
            dashboard._get_page(vals.get('page_id'))._check_design_unlocked()
        return super().create(vals_list)

    def write(self, vals):
        self.page_id._check_design_unlocked()
        if 'page_id' in vals:
            if not vals['page_id']:
                raise ValidationError(_('El componente debe pertenecer a una hoja.'))
            self.env['bi.dashboard.page'].browse(vals['page_id'])._check_design_unlocked()
        return super().write(vals)

    def unlink(self):
        self.page_id._check_design_unlocked()
        return super().unlink()

    def _get_widget_payload(self, filters):
        payload = super()._get_widget_payload(filters)
        if self.button_action == 'go_to_page' and self.target_page_id:
            if self.target_page_id not in self.dashboard_id._visible_pages():
                payload.update({'target_page_id': False, 'navigation_unavailable': True})
        return payload
