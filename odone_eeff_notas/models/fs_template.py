# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .fs_tools import (
    CODE_PATTERN, PREV_SUFFIX, SECTION_SIGN, FormulaError, formula_names, normalize_header, split_name,
)

SECTIONS = [
    ('asset', 'Activo'),
    ('liability', 'Pasivo'),
    ('equity', 'Patrimonio'),
    ('income', 'Ingreso'),
    ('expense', 'Gasto'),
    ('cost', 'Costo'),
]
EQUITY_ROLES = [
    ('capital', 'Capital'),
    ('reserve', 'Reservas'),
    ('retained', 'Resultados acumulados'),
    ('result', 'Resultado del período'),
    ('other', 'Otros componentes'),
]
STANDARD_NARRATIVE_NOTES = [
    ('entity', "Entidad que reporta",
     "<p>{empresa}, identificada con NIT {nit}, presenta sus estados financieros con corte al {fecha_corte}.</p>"),
    ('basis', "Bases de preparación y políticas contables significativas",
     "<p>Los estados financieros se prepararon de acuerdo con {marco}. Se presentan en pesos colombianos, "
     "que es la moneda funcional y de presentación, y comparan {periodo_actual} con {periodo_anterior}.</p>"),
    ('subsequent', "Hechos ocurridos después del período sobre el que se informa",
     "<p>Entre el {fecha_corte} y la fecha de aprobación de los estados financieros no se presentaron hechos "
     "que requieran ajustes o revelaciones adicionales. [COMPLETAR]</p>"),
    ('approval', "Aprobación de los estados financieros",
     "<p>Los estados financieros con corte al {fecha_corte} fueron autorizados para su publicación por "
     "[COMPLETAR] el [COMPLETAR].</p>"),
]


