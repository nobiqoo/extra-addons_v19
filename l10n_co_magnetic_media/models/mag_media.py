# -*- coding: utf-8 -*-

import io
import base64
import logging

from datetime import date, datetime
from dateutil.relativedelta import relativedelta
from odoo.exceptions import UserError
import pandas as pd

from odoo import models, fields, _, api

from ..tools import cleaner
from ..tools import engine as mm_engine

_logger = logging.getLogger(__name__)


def excel_letter(position):
    """1 -> A, 13 -> M, 27 -> AA."""
    letters = ''
    while position > 0:
        position, rest = divmod(position - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


class MagneticMediaWizard(models.TransientModel):
    _name = 'mag.media.wizard'
    _description = 'Wizard Medios Magnéticos'

    def _default_date(self, end=False):
        report = self.env['mag.media'].browse(self.env.context.get('active_id'))
        if self.env.context.get('active_model') == 'mag.media' and report.exists() and report.tax_year:
            return date(report.tax_year, 12, 31) if end else date(report.tax_year, 1, 1)
        return False

    date_from = fields.Date(string='Date from', required=True, default=lambda self: self._default_date())
    date_to = fields.Date(string='Date to', required=True, default=lambda self: self._default_date(end=True))
    city_id = fields.Many2one('res.city', string='City', help='Select the city for which you want to generate the report')
    run_validations = fields.Boolean(
        string='Validar antes de exportar', default=True,
        help='Agrega las hojas Validaciones y Cuadre con la balanza: cuentas sin relacionar, signos '
             'contrarios a la naturaleza, retenciones sin pago y diferencias por grupo de cuentas.')
    compare_engines = fields.Boolean(
        string='Comparar con el motor por especificación',
        help='Genera el formato con los dos motores (consulta SQL y especificación de columnas) y '
             'agrega la hoja Comparación con las diferencias por concepto y tercero.')

    def _report(self):
        report = self.env['mag.media'].browse(self.env.context.get('active_id'))
        if not report.exists():
            raise UserError(_('Abra el asistente desde un formato de medios magnéticos.'))
        return report

    def export(self):
        report = self._report()
        run = report._export(self.date_from, self.date_to, city=self.city_id,
                             validate=self.run_validations, compare=self.compare_engines)
        return {
            "type": "ir.actions.act_url",
            "url": '/web/content/%s?download=true' % run.attachment_id.id,
            "target": "self",
        }

    def action_validate(self):
        """Solo valida: no genera archivo. Deja la ejecución con sus hallazgos."""
        report = self._report()
        run = report._validate_only(self.date_from, self.date_to, city=self.city_id)
        return run._open_form()


class MagneticMedia(models.Model):
    _name = 'mag.media'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Medios Magnéticos'
    _order = 'tax_year desc, code, id'

    active = fields.Boolean('Activo', default=True)
    code = fields.Char('Code', required=True, help='Code for magnetic media format', tracking=True)
    name = fields.Char('Name', required=True, help='Name for magnetic media format', tracking=True)
    tax_year = fields.Integer(
        'Año gravable', index=True, tracking=True, aggregator=None,
        help='Año gravable de esta configuración. Vacío (0) = plantilla del módulo. Cada año se copia '
             'del anterior con sus cuentas y solo se le aplican los cambios de la norma.')
    template_id = fields.Many2one(
        'mag.media', 'Plantilla', copy=False, ondelete='set null', index=True,
        help='Formato del módulo del que salió esta configuración. Si esta no tiene consulta propia, '
             'usa la de la plantilla.')
    year_format_ids = fields.One2many('mag.media', 'template_id', string='Configuraciones por año')
    version_label = fields.Char('Versión del formato', tracking=True)
    resolution_id = fields.Many2one('mag.media.resolution', 'Resolución vigente', tracking=True, copy=True)
    smaller_amount = fields.Float('Minor amounts', default=0.0, help='The value must be indicated for minor amounts', tracking=True)
    threshold_unit = fields.Selection(
        [('cop', 'Pesos'), ('uvt', 'UVT')], string='Tope expresado en', default='cop', required=True,
        tracking=True,
        help='Si el tope está en UVT, al exportar se convierte a pesos con la UVT del año gravable '
             '(el del formato o, si es plantilla, el de la fecha final).')
    smaller_amount_uvt = fields.Float('Tope en UVT', tracking=True)
    line_ids = fields.One2many('mag.media.lines', 'magnetic_id', string='Lines', tracking=True)
    # Solo administradores: la consulta se ejecuta directamente en la base de datos.
    query = fields.Text(string='Query', groups='base.group_system', copy=False)
    engine = fields.Selection(
        [('sql', 'Consulta SQL'), ('spec', 'Especificación de columnas')], string='Motor',
        default='sql', required=True, tracking=True,
        help='Consulta SQL: la consulta del formato arma el archivo. '
             'Especificación de columnas: el archivo se arma desde la pestaña Columnas (origen y letra '
             'de cada columna) y las cuentas de los conceptos; si la DIAN agrega o cambia una columna '
             'basta con ajustar la pestaña, sin tocar SQL.')
    balance_mode = fields.Selection(
        [('period', 'Movimiento del periodo'), ('cumulative', 'Saldo a la fecha de corte')],
        string='Valores', default='period', required=True,
        help='Saldo a la fecha de corte para formatos de saldos (1008, 1009); movimiento del periodo para los demás.')
    negative_policy = fields.Selection(
        mm_engine.NEGATIVE_POLICIES, string='Signo contrario a la naturaleza', default='alert_abs', required=True,
        help='Qué hacer cuando un valor sale con signo contrario a la naturaleza de la cuenta. '
             'Siempre queda una alerta; nunca se oculta en silencio.')
    balance_prefixes = fields.Char(
        'Grupos a cuadrar con la balanza',
        help='Prefijos de cuenta separados por coma (p. ej. 5,6,7 para el 1001 o 4 para el 1007). '
             'Las cuentas de esos grupos con movimiento que no estén en ningún concepto salen como alerta. '
             'Vacío: se cuadran solo los grupos de 4 dígitos de las cuentas relacionadas.')
    pending_source = fields.Boolean(
        'Falta definir el origen de los datos', tracking=True,
        help='Formato creado desde la norma: tiene su estructura, pero falta relacionar cuentas o columnas.')
    norm_notes = fields.Html('Reglas y notas de la norma')
    clean_data = fields.Boolean(
        string='Limpiar datos', default=True,
        help='Quita tildes, caracteres especiales y dobles espacios, depura la identificación '
             'y agrega al Excel las hojas de Alertas y Limpieza.')
    column_ids = fields.One2many('mag.media.column', 'magnetic_id', string='Columnas', copy=False)
    state = fields.Selection([('draft', 'Draft'), ('confirm', 'Confirm'), ('cancel', 'Cancel')], name='State',
                             default='draft', tracking=True)
    update_worked_days = fields.Boolean(string='Update worked days', default=False)
    run_ids = fields.One2many('mag.media.run', 'format_id', string='Ejecuciones')
    run_count = fields.Integer(compute='_compute_counts', string='Ejecuciones')
    account_count = fields.Integer(compute='_compute_counts', string='Cuentas relacionadas')
    has_query = fields.Boolean(compute='_compute_has_query')

    @api.depends('code', 'name', 'tax_year')
    def _compute_display_name(self):
        for report in self:
            name = report.name or report.code or ''
            report.display_name = '%s (%s)' % (name, report.tax_year) if report.tax_year else name

    def _compute_counts(self):
        for report in self:
            report.run_count = len(report.run_ids)
            report.account_count = len(report.line_ids.concept_ids.account_ids)

    def _compute_has_query(self):
        for report in self:
            report.has_query = bool(report.sudo()._get_query())

    def confirm(self):
        self.state = 'confirm'

    def cancel(self):
        self.state = 'cancel'

    def to_draft(self):
        self.state = 'draft'

    # ── Configuración por año gravable ───────────────────────────────────────

    @api.model
    def _apply_validation_defaults(self):
        """Valores por defecto de validación de las plantillas. Se aplican una sola vez, también al
        actualizar una base donde el módulo ya estaba instalado (un registro noupdate sobre una plantilla
        existente no se carga en una actualización); luego el usuario los puede ajustar."""
        param = 'l10n_co_magnetic_media.validation_defaults'
        ICP = self.env['ir.config_parameter'].sudo()
        if ICP.get_param(param):
            return False
        defaults = {
            'form_1001': {'balance_prefixes': '5,6,7'},
            'form_1007': {'balance_prefixes': '4'},
            'form_1008': {'balance_mode': 'cumulative'},
            'form_1009': {'balance_mode': 'cumulative'},
        }
        for xmlid, vals in defaults.items():
            report = self.env.ref('l10n_co_magnetic_media.%s' % xmlid, raise_if_not_found=False)
            if report:
                report.write({k: v for k, v in vals.items() if k != 'balance_prefixes' or not report[k]})
        ICP.set_param(param, '1')
        return True

    def _get_query(self):
        self.ensure_one()
        record = self.sudo()
        return record.query or record.template_id.query or ''

    @api.model
    def _find_config(self, code, year):
        """Configuración vigente de un formato para un año: la del año, si no la del último año
        anterior y, si no, la plantilla del módulo."""
        domain = [('code', '=', code)]
        exact = self.search(domain + [('tax_year', '=', year)], limit=1)
        if exact:
            return exact
        previous = self.search(domain + [('tax_year', '<', year), ('tax_year', '>', 0)],
                               order='tax_year desc', limit=1)
        return previous or self.search(domain + ['|', ('tax_year', '=', 0), ('tax_year', '=', False)], limit=1)

    @api.model
    def _get_year_format(self, code, year, create=False):
        report = self.search([('code', '=', code), ('tax_year', '=', year)], limit=1)
        if report or not create:
            return report
        base = self._find_config(code, year)
        return base._copy_to_year(year) if base else self.browse()

    def _copy_to_year(self, year):
        """Copia los formatos al año gravable con conceptos, cuentas, etiquetas, diarios y columnas."""
        new_reports = self.browse()
        for report in self:
            existing = self.search([('code', '=', report.code), ('tax_year', '=', year)], limit=1)
            if existing:
                new_reports |= existing
                continue
            template = report if not report.tax_year else (report.template_id or report)
            new = report.copy({
                'tax_year': year,
                'template_id': template.id,
                'state': 'draft',
                'name': report.name,
                'pending_source': report.pending_source,
            })
            if report.sudo().query and report.tax_year:
                new.sudo().query = report.sudo().query
            concept_map = {}
            for line in report.line_ids:
                new_line = line.copy({'magnetic_id': new.id})
                for concept in line.concept_ids:
                    concept_map[concept] = concept.copy({'line_id': new_line.id})
            for concept, new_concept in concept_map.items():
                if concept.sum_concepts_ids:
                    new_concept.sum_concepts_ids = [
                        (6, 0, [concept_map[c].id for c in concept.sum_concepts_ids if c in concept_map])]
            for column in report.column_ids:
                column.copy({'magnetic_id': new.id})
            new.message_post(body=_('Configuración del año gravable %(year)s copiada de %(source)s.',
                                    year=year, source=report.display_name))
            new_reports |= new
        return new_reports

    def _config_dict(self):
        """Configuración vigente en el mismo formato de la especificación (ver tools.spec_diff)."""
        self.ensure_one()
        uvt = self.threshold_unit == 'uvt'
        rules = self.env['mag.media.lesson'].search([
            ('kind', '=', 'norm'), ('state', '=', 'learned'), ('format_code', '=', self.code)])
        return {
            'code': self.code,
            'name': self.name,
            'version': self.version_label or '',
            'threshold_amount': self.smaller_amount_uvt if uvt else self.smaller_amount,
            'threshold_unit': self.threshold_unit,
            'concepts': [{'code': line.code, 'name': line.name} for line in self.line_ids],
            'columns': [{'name': c.name, 'col_type': c.col_type, 'size': c.size, 'required': c.required}
                        for c in self.column_ids] or [{'name': h} for h in self._query_headers()],
            'rules': rules.mapped('content'),
        }

    def _apply_uvt_threshold(self, year):
        """Convierte el tope en UVT a pesos con la UVT del año gravable."""
        for report in self.filtered(lambda r: r.threshold_unit == 'uvt'):
            uvt = self.env['mag.media.uvt'].search([('year', '=', year)], limit=1)
            if not uvt:
                raise UserError(_('No hay valor de UVT registrado para el año %s. '
                                  'Regístrelo en Medios Magnéticos > UVT por año.') % year)
            amount = round(report.smaller_amount_uvt * uvt.value)
            if report.smaller_amount != amount:
                report.sudo().smaller_amount = amount
                report.message_post(body=_('Tope de cuantías menores: %s UVT x $%s (año %s) = $%s') % (
                    report.smaller_amount_uvt, uvt.value, year, amount))

    def _render_query(self, date_from, date_to, city_filter='', date_from_an=False):
        self.ensure_one()
        return str(self._get_query()).format(
            id=self.id, date_from=date_from, date_to=date_to, city_filter=city_filter,
            date_from_an=date_from_an, company_id=self.env.company.id)

    def _column_specs(self):
        self.ensure_one()
        return {
            col.name: {'col_type': col.col_type, 'size': col.size,
                       'required': col.required, 'clean': col.clean}
            for col in self.column_ids
        }

    def _letters_by_name(self):
        """{nombre de la columna de conceptos: letra} según los conceptos del formato."""
        self.ensure_one()
        result = {}
        for concept in self.line_ids.concept_ids:
            if concept.sequence and concept.name:
                result.setdefault(concept.name, concept.sequence)
        return result

    def _query_headers(self):
        """Encabezados que devuelve la consulta SQL (sin traer datos)."""
        self.ensure_one()
        if not self._get_query():
            return []
        today = fields.Date.context_today(self)
        sql = self._render_query(date_from=today, date_to=today, date_from_an=today).strip().rstrip(';')
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute('SELECT * FROM (%s) AS q LIMIT 0' % sql)
                return [d.name for d in self.env.cr.description]
        except Exception:  # noqa: BLE001 - una consulta inválida no debe impedir comparar el resto
            _logger.warning('No se pudieron leer los encabezados de la consulta de %s', self.display_name)
            return []

    def action_detect_columns(self):
        """Crea las columnas del formato a partir de los encabezados de la consulta."""
        for report in self:
            headers = report._query_headers()
            if not headers:
                continue
            existing = {c.name: c for c in report.column_ids}
            vals = []
            letters = report._letters_by_name()
            for seq, header in enumerate(headers, start=1):
                if header in existing:
                    existing[header].sequence = seq
                    continue
                source, letter = mm_engine.guess_source(header, letters)
                col_type = cleaner.guess_col_type(header) or cleaner.AMOUNT
                vals.append({
                    'magnetic_id': report.id,
                    'sequence': seq,
                    'name': header,
                    'col_type': col_type if source != 'amount' else cleaner.AMOUNT,
                    'source': source,
                    'amount_key': letter or (excel_letter(seq) if source == 'amount' else False),
                    'role': mm_engine.guess_role(header) if source == 'amount' else False,
                })
            self.env['mag.media.column'].create(vals)
            report._default_threshold_base()
        return True

    def action_suggest_sources(self):
        """Completa origen, letra y rol de las columnas que no los tengan."""
        for report in self:
            letters = report._letters_by_name()
            for column in report.column_ids:
                vals = {}
                source, letter = mm_engine.guess_source(column.name, letters)
                if not column.source:
                    vals['source'] = source
                if (column.source or source) == 'amount':
                    if not column.amount_key:
                        vals['amount_key'] = letter or excel_letter(column.sequence or 1)
                    if not column.role:
                        vals['role'] = mm_engine.guess_role(column.name)
                if vals:
                    column.write(vals)
            report._default_threshold_base()
        return True

    def _default_threshold_base(self):
        """Si ninguna columna está marcada como base del tope, marca las de pago o abono/saldo."""
        for report in self:
            amount_cols = report.column_ids.filtered(lambda c: c.source == 'amount')
            if amount_cols and not amount_cols.filtered('threshold_base'):
                amount_cols.filtered(lambda c: c.role == 'payment').write({'threshold_base': True})

    def export(self):
        return {'type': 'ir.actions.act_window',
                'name': _('Exportar %s', self.display_name),
                'res_model': 'mag.media.wizard',
                'views': [[False, 'form']],
                'target': 'new',
                'context': {'active_id': self.id, 'active_model': 'mag.media'},
                }

    def action_open_runs(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_magnetic_media.mag_media_run_action')
        action['domain'] = [('format_id', '=', self.id)]
        action['context'] = {'default_format_id': self.id}
        return action

    def action_open_year_wizard(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Crear año gravable'),
            'res_model': 'mag.media.year.wizard',
            'views': [[False, 'form']],
            'target': 'new',
            'context': {'default_format_ids': [(6, 0, self.ids)]},
        }

    # ── Generación y exportación ────────────────────────────────────────────

    def _generate(self, date_from, date_to, city=None, engine_name=None):
        """Filas del formato (lista de dicts en el orden de las columnas) y alertas del motor."""
        self.ensure_one()
        engine_name = engine_name or self.engine
        if engine_name == 'spec':
            return self._generate_spec(date_from, date_to, city=city)
        return self._generate_sql(date_from, date_to, city=city), []

    def _generate_sql(self, date_from, date_to, city=None):
        if not self._get_query():
            raise UserError(_('El formato %s no tiene consulta SQL. Use el motor por especificación '
                              'o pida a un administrador que defina la consulta.') % self.display_name)
        city_filter = ""
        if city:
            # Parámetro escapado por el cursor (evita inyección SQL)
            city_filter = self.env.cr.mogrify(
                "AND rcsc.dian_code = %s", (city.dian_code,)).decode()
        date_from_an = False
        if self.update_worked_days:
            date_from_an = date_to - relativedelta(months=5)
            date_from_an = date_from_an.replace(day=1)
            self.env['hr.contract'].search([])._set_worked_days(date_from, date_from_an, date_to)
        sql = self._render_query(date_from=date_from, date_to=date_to,
                                 city_filter=city_filter, date_from_an=date_from_an)
        self.env.flush_all()
        _logger.info(sql)
        self.env.cr.execute(sql)
        return self.env.cr.dictfetchall()

    def _export(self, date_from, date_to, city=None, validate=True, compare=False):
        self.ensure_one()
        if date_from > date_to:
            raise UserError(_('La fecha inicial no puede ser posterior a la final.'))
        year = self.tax_year or date_to.year
        self._apply_uvt_threshold(year)

        datas, alerts = self._generate(date_from, date_to, city=city)
        if not datas:
            raise UserError(_('''There is no information to display. Check the parameters.'''))

        changes = []
        if self.clean_data:
            datas, clean_alerts, changes = cleaner.clean_rows(datas, self._column_specs())
            alerts = list(alerts) + clean_alerts

        validation = {'issues': [], 'balance': []}
        if validate:
            validation = self._validate_period(date_from, date_to, rows=datas, city=city)
        comparison = self._compare_engines(date_from, date_to, city=city) if compare else None

        content = self._build_excel(datas, alerts, changes, validation, comparison)

        actual = str(datetime.now()).replace('-', '').replace(':', '').replace('.', '').replace(' ', '')
        user = self.env.user
        # elimina adjuntos anteriores del usuario para este formato
        self.env['ir.attachment'].search(
            [('res_model', '=', 'mag.media'), ('res_id', '=', self.id), ('company_id', '=', self.env.company.id),
             ('name', 'like', '%' + self.name + '%' + user.name + '%')]).unlink()
        file_name = self.name + '_' + self.env.company.name + user.name + '_' + actual + '.xlsx'
        attachment = self.env['ir.attachment'].create({
            'name': file_name,
            'datas': base64.b64encode(content).decode('utf-8'),
            'res_model': 'mag.media',
            'res_id': self.id,
        })
        run = self.env['mag.media.run']._create_from_export(
            self, date_from, date_to, datas, alerts, validation, attachment, comparison=comparison)

        if alerts or validation['issues']:
            self.message_post(body=_('%s: exportado con %s alertas de calidad de datos y %s hallazgos de validación.') % (
                self.name, len(alerts), len(validation['issues'])))
        return run

    def _validate_only(self, date_from, date_to, city=None):
        self.ensure_one()
        self._apply_uvt_threshold(self.tax_year or date_to.year)
        validation = self._validate_period(date_from, date_to, city=city)
        return self.env['mag.media.run']._create_from_export(
            self, date_from, date_to, [], [], validation, self.env['ir.attachment'])

    def _build_excel(self, datas, alerts, changes, validation, comparison=None):
        df = pd.DataFrame(data=datas, columns=list(datas[0].keys()))
        buffer = io.BytesIO()
        sheet_name = self.name[:31]
        with pd.ExcelWriter(buffer, engine='xlsxwriter') as writer:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
            if self.clean_data or alerts:
                pd.DataFrame(alerts or [{'fila': '', 'columna': '', 'valor': '', 'problema': 'Sin alertas'}],
                             columns=['fila', 'columna', 'valor', 'problema']).to_excel(
                    writer, sheet_name='Alertas', index=False)
            if self.clean_data:
                pd.DataFrame(changes, columns=['fila', 'columna', 'antes', 'despues']).to_excel(
                    writer, sheet_name='Limpieza', index=False)
            if validation.get('issues') or validation.get('balance'):
                labels = {'info': 'información', 'warning': 'advertencia', 'error': 'error'}
                issues = [dict(i, severidad=labels.get(i.get('severidad'), i.get('severidad')))
                          for i in validation['issues']]
                pd.DataFrame(issues or [{'tipo': '', 'severidad': '', 'cuenta': '', 'valor': '',
                                                       'problema': 'Sin hallazgos'}],
                             columns=['tipo', 'severidad', 'cuenta', 'valor', 'problema']).to_excel(
                    writer, sheet_name='Validaciones', index=False)
                pd.DataFrame(validation['balance'],
                             columns=['grupo', 'nombre', 'balanza', 'reportado', 'diferencia',
                                      'cuentas sin relacionar']).to_excel(
                    writer, sheet_name='Cuadre balanza', index=False)
            if comparison is not None:
                pd.DataFrame(comparison or [{'concepto': '', 'identificacion': '', 'sql': '', 'especificacion': '',
                                             'diferencia': '', 'detalle': 'Sin diferencias'}],
                             columns=['concepto', 'identificacion', 'sql', 'especificacion', 'diferencia',
                                      'detalle']).to_excel(writer, sheet_name='Comparación', index=False)
            for ws in writer.sheets.values():
                ws.freeze_panes(1, 0)
        return buffer.getvalue()


class MagneticMediaUvt(models.Model):
    _name = 'mag.media.uvt'
    _description = 'Valor de la UVT por año'
    _order = 'year desc'

    year = fields.Integer(string='Año gravable', required=True)
    value = fields.Float(string='Valor UVT', required=True)
    resolution = fields.Char(string='Resolución DIAN')

    # Restricción en Python: _sql_constraints cambió de forma en Odoo 19 (models.Constraint)
    @api.constrains('year')
    def _check_year_unique(self):
        for rec in self:
            if self.search_count([('year', '=', rec.year), ('id', '!=', rec.id)]):
                raise UserError(_('Ya existe un valor de UVT para el año %s.') % rec.year)

    @api.model
    def _to_pesos(self, amount_uvt, year):
        uvt = self.search([('year', '=', year)], limit=1)
        if not uvt:
            raise UserError(_('No hay valor de UVT registrado para el año %s.') % year)
        return round(amount_uvt * uvt.value)


class MagneticMediaColumn(models.Model):
    _name = 'mag.media.column'
    _description = 'Columna de formato de medios magnéticos'
    _order = 'magnetic_id, sequence, id'

    magnetic_id = fields.Many2one('mag.media', string='Formato', required=True, ondelete='cascade')
    sequence = fields.Integer(string='Orden', default=10)
    name = fields.Char(string='Encabezado', required=True,
                       help='Debe coincidir con el encabezado que devuelve la consulta.')
    col_type = fields.Selection(cleaner.COL_TYPES, string='Tipo', required=True, default=cleaner.TEXT)
    size = fields.Integer(string='Longitud máxima', help='0 = sin límite')
    required = fields.Boolean(string='Obligatorio')
    clean = fields.Boolean(string='Limpiar', default=True)
    source = fields.Selection(
        mm_engine.SOURCES, string='Origen',
        help='De dónde sale el valor cuando el formato usa el motor por especificación.')
    amount_key = fields.Char(
        string='Letra', help='Columna de los conceptos de la que sale el valor (M, N, O…).')
    constant_value = fields.Char(string='Valor fijo')
    value_map = fields.Char(
        string='Equivalencias', help='Reemplazos exactos separados por coma, p. ej. 50:42 '
                                     '(NIT de otro país se reporta como 42).')
    role = fields.Selection(mm_engine.ROLES, string='Rol',
                            help='Se usa para validar retenciones sin pago y para el tope.')
    threshold_base = fields.Boolean(
        string='Base del tope', help='Las columnas marcadas se suman para decidir si el tercero va al '
                                     'detalle o a cuantías menores (en el 1001: pago deducible + no deducible).')
    rounding = fields.Selection(mm_engine.ROUNDINGS, string='Redondeo', default='unit')
    article = fields.Char(string='Fuente', help='Artículo o anexo de la norma de donde sale la columna.')


class MagneticMediaLines(models.Model):
    _name = 'mag.media.lines'
    _description = 'Lineas de Medios Magnéticos'
    _order = 'magnetic_id, code, id'

    code = fields.Char('Code', required=True, help='Code for magnetic media format')
    name = fields.Char(string='Line name', required=True,
                       help='The name of the line must be indicated for each concept of magnetic media')
    magnetic_id = fields.Many2one('mag.media', string='Magnetic media', ondelete='cascade')
    concept_ids = fields.One2many('mag.media.lines.concepts', 'line_id', string='Concepts')
    article = fields.Char(string='Fuente', help='Artículo o anexo de la norma de donde sale el concepto.')

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for line in self:
            line.display_name = '%s %s' % (line.code or '', line.name or '')


class MagneticMediaLinesConcepts(models.Model):
    _name = 'mag.media.lines.concepts'
    _description = 'Conceptos'

    sequence = fields.Char(string='Sequence',
                           help='You must indicate the sequence as it will be shown in the media format')
    name = fields.Char(string='Concept name', required=True,
                       help='The name of the concepts of magnetic media')
    type = fields.Selection([('d', 'Debit'), ('c', 'Credit'), ('sf', 'Saldo final'), ('bi', 'Base impuesto')], string='Type', default='sf', required=True)
    account_ids = fields.Many2many('account.account', string='Accounts',
                                   help='You must select the accounts that apply to this concept')
    tag_ids = fields.Many2many('account.account.tag', 'mag_media_lines_concepts_account_account_tag',
                               'concept_ids',
                               'tag_ids', string='Account Tags',
                               help='You must select the account tags that apply to this concept')
    line_id = fields.Many2one('mag.media.lines', string='Magnetic media', ondelete='cascade')
    magnetic_id = fields.Many2one(related='line_id.magnetic_id', store=True, string='Formato')
    by_concept = fields.Boolean(string='Por concepto')
    by_jounals = fields.Boolean(string='Por diarios')
    concepts_ids = fields.Many2many(
        comodel_name='income.and.withholding.concepts',
        column1='concept_id',
        column2='line_id',
        relation='media_line_concept_rel',string='Conceptos', help="Selecciona los conceptos que necesitas para el informe")
    journal_ids = fields.Many2many(
        comodel_name='account.journal',
        relation='mag_media_lines_concepts_journal_rel',
        column1='concept_id',
        column2='journal_id',
        string='Journals',
        help='Selecciona los diarios que aplican a este concepto')
    sum_concepts = fields.Boolean(
        string='Sumar por conceptos'
    )
    sum_concepts_ids = fields.Many2many(
        comodel_name='mag.media.lines.concepts',
        relation='mag_media_concepts_rel',
        column1='concept_id',
        column2='rel_concept_id',
        domain="[('line_id', '=', line_id)]",
        string='Conceptos',
        help='Selecciona los conceptos que aplican a este concepto')

    @api.depends('line_id.code', 'sequence', 'name')
    def _compute_display_name(self):
        for concept in self:
            concept.display_name = '%s %s - %s' % (
                concept.line_id.magnetic_id.code or '', concept.line_id.code or '',
                '%s %s' % (concept.sequence or '', concept.name or ''))

    @api.onchange('sum_concepts_ids')
    def _onchange_sum_concepts_ids(self):
        for record in self:
            for concept in record.sum_concepts_ids:
                for line in concept.concepts_ids:
                    record.concepts_ids += line
