# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

RUBRO_GROUPS = [
    ('activo_corriente', 'Activo corriente'),
    ('activo_no_corriente', 'Activo no corriente'),
    ('pasivo_corriente', 'Pasivo corriente'),
    ('pasivo_no_corriente', 'Pasivo no corriente'),
    ('patrimonio', 'Patrimonio'),
    ('ingreso_operacional', 'Ingresos operacionales'),
    ('costo', 'Costo de ventas'),
    ('gasto_operacional', 'Gastos operacionales'),
    ('ingreso_no_operacional', 'Ingresos no operacionales'),
    ('gasto_no_operacional', 'Gastos no operacionales'),
    ('impuesto', 'Impuesto de renta'),
    ('excluido', 'Excluido del análisis'),
]
BS_GROUPS = ('activo_corriente', 'activo_no_corriente', 'pasivo_corriente', 'pasivo_no_corriente', 'patrimonio')
PL_GROUPS = ('ingreso_operacional', 'costo', 'gasto_operacional', 'ingreso_no_operacional',
             'gasto_no_operacional', 'impuesto')

# Default PUC homologation (Decreto 2650): prefix -> rubro code. The longest prefix wins.
DEFAULT_PUC = {
    '11': 'CAJA', '12': 'INVERSIONES', '1305': 'CARTERA', '13': 'OTRAS_CXC', '14': 'INVENTARIOS',
    '15': 'ACTIVOS_FIJOS', '16': 'INTANGIBLES', '17': 'DIFERIDOS', '18': 'OTROS_ACTIVOS_NC', '19': 'OTROS_ACTIVOS_NC',
    '21': 'OBLIG_FIN', '22': 'PROVEEDORES', '23': 'CXP', '24': 'IMPUESTOS_PAGAR', '25': 'OBLIG_LABORALES',
    '26': 'PASIVOS_ESTIMADOS', '27': 'OTROS_PASIVOS_NC', '28': 'OTROS_PASIVOS', '29': 'OTROS_PASIVOS_NC',
    '31': 'CAPITAL', '32': 'PATRIMONIO_OTROS', '33': 'RESERVAS', '34': 'PATRIMONIO_OTROS', '35': 'PATRIMONIO_OTROS',
    '36': 'UTILIDAD_EJERCICIO', '37': 'UTILIDADES_RETENIDAS', '38': 'PATRIMONIO_OTROS',
    '41': 'VENTAS', '4175': 'DEVOLUCIONES',
    '42': 'OTROS_INGRESOS', '4210': 'INGRESOS_FIN',
    '5105': 'GASTO_PERSONAL', '5205': 'GASTO_PERSONAL',
    '5160': 'DEPRECIACION', '5165': 'DEPRECIACION', '5260': 'DEPRECIACION', '5265': 'DEPRECIACION',
    '51': 'GASTO_ADMIN', '52': 'GASTO_VENTAS',
    '5305': 'GASTOS_FIN', '53': 'OTROS_GASTOS', '54': 'IMPUESTO_RENTA',
    '6': 'COSTO_VENTAS', '7': 'COSTO_VENTAS',
    '8': 'EXCLUIDO', '9': 'EXCLUIDO',
}
# Fallback for accounts that match no prefix (non PUC charts)
DEFAULT_BY_TYPE = {
    'asset_cash': 'CAJA', 'asset_receivable': 'CARTERA', 'asset_current': 'OTRAS_CXC',
    'asset_prepayments': 'OTRAS_CXC', 'asset_non_current': 'OTROS_ACTIVOS_NC', 'asset_fixed': 'ACTIVOS_FIJOS',
    'liability_payable': 'PROVEEDORES', 'liability_credit_card': 'OBLIG_FIN', 'liability_current': 'CXP',
    'liability_non_current': 'OTROS_PASIVOS_NC', 'equity': 'PATRIMONIO_OTROS',
    'equity_unaffected': 'UTILIDAD_EJERCICIO', 'income': 'VENTAS', 'income_other': 'OTROS_INGRESOS',
    'expense': 'GASTO_ADMIN', 'expense_depreciation': 'DEPRECIACION', 'expense_direct_cost': 'COSTO_VENTAS',
    'off_balance': 'EXCLUIDO',
}