class OdoneFsTemplate(models.Model):
    _name = 'odone.fs.template'
    _description = "Formato de estados financieros"
    _inherit = ['mail.thread']
    _order = 'company_id, name'

    name = fields.Char(string="Nombre", required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string="Compañía", required=True, default=lambda self: self.env.company, tracking=True)
    framework = fields.Selection([
        ('group1', "NIIF plenas (Grupo 1)"),
        ('group2', "NIIF para las PYMES (Grupo 2)"),
        ('group3', "Contabilidad simplificada para microempresas (Grupo 3)"),
    ], string="Marco técnico", required=True, default='group2', tracking=True)
    currency_legend = fields.Char(
        string="Leyenda de moneda", default="Cifras expresadas en pesos colombianos")
    scale = fields.Selection([
        ('1', "Pesos"),
        ('1000', "Miles de pesos"),
        ('1000000', "Millones de pesos"),
    ], string="Presentar en", required=True, default='1', tracking=True)
    rounding_method = fields.Selection([
        ('line', "Redondear cada línea (los totales suman lo presentado)"),
        ('total', "Redondear solo al presentar (los totales son exactos)"),
    ], string="Redondeo", required=True, default='line',
        help="Al presentar en miles o millones, la suma de líneas redondeadas puede diferir del total redondeado. "
             "Con 'Redondear cada línea' los subtotales y totales se calculan sobre las cifras ya redondeadas, "
             "así el estado suma visualmente; las validaciones de cuadre siempre se hacen al peso.")
    renumber_notes = fields.Boolean(
        string="Renumerar notas", default=True,
        help="Numera consecutivamente desde 1 las notas visibles, en el orden de su número.")
    show_variation = fields.Boolean(string="Mostrar variaciones", default=True)
    legal_rep_name = fields.Char(string="Representante legal")
    accountant_name = fields.Char(string="Contador")
    accountant_tp = fields.Char(string="T.P. del contador")
    auditor_name = fields.Char(string="Revisor fiscal")
    auditor_tp = fields.Char(string="T.P. del revisor fiscal")
    ai_instructions = fields.Text(
        string="Instrucciones generales para la IA",
        help="Se agregan al redactar cada nota: tono, extensión, aspectos a resaltar.")
    excluded_journal_ids = fields.Many2many(
        'account.journal', string="Diarios excluidos por defecto",
        domain="[('company_id', '=', company_id)]",
        help="Se proponen en cada juego nuevo, p. ej. el diario de cierre anual.")

    classification_ids = fields.One2many('odone.fs.classification', 'template_id', string="Clasificaciones")
    mapping_ids = fields.One2many('odone.fs.mapping', 'template_id', string="Homologación")
    note_ids = fields.One2many('odone.fs.note', 'template_id', string="Notas")
    statement_ids = fields.One2many('odone.fs.statement', 'template_id', string="Estados")
    line_ids = fields.One2many('odone.fs.statement.line', 'template_id', string="Líneas")
    check_ids = fields.One2many('odone.fs.check', 'template_id', string="Validaciones")

    mapping_count = fields.Integer(compute='_compute_counts', string="Cuentas homologadas")
    report_count = fields.Integer(compute='_compute_counts', string="Juegos")
    formula_issues = fields.Text(compute='_compute_formula_issues', string="Fórmulas por revisar")

    def _compute_counts(self):
        mapping_data = dict(self.env['odone.fs.mapping']._read_group(
            [('template_id', 'in', self.ids)], ['template_id'], ['__count']))
        report_data = dict(self.env['odone.fs.report']._read_group(
            [('template_id', 'in', self.ids)], ['template_id'], ['__count']))
        for template in self:
            template.mapping_count = mapping_data.get(template, 0)
            template.report_count = report_data.get(template, 0)

    @api.depends('line_ids.code', 'line_ids.formula', 'check_ids.left_expr', 'check_ids.right_expr')
    def _compute_formula_issues(self):
        for template in self:
            template.formula_issues = '\n'.join(template._get_formula_issues()) or False

    def _get_formula_issues(self):
        """Unknown codes used by the formulas and checks (they are allowed while configuring)."""
        self.ensure_one()
        codes = set(self.line_ids.filtered('code').mapped('code'))
        issues = []
        expressions = [(line.code or line.name, line.formula) for line in self.line_ids if line.line_type == 'formula']
        expressions += [(check.name, check.left_expr) for check in self.check_ids]
        expressions += [(check.name, check.right_expr) for check in self.check_ids]
        for label, expression in expressions:
            try:
                names = formula_names(expression)
            except FormulaError:
                continue
            missing = sorted({split_name(name)[0] for name in names} - codes)
            if missing:
                issues.append(_("%(label)s: códigos inexistentes %(codes)s", label=label, codes=', '.join(missing)))
        return issues

    def _check_formula_cycles(self):
        """Raise when a formula depends on itself in the same period (_prev references are not cycles)."""
        for template in self:
            graph = {}
            for line in template.line_ids.filtered(lambda l: l.line_type == 'formula' and l.code):
                try:
                    names = formula_names(line.formula)
                except FormulaError:
                    continue
                graph[line.code] = {name for name in names if not name.endswith(PREV_SUFFIX)}
            visiting, done = set(), set()

            def visit(code, path):
                if code in done or code not in graph:
                    return
                if code in visiting:
                    cycle = path[path.index(code):] + [code]
                    raise ValidationError(template.env._("Referencia circular entre fórmulas: %s", ' → '.join(cycle)))
                visiting.add(code)
                for dependency in graph[code]:
                    visit(dependency, path + [code])
                visiting.discard(code)
                done.add(code)

            for code in graph:
                visit(code, [])

    def action_view_reports(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Juegos de EEFF"),
            'res_model': 'odone.fs.report',
            'view_mode': 'list,form',
            'domain': [('template_id', '=', self.id)],
            'context': {'default_template_id': self.id},
        }

    def action_view_mappings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Homologación"),
            'res_model': 'odone.fs.mapping',
            'view_mode': 'list',
            'domain': [('template_id', '=', self.id)],
            'context': {'default_template_id': self.id},
        }

    def action_open_import(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Importar homologación"),
            'res_model': 'odone.fs.import.mapping',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_template_id': self.id},
        }

    def action_create_standard_structure(self):
        for template in self:
            template._create_standard_structure()

    # ------------------------------------------------------------------
    # Standard NIIF structure
    # ------------------------------------------------------------------

    def _create_standard_structure(self):
        """Create ESF, ERI, ECP and EFE from the classifications, the 3 standard checks and the
        narrative notes. Statements and checks that already exist (by code / name) are kept."""
        self.ensure_one()
        builder = _StandardBuilder(self)
        created = builder.build()
        if created:
            self.message_post(body=_("Estructura estándar creada: %s.", ', '.join(created)))
        return created


