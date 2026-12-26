# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountConceptType(models.Model):
    
    _name = 'account.concept.type'
    _description = 'Tipo de Concepto Presupuestal'
    _parent_store = True
    _order = 'sequence, complete_name'
    _rec_name = 'complete_name'

    name = fields.Char(string='Nombre', required=True)
    complete_name = fields.Char(
        string='Nombre Completo', compute='_compute_complete_name',
        recursive=True, store=True)
    parent_id = fields.Many2one(
        'account.concept.type', string='Concepto Padre',
        ondelete='restrict', index=True,
        domain="[('company_id', 'in', (False, company_id))]")
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many(
        'account.concept.type', 'parent_id', string='Conceptos Hijos')
    level = fields.Integer(
        string='Nivel', compute='_compute_level', store=True,
        help='Nivel de profundidad en la jerarquía (0 = raíz), a semejanza '
             'de los niveles usados en el informe Estado de Resultados.')
    sequence = fields.Integer(string='Secuencia', default=10)
    company_id = fields.Many2one(
        'res.company', string='Empresa', default=lambda self: self.env.company,
        help='Dejar vacío para que el Tipo de Concepto esté disponible en '
             'todas las compañías.')
    account_ids = fields.One2many(
        'account.account', 'concept_type_id', string='Cuentas Contables',
        help='Cuentas del Plan de Cuentas asociadas a este concepto. Solo '
             'debe asociarse cuentas al último nivel (hijo final) de la '
             'jerarquía.')
    account_count = fields.Integer(
        string='# Cuentas', compute='_compute_account_count')
    active = fields.Boolean(string='Activo', default=True)

    _sql_constraints = [
        ('name_parent_company_uniq', 'unique(name, parent_id, company_id)',
         'Ya existe un Tipo de Concepto con este nombre bajo el mismo '
         'Concepto Padre y Empresa.'),
    ]

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for concept in self:
            if concept.parent_id:
                concept.complete_name = '%s / %s' % (
                    concept.parent_id.complete_name, concept.name)
            else:
                concept.complete_name = concept.name

    @api.depends('parent_id.level')
    def _compute_level(self):
        for concept in self:
            concept.level = concept.parent_id.level + 1 if concept.parent_id else 0

    @api.depends('account_ids')
    def _compute_account_count(self):
        for concept in self:
            concept.account_count = len(concept.account_ids)

    @api.constrains('parent_id')
    def _check_parent_recursion(self):
        if not self._check_recursion():
            raise ValidationError(_(
                'No se puede guardar el Tipo de Concepto: el Concepto Padre '
                'genera un ciclo recursivo en la jerarquía.'))

    @api.constrains('child_ids', 'account_ids')
    def _check_leaf_only_accounts(self):
        for concept in self:
            if concept.child_ids and concept.account_ids:
                raise ValidationError(_(
                    'El Tipo de Concepto "%s" tiene sub-conceptos: las '
                    'cuentas contables solo pueden asociarse al último nivel '
                    '(hijo final) de la jerarquía.') % concept.name)


    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_flujo_caja_report()
        return records

    def write(self, vals):
        result = super().write(vals)
        if set(vals) & {'name', 'parent_id', 'sequence', 'account_ids', 'active'}:
            self._sync_flujo_caja_report()
        return result

    def unlink(self):
        result = super().unlink()
        self._sync_flujo_caja_report()
        return result

    def _get_flujo_caja_report(self):
        return self.env.ref(
            'informe_flujo_illitium.account_report_flujo_caja', raise_if_not_found=False)

    def _register_hook(self):
        
        super()._register_hook()
        self.env['account.concept.type']._sync_flujo_caja_report()

    def _sync_flujo_caja_report(self):
        report = self._get_flujo_caja_report()
        if not report:
            return
        report.line_ids.unlink()
        line_model = self.env['account.report.line']
        expression_model = self.env['account.report.expression']
        roots = self.env['account.concept.type'].search(
            [('parent_id', '=', False)], order='sequence, name')
        sequence = 0
        for root in roots:
            sequence = root._create_report_line(line_model, expression_model, report, None, sequence)

    def _create_report_line(self, line_model, expression_model, report, parent_line, sequence):
        self.ensure_one()
        sequence += 1
        line = line_model.create({
            'report_id': report.id,
            'name': self.name,
            'code': 'CT_%d' % self.id,
            'parent_id': parent_line.id if parent_line else False,
            'sequence': sequence,
        })
        children = self.child_ids.sorted(key=lambda c: (c.sequence, c.name))
        if children:
            child_codes = []
            for child in children:
                sequence = child._create_report_line(line_model, expression_model, report, line, sequence)
                child_codes.append('CT_%d' % child.id)
            expression_model.create({
                'report_line_id': line.id,
                'label': 'balance',
                'engine': 'aggregation',
                'formula': ' + '.join('%s.balance' % code for code in child_codes),
            })
        else:
            account_ids = self.account_ids.ids or [0]
            expression_model.create({
                'report_line_id': line.id,
                'label': 'balance',
                'engine': 'domain',
                'formula': str([('account_id', 'in', account_ids)]),
                'subformula': 'sum',
            })
            if self.account_ids:
                
                line.foldable = True
                for account in self.account_ids.sorted(key=lambda a: a.code or ''):
                    sequence += 1
                    account_line = line_model.create({
                        'report_id': report.id,
                        'name': account.name,
                        'code': 'CT_%d_A_%d' % (self.id, account.id),
                        'parent_id': line.id,
                        'sequence': sequence,
                    })
                    expression_model.create({
                        'report_line_id': account_line.id,
                        'label': 'balance',
                        'engine': 'domain',
                        'formula': str([('account_id', '=', account.id)]),
                        'subformula': 'sum',
                    })
        return sequence
