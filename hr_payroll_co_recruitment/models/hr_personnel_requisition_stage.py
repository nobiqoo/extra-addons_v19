# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hr_personnel_requisition import STATES


class HrPersonnelRequisitionStage(models.Model):
    """Etapas visibles de la requisición. El cliente las renombra, ordena,
    pliega o agrega; cada etapa se amarra a un estado técnico del flujo, que es
    el que gobierna las aprobaciones y la vacante."""
    _name = 'hr.personnel.requisition.stage'
    _description = 'Etapa de requisición de personal'
    _order = 'sequence, id'

    name = fields.Char(string='Nombre', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    state = fields.Selection(
        STATES, string='Estado del flujo', required=True,
        help='Estado técnico al que corresponde la etapa. Una requisición entra a la primera etapa '
             '(por orden) de su estado; entre etapas del mismo estado se puede mover libremente.')
    fold = fields.Boolean(
        string='Plegada en kanban',
        help='La etapa se muestra plegada en el kanban y solo aparece en la barra de estado '
             'cuando la requisición está en ella.')
    description = fields.Text(string='Descripción', translate=True)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_last_stage_of_state(self):
        Stage = self.sudo()
        for stage in self:
            if not Stage.search_count([('state', '=', stage.state), ('id', 'not in', self.ids)]):
                raise UserError(_(
                    'No puede eliminar la etapa "%(stage)s": es la única del estado "%(state)s". '
                    'Puede renombrarla o cambiar su orden.',
                    stage=stage.name, state=dict(STATES)[stage.state]))

    @api.model
    def _place_distributed_stage(self):
        """Una sola vez: ubica la etapa Distribuida después de las de Borrador,
        respetando el orden que el cliente ya haya dado a las demás etapas."""
        params = self.env['ir.config_parameter'].sudo()
        key = 'hr_payroll_co_recruitment.distributed_stage_placed'
        stage = self.env.ref('hr_payroll_co_recruitment.stage_distributed', raise_if_not_found=False)
        if params.get_param(key) or not stage:
            return
        others = self.sudo().search([('id', '!=', stage.id)], order='sequence, id')
        position = max((index + 1 for index, other in enumerate(others) if other.state == 'draft'), default=0)
        ordered = others[:position] | stage.sudo() | others[position:]
        for sequence, record in enumerate(ordered, start=1):
            if record.sequence != sequence * 10:
                record.sequence = sequence * 10
        params.set_param(key, '1')