RESERVED_CODES = [
    'ESF_EFECTIVO', 'ESF_TOTAL_ACTIVO', 'ESF_TOTAL_PASIVO', 'ESF_RESULTADO', 'ESF_TOTAL_PATRIMONIO',
    'ESF_TOTAL_PASIVO_PATRIMONIO', 'ERI_INGRESOS', 'ERI_COSTOS', 'ERI_GASTOS', 'ERI_UTILIDAD_BRUTA', 'ERI_RESULTADO',
    'ERI_ORI', 'ERI_RESULTADO_INTEGRAL', 'ECP_RESULTADO', 'ECP_TOTAL', 'EFE_RESULTADO', 'EFE_DEPRECIACION',
    'EFE_OPERACION', 'EFE_INVERSION', 'EFE_PATRIMONIO', 'EFE_FINANCIACION', 'EFE_VARIACION', 'EFE_INICIAL',
    'EFE_FINAL',
]


class _StandardBuilder:
    """Builds the standard statements from the classifications of a template."""

    def __init__(self, template):
        self.template = template
        self.env = template.env
        self.used_codes = set(template.line_ids.filtered('code').mapped('code')) | set(RESERVED_CODES)
        self.class_codes = {}

    def build(self):
        created = []
        existing = set(self.template.statement_ids.mapped('code'))
        classifications = self.template.classification_ids.sorted(lambda c: (c.sequence, c.id))
        by_section = {key: classifications.filtered(lambda c, key=key: c.section == key) for key, __ in SECTIONS}
        builders = [
            ('ESF', "Estado de situación financiera", 'balance', "Sección 4", self._esf_lines),
            ('ERI', "Estado del resultado integral", 'income', "Sección 5", self._eri_lines),
            ('ECP', "Estado de cambios en el patrimonio", 'equity', "Sección 6", self._ecp_lines),
            ('EFE', "Estado de flujos de efectivo (método indirecto)", 'cashflow', "Sección 7", self._efe_lines),
        ]
        for sequence, (code, title, statement_type, reference, lines_builder) in enumerate(builders, 1):
            if code in existing:
                continue
            lines = lines_builder(by_section)
            for line_sequence, line in enumerate(lines, 1):
                line['sequence'] = line_sequence * 10
            self.env['odone.fs.statement'].create({
                'template_id': self.template.id,
                'sequence': sequence * 10,
                'code': code,
                'name': title,
                'statement_type': statement_type,
                'ifrs_reference': reference if self.template.framework == 'group2' else False,
                'line_ids': [fields.Command.create(line) for line in lines],
            })
            created.append(code)
        created += self._create_checks()
        created += self._create_narrative_notes()
        return created

    # helpers

    def _code(self, prefix, name):
        base = '%s_%s' % (prefix, re.sub(r'[^A-Z0-9]+', '_', normalize_header(name).upper()).strip('_'))
        base = base[:40].rstrip('_')
        code, index = base, 2
        while code in self.used_codes:
            code = '%s_%s' % (base, index)
            index += 1
        self.used_codes.add(code)
        return code

    def _fixed_code(self, code):
        self.used_codes.add(code)
        return code

    def _title(self, name, indent=0):
        return {'line_type': 'title', 'name': name, 'style': 'bold', 'indent': indent}

    def _blank(self):
        return {'line_type': 'blank', 'name': ' '}

    def _formula(self, code, name, formula, style='bold', indent=0, **extra):
        return dict({'line_type': 'formula', 'code': self._fixed_code(code), 'name': name,
                     'formula': formula or '0', 'style': style, 'indent': indent}, **extra)

    def _classification(self, prefix, classification, indent=1, code=None, **extra):
        line_code = self._fixed_code(code) if code else self._code(prefix, classification.name)
        self.class_codes.setdefault(prefix, {})[classification.id] = line_code
        return dict({'line_type': 'classification', 'code': line_code, 'name': classification.name,
                     'classification_ids': [fields.Command.set(classification.ids)], 'indent': indent,
                     'hide_if_zero': True}, **extra)

    def _grouped(self, classifications, section_label):
        groups = {}
        for classification in classifications:
            groups.setdefault(classification.category or section_label, []).append(classification)
        return groups

    def _cash_classification(self, assets):
        return next((c for c in assets if 'efectivo' in normalize_header(c.name)), None)

    # statements

    def _section_block(self, prefix, classifications, section_label, total_code, total_name, cash=None):
        lines, subtotal_codes = [], []
        groups = self._grouped(classifications, section_label)
        for category, items in groups.items():
            if len(groups) > 1:
                lines.append(self._title(category, indent=1))
            codes = []
            for classification in items:
                special = 'ESF_EFECTIVO' if cash and classification == cash else None
                line = self._classification(prefix, classification, indent=2 if len(groups) > 1 else 1, code=special)
                lines.append(line)
                codes.append(line['code'])
            if len(groups) > 1:
                subtotal = self._formula(
                    self._code('%s_T' % prefix, category), self.env._("Total %s", category.lower()) if category else "Total",
                    ' + '.join(codes), indent=1)
                lines.append(subtotal)
                subtotal_codes.append(subtotal['code'])
            else:
                subtotal_codes += codes
        lines.append(self._formula(total_code, total_name, ' + '.join(subtotal_codes), style='total'))
        return lines

    def _esf_lines(self, by_section):
        assets = by_section['asset']
        cash = self._cash_classification(assets)
        lines = [self._title("ACTIVO")]
        lines += self._section_block('ESF', assets, "Activo", 'ESF_TOTAL_ACTIVO', "TOTAL ACTIVO", cash=cash)
        lines += [self._blank(), self._title("PASIVO")]
        lines += self._section_block('ESF', by_section['liability'], "Pasivo", 'ESF_TOTAL_PASIVO', "TOTAL PASIVO")
        lines += [self._blank(), self._title("PATRIMONIO")]
        equity_codes = []
        for classification in by_section['equity']:
            line = self._classification('ESF', classification)
            lines.append(line)
            equity_codes.append(line['code'])
        lines.append({'line_type': 'result', 'code': self._fixed_code('ESF_RESULTADO'),
                      'name': "Resultado del período", 'indent': 1})
        equity_codes.append('ESF_RESULTADO')
        lines.append(self._formula('ESF_TOTAL_PATRIMONIO', "TOTAL PATRIMONIO", ' + '.join(equity_codes), style='total'))
        lines += [self._blank(), self._formula(
            'ESF_TOTAL_PASIVO_PATRIMONIO', "TOTAL PASIVO Y PATRIMONIO",
            'ESF_TOTAL_PASIVO + ESF_TOTAL_PATRIMONIO', style='total')]
        return lines

    def _eri_lines(self, by_section):
        lines = []
        totals = {}
        for section, label, total_code, total_name in (
            ('income', "Ingresos", 'ERI_INGRESOS', "Total ingresos"),
            ('cost', "Costos", 'ERI_COSTOS', "Total costos"),
            ('expense', "Gastos", 'ERI_GASTOS', "Total gastos"),
        ):
            codes = []
            if by_section[section]:
                lines.append(self._title(label.upper()))
            for classification in by_section[section]:
                line = self._classification('ERI', classification)
                lines.append(line)
                codes.append(line['code'])
            totals[section] = total_code
            lines.append(self._formula(total_code, total_name, ' + '.join(codes), hide_if_zero=True))
            if section == 'cost':
                lines.append(self._formula('ERI_UTILIDAD_BRUTA', "Utilidad bruta", 'ERI_INGRESOS - ERI_COSTOS'))
            lines.append(self._blank())
        lines.append(self._formula('ERI_RESULTADO', "RESULTADO DEL PERÍODO", 'ERI_UTILIDAD_BRUTA - ERI_GASTOS',
                                   style='total'))
        lines.append(self._formula('ERI_ORI', "Otro resultado integral", '0', style='normal', hide_if_zero=True))
        lines.append(self._formula('ERI_RESULTADO_INTEGRAL', "RESULTADO INTEGRAL TOTAL", 'ERI_RESULTADO + ERI_ORI',
                                   style='total'))
        return lines

    def _equity_role(self, classification):
        name = normalize_header('%s %s' % (classification.name, classification.category or ''))
        if 'integral' in name or 'superavit' in name or 'revaluacion' in name:
            return 'other'
        if 'capital' in name:
            return 'capital'
        if 'reserva' in name:
            return 'reserve'
        if any(word in name for word in ('anterior', 'acumulad', 'ejercicio', 'utilidad', 'perdida', 'resultado')):
            return 'retained'
        return 'other'

    def _ecp_lines(self, by_section):
        lines, codes = [], []
        for classification in by_section['equity']:
            line = self._classification('ECP', classification, indent=0,
                                        equity_role=self._equity_role(classification))
            lines.append(line)
            codes.append(line['code'])
        lines.append({'line_type': 'result', 'code': self._fixed_code('ECP_RESULTADO'),
                      'name': "Resultado del período", 'equity_role': 'result'})
        codes.append('ECP_RESULTADO')
        lines.append(self._formula('ECP_TOTAL', "Total patrimonio", ' + '.join(codes), style='total'))
        return lines

    def _efe_lines(self, by_section):
        esf_codes = self.class_codes.get('ESF', {})
        assets = by_section['asset']
        cash = self._cash_classification(assets)
        investing_words = ('no corriente', 'propiedad', 'planta', 'intangible', 'inversion', 'activo fijo', 'activos fijos')
        financing_words = ('financier', 'prestamo', 'leasing', 'obligaciones con')
        operating, investing, financing = [], [], []
        for classification in assets:
            if classification == cash or classification.id not in esf_codes:
                continue
            text = normalize_header('%s %s' % (classification.name, classification.category or ''))
            target = investing if any(word in text for word in investing_words) else operating
            target.append((classification, '-(%s - %s_prev)' % ((esf_codes[classification.id],) * 2)))
        for classification in by_section['liability']:
            if classification.id not in esf_codes:
                continue
            text = normalize_header('%s %s' % (classification.name, classification.category or ''))
            target = financing if any(word in text for word in financing_words) else operating
            target.append((classification, '%s - %s_prev' % ((esf_codes[classification.id],) * 2)))

        lines = [self._title("FLUJOS DE EFECTIVO DE ACTIVIDADES DE OPERACIÓN"),
                 self._formula('EFE_RESULTADO', "Resultado del período", 'ESF_RESULTADO', style='normal', indent=1)]
        operating_codes = ['EFE_RESULTADO']
        if investing:
            # Depreciation is not a cash movement: added back in operation, deducted from the investment
            lines.append({'line_type': 'prefix', 'code': self._fixed_code('EFE_DEPRECIACION'),
                          'name': "Depreciación y amortización", 'prefixes': '5160, 5165, 5260, 5265, 7360, 7365',
                          'indent': 1})
            operating_codes.append('EFE_DEPRECIACION')
        lines.append(self._title("Cambios en el capital de trabajo", indent=1))
        for classification, formula in operating:
            verb = "(Aumento) disminución" if classification.section == 'asset' else "Aumento (disminución)"
            code = self._code('EFE', classification.name)
            lines.append(self._formula(code, "%s en %s" % (verb, classification.name.lower()), formula,
                                       style='normal', indent=2, hide_if_zero=True))
            operating_codes.append(code)
        lines.append(self._formula('EFE_OPERACION', "Efectivo neto de actividades de operación",
                                   ' + '.join(operating_codes)))
        lines += [self._blank(), self._title("FLUJOS DE EFECTIVO DE ACTIVIDADES DE INVERSIÓN")]
        investing_codes = []
        # depreciation is deducted from the fixed assets (or the first investing line)
        fixed_assets = next((c for c, __ in investing if any(
            word in normalize_header(c.name) for word in ('propiedad', 'planta', 'activo fijo', 'activos fijos'))),
            investing[0][0] if investing else None)
        for classification, formula in investing:
            if classification == fixed_assets:
                formula += ' - EFE_DEPRECIACION'
            code = self._code('EFE', classification.name)
            lines.append(self._formula(code, "Inversión en %s" % classification.name.lower(), formula,
                                       style='normal', indent=1, hide_if_zero=True))
            investing_codes.append(code)
        lines.append(self._formula('EFE_INVERSION', "Efectivo neto de actividades de inversión",
                                   ' + '.join(investing_codes)))
        lines += [self._blank(), self._title("FLUJOS DE EFECTIVO DE ACTIVIDADES DE FINANCIACIÓN")]
        financing_codes = []
        for classification, formula in financing:
            code = self._code('EFE', classification.name)
            lines.append(self._formula(code, "Aumento (disminución) en %s" % classification.name.lower(), formula,
                                       style='normal', indent=1, hide_if_zero=True))
            financing_codes.append(code)
        lines.append(self._formula(
            'EFE_PATRIMONIO', "Aportes, dividendos y otros movimientos patrimoniales",
            '(ESF_TOTAL_PATRIMONIO - ESF_TOTAL_PATRIMONIO_prev) - ESF_RESULTADO',
            style='normal', indent=1, hide_if_zero=True))
        financing_codes.append('EFE_PATRIMONIO')
        lines.append(self._formula('EFE_FINANCIACION', "Efectivo neto de actividades de financiación",
                                   ' + '.join(financing_codes)))
        lines += [
            self._blank(),
            self._formula('EFE_VARIACION', "Aumento (disminución) neto del efectivo",
                          'EFE_OPERACION + EFE_INVERSION + EFE_FINANCIACION'),
            self._formula('EFE_INICIAL', "Efectivo al inicio del período", 'ESF_EFECTIVO_prev', style='normal'),
            self._formula('EFE_FINAL', "EFECTIVO AL FINAL DEL PERÍODO", 'EFE_INICIAL + EFE_VARIACION', style='total'),
        ]
        return lines

    def _create_checks(self):
        existing = set(self.template.check_ids.mapped('name'))
        checks = [
            ("Activo = Pasivo + Patrimonio", 'ESF_TOTAL_ACTIVO', 'ESF_TOTAL_PASIVO + ESF_TOTAL_PATRIMONIO'),
            ("Resultado del ERI = Resultado del ESF", 'ERI_RESULTADO', 'ESF_RESULTADO'),
            ("Efectivo final del EFE = Efectivo del ESF", 'EFE_FINAL', 'ESF_EFECTIVO'),
        ]
        created = []
        for sequence, (name, left, right) in enumerate(checks, 1):
            if name in existing:
                continue
            self.env['odone.fs.check'].create({
                'template_id': self.template.id, 'sequence': sequence * 10, 'name': name,
                'left_expr': left, 'right_expr': right, 'tolerance': 1.0, 'severity': 'error',
            })
            created.append(name)
        return created

    def _create_narrative_notes(self):
        notes = self.template.note_ids
        titles = {normalize_header(title) for title in notes.mapped('title')}
        numbers = set(notes.mapped('number'))
        created = []
        for key, title, text in STANDARD_NARRATIVE_NOTES:
            if normalize_header(title) in titles:
                continue
            if key in ('entity', 'basis'):
                number = 1 if key == 'entity' else 2
                if number in numbers:
                    number = max(numbers | {0}) + 1
            else:
                number = max(numbers | {0}) + 1
            numbers.add(number)
            self.env['odone.fs.note'].create({
                'template_id': self.template.id, 'number': number, 'title': title,
                'note_type': 'narrative', 'base_text': text,
            })
            created.append(self.env._("Nota %(number)s %(title)s", number=number, title=title))
        return created


