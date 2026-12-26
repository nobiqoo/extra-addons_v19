# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MagMediaYearWizard(models.TransientModel):
    _name = 'mag.media.year.wizard'
    _description = 'Crear la configuración de un año gravable'

    target_year = fields.Integer('Año gravable nuevo', required=True,
                                 default=lambda self: fields.Date.today().year - 1)
    format_ids = fields.Many2many(
        'mag.media', string='Formatos a copiar',
        help='Vacío: se copian todos los formatos vigentes (los del año anterior más reciente o, si no hay, '
             'las plantillas del módulo).')
    copy_uvt_threshold = fields.Boolean('Recalcular topes en UVT', default=True)

    @api.model
    def _source_formats(self, year):
        """El formato vigente de cada código: el del último año anterior o la plantilla."""
        Media = self.env['mag.media']
        codes = set(Media.search([]).mapped('code'))
        result = Media.browse()
        for code in sorted(codes):
            if Media.search_count([('code', '=', code), ('tax_year', '=', year)]):
                continue
            result |= Media._find_config(code, year)
        return result

    def action_create(self):
        self.ensure_one()
        if self.target_year < 2000 or self.target_year > 2100:
            raise UserError(_('Año gravable inválido.'))
        sources = self.format_ids or self._source_formats(self.target_year)
        sources = sources.filtered(lambda f: f.tax_year != self.target_year)
        if not sources:
            raise UserError(_('No hay formatos para copiar al año %s (puede que ya existan).') % self.target_year)
        new = sources._copy_to_year(self.target_year)
        if self.copy_uvt_threshold and self.env['mag.media.uvt'].search_count([('year', '=', self.target_year)]):
            new._apply_uvt_threshold(self.target_year)
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_magnetic_media.magnetic_media_view_action')
        action['domain'] = [('id', 'in', new.ids)]
        action['context'] = {}
        return action