class GfRubro(models.Model):
    _name = 'gf.rubro'
    _description = 'Rubro de gestión'
    _order = 'sequence, id'

    name = fields.Char(string='Rubro', required=True, translate=True)
    code = fields.Char(string='Código', required=True,
                       help='Nombre del rubro en las fórmulas de los indicadores (r_CODIGO).')
    sequence = fields.Integer(default=10)
    group = fields.Selection(RUBRO_GROUPS, string='Grupo', required=True)
    statement = fields.Selection([('bs', 'Balance'), ('pl', 'Resultados'), ('none', 'Ninguno')],
                                 compute='_compute_statement', store=True, string='Estado')
    nature = fields.Selection([('debit', 'Débito'), ('credit', 'Crédito')], string='Naturaleza', required=True,
                              help='Débito: el saldo débito es positivo (activos, costos y gastos). '
                                   'Crédito: el saldo crédito es positivo (pasivos, patrimonio e ingresos).')
    sensitive = fields.Boolean(string='Información sensible',
                               help='El detalle por tercero solo lo ven quienes tienen el permiso de ver nómina; '
                                    'a la IA nunca se le envía por tercero.')
    description = fields.Text(string='En palabras sencillas', translate=True)
    mapping_ids = fields.One2many('gf.rubro.mapping', 'rubro_id', string='Homologación')
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint('unique(code)', 'El código del rubro debe ser único.')

    @api.depends('group')
    def _compute_statement(self):
        for rubro in self:
            if rubro.group in BS_GROUPS:
                rubro.statement = 'bs'
            elif rubro.group in PL_GROUPS:
                rubro.statement = 'pl'
            else:
                rubro.statement = 'none'

    @api.constrains('code')
    def _check_code(self):
        for rubro in self:
            if not rubro.code.replace('_', '').isalnum():
                raise ValidationError(_("El código %s solo puede tener letras, números y guion bajo.", rubro.code))

    def _sign(self):
        self.ensure_one()
        return 1.0 if self.nature == 'debit' else -1.0


class GfRubroMapping(models.Model):
    _name = 'gf.rubro.mapping'
    _description = 'Homologación de cuentas a rubros'
    _order = 'company_id, code'
    _rec_name = 'code'

    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    code = fields.Char(string='Prefijo de cuenta', required=True,
                       help='Cuentas cuyo código empieza por este prefijo. Gana el prefijo más largo.')
    rubro_id = fields.Many2one('gf.rubro', string='Rubro', required=True, ondelete='cascade')
    group = fields.Selection(related='rubro_id.group')
    account_count = fields.Integer(string='Cuentas', compute='_compute_account_count')

    _code_company_uniq = models.Constraint('unique(company_id, code)',
                                           'El prefijo ya está homologado en esta compañía.')

    def _compute_account_count(self):
        for mapping in self:
            accounts = self.env['account.account'].with_company(mapping.company_id).search(
                [('company_ids', 'in', mapping.company_id.id), ('code', '=like', f'{mapping.code}%')])
            mapping.account_count = len(accounts)

    @api.model
    def _generate_default_mapping(self, company):
        """Create the PUC prefixes missing in the company. Never overwrites a prefix already set."""
        rubros = {r.code: r for r in self.env['gf.rubro'].with_context(active_test=False).search([])}
        existing = set(self.search([('company_id', '=', company.id)]).mapped('code'))
        vals = [{'company_id': company.id, 'code': code, 'rubro_id': rubros[rubro].id}
                for code, rubro in DEFAULT_PUC.items() if code not in existing and rubro in rubros]
        return self.create(vals)

    @api.model
    def _account_rubro_map(self, company):
        """{account_id: rubro} for every account of the company (longest prefix, then account type)."""
        mappings = sorted(self.search([('company_id', '=', company.id)]), key=lambda m: -len(m.code))
        rubros = {r.code: r for r in self.env['gf.rubro'].search([])}
        result = {}
        accounts = self.env['account.account'].with_company(company).with_context(active_test=False).search(
            [('company_ids', 'in', company.id)])
        for account in accounts:
            code = account.code or ''
            rubro = next((m.rubro_id for m in mappings if code.startswith(m.code)), None)
            if not rubro:
                rubro = rubros.get(DEFAULT_BY_TYPE.get(account.account_type))
            result[account.id] = rubro
        return result

    def action_open_accounts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Cuentas %s', self.code),
            'res_model': 'account.account',
            'view_mode': 'list,form',
            'domain': [('company_ids', 'in', self.company_id.id), ('code', '=like', f'{self.code}%')],
        }

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env['gf.cube.line']._remap_rubros(records.company_id)
        return records

    def write(self, vals):
        companies = self.company_id
        result = super().write(vals)
        self.env['gf.cube.line']._remap_rubros(companies | self.company_id)
        return result

    def unlink(self):
        companies = self.company_id
        result = super().unlink()
        self.env['gf.cube.line']._remap_rubros(companies)
        return result