class OdoneFsClassification(models.Model):
    _name = 'odone.fs.classification'
    _description = "Clasificación de estados financieros"
    _order = 'template_id, sequence, id'

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Nombre", required=True)
    category = fields.Char(string="Rubro", help="Agrupa las clasificaciones en el estado, p. ej. Activo corriente.")
    section = fields.Selection(SECTIONS, string="Sección", required=True)
    sign = fields.Integer(string="Signo", compute='_compute_sign',
                          help="Saldo natural = (débito − crédito) × signo de la sección.")
    mapping_ids = fields.One2many('odone.fs.mapping', 'classification_id', string="Cuentas")
    note_ids = fields.Many2many('odone.fs.note', compute='_compute_note_ids', string="Notas")

    _name_uniq = models.Constraint(
        'UNIQUE(template_id, name)',
        "Ya existe una clasificación con ese nombre en el formato.",
    )

    @api.depends('section')
    def _compute_sign(self):
        for classification in self:
            classification.sign = SECTION_SIGN.get(classification.section, 1)

    @api.depends('mapping_ids.note_id')
    def _compute_note_ids(self):
        for classification in self:
            classification.note_ids = classification.mapping_ids.note_id


class OdoneFsMapping(models.Model):
    _name = 'odone.fs.mapping'
    _description = "Homologación de cuentas"
    _order = 'template_id, code'
    _rec_name = 'code'

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='cascade', index=True)
    code = fields.Char(string="Código / prefijo", required=True,
                       help="Cada cuenta toma la fila del prefijo más largo que coincida.")
    name = fields.Char(string="Nombre")
    classification_id = fields.Many2one(
        'odone.fs.classification', string="Clasificación", required=True, ondelete='restrict',
        domain="[('template_id', '=', template_id)]")
    section = fields.Selection(related='classification_id.section')
    note_id = fields.Many2one('odone.fs.note', string="Nota", ondelete='set null',
                              domain="[('template_id', '=', template_id)]")
    detail = fields.Char(string="Detalle", help="Agrupa las cuentas en la tabla de la nota.")
    detail_sequence = fields.Integer(string="Orden del detalle", default=10)

    _code_uniq = models.Constraint(
        'UNIQUE(template_id, code)',
        "El código o prefijo ya está homologado en este formato.",
    )

    @api.constrains('code')
    def _check_code(self):
        for mapping in self:
            if not re.fullmatch(r'[0-9A-Za-z]+', mapping.code or ''):
                raise ValidationError(_("El código %s solo puede tener letras y números.", mapping.code))


