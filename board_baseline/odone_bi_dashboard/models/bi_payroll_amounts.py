from odoo import api, fields, models


EARNINGS = (
    'earnings', 'o_salarial_earnings', 'comp_earnings', 'o_rights',
    'o_earnings', 'non_taxed_earnings',
)
COST_CATEGORIES = (*EARNINGS, 'contributions', 'provisions')
OVERTIME_CODES = ('HED', 'HEN', 'HEDDF', 'HENDF')
SURCHARGE_CODES = ('HRN', 'HRDDF', 'HRNDF')


class BiPayrollAmounts(models.AbstractModel):
    _name = 'bi.payroll.amounts'
    _description = 'Importes de nómina para OdOne BI'

    @api.model
    def _payroll_setup(self, company):
        if company not in self.env.companies:
            return None, self.env._('La compañía seleccionada no está habilitada.')
        if 'hr.payslip' not in self.env or 'hr.payslip.line' not in self.env:
            return None, self.env._('La nómina de Odoo no está instalada en esta base.')

        slips = self.env['hr.payslip']
        lines = self.env['hr.payslip.line']
        if not slips.has_access('read') or not lines.has_access('read'):
            return None, self.env._('Su usuario necesita acceso de lectura a la nómina y sus conceptos.')

        custom_fields = {'payslip_id', 'category', 'concept_id', 'total', 'qty', 'overtime_id', 'novelty_id'}
        if 'period_id' in slips._fields and custom_fields.issubset(lines._fields):
            return 'colombia', ''
        if 'date_to' in slips._fields and {'slip_id', 'code', 'total'}.issubset(lines._fields):
            return 'standard', ''
        return None, self.env._('Los campos de la nómina instalada requieren una configuración de indicadores.')

    @api.model
    def _default_end(self, company):
        setup, _note = self._payroll_setup(company)
        domain = [('company_id', '=', company.id), ('state', '=', 'paid')]
        if setup == 'colombia':
            date_group = 'period_id.end:day'
            rows = self.env['hr.payslip']._read_group(
                domain + [('period_id.end', '!=', False)], [date_group],
                order=f'{date_group} DESC', limit=1,
            )
            return fields.Date.to_date(rows[0][0]) if rows else False
        if setup == 'standard':
            return self.env['hr.payslip'].search(domain, order='date_to DESC', limit=1).date_to
        return False

    @api.model
    def _facts(self, company, start, end):
        setup, note = self._payroll_setup(company)
        if not setup:
            return {'departments': {}, 'note': note}

        custom = setup == 'colombia'
        period_end = 'period_id.end' if custom else 'date_to'
        domain = [
            ('company_id', '=', company.id), ('state', '=', 'paid'),
            (period_end, '>=', start), (period_end, '<=', end),
        ]
        slips = self.env['hr.payslip'].search_fetch(domain, ['employee_id'])
        if not slips:
            return {'departments': {}, 'note': self.env._('No hay nóminas pagadas en el período seleccionado.')}

        departments, slip_departments = self._payroll_departments(slips, custom)
        if custom:
            self._colombian_amounts(slips, departments, slip_departments)
            note = self.env._(
                'Costo registrado en nóminas pagadas por fin de período, con devengos y provisiones. '
                'Los aportes contabilizados por separado en PILA quedan fuera de este valor. '
                'El área corresponde al departamento actual del empleado.'
            )
        else:
            self._standard_amounts(slips, departments, slip_departments)
            note = self.env._(
                'Salario básico de las nóminas pagadas por fin de período. '
                'El costo completo, las horas extra y las novedades requieren reglas de nómina específicas.'
            )
        return {'departments': departments, 'note': note}

    @api.model
    def _payroll_departments(self, slips, custom):
        if not custom and 'version_id' in slips._fields and self.env['hr.version'].has_access('read'):
            slip_departments = {slip.id: slip.version_id.department_id for slip in slips}
        else:
            employees = self.env['hr.employee.public'].with_context(active_test=False).search_fetch(
                [('id', 'in', slips.employee_id.ids)], ['department_id'],
            )
            employee_departments = {employee.id: employee.department_id for employee in employees}
            slip_departments = {slip.id: employee_departments.get(slip.employee_id.id) for slip in slips}

        # The public employee and department keep their own read rules. Payroll
        # amounts from a visible slip can still be reported without a department.
        department_ids = {department.id for department in slip_departments.values() if department}
        visible = self.env['hr.department'].with_context(active_test=False).search_fetch(
            [('id', 'in', list(department_ids))], ['name'],
        )
        labels = {department.id: department.name for department in visible}
        labels[0] = self.env._('Sin departamento')
        slip_departments = {
            slip: department.id if department and department.id in labels else 0
            for slip, department in slip_departments.items()
        }
        departments = {
            department_id: {
                'label': labels[department_id],
                'cost': None,
                'salary': None,
                'overtime': 0.0 if custom else None,
                'overtime_hours': None,
                'novelties': 0 if custom else None,
                'concepts': {},
            }
            for department_id in set(slip_departments.values())
        }
        return departments, slip_departments

    @api.model
    def _colombian_amounts(self, slips, departments, slip_departments):
        lines = self.env['hr.payslip.line']
        scope = [('payslip_id', 'in', slips.ids)]
        salary_label = self.env._('Salario básico')
        other_earnings = self.env._('Otros devengos')
        overtime_label = self.env._('Horas extra y recargos')
        cost_labels = {
            'contributions': self.env._('Aportes patronales'),
            'provisions': self.env._('Provisiones'),
        }
        for slip, category, amount in lines._read_group(
            scope + [('category', 'in', COST_CATEGORIES)], ['payslip_id', 'category'], ['total:sum'],
        ):
            entry = departments[slip_departments[slip.id]]
            label = cost_labels.get(category, other_earnings)
            entry['cost'] = (entry['cost'] or 0.0) + amount
            entry['concepts'][label] = entry['concepts'].get(label, 0.0) + amount

        for slip, amount in lines._read_group(
            scope + [('category', 'in', EARNINGS), ('concept_id.code', '=', 'BASICO')],
            ['payslip_id'], ['total:sum'],
        ):
            entry = departments[slip_departments[slip.id]]
            entry['salary'] = (entry['salary'] or 0.0) + amount
            entry['concepts'][salary_label] = entry['salary']
            entry['concepts'][other_earnings] -= amount

        overtime_scope = scope + [('category', 'in', EARNINGS), ('overtime_id', '!=', False)]
        for slip, amount in lines._read_group(overtime_scope, ['payslip_id'], ['total:sum']):
            entry = departments[slip_departments[slip.id]]
            entry['overtime'] += amount
            entry['concepts'][overtime_label] = entry['overtime']
            entry['concepts'][other_earnings] -= amount
        self._colombian_overtime_hours(lines, overtime_scope, departments, slip_departments)

        novelties = {department: set() for department in departments}
        for slip, novelty in lines._read_group(
            scope + [('novelty_id', '!=', False)], ['payslip_id', 'novelty_id'],
        ):
            novelties[slip_departments[slip.id]].add(novelty.id)
        for department, novelty_ids in novelties.items():
            departments[department]['novelties'] = len(novelty_ids)

    @api.model
    def _colombian_overtime_hours(self, lines, scope, departments, slip_departments):
        overtime_types = self.env['hr.overtime.type']
        if 'dian_concept_id' not in overtime_types._fields or not overtime_types.has_access('read'):
            return
        dian_concepts = self.env[overtime_types._fields['dian_concept_id'].comodel_name]
        if not dian_concepts.has_access('read') or 'dian_code' not in dian_concepts._fields:
            return

        for entry in departments.values():
            entry['overtime_hours'] = 0.0
        unknown_departments = set()
        for slip, code, quantity in lines._read_group(
            scope, ['payslip_id', 'overtime_id.overtime_type_id.dian_concept_id.dian_code'], ['qty:sum'],
        ):
            department = slip_departments[slip.id]
            if code in OVERTIME_CODES:
                departments[department]['overtime_hours'] += quantity
            elif code not in SURCHARGE_CODES:
                unknown_departments.add(department)
        for department in unknown_departments:
            departments[department]['overtime_hours'] = None

    @api.model
    def _standard_amounts(self, slips, departments, slip_departments):
        domain = [('slip_id', 'in', slips.ids), ('code', '=', 'BASIC')]
        label = self.env._('Salario básico')
        for slip, amount in self.env['hr.payslip.line']._read_group(domain, ['slip_id'], ['total:sum']):
            entry = departments[slip_departments[slip.id]]
            entry['salary'] = (entry['salary'] or 0.0) + amount
            entry['concepts'][label] = entry['salary']
