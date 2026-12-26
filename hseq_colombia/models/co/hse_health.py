# -*- coding: utf-8 -*-
"""Perfil sociodemográfico, diagnóstico de condiciones de salud y vigilancia epidemiológica.

Res. 0312 de 2019, estándares 3.1.1 (descripción sociodemográfica y
diagnóstico de condiciones de salud), 3.1.2 (actividades de medicina del
trabajo y de prevención y promoción), 3.1.6 (restricciones y
recomendaciones médico laborales); Res. 1016 de 1989 (vigilancia
epidemiológica). Decreto 1072 de 2015,
art. 2.2.4.6.12 y 2.2.4.6.16. Res. 1843 de 2025 (evaluaciones médicas).
Ley 1581 de 2012: datos sensibles con autorización y acceso restringido.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

SVE_TYPES = [
    ('osteomuscular', 'Osteomuscular / biomecánico'),
    ('auditory', 'Conservación auditiva'),
    ('respiratory', 'Respiratorio'),
    ('cardiovascular', 'Cardiovascular'),
    ('psychosocial', 'Psicosocial'),
    ('visual', 'Visual'),
    ('chemical', 'Riesgo químico'),
    ('dermatological', 'Dermatológico'),
    ('other', 'Otro'),
]
HEALTH_CATEGORIES = SVE_TYPES[:4] + [
    ('metabolic', 'Metabólico / nutricional'), ('mental', 'Salud mental'),
] + SVE_TYPES[5:]
EDUCATION = [
    ('none', 'Sin escolaridad'), ('primary', 'Primaria'), ('secondary', 'Bachillerato'),
    ('technical', 'Técnico'), ('technologist', 'Tecnólogo'), ('professional', 'Profesional'),
    ('specialization', 'Especialización'), ('master', 'Maestría'), ('doctorate', 'Doctorado'),
]
AGE_RANGES = [('lt18', 'Menor de 18'), ('18_25', '18 a 25'), ('26_35', '26 a 35'), ('36_45', '36 a 45'),
              ('46_55', '46 a 55'), ('gt55', 'Mayor de 55')]
SENIORITY_RANGES = [('lt1', 'Menos de 1 año'), ('1_5', '1 a 5 años'), ('5_10', '5 a 10 años'),
                    ('gt10', 'Más de 10 años')]


def _age_range(age):
    if age < 18:
        return 'lt18'
    for limit, key in ((25, '18_25'), (35, '26_35'), (45, '36_45'), (55, '46_55')):
        if age <= limit:
            return key
    return 'gt55'


class HseSociodemographicProfile(models.Model):
    """Encuesta del perfil sociodemográfico (una por trabajador y año).

    Los listados pivote y gráficos de este modelo son la descripción
    sociodemográfica consolidada que pide el estándar 3.1.1.
    """
    _name = 'hse.sociodemographic.profile'
    _description = 'Perfil sociodemográfico del trabajador'
    _order = 'year desc, employee_id'

    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    date = fields.Date('Fecha de diligenciamiento', required=True, default=fields.Date.context_today)
    consent = fields.Boolean('Autoriza el tratamiento de sus datos (Ley 1581 de 2012)')
    consent_date = fields.Date('Fecha de la autorización')
    job_id = fields.Many2one('hr.job', 'Cargo', compute='_compute_from_employee', store=True, readonly=False)
    department_id = fields.Many2one('hr.department', 'Área', compute='_compute_from_employee', store=True,
                                    readonly=False)
    work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', compute='_compute_from_employee',
                                     store=True, readonly=False)
    age = fields.Integer('Edad', compute='_compute_from_employee', store=True, readonly=False)
    age_range = fields.Selection(AGE_RANGES, 'Rango de edad', compute='_compute_ranges', store=True)
    sex = fields.Selection([('male', 'Hombre'), ('female', 'Mujer'), ('other', 'Otro')], 'Sexo',
                           compute='_compute_from_employee', store=True, readonly=False)
    marital = fields.Selection([
        ('single', 'Soltero(a)'), ('married', 'Casado(a)'), ('cohabitant', 'Unión libre'),
        ('widower', 'Viudo(a)'), ('divorced', 'Separado(a) / divorciado(a)'),
    ], 'Estado civil', compute='_compute_from_employee', store=True, readonly=False)
    children = fields.Integer('Hijos', compute='_compute_from_employee', store=True, readonly=False)
    dependents = fields.Integer('Personas a cargo')
    education = fields.Selection(EDUCATION, 'Escolaridad')
    stratum = fields.Selection([(str(i), str(i)) for i in range(1, 7)], 'Estrato')
    housing = fields.Selection([('own', 'Propia'), ('rented', 'Arrendada'), ('family', 'Familiar'),
                                ('other', 'Otra')], 'Vivienda')
    zone = fields.Selection([('urban', 'Urbana'), ('rural', 'Rural')], 'Zona de residencia')
    transport = fields.Selection([('walk', 'A pie'), ('bike', 'Bicicleta'), ('motorcycle', 'Motocicleta'),
                                  ('car', 'Carro'), ('public', 'Transporte público'),
                                  ('company', 'Ruta de la empresa')], 'Medio de transporte')
    income_range = fields.Selection([('1', 'Hasta 1 SMMLV'), ('2', 'Más de 1 y hasta 2 SMMLV'),
                                     ('4', 'Más de 2 y hasta 4 SMMLV'), ('5', 'Más de 4 SMMLV')],
                                    'Ingresos')
    shift = fields.Selection([('day', 'Diurno'), ('night', 'Nocturno'), ('rotating', 'Rotativo'),
                              ('mixed', 'Mixto')], 'Turno')
    seniority_years = fields.Float('Antigüedad (años)', digits=(4, 1), compute='_compute_from_employee',
                                   store=True, readonly=False)
    seniority_range = fields.Selection(SENIORITY_RANGES, 'Antigüedad', compute='_compute_ranges', store=True)
    # Hábitos y condiciones de salud declaradas: datos sensibles
    smoker = fields.Boolean('Fuma', groups='hseq_colombia.group_hse_medical')
    alcohol = fields.Selection([('no', 'No consume'), ('occasional', 'Ocasional'), ('frequent', 'Frecuente')],
                               'Consumo de alcohol', groups='hseq_colombia.group_hse_medical')
    physical_activity = fields.Boolean('Practica actividad física (150 min/semana o más)',
                                       groups='hseq_colombia.group_hse_medical')
    disability = fields.Boolean('Persona con discapacidad', groups='hseq_colombia.group_hse_medical')
    declared_conditions = fields.Text('Enfermedades diagnosticadas que declara',
                                      groups='hseq_colombia.group_hse_medical')

    _employee_year_uniq = models.Constraint('unique(employee_id, year)', 'El trabajador ya tiene perfil sociodemográfico en ese año.')

    @api.model
    def _first_contract_date(self, employee):
        """Inicio de la vinculación actual: contratos seguidos, con interrupciones de menos de 4 días."""
        start = False
        contracts = employee.contract_ids.filtered(lambda c: c.date_start and c.state != 'cancel')
        for contract in contracts.sorted('date_start', reverse=True):
            if start and contract.date_end and (start - contract.date_end).days >= 4:
                break
            start = contract.date_start
        return start

    @api.depends('employee_id', 'date')
    def _compute_from_employee(self):
        marital_map = {'single': 'single', 'married': 'married', 'cohabitant': 'cohabitant',
                       'widower': 'widower', 'divorced': 'divorced'}
        for rec in self:
            emp = rec.employee_id.sudo()
            if not emp:
                continue
            day = rec.date or fields.Date.context_today(rec)
            rec.job_id = emp.job_id
            rec.department_id = emp.department_id
            rec.work_center_id = emp.hse_work_center_id
            if emp.birthday:
                rec.age = relativedelta(day, emp.birthday).years
            if emp.sex in ('male', 'female', 'other'):
                rec.sex = emp.sex
            rec.marital = marital_map.get(emp.marital) or rec.marital
            rec.children = emp.children
            # Primer contrato de la nómina colombiana (hr_payroll_co) o, sin contratos, la fecha de creación
            start = self._first_contract_date(emp) or (emp.create_date and emp.create_date.date())
            if start:
                rec.seniority_years = round((day - start).days / 365.25, 1)

    @api.depends('age', 'seniority_years')
    def _compute_ranges(self):
        for rec in self:
            rec.age_range = _age_range(rec.age) if rec.age else False
            years = rec.seniority_years
            rec.seniority_range = 'lt1' if years < 1 else '1_5' if years < 5 else '5_10' if years < 10 else 'gt10'

    @api.model
    def action_generate_year(self):
        """Crea el perfil del año en curso para los trabajadores activos que no lo tienen."""
        year = fields.Date.context_today(self).year
        employees = self.env['hr.employee'].search([('company_id', 'in', self.env.companies.ids)])
        existing = self.search([('year', '=', year)]).mapped('employee_id')
        self.create([{'employee_id': e.id, 'year': year} for e in employees - existing])
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'list,pivot,graph,form',
                'name': _('Perfil sociodemográfico %s', year), 'domain': [('year', '=', year)]}


class HseHealthDiagnosis(models.Model):
    """Diagnóstico de condiciones de salud: consolidado anonimizado que entrega la IPS."""
    _name = 'hse.health.diagnosis'
    _description = 'Diagnóstico de condiciones de salud'
    _inherit = ['mail.thread']
    _order = 'year desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    date = fields.Date('Fecha del informe', required=True, default=fields.Date.context_today)
    ips_id = fields.Many2one('res.partner', 'IPS / médico', domain=[('hse_is_ips', '=', True)])
    population = fields.Integer('Trabajadores evaluados', required=True)
    report = fields.Binary('Informe de la IPS', attachment=True)
    report_name = fields.Char('Nombre del informe')
    summary = fields.Html('Conclusiones')
    recommendations = fields.Html('Recomendaciones para el SG-SST')
    line_ids = fields.One2many('hse.health.diagnosis.line', 'diagnosis_id', 'Hallazgos agregados', copy=True)
    sve_program_ids = fields.Many2many('hse.sve.program', string='Programas de vigilancia que alimenta')
    state = fields.Selection([('draft', 'Borrador'), ('done', 'Revisado')], default='draft', required=True,
                             tracking=True, string='Estado')

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Diagnóstico de condiciones de salud %s', rec.year)

    @api.constrains('line_ids', 'population')
    def _check_lines(self):
        for rec in self:
            for line in rec.line_ids:
                if line.cases > rec.population:
                    raise UserError(_('Hay más casos (%s) que trabajadores evaluados en "%s".',
                                      line.cases, line.finding))

    def action_done(self):
        for rec in self:
            if not rec.line_ids:
                raise UserError(_('Registre los hallazgos agregados del informe.'))
        self.write({'state': 'done'})

    def action_reset(self):
        self.write({'state': 'draft'})


class HseHealthDiagnosisLine(models.Model):
    _name = 'hse.health.diagnosis.line'
    _description = 'Hallazgo agregado del diagnóstico de salud'
    _order = 'cases desc'

    diagnosis_id = fields.Many2one('hse.health.diagnosis', required=True, ondelete='cascade', string='Diagnóstico')
    category = fields.Selection(HEALTH_CATEGORIES, 'Sistema', required=True)
    finding = fields.Char('Hallazgo / grupo diagnóstico (CIE-10)', required=True)
    cases = fields.Integer('N.º de casos', required=True)
    percent = fields.Float('% de la población', compute='_compute_percent', store=True, digits=(5, 2))

    @api.depends('cases', 'diagnosis_id.population')
    def _compute_percent(self):
        for rec in self:
            pop = rec.diagnosis_id.population
            rec.percent = rec.cases * 100.0 / pop if pop else 0.0


class HseSveProgram(models.Model):
    _name = 'hse.sve.program'
    _description = 'Programa de vigilancia epidemiológica'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'
    _check_company_auto = True

    name = fields.Char('Programa', required=True)
    sve_type = fields.Selection(SVE_TYPES, 'Tipo', required=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean('Activo', default=True)
    responsible_id = fields.Many2one('res.users', 'Responsable', default=lambda self: self.env.user)
    objective = fields.Text('Objetivo')
    methodology = fields.Html('Metodología, criterios de inclusión y clasificación de casos')
    hazard_classification_ids = fields.Many2many('hse.hazard.classification', string='Peligros que vigila')
    hazard_line_ids = fields.Many2many('hse.hazard.matrix.line', string='Peligros de la matriz')
    diagnosis_ids = fields.Many2many('hse.health.diagnosis', string='Diagnósticos de salud')
    exposed_population = fields.Integer('Población expuesta')
    case_ids = fields.One2many('hse.sve.case', 'program_id', 'Casos',
                               groups='hseq_colombia.group_hse_medical')
    case_count = fields.Integer('Casos en seguimiento', compute='_compute_counts')
    suspect_count = fields.Integer('Sospechosos', compute='_compute_counts')
    confirmed_count = fields.Integer('Confirmados', compute='_compute_counts')
    prevalence = fields.Float('Prevalencia de casos (%)', compute='_compute_counts', digits=(5, 2))
    action_ids = fields.One2many('safety.action', 'hse_sve_program_id', 'Actividades de intervención')
    review_date = fields.Date('Próxima revisión del programa')

    def _compute_counts(self):
        Case = self.env['hse.sve.case'].sudo()
        for rec in self:
            cases = Case.search([('program_id', '=', rec.id), ('state', '=', 'open')])
            rec.case_count = len(cases)
            rec.suspect_count = len(cases.filtered(lambda c: c.classification == 'suspect'))
            rec.confirmed_count = len(cases.filtered(lambda c: c.classification == 'confirmed'))
            pop = rec.exposed_population
            rec.prevalence = (rec.suspect_count + rec.confirmed_count) * 100.0 / pop if pop else 0.0


class HseSveCase(models.Model):
    """Caso de salud de un trabajador: vigilancia, restricciones, calificación y reintegro. Confidencial."""
    _name = 'hse.sve.case'
    _description = 'Caso de salud en seguimiento'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'next_followup_date, id desc'

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True, tracking=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    program_id = fields.Many2one('hse.sve.program', 'Programa de vigilancia', index=True)
    case_type = fields.Selection([
        ('surveillance', 'Vigilancia epidemiológica'),
        ('restriction', 'Restricciones / recomendaciones médico laborales'),
        ('origin', 'Calificación de origen'),
        ('pcl', 'Calificación de pérdida de capacidad laboral (PCL)'),
        ('reintegration', 'Reintegro o reubicación laboral'),
    ], 'Tipo de caso', required=True, default='surveillance', tracking=True)
    classification = fields.Selection([('exposed', 'Expuesto sin alteración'), ('suspect', 'Caso sospechoso'),
                                       ('confirmed', 'Caso confirmado')], 'Clasificación en el SVE',
                                      default='exposed', tracking=True)
    date_open = fields.Date('Apertura', required=True, default=fields.Date.context_today)
    origin_exam_id = fields.Many2one('hse.medical.exam', 'Evaluación médica de origen')
    restrictions = fields.Text('Restricciones y recomendaciones')
    restriction_end_date = fields.Date('Vigentes hasta')
    workplace_adjustments = fields.Text('Ajustes realizados en el puesto o la tarea')
    communicated_to_boss = fields.Boolean('Recomendaciones comunicadas al jefe inmediato',
                                          help='Solo las recomendaciones, nunca el diagnóstico.')
    qualifier = fields.Selection([('eps', 'EPS'), ('arl', 'ARL'), ('afp', 'AFP / Colpensiones'),
                                  ('regional_board', 'Junta regional'), ('national_board', 'Junta nacional')],
                                 'Instancia que califica')
    origin_result = fields.Selection([('pending', 'En trámite'), ('common', 'Origen común'),
                                      ('occupational', 'Origen laboral')], 'Origen')
    pcl_percentage = fields.Float('PCL (%)', digits=(5, 2))
    qualification_date = fields.Date('Fecha del dictamen')
    disputed = fields.Boolean('Dictamen controvertido')
    incident_id = fields.Many2one('safety.incident', 'AT / EL relacionado')
    reintegration_plan = fields.Html('Plan de reintegro o reubicación')
    followup_ids = fields.One2many('hse.sve.followup', 'case_id', 'Seguimientos')
    followup_months = fields.Integer('Seguimiento cada (meses)', default=3)
    next_followup_date = fields.Date('Próximo seguimiento', compute='_compute_next_followup', store=True,
                                     readonly=False)
    state = fields.Selection([('open', 'Abierto'), ('closed', 'Cerrado')], default='open', required=True,
                             tracking=True, string='Estado')
    closing_reason = fields.Text('Motivo de cierre')

    @api.depends('followup_ids.date', 'date_open', 'followup_months')
    def _compute_next_followup(self):
        for rec in self:
            last = max(rec.followup_ids.mapped('date') or [rec.date_open]) if rec.date_open else False
            rec.next_followup_date = last + relativedelta(months=rec.followup_months or 3) if last else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.sve.case') or '/'
        return super().create(vals_list)

    def action_close(self):
        for rec in self:
            if not rec.closing_reason:
                raise UserError(_('Indique el motivo de cierre del caso %s.', rec.name))
        self.write({'state': 'closed'})

    def action_reopen(self):
        self.write({'state': 'open'})

    @api.model
    def _cron_followups(self):
        today = fields.Date.context_today(self)
        for case in self.search([('state', '=', 'open'), ('next_followup_date', '<=', today + timedelta(days=7))]):
            if case.activity_ids:
                continue
            user = case.program_id.responsible_id or case.company_id.hse_responsible_id.user_id or case.create_uid
            case.activity_schedule('mail.mail_activity_data_todo', date_deadline=case.next_followup_date,
                                   summary=_('Seguimiento del caso de salud'), user_id=user.id)


class HseSveFollowup(models.Model):
    _name = 'hse.sve.followup'
    _description = 'Seguimiento de caso de salud'
    _order = 'date desc'

    case_id = fields.Many2one('hse.sve.case', required=True, ondelete='cascade', string='Caso')
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    kind = fields.Selection([('medical', 'Valoración médica'), ('job', 'Seguimiento en el puesto'),
                             ('test', 'Prueba complementaria'), ('other', 'Otro')], 'Tipo', default='medical')
    notes = fields.Text('Resultado')
    user_id = fields.Many2one('res.users', 'Registró', default=lambda self: self.env.user)


class HseMedicalExam(models.Model):
    _inherit = 'hse.medical.exam'

    sve_case_ids = fields.One2many('hse.sve.case', 'origin_exam_id', 'Casos de salud')

    def action_done(self):
        res = super().action_done()
        Case = self.env['hse.sve.case']
        for exam in self.filtered(lambda e: e.concept == 'fit_restrictions'):
            if Case.search_count([('employee_id', '=', exam.employee_id.id), ('case_type', '=', 'restriction'),
                                  ('state', '=', 'open')]):
                continue
            Case.create({
                'employee_id': exam.employee_id.id, 'case_type': 'restriction', 'origin_exam_id': exam.id,
                'restrictions': exam.restrictions, 'restriction_end_date': exam.restriction_end_date,
            })
        return res