class OdoneFsNote(models.Model):
    _name = 'odone.fs.note'
    _description = "Nota a los estados financieros"
    _order = 'template_id, number, id'

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='cascade', index=True)
    number = fields.Integer(string="Número", required=True)
    title = fields.Char(string="Título", required=True)
    note_type = fields.Selection([
        ('figures', "Con cifras"),
        ('narrative', "Narrativa"),
    ], string="Tipo", required=True, default='figures')
    base_text = fields.Html(
        string="Texto base", sanitize=True,
        help="Variables: {empresa}, {nit}, {marco}, {fecha_corte}, {periodo_actual}, {periodo_anterior}, "
             "{total_actual}, {total_anterior}, {variacion}, {variacion_pct}.")
    policy = fields.Html(string="Política contable")
    ai_instructions = fields.Text(string="Instrucciones IA")
    ai_enabled = fields.Boolean(string="Redactar con IA", default=True)
    show_detail = fields.Boolean(string="Mostrar detalle", default=True)
    by_account = fields.Boolean(string="Desglosar por cuenta")
    show_variation = fields.Boolean(string="Mostrar variación", default=True)
    hide_if_zero = fields.Boolean(string="Ocultar si es cero", default=True)
    mapping_ids = fields.One2many('odone.fs.mapping', 'note_id', string="Cuentas")

    _number_uniq = models.Constraint(
        'UNIQUE(template_id, number)',
        "Ya existe una nota con ese número en el formato.",
    )

    @api.depends('number', 'title')
    def _compute_display_name(self):
        for note in self:
            note.display_name = _("Nota %(number)s. %(title)s", number=note.number, title=note.title or '')


