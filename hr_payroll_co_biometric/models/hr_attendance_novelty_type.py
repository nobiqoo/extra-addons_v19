import re
from odoo import api, fields, models
from odoo.exceptions import ValidationError, UserError
from .hr_attendance_novelty import NOVELTY_TYPE


class HrAttendanceNoveltyType(models.Model):
    _name = 'hr.attendance.novelty.type'
    _description = 'Tipo de Novedad de Asistencia'
    _inherit = ['mail.thread']
    _order = 'sequence, id'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    code = fields.Char(string='Código', required=True, index=True,
        help='Identificador estable. Los tipos adicionales son novedades manuales; no generan conceptos de nómina automáticamente.')
    sequence = fields.Integer(default=10)
    description = fields.Text(string='Descripción', tracking=True)
    _unique_code = models.Constraint('unique(code)', 'El código de novedad ya existe.')

    @api.constrains('code')
    def _check_code(self):
        for rec in self:
            if not re.fullmatch(r'[a-z][a-z0-9_]*', rec.code):
                raise ValidationError('Use minúsculas, números y guiones bajos en el código.')

    def write(self, vals):
        if 'code' in vals and any(rec.code != vals['code'] for rec in self):
            raise UserError('El código de un tipo de novedad no se puede cambiar. Puede modificar su nombre y descripción.')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_unused(self):
        if set(self.mapped('code')) & dict(NOVELTY_TYPE).keys():
            raise UserError('Los tipos utilizados por las reglas automáticas no se pueden eliminar.')
        if self.env['hr.attendance.novelty'].sudo().search_count([('novelty_type', 'in', self.mapped('code'))]):
            raise UserError('No se puede eliminar un tipo de novedad que tiene registros asociados.')
