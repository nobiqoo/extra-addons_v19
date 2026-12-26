# -*- coding: utf-8 -*-
import base64
import io
import json
import logging
import re
import zipfile
from datetime import date
from xml.etree import ElementTree

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.mimetypes import guess_mimetype

_logger = logging.getLogger(__name__)

DOC_TYPES = [
    ('cv', 'Hoja de vida'),
    ('id', 'Documento de identidad'),
    ('eps', 'Certificado EPS'),
    ('afp', 'Certificado fondo de pensiones'),
    ('severance', 'Certificado fondo de cesantías'),
    ('bank', 'Certificado bancario'),
    ('diploma', 'Diploma o acta de grado'),
    ('form', 'Formato de ingreso o solicitud'),
    ('civil', 'Registro civil'),
    ('migration', 'Documento migratorio'),
    ('other', 'Otro'),
]
SECTIONS = [
    ('applicant', 'Información de postulación'),
    ('partner', 'Tercero'),
    ('personal', 'Información privada'),
    ('education', 'Educación'),
    ('permit', 'Permiso de trabajo'),
    ('bank', 'Cuenta bancaria'),
    ('social', 'Seguridad social (contrato)'),
    ('emergency', 'Contactos de emergencia'),
    ('family', 'Información familiar'),
    ('reference', 'Referencias personales'),
]
# key: (label, section, document types in order of precedence; only these are valid sources)
FIELDS = {
    'identification_type': ('Tipo de identificación', 'applicant', ('id', 'migration', 'form', 'cv')),
    'identification_number': ('Número de identificación', 'applicant', ('id', 'migration', 'form', 'cv')),
    'street': ('Dirección de residencia', 'applicant', ('form', 'cv', 'bank')),
    'city': ('Ciudad de residencia', 'applicant', ('form', 'cv')),
    'first_name': ('Primer nombre', 'partner', ('id', 'migration', 'form', 'cv')),
    'second_name': ('Segundo nombre', 'partner', ('id', 'migration', 'form', 'cv')),
    'first_lastname': ('Primer apellido', 'partner', ('id', 'migration', 'form', 'cv')),
    'second_lastname': ('Segundo apellido', 'partner', ('id', 'migration', 'form', 'cv')),
    'birthdate': ('Fecha de nacimiento', 'personal', ('id', 'migration', 'form', 'civil', 'cv')),
    'place_of_birth': ('Lugar de nacimiento', 'personal', ('id', 'migration', 'form', 'cv')),
    'country_of_birth': ('País de nacimiento', 'personal', ('id', 'migration', 'form', 'cv')),
    'nationality': ('Nacionalidad', 'personal', ('id', 'migration', 'form', 'cv')),
    'sex': ('Sexo', 'personal', ('id', 'migration', 'form')),
    'phone': ('Teléfono personal', 'personal', ('form', 'cv')),
    'email': ('Correo personal', 'personal', ('form', 'cv')),
    'marital': ('Estado civil', 'personal', ('form', 'cv')),
    'children': ('Hijos dependientes', 'personal', ('form', 'cv')),
    'certificate': ('Nivel de estudios', 'education', ('diploma', 'cv', 'form')),
    'study_field': ('Campo de estudio', 'education', ('diploma', 'cv', 'form')),
    'study_school': ('Institución educativa', 'education', ('diploma', 'cv', 'form')),
    'permit_no': ('Número de permiso de trabajo', 'permit', ('migration', 'id')),
    'visa_no': ('Número de visa', 'permit', ('migration', 'id')),
    'visa_expire': ('Vencimiento de la visa', 'permit', ('migration', 'id')),
    'permit_expire': ('Vencimiento del permiso de trabajo', 'permit', ('migration', 'id')),
    'bank_name': ('Banco', 'bank', ('bank',)),
    'bank_account_number': ('Número de cuenta', 'bank', ('bank',)),
    'eps': ('EPS', 'social', ('eps',)),
    'afp_pension': ('Fondo de pensiones', 'social', ('afp',)),
    'afp_severance': ('Fondo de cesantías', 'social', ('severance', 'afp')),
}
LIST_KEYS = {
    'emergency_contact': ('Contacto de emergencia', 'emergency', ('form', 'cv')),
    'family_member': ('Familiar', 'family', ('form', 'civil')),
    'personal_reference': ('Referencia', 'reference', ('cv', 'form')),
}
# Values the model may propose: code -> label (the label is shown and also accepted when editing)
CHOICES = {
    'identification_type': {
        'CC': 'Cédula de ciudadanía', 'CE': 'Cédula de extranjería', 'TI': 'Tarjeta de identidad',
        'PA': 'Pasaporte', 'PPT': 'Permiso por Protección Temporal', 'PEP': 'PEP'},
    'sex': {'male': 'Masculino', 'female': 'Femenino', 'other': 'Otro'},
    'marital': {'single': 'Soltero(a)', 'married': 'Casado(a)', 'cohabitant': 'Unión libre',
                'widower': 'Viudo(a)', 'divorced': 'Divorciado(a)'},
    'certificate': {'graduate': 'Bachiller o técnico', 'bachelor': 'Profesional', 'master': 'Maestría o especialización',
                    'doctor': 'Doctorado', 'other': 'Otro'},
}
# l10n_latam identification types by their Colombian DIAN code
ID_TYPE_CODES = {
    'CC': ('national_citizen_id',), 'CE': ('foreign_resident_card', 'foreign_colombian_card'),
    'TI': ('id_card',), 'PA': ('passport',), 'PPT': ('PPT', 'ppt'), 'PEP': ('PEP', 'pep'),
}
ID_TYPE_NAMES = {'CC': 'Cédula de ciudadanía', 'CE': 'Cédula de extranjería', 'TI': 'Tarjeta de identidad',
                 'PA': 'Pasaporte', 'PPT': 'Permiso por Protección Temporal', 'PEP': 'PEP'}