class OdoneFsStatement(models.Model):
    _name = 'odone.fs.statement'
    _description = "Estado financiero"
    _order = 'template_id, sequence, id'

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Título", required=True)
    code = fields.Char(string="Código", required=True)
    statement_type = fields.Selection([
        ('balance', "Situación financiera"),
        ('income', "Resultado integral"),
        ('equity', "Cambios en el patrimonio"),
        ('cashflow', "Flujos de efectivo"),
        ('other', "Otro"),
    ], string="Tipo", required=True, default='other')
    ifrs_reference = fields.Char(string="Referencia NIIF")
    show_reference = fields.Boolean(string="Mostrar referencia")
    active = fields.Boolean(default=True)
    line_ids = fields.One2many('odone.fs.statement.line', 'statement_id', string="Líneas", copy=True)

    _code_uniq = models.Constraint(
        'UNIQUE(template_id, code)',
        "Ya existe un estado con ese código en el formato.",
    )


class OdoneFsStatementLine(models.Model):
    _name = 'odone.fs.statement.line'
    _description = "Línea de estado financiero"
    _order = 'statement_id, sequence, id'

    statement_id = fields.Many2one('odone.fs.statement', string="Estado", required=True, ondelete='cascade',
                                   index=True)
    template_id = fields.Many2one(related='statement_id.template_id', store=True, index=True)
    sequence = fields.Integer(default=10)
    code = fields.Char(string="Código", help="Nombre de la línea en las fórmulas; único en el formato.")
    name = fields.Char(string="Concepto", required=True)
    line_type = fields.Selection([
        ('title', "Título"),
        ('classification', "Clasificaciones"),
        ('prefix', "Prefijos de cuenta"),
        ('result', "Resultado del período"),
        ('formula', "Fórmula"),
        ('blank', "Espacio"),
    ], string="Tipo", required=True, default='classification')
    classification_ids = fields.Many2many(
        'odone.fs.classification', string="Clasificaciones", domain="[('template_id', '=', template_id)]")
    prefixes = fields.Char(
        string="Prefijos", help="Separados por coma; con '-' se excluyen. P. ej. 1105, 1110, -111099. "
                                "Suma débito − crédito × signo.")
    formula = fields.Char(
        string="Fórmula", help="Códigos de línea con + - * / ( ), abs, min, max y round. "
                               "El sufijo _prev toma el período anterior, p. ej. -(ESF_CXC - ESF_CXC_prev).")
    sign = fields.Selection([('1', "+"), ('-1', "−")], string="Signo", required=True, default='1')
    style = fields.Selection([
        ('normal', "Normal"),
        ('bold', "Negrita"),
        ('total', "Total"),
    ], string="Estilo", required=True, default='normal')
    indent = fields.Integer(string="Sangría", default=0)
    note_id = fields.Many2one('odone.fs.note', string="Nota forzada", ondelete='set null',
                              domain="[('template_id', '=', template_id)]",
                              help="Reemplaza las notas que salen de la homologación.")
    hide_if_zero = fields.Boolean(string="Ocultar si es cero")
    visible = fields.Boolean(string="Visible", default=True)
    equity_role = fields.Selection(EQUITY_ROLES, string="Rol en patrimonio",
                                   help="Columna del estado de cambios en el patrimonio.")

    _code_uniq = models.Constraint(
        'UNIQUE(template_id, code)',
        "El código de línea debe ser único en el formato.",
    )

    @api.constrains('code', 'formula', 'line_type')
    def _check_formula(self):
        for line in self:
            if line.code and (not CODE_PATTERN.match(line.code) or line.code.endswith(PREV_SUFFIX)):
                raise ValidationError(_(
                    "El código %s debe empezar por una letra, tener solo letras, números y _ "
                    "y no terminar en _prev.", line.code))
            if line.line_type == 'formula':
                try:
                    formula_names(line.formula)
                except FormulaError as e:
                    raise ValidationError(_("Fórmula inválida en %(line)s: %(error)s",
                                            line=line.code or line.name, error=e)) from e
        self.template_id._check_formula_cycles()


class OdoneFsCheck(models.Model):
    _name = 'odone.fs.check'
    _description = "Validación de estados financieros"
    _order = 'template_id, sequence, id'

    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Nombre", required=True)
    left_expr = fields.Char(string="Expresión izquierda", required=True)
    right_expr = fields.Char(string="Expresión derecha", required=True)
    tolerance = fields.Float(string="Tolerancia", default=1.0)
    severity = fields.Selection([('error', "Error"), ('warning', "Advertencia")], string="Severidad",
                                required=True, default='error')
    active = fields.Boolean(default=True)

    @api.constrains('left_expr', 'right_expr')
    def _check_expressions(self):
        for check in self:
            for expression in (check.left_expr, check.right_expr):
                try:
                    formula_names(expression)
                except FormulaError as e:
                    raise ValidationError(_("Expresión inválida en %(check)s: %(error)s",
                                            check=check.name, error=e)) from e
