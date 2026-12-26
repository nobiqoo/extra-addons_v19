# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError

PILA_SUBSYSTEM = [
    ('salud', 'Salud'),
    ('pension', 'Pensión'),
    ('fsp', 'Fondo de solidaridad pensional'),
    ('arl', 'ARL'),
    ('ccf', 'Caja de compensación'),
    ('icbf', 'ICBF'),
    ('sena', 'SENA'),
]
# Orden de prioridad cuando una cuenta y un tercero sirven a varios subsistemas
PILA_SUBSYSTEM_ORDER = [s[0] for s in PILA_SUBSYSTEM]


class HrPilaAccountMap(models.Model):
    _name = 'hr.pila.account.map'
    _description = 'Cuentas de pasivo de PILA por subsistema'
    _order = 'company_id, sequence, id'

    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        comodel_name='res.company', string='Compañía', required=True,
        default=lambda self: self.env.company)
    subsystem = fields.Selection(
        selection=PILA_SUBSYSTEM, string='Subsistema', required=True)
    account_ids = fields.Many2many(
        comodel_name='account.account', string='Cuentas de pasivo',
        relation='hr_pila_account_map_account_rel',
        column1='map_id', column2='account_id', check_company=True,
        help='Cuentas donde nómina y PILA dejan el pasivo de este subsistema. '
             'Deben ser conciliables. Una cuenta puede estar en varios '
             'subsistemas (p. ej. parafiscales); el subsistema se define '
             'por la entidad de la planilla.')

    _company_subsystem_uniq = models.Constraint(
        'UNIQUE (company_id, subsystem)',
        'Ya hay cuentas configuradas para este subsistema en la compañía.',
    )

    @api.constrains('account_ids')
    def _check_reconcile(self):
        # PPG-08
        for record in self:
            not_reconcile = record.account_ids.filtered(lambda a: not a.reconcile)
            if not_reconcile:
                raise ValidationError(
                    'PPG-08: Las cuentas %s no son conciliables. Actívelas como '
                    'conciliables antes de usarlas en el pago de PILA.'
                    % ', '.join(not_reconcile.mapped('display_name')))

    @api.model
    def _get_map(self, company):
        """ {subsystem: account.account} de la compañía """
        res = {}
        for record in self.search([('company_id', '=', company.id)]):
            res[record.subsystem] = record.account_ids
        return res