DATE_KEYS = ('birthdate', 'visa_expire', 'permit_expire')
# Fill-in values of forms and CVs that mean "no data"
PLACEHOLDERS = {'n/a', 'na', 'n.a', 'n.a.', 'no aplica', 'ninguno', 'ninguna', 'no', 'none', 'null', '-', '--', '0',
                'na@gmail.com', 'n/a@gmail.com', 'no@no.com', 'noaplica@gmail.com', 'xxx', 'sin dato', 'sin información'}
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$')
FAMILY_RELATIONS = ('father', 'mother', 'child', 'grandparent', 'spouse', 'nephew', 'stepchild')
MIMETYPES = {'pdf': 'application/pdf', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
             'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}

AI_PROMPT = """Lee los documentos del candidato que vienen adjuntos, en este orden:
%(documents)s

1. Clasifica cada documento en "documents" con su número y su tipo (cv: hoja de vida; id: cédula o documento de identidad; eps: certificado de afiliación a EPS; afp: certificado del fondo de pensiones; severance: certificado del fondo de cesantías; bank: certificado bancario; diploma: diploma o acta de grado; form: formato de ingreso o solicitud de empleo; civil: registro civil; migration: documento migratorio, visa o permiso de trabajo; other: otro). Si el tipo ya viene indicado por el usuario, respétalo.
2. En "fields" propone los datos que encuentres, uno por clave y por documento donde aparezca (si el mismo dato está en la cédula y en la hoja de vida, devuelve ambos, cada uno con su documento). Para cada uno: la clave, el valor tal como debe quedar, la confianza de 0 a 1, el fragmento literal del documento de donde salió y el número del documento. En "nit" va el NIT de la entidad cuando la clave sea eps, afp_pension o afp_severance (vacío en las demás).
   - Fechas en formato AAAA-MM-DD. Nombres y apellidos separados como están en el documento de identidad.
   - identification_type: CC, CE, TI, PA, PPT o PEP. sex: male, female u other. marital: single, married, cohabitant, widower o divorced. certificate (el título de mayor nivel): graduate (bachiller o técnico), bachelor (profesional), master (especialización o maestría), doctor u other. children: número de hijos dependientes.
   - city: solo el nombre del municipio. phone: solo dígitos. bank_account_number: solo dígitos.
3. En "emergency_contacts", "family" y "references" las listas de contactos de emergencia, familiares (con su documento, parentesco father, mother, child, grandparent, spouse, nephew o stepchild, fecha de nacimiento y si depende del candidato) y referencias (reference_type: work si es laboral, family si es familiar, other si es personal).
No propongas datos que no estén escritos en los documentos. No extraigas datos de salud."""

_ITEM = {'confidence': {'type': 'number'}, 'source': {'type': 'string'}, 'document': {'type': 'integer'}}


def _object(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def _schema():
    string = {'type': 'string'}
    return _object({
        'documents': {'type': 'array', 'items': _object({
            'document': {'type': 'integer'}, 'type': {'type': 'string', 'enum': [key for key, _label in DOC_TYPES]}})},
        'fields': {'type': 'array', 'items': _object(dict(
            key={'type': 'string', 'enum': list(FIELDS)}, value=string, nit=string, **_ITEM))},
        'emergency_contacts': {'type': 'array', 'items': _object(dict(
            name=string, phone=string, relationship=string, **_ITEM))},
        'family': {'type': 'array', 'items': _object(dict(
            name=string, document_type=string, document_number=string,
            relationship={'type': 'string', 'enum': list(FAMILY_RELATIONS)},
            birth_date=string, dependent={'type': 'boolean'}, **_ITEM))},
        'references': {'type': 'array', 'items': _object(dict(
            name=string, reference_type={'type': 'string', 'enum': ['work', 'family', 'other']},
            relationship=string, phone=string, **_ITEM))},
    })


def docx_text(data):
    """Plain text of a Word document (DOCX), paragraph by paragraph."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        root = ElementTree.fromstring(archive.read('word/document.xml'))
    namespace = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    paragraphs = [''.join(node.text or '' for node in paragraph.iter(namespace + 't'))
                  for paragraph in root.iter(namespace + 'p')]
    return '\n'.join(text for text in paragraphs if text.strip())


def clean_text(value):
    value = re.sub(r'\s+', ' ', str(value or '')).strip()
    return '' if value.lower() in PLACEHOLDERS else value


def clean_phone(value):
    digits = re.sub(r'\D', '', value or '')
    if digits.startswith('57') and len(digits) == 12:
        digits = digits[2:]
    return digits if 7 <= len(digits) <= 15 else ''


def parse_date(value):
    try:
        return fields.Date.to_date((value or '').strip()[:10])
    except ValueError:
        return False


def normalize(text):
    return re.sub(r'\s+', ' ', (text or '').strip().lower())


class HrAiOnboarding(models.Model):
    _name = 'hr.ai.onboarding'
    _description = 'Expediente de vinculación con IA'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char('Expediente', compute='_compute_name', store=True)
    applicant_id = fields.Many2one('hr.applicant', 'Postulación', index='btree_not_null', ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', 'Empleado', index='btree_not_null', ondelete='set null')
    partner_id = fields.Many2one('res.partner', 'Tercero', compute='_compute_partner_id')
    contract_id = fields.Many2one('hr.contract', 'Contrato', readonly=True, copy=False)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('extracted', 'En revisión'),
        ('approved', 'Aprobado'),
        ('applied', 'Aplicado'),
        ('error', 'Error'),
    ], 'Estado', default='draft', required=True, tracking=True, copy=False)
    document_ids = fields.One2many('hr.ai.onboarding.document', 'onboarding_id', 'Documentos')
    line_ids = fields.One2many('hr.ai.onboarding.line', 'onboarding_id', 'Campos propuestos')
    alerts = fields.Text('Alertas', readonly=True, copy=False)
    error_message = fields.Text('Error', readonly=True, copy=False)
    extracted_json = fields.Text('JSON extraído', readonly=True, copy=False)
    ai_model = fields.Char('Modelo de IA', readonly=True, copy=False)
    ai_tokens = fields.Integer('Tokens', readonly=True, copy=False)
    extraction_date = fields.Datetime('Fecha de extracción', readonly=True, copy=False)
    approved_by_id = fields.Many2one('res.users', 'Aprobado por', readonly=True, copy=False)
    approved_date = fields.Datetime('Fecha de aprobación', readonly=True, copy=False)
    applied_date = fields.Datetime('Fecha de aplicación', readonly=True, copy=False)
    threshold = fields.Float(related='company_id.hr_ai_onboarding_threshold')
    line_count = fields.Integer(compute='_compute_line_count')
    low_confidence_count = fields.Integer(compute='_compute_line_count')

    @api.depends('applicant_id.partner_name', 'employee_id.name')
    def _compute_name(self):
        for record in self:
            person = record.employee_id.name or record.applicant_id.partner_name or record.applicant_id.display_name
            record.name = _('Vinculación de %s', person) if person else _('Vinculación')

    @api.depends('applicant_id.partner_id', 'employee_id.partner_id')
    def _compute_partner_id(self):
        for record in self:
            record.partner_id = record.employee_id.partner_id or record.applicant_id.partner_id

    @api.depends('line_ids.confidence', 'line_ids.decision')
    def _compute_line_count(self):
        for record in self:
            record.line_count = len(record.line_ids)
            record.low_confidence_count = len(record.line_ids.filtered('low_confidence'))

    def action_open_applicant(self):
        return self.applicant_id._get_records_action()

    def action_open_employee(self):
        return self.employee_id._get_records_action()

    def action_open_contract(self):
        return self.contract_id._get_records_action()

    # ------------------------------------------------------------------ documents

    def _add_documents_from(self, attachments):
        """Documents of the dossier from the attachments of the applicant or the employee (e.g. the CV)."""
        self.ensure_one()
        known = set(self.document_ids.mapped('checksum'))
        for attachment in attachments:
            extension = (attachment.name or '').rsplit('.', 1)[-1].lower()
            if extension not in MIMETYPES or attachment.checksum in known:
                continue
            known.add(attachment.checksum)
            self.env['hr.ai.onboarding.document'].create({
                'onboarding_id': self.id,
                'file': attachment.datas,
                'file_name': attachment.name,
            })

    def _ai_files(self):
        """Files for the AI and the description of each one for the prompt."""
        files, lines = [], []
        for index, document in enumerate(self.document_ids, start=1):
            data = base64.b64decode(document.file or b'')
            mimetype = document.mimetype
            label = dict(DOC_TYPES).get(document.doc_type) if document.type_manual and document.doc_type else ''
            lines.append('Documento %s: %s%s' % (index, document.file_name, _(' (tipo indicado: %s)', label) if label else ''))
            if mimetype == MIMETYPES['docx']:
                files.append({'mimetype': 'text/plain', 'file_ref': '<file_#%s>' % index,
                              'value': _('Documento %(index)s (%(name)s):\n%(text)s',
                                         index=index, name=document.file_name, text=docx_text(data))})
            else:
                files.append({'mimetype': mimetype, 'file_ref': '<file_#%s>' % index,
                              'value': base64.b64encode(data).decode()})
        return files, '\n'.join(lines)

    # ------------------------------------------------------------------ extraction

    def action_extract(self):
        """HU-02: the AI reads the documents and proposes every field. Errors leave the dossier in Error."""
        self.ensure_one()
        if self.state in ('approved', 'applied'):
            raise UserError(_('El expediente ya fue aprobado.'))
        if not self.document_ids:
            raise UserError(_('Cargue la hoja de vida o los soportes del candidato.'))
        files, documents = self._ai_files()
        try:
            answer, tokens, model = self.company_id._hr_ai_onboarding_request(
                AI_PROMPT % {'documents': documents}, files=files, schema=_schema())
            if not isinstance(answer, dict) or not isinstance(answer.get('fields'), list):
                raise UserError(_('La IA no devolvió los datos en el formato esperado.'))
        except Exception as error:  # noqa: BLE001 - kept in the dossier for RR. HH.
            _logger.warning('Onboarding extraction %s failed: %s', self.id, error)
            self.write({'state': 'error', 'error_message': str(error)})
            self.message_post(body=_('La extracción con IA falló: %s', error))
            return True
        self.write({
            'extracted_json': json.dumps(answer, ensure_ascii=False, indent=1),
            'ai_model': model,
            'ai_tokens': tokens,
            'extraction_date': fields.Datetime.now(),
            'error_message': False,
        })
        self._load_answer(answer)
        self.message_post(body=_('Documentos leídos con IA (%(model)s, %(tokens)s tokens): %(count)s campos propuestos.',
                                 model=model, tokens=tokens, count=len(self.line_ids)))
        return True

    def _load_answer(self, answer):
        """Lines and alerts from the answer of the AI. The rules are code, not criteria of the AI."""
        self.ensure_one()
        documents = {index: document for index, document in enumerate(self.document_ids, start=1)}
        for item in answer.get('documents') or []:
            document = documents.get(item.get('document'))
            if document and not document.type_manual and item.get('type') in dict(DOC_TYPES):
                document.write({'doc_type': item['type'], 'type_manual': False})
        alerts = []
        candidates = {}
        for item in answer.get('fields') or []:
            key = item.get('key')
            document = documents.get(item.get('document'))
            if key not in FIELDS:
                continue
            value, alert = self._clean_value(key, item.get('value'))
            if alert:
                alerts.append(alert)
            if not value:
                continue
            allowed = FIELDS[key][2]
            doc_type = document.doc_type if document else False
            if doc_type not in allowed:
                if key in ('bank_name', 'bank_account_number', 'eps', 'afp_pension', 'afp_severance'):
                    alerts.append(_('%(field)s: se ignoró el dato de %(document)s; solo se toma del certificado.',
                                    field=FIELDS[key][0], document=document.file_name if document else '?'))
                    continue
                rank = len(allowed)
            else:
                rank = allowed.index(doc_type)
            candidates.setdefault(key, []).append((rank, value, item, document))

        lines = []
        for key, found in candidates.items():
            found.sort(key=lambda candidate: candidate[0])
            _rank, value, item, document = found[0]
            others = {candidate[1] for candidate in found[1:] if normalize(candidate[1]) != normalize(value)}
            if others and key in ('first_name', 'second_name', 'first_lastname', 'second_lastname', 'birthdate',
                                  'identification_number'):
                alerts.append(_('%(field)s: %(document)s dice «%(value)s» y otro documento dice «%(others)s». '
                                'Prevalece %(document)s.', field=FIELDS[key][0], value=value,
                                others=', '.join(sorted(others)), document=document.file_name if document else ''))
            lines.append(self._line_vals(key, value, item, document))

        for list_key, answer_key in (('emergency_contact', 'emergency_contacts'), ('family_member', 'family'),
                                     ('personal_reference', 'references')):
            for item in answer.get(answer_key) or []:
                data = self._clean_list_item(list_key, item, alerts)
                if data:
                    lines.append(self._list_line_vals(list_key, data, item, documents.get(item.get('document'))))

        alerts += self._check_rules(lines)
        self.line_ids.unlink()
        self.write({
            'line_ids': [fields.Command.create(vals) for vals in lines],
            'alerts': '\n'.join('• ' + alert for alert in alerts) or False,
            'state': 'extracted',
        })

    def _clean_value(self, key, raw):
        """Value as shown in the review, or '' with an alert when it is not valid."""
        value = clean_text(raw)
        label = FIELDS[key][0]
        if not value:
            return '', None
        if key in CHOICES:
            code = self._choice_code(key, value)
            return (CHOICES[key][code], None) if code else ('', _('%(field)s: «%(value)s» no es un valor válido.',
                                                                  field=label, value=value))
        if key in DATE_KEYS:
            parsed = parse_date(value)
            return (fields.Date.to_string(parsed), None) if parsed else (
                '', _('%(field)s: «%(value)s» no es una fecha válida.', field=label, value=value))
        if key == 'email':
            return (value.lower(), None) if EMAIL_RE.match(value) else (
                '', _('Correo personal: «%s» no es un correo válido; se deja vacío.', value))
        if key == 'phone':
            phone = clean_phone(value)
            return (phone, None) if phone else ('', _('Teléfono: «%s» no es un teléfono válido; se deja vacío.', value))
        if key == 'children':
            return (str(int(value)), None) if value.isdigit() else ('', None)
        if key in ('identification_number', 'bank_account_number'):
            return re.sub(r'[^0-9A-Za-z]', '', value).upper(), None
        return value, None

    def _clean_list_item(self, list_key, item, alerts):
        name = clean_text(item.get('name'))
        if not name:
            return None
        phone = clean_phone(item.get('phone')) if 'phone' in item else ''
        if list_key == 'emergency_contact':
            return {'name': name, 'phone': phone, 'relationship': clean_text(item.get('relationship'))}
        if list_key == 'personal_reference':
            return {'name': name, 'phone': phone, 'relationship': clean_text(item.get('relationship')),
                    'reference_type': item.get('reference_type') if item.get('reference_type') in (
                        'work', 'family', 'other') else 'other'}
        birth_date = parse_date(item.get('birth_date'))
        data = {'name': name, 'document_type': clean_text(item.get('document_type')),
                'document_number': re.sub(r'\W', '', item.get('document_number') or ''),
                'relationship': item.get('relationship') if item.get('relationship') in FAMILY_RELATIONS else '',
                'birth_date': fields.Date.to_string(birth_date) if birth_date else '',
                'dependent': bool(item.get('dependent'))}
        if not (data['document_number'] and data['relationship'] and data['birth_date']):
            alerts.append(_('Familiar %s: sin documento, parentesco o fecha de nacimiento; queda pendiente para RR. HH.', name))
            return None
        return data

    @api.model
    def _choice_code(self, key, value):
        """Code of a choice from its code or its label (also when RR. HH. edits the value)."""
        text = normalize(value)
        for code, label in CHOICES[key].items():
            if text in (code.lower(), normalize(label)):
                return code
        return False

    def _line_vals(self, key, value, item, document):
        try:
            confidence = min(max(float(item.get('confidence') or 0), 0), 1)
        except (TypeError, ValueError):
            confidence = 0
        return {
            'key': key,
            'section': FIELDS[key][1],
            'proposed_value': value,
            'value': value,
            'nit': clean_text(item.get('nit')),
            'current_value': self._current_value(key),
            'confidence': confidence,
            'source_text': clean_text(item.get('source'))[:500],
            'document_id': document.id if document else False,
        }

    def _list_line_vals(self, list_key, data, item, document):
        vals = self._line_vals('identification_type', '', item, document)
        relation = dict(self.env['hr.family.information']._fields['relationship']._description_selection(self.env)).get(
            data.get('relationship'), data.get('relationship')) if list_key == 'family_member' else data.get('relationship')
        text = ' · '.join(part for part in (data['name'], data.get('document_number'), relation, data.get('phone'),
                                            data.get('birth_date')) if part)
        vals.update(key=False, list_key=list_key, section=LIST_KEYS[list_key][1], proposed_value=text, value=text,
                    current_value='', data=json.dumps(data, ensure_ascii=False))
        return vals

    def _check_rules(self, lines):
        """Alerts of the validation rules (code, not AI)."""
        alerts = []
        values = {vals['key']: vals['value'] for vals in lines if vals.get('key')}
        birthdate = parse_date(values.get('birthdate'))
        if birthdate and relativedelta(date.today(), birthdate).years < 18:
            alerts.append(_('La fecha de nacimiento da menor de 18 años: verifique la autorización de trabajo.'))
        number = values.get('identification_number')
        if number:
            duplicate = self._find_partner_by_number(number)
            if duplicate:
                employee = self._partner_employee(duplicate)
                alerts.append(_('La identificación %(number)s ya existe en el tercero %(partner)s%(employee)s: '
                                'al aprobar se vincula a ese tercero.', number=number, partner=duplicate.display_name,
                                employee=_(' (empleado %s)', employee.name) if employee else ''))
        if not values.get('identification_number'):
            alerts.append(_('No se encontró el número de identificación: cargue la cédula o digítelo antes de aprobar.'))
        return alerts

    def _current_value(self, key):
        """Value the target record has today, shown next to the proposed one."""
        partner = self.partner_id
        employee = self.employee_id
        contract = self._target_contract()
        name_fields = {'first_name': 'name1', 'second_name': 'name2', 'first_lastname': 'lastname1',
                       'second_lastname': 'lastname2'}
        if key in name_fields:
            return partner[name_fields[key]] or '' if partner and name_fields[key] in partner._fields else ''
        getters = {
            'identification_type': lambda: partner.l10n_latam_identification_type_id.name,
            'identification_number': lambda: partner.vat,
            'street': lambda: partner.street,
            'city': lambda: partner.city_id.name or partner.city,
            'phone': lambda: partner.phone,
            'email': lambda: partner.email,
            'birthdate': lambda: employee.birthday and fields.Date.to_string(employee.birthday),
            'place_of_birth': lambda: employee.place_of_birth,
            'country_of_birth': lambda: employee.country_of_birth.name,
            'nationality': lambda: employee.country_id.name,
            'sex': lambda: CHOICES['sex'].get(employee[self._sex_field()]) if self._sex_field() else '',
            'marital': lambda: CHOICES['marital'].get(employee.marital),
            'children': lambda: employee and str(employee.children),
            'certificate': lambda: CHOICES['certificate'].get(employee.certificate),
            'study_field': lambda: employee.study_field,
            'study_school': lambda: employee.study_school,
            'permit_no': lambda: employee.permit_no,
            'visa_no': lambda: employee.visa_no,
            'visa_expire': lambda: employee.visa_expire and fields.Date.to_string(employee.visa_expire),
            'permit_expire': lambda: employee.work_permit_expiration_date and fields.Date.to_string(
                employee.work_permit_expiration_date),
            'bank_name': lambda: employee.bank_account_id.bank_id.name,
            'bank_account_number': lambda: employee.bank_account_id.acc_number,
            'eps': lambda: contract.eps_id.name,
            'afp_pension': lambda: contract.afp_pension_id.name,
            'afp_severance': lambda: contract.afp_severance_id.name,
        }
        return (getters[key]() or '') if key in getters else ''

    def _sex_field(self):
        employee_fields = self.env['hr.employee']._fields
        return 'sex' if 'sex' in employee_fields else ('gender' if 'gender' in employee_fields else False)

    def _target_contract(self):
        """Contract where the social security is written: the last draft or running one of the employee."""
        contracts = self.employee_id.contract_ids.filtered(lambda contract: contract.state in ('draft', 'open'))
        return contracts.sorted(lambda contract: (contract.date_start or date.min, contract.id))[-1:] \
            if contracts else self.env['hr.contract']

    def _find_partner_by_number(self, number):
        number = re.sub(r'[^0-9A-Za-z]', '', number or '')
        if not number:
            return self.env['res.partner']
        return self.env['res.partner'].search([
            ('vat', '=', number), ('id', '!=', self.partner_id.id),
            '|', ('company_id', '=', False), ('company_id', '=', self.company_id.id),
        ], limit=1)

    def _partner_employee(self, partner):
        return self.env['hr.employee'].with_context(active_test=False).search(
            [('partner_id', '=', partner.id), ('company_id', '=', self.company_id.id)], limit=1)

    # ------------------------------------------------------------------ approval

    def _accepted(self):
        """Accepted values: {key: line} for single fields and {list_key: [data]} for the lists."""
        values, lists = {}, {}
        for line in self.line_ids.filtered(lambda line: line.decision == 'accept'):
            if line.list_key:
                lists.setdefault(line.list_key, []).append(json.loads(line.data or '{}'))
            elif (line.value or '').strip():
                values[line.key] = line
        return values, lists

    def action_approve(self):
        """HU-03: writes the applicant information; the rest waits for Crear empleado.
        On an employee (or an applicant whose employee already exists) everything is written at once."""
        self.ensure_one()
        if self.state != 'extracted':
            raise UserError(_('Solo se aprueba un expediente en revisión.'))
        values, _lists = self._accepted()
        if 'identification_number' not in values and not self.partner_id.vat:
            raise UserError(_('Acepte o digite el número de identificación: Crear empleado lo exige para crear el tercero.'))
        for line in self.line_ids.filtered(lambda line: line.decision == 'accept' and line.key):
            line._check_value()
        self.write({'approved_by_id': self.env.uid, 'approved_date': fields.Datetime.now(), 'state': 'approved'})
        self._apply_applicant(values)
        employee = self.employee_id or self.applicant_id.employee_id
        if employee:
            self._apply_employee(employee)
        else:
            self.message_post(body=_('Aprobado por %s: la información de postulación quedó diligenciada; '
                                     'el resto se escribe al crear el empleado.', self.env.user.name))
        return True

    def action_reset(self):
        self.ensure_one()
        if self.state == 'applied':
            raise UserError(_('El expediente ya se aplicó al empleado.'))
        self.write({'state': 'draft', 'approved_by_id': False, 'approved_date': False})
        return True

    def _signature(self):
        return Markup(_('Diligenciado por agente IA – aprobado por %(user)s. Expediente: %(link)s')) % {
            'user': self.approved_by_id.name or self.env.user.name, 'link': self._get_html_link()}

    def _ensure_partner(self):
        """The contact of the applicant, created like Crear empleado does when it is missing."""
        applicant = self.applicant_id
        if self.partner_id or not applicant:
            return self.partner_id
        if not applicant.partner_name:
            raise UserError(_('La postulación no tiene el nombre del candidato.'))
        applicant.partner_id = self.env['res.partner'].create({
            'is_company': False, 'name': applicant.partner_name, 'email': applicant.email_from,
            'phone': applicant.partner_phone})
        return applicant.partner_id

    def _apply_applicant(self, values):
        """Step 4: identification type, number, city and address of the applicant (on its contact)."""
        number = values.get('identification_number')
        if number and self.applicant_id:
            duplicate = self._find_partner_by_number(number.value)
            if duplicate:
                employee = self._partner_employee(duplicate)
                if employee and not self.employee_id:
                    raise UserError(_(
                        'La identificación %(number)s ya es del empleado %(employee)s. Si es un reingreso, '
                        'use Completar con IA en ese empleado.', number=number.value, employee=employee.name))
                previous = self.applicant_id.partner_id
                self.applicant_id.partner_id = duplicate
                self.applicant_id.message_post(body=_(
                    'La identificación %(number)s ya existía en el tercero %(partner)s: la postulación quedó vinculada '
                    'a ese tercero%(previous)s.', number=number.value, partner=duplicate.display_name,
                    previous=_(' (antes %s)', previous.display_name) if previous else ''))
        partner = self._ensure_partner()
        vals = {}
        if number:
            vals['vat'] = number.value
        id_type = values.get('identification_type') and values['identification_type']._record()
        if not id_type and number and (not partner.l10n_latam_identification_type_id
                                       or partner.l10n_latam_identification_type_id.is_vat):
            # A person's number is not a NIT: without a proposed type it is a citizenship card
            id_type = self.env['hr.ai.onboarding.line']._identification_type('CC')
        if id_type:
            vals['l10n_latam_identification_type_id'] = id_type.id
        if values.get('street'):
            vals['street'] = values['street'].value
        if values.get('city'):
            city = values['city']._record()
            if city:
                vals.update(city_id=city.id, city=city.name, state_id=city.state_id.id, country_id=city.country_id.id)
            else:
                vals['city'] = values['city'].value
        if vals:
            partner.write(vals)
        if self.applicant_id:
            applicant_vals = self.applicant_id._ai_onboarding_applicant_vals(values)
            if applicant_vals:
                self.applicant_id.write(applicant_vals)
            self.applicant_id.message_post(body=self._signature())

    def _apply_partner(self, values):
        """Step 6: names, phone and email of the contact (the ID prevails, already chosen by precedence)."""
        partner = self.partner_id
        name_fields = {'first_name': 'name1', 'second_name': 'name2', 'first_lastname': 'lastname1',
                       'second_lastname': 'lastname2'}
        vals = {}
        names = [values[key].value for key in name_fields if values.get(key)]
        if values.get('first_name') and values.get('first_lastname'):
            vals['name'] = ' '.join(names)
        for key, field_name in name_fields.items():
            if values.get(key) and field_name in partner._fields:
                vals[field_name] = values[key].value
        if values.get('phone'):
            vals['phone'] = values['phone'].value
        if values.get('email'):
            vals['email'] = values['email'].value
        if vals:
            partner.write(vals)

    def _apply_employee(self, employee):
        """Step 6 (HU-04): contact, employee tabs and the contract, in the transaction of Crear empleado."""
        self.ensure_one()
        values, lists = self._accepted()
        self.employee_id = employee
        self._apply_partner(values)
        vals = {}
        simple = {'place_of_birth': 'place_of_birth', 'study_field': 'study_field', 'study_school': 'study_school',
                  'permit_no': 'permit_no', 'visa_no': 'visa_no'}
        for key, field_name in simple.items():
            if values.get(key):
                vals[field_name] = values[key].value
        dates = {'birthdate': 'birthday', 'visa_expire': 'visa_expire', 'permit_expire': 'work_permit_expiration_date'}
        for key, field_name in dates.items():
            if values.get(key):
                vals[field_name] = parse_date(values[key].value)
        for key, field_name in (('sex', self._sex_field()), ('marital', 'marital'), ('certificate', 'certificate')):
            if values.get(key) and field_name:
                vals[field_name] = self._choice_code(key, values[key].value)
        if values.get('children'):
            vals['children'] = int(values['children'].value)
        for key, field_name in (('country_of_birth', 'country_of_birth'), ('nationality', 'country_id')):
            country = values.get(key) and values[key]._record()
            if country:
                vals[field_name] = country.id
        if values.get('email'):
            vals['payroll_mail_notifier'] = values['email'].value
        if values.get('bank_account_number'):
            account = self._bank_account(employee, values)
            vals['bank_account_id'] = account.id
            if 'bank_account_ids' in employee._fields:
                # Odoo 19 shows the accounts of the employee in Personal; the payroll pays to bank_account_id
                vals['bank_account_ids'] = [Command.link(account.id)]
        contacts = lists.get('emergency_contact') or []
        if contacts:
            vals['emergency_contact'] = contacts[0]['name']
            vals['emergency_phone'] = contacts[0].get('phone')
        if vals:
            employee.write(vals)
        self._apply_lists(employee, lists)
        self._apply_contract(self._target_contract())
        self.write({'state': 'applied', 'applied_date': fields.Datetime.now()})
        employee.message_post(body=self._signature())
        employee.partner_id.message_post(body=self._signature())
        self.message_post(body=_('Datos aplicados al empleado %s.', employee._get_html_link()))

    def _bank_account(self, employee, values):
        """Account of the bank certificate (never from the CV), reused when the contact already has it."""
        number = values['bank_account_number'].value
        partner = employee.partner_id
        Bank = self.env['res.partner.bank'].sudo()
        account = Bank.with_context(active_test=False).search(
            [('partner_id', '=', partner.id), ('acc_number', '=', number)], limit=1)
        if not account:
            bank = values.get('bank_name') and values['bank_name']._record()
            account = Bank.create({'partner_id': partner.id, 'acc_number': number, 'bank_id': bank.id if bank else False})
        return account

    def _apply_lists(self, employee, lists):
        for data in lists.get('emergency_contact') or []:
            if not employee.emergency_contact_ids.filtered(lambda contact: normalize(contact.name) == normalize(data['name'])):
                self.env['res.partner'].create({
                    'name': data['name'], 'phone': data.get('phone') or False, 'function': data.get('relationship'),
                    'employee2emergency_id': employee.id, 'type': 'other', 'parent_id': False})
        Family = self.env['hr.family.information']
        for data in lists.get('family_member') or []:
            if employee.family_information_ids.filtered(lambda member: member.document_number == data['document_number']):
                continue
            id_type = self.env['hr.ai.onboarding.line']._identification_type(data.get('document_type'))
            Family.create({
                'employee_id': employee.id, 'name': data['name'], 'document_number': data['document_number'],
                'l10n_latam_identification_type_id': id_type.id, 'relationship': data['relationship'],
                'birth_date': data['birth_date'],
                'dependency_status': 'dependent' if data.get('dependent') else 'independent'})
        for data in lists.get('personal_reference') or []:
            if not (data.get('phone') and data.get('relationship')):
                continue
            if not employee.personal_reference_ids.filtered(lambda ref: normalize(ref.name) == normalize(data['name'])):
                self.env['hr.personal.reference'].create({
                    'employee_id': employee.id, 'name': data['name'], 'reference_type': data['reference_type'],
                    'relationship': data['relationship'], 'phone': data['phone']})

    def _contract_vals(self, contract=None):
        """Social security of the certificates and the job title for the contract (only empty fields
        on a new contract; accepted values on an existing one)."""
        self.ensure_one()
        values, _lists = self._accepted()
        vals = {}
        for key, field_name in (('eps', 'eps_id'), ('afp_pension', 'afp_pension_id'),
                                ('afp_severance', 'afp_severance_id')):
            entity = values.get(key) and values[key]._record()
            if entity:
                vals[field_name] = entity.id
        job = self.employee_id.job_id or self.applicant_id.job_id
        if job and not (contract and contract.job_id):
            vals['job_id'] = job.id
        return vals

    def _apply_contract(self, contract):
        if not contract:
            return
        vals = self._contract_vals(contract)
        if vals:
            contract.write(vals)
            contract.message_post(body=self._signature())
        self.contract_id = contract


class HrAiOnboardingDocument(models.Model):
    _name = 'hr.ai.onboarding.document'
    _description = 'Documento del expediente de vinculación'
    _order = 'sequence, id'
    _rec_name = 'file_name'

    onboarding_id = fields.Many2one('hr.ai.onboarding', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    file = fields.Binary('Archivo', attachment=True, required=True)
    file_name = fields.Char('Nombre del archivo')
    checksum = fields.Char(compute='_compute_file_info', store=True)
    mimetype = fields.Char(compute='_compute_file_info', store=True)
    doc_type = fields.Selection(DOC_TYPES, 'Tipo de documento')
    type_manual = fields.Boolean('Tipo indicado por el usuario')

    @api.depends('file', 'file_name')
    def _compute_file_info(self):
        for document in self:
            data = base64.b64decode(document.file or b'')
            extension = (document.file_name or '').rsplit('.', 1)[-1].lower()
            document.mimetype = MIMETYPES.get(extension) or guess_mimetype(data)
            document.checksum = self.env['ir.attachment']._compute_checksum(data) if data else False

    @api.constrains('file', 'file_name')
    def _check_file(self):
        for document in self:
            if document.mimetype not in MIMETYPES.values():
                raise UserError(_('%s: solo se aceptan archivos PDF, DOCX, JPG o PNG.', document.file_name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('doc_type') and 'type_manual' not in vals:
                vals['type_manual'] = True
        return super().create(vals_list)

    def write(self, vals):
        if 'doc_type' in vals and 'type_manual' not in vals:
            vals['type_manual'] = bool(vals['doc_type'])
        return super().write(vals)


class HrAiOnboardingLine(models.Model):
    _name = 'hr.ai.onboarding.line'
    _description = 'Campo propuesto del expediente de vinculación'
    _order = 'section_sequence, id'

    onboarding_id = fields.Many2one('hr.ai.onboarding', required=True, ondelete='cascade', index=True)
    key = fields.Selection([(key, value[0]) for key, value in FIELDS.items()], 'Campo', readonly=True)
    list_key = fields.Selection([(key, value[0]) for key, value in LIST_KEYS.items()], 'Registro', readonly=True)
    label = fields.Char('Dato', compute='_compute_label')
    section = fields.Selection(SECTIONS, 'Sección', readonly=True)
    section_sequence = fields.Integer(compute='_compute_section_sequence', store=True)
    proposed_value = fields.Char('Propuesto por la IA', readonly=True)
    value = fields.Char('Valor')
    nit = fields.Char('NIT', readonly=True)
    current_value = fields.Char('Valor actual', readonly=True)
    confidence = fields.Float('Confianza', readonly=True)
    low_confidence = fields.Boolean(compute='_compute_low_confidence')
    edited = fields.Boolean('Editado', compute='_compute_edited')
    source_text = fields.Char('Fragmento fuente', readonly=True)
    document_id = fields.Many2one('hr.ai.onboarding.document', 'Documento', readonly=True, ondelete='set null')
    decision = fields.Selection([('accept', 'Aceptar'), ('discard', 'Descartar')], 'Decisión',
                                default='accept', required=True)
    data = fields.Text(readonly=True)

    @api.depends('key', 'list_key')
    def _compute_label(self):
        for line in self:
            line.label = FIELDS[line.key][0] if line.key else (LIST_KEYS[line.list_key][0] if line.list_key else '')

    @api.depends('section')
    def _compute_section_sequence(self):
        order = [key for key, _label in SECTIONS]
        for line in self:
            line.section_sequence = order.index(line.section) if line.section in order else len(order)

    @api.depends('confidence', 'onboarding_id.threshold')
    def _compute_low_confidence(self):
        for line in self:
            line.low_confidence = line.confidence < line.onboarding_id.threshold

    @api.depends('value', 'proposed_value')
    def _compute_edited(self):
        for line in self:
            line.edited = (line.value or '').strip() != (line.proposed_value or '').strip()

    def write(self, vals):
        if 'value' in vals and self.filtered(lambda line: line.list_key or line.onboarding_id.state != 'extracted'):
            raise UserError(_('Solo se editan los valores de un expediente en revisión; los contactos, familiares y '
                              'referencias se aceptan o descartan y se corrigen después en el empleado.'))
        return super().write(vals)

    def action_accept(self):
        self.decision = 'accept'

    def action_discard(self):
        self.decision = 'discard'

    @api.model
    def _identification_type(self, text):
        """l10n_latam identification type from CC, CE, TI, PA, PPT, PEP or its name."""
        IdType = self.env['l10n_latam.identification.type']
        text = (text or '').strip()
        code = self.env['hr.ai.onboarding']._choice_code('identification_type', text) if text else False
        code = code or text.upper()
        if 'l10n_co_document_code' in IdType._fields and code in ID_TYPE_CODES:
            found = IdType.search([('l10n_co_document_code', 'in', ID_TYPE_CODES[code])], limit=1)
            if found:
                return found
        name = ID_TYPE_NAMES.get(code) or text
        return IdType.search([('name', '=ilike', name)], limit=1) or (
            IdType.search([('name', 'ilike', name)], limit=1) if name else IdType)

    def _record(self):
        """Odoo record of a value that points to one (city, country, bank, entity, identification type)."""
        self.ensure_one()
        value = (self.value or '').strip()
        if self.key == 'identification_type':
            return self._identification_type(value)
        if self.key == 'city':
            City = self.env['res.city']
            colombia = self.env.ref('base.co', raise_if_not_found=False)
            domain = [('country_id', '=', colombia.id)] if colombia else []
            name = value.split(',')[0].strip()
            return City.search(domain + [('name', '=ilike', name)], limit=1) or City.search(
                domain + [('name', 'ilike', name)], limit=1)
        if self.key in ('country_of_birth', 'nationality'):
            Country = self.env['res.country']
            word = value.lower()
            if word.startswith('colombian') or word == 'colombia':
                return self.env.ref('base.co', raise_if_not_found=False) or Country
            return Country.search(['|', ('name', '=ilike', value), ('code', '=ilike', value)], limit=1) or \
                Country.search([('name', 'ilike', value)], limit=1)
        if self.key == 'bank_name':
            Bank = self.env['res.bank']
            return Bank.search([('name', '=ilike', value)], limit=1) or Bank.search([('name', 'ilike', value)], limit=1)
        if self.key in ('eps', 'afp_pension', 'afp_severance'):
            flag = 'eps' if self.key == 'eps' else 'afp'
            Partner = self.env['res.partner']
            nit = re.sub(r'\D', '', self.nit or '')
            if len(nit) >= 9:
                # NIT with or without the verification digit, with or without dots and dash
                found = Partner.search([(flag, '=', True), ('vat', 'in', [nit, nit[:-1], nit[:9]])], limit=1) or \
                    Partner.search([(flag, '=', True), ('vat', '=like', nit[:9] + '%')], limit=1)
                if found:
                    return found
            return Partner.search([(flag, '=', True), ('name', '=ilike', value)], limit=1) or \
                Partner.search([(flag, '=', True), ('name', 'ilike', value)], limit=1)
        return None

    def _check_value(self):
        """Edited values must still be valid before they are written."""
        for line in self:
            value = (line.value or '').strip()
            label = FIELDS[line.key][0]
            if line.key in CHOICES and not self.env['hr.ai.onboarding']._choice_code(line.key, value):
                raise UserError(_('%(field)s: «%(value)s» no es válido. Opciones: %(options)s.', field=label, value=value,
                                  options=', '.join(CHOICES[line.key].values())))
            if line.key in DATE_KEYS and not parse_date(value):
                raise UserError(_('%(field)s: «%(value)s» no es una fecha (AAAA-MM-DD).', field=label, value=value))
            if line.key == 'email' and not EMAIL_RE.match(value):
                raise UserError(_('Correo personal: «%s» no es un correo válido.', value))
            if line.key == 'children' and not value.isdigit():
                raise UserError(_('Hijos dependientes debe ser un número.'))
            if line.key in ('eps', 'afp_pension', 'afp_severance', 'identification_type') and not line._record():
                raise UserError(_('%(field)s: no se encontró «%(value)s» en Odoo. Corrija el nombre o descarte el campo.',
                                  field=label, value=value))
