# -*- coding: utf-8 -*-
"""Herramientas del chat del asistente de medios magnéticos.

Se ejecutan con los permisos del usuario que conversa. Leen la configuración y calculan con el
mismo código de la exportación; el modelo solo elige la herramienta y explica el resultado.
Por defecto no devuelven datos de terceros (nombres, identificaciones, direcciones).
"""
import json
import logging
from functools import wraps

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)

TYPE_LABELS = {'d': 'débitos', 'c': 'créditos', 'sf': 'saldo (débitos - créditos, con el signo de la naturaleza)',
               'bi': 'base del impuesto'}


def ai_tool(func):
    @wraps(func)
    def wrapper(self, **kwargs):
        if not self.env.user.has_group('account.group_account_user'):
            return json.dumps({'ok': False, 'error': _('Solo los usuarios de contabilidad pueden usar el asistente '
                                                       'de medios magnéticos.')}, ensure_ascii=False)
        kwargs = {k: v for k, v in kwargs.items() if v not in (None, '')}
        try:
            with self.env.cr.savepoint():
                result = func(self, **kwargs)
        except (UserError, AccessError, ValueError) as e:
            result = {'ok': False, 'error': str(e)}
        except Exception as e:  # noqa: BLE001 - el error vuelve al modelo, no al usuario
            _logger.exception('Error en la herramienta %s', func.__name__)
            result = {'ok': False, 'error': str(e)}
        return json.dumps(result, ensure_ascii=False, default=str)
    return wrapper


class MagMediaAiTools(models.AbstractModel):
    _name = 'mag.media.ai.tools'
    _description = 'Herramientas del asistente de medios magnéticos'

    # ── Utilidades ──────────────────────────────────────────────────────────

    def _year(self, year):
        try:
            return int(year) if year else fields.Date.context_today(self).year - 1
        except (TypeError, ValueError):
            raise UserError(_('Año gravable inválido: %s') % year)

    def _format(self, format_code, year):
        report = self.env['mag.media']._find_config(str(format_code).strip(), self._year(year))
        if not report:
            raise UserError(_('No existe el formato %s.') % format_code)
        return report

    def _config(self):
        return self.env['mag.media.ai.config']._get(raise_if_missing=False)

    # ── Consultas ───────────────────────────────────────────────────────────

    @ai_tool
    def _ai_tool_formats(self, year=None):
        year = self._year(year)
        Media = self.env['mag.media']
        codes = sorted(set(Media.search([]).mapped('code')))
        result = []
        for code in codes:
            report = Media._find_config(code, year)
            result.append({
                'codigo': report.code, 'nombre': report.name,
                'configuracion': report.tax_year or 'plantilla del módulo',
                'es_del_año': report.tax_year == year,
                'version': report.version_label or '', 'motor': report.engine,
                'tope_pesos': report.smaller_amount,
                'tope_uvt': report.smaller_amount_uvt if report.threshold_unit == 'uvt' else None,
                'conceptos': len(report.line_ids), 'cuentas_relacionadas': report.account_count,
                'falta_origen': report.pending_source,
            })
        return {'ok': True, 'año_gravable': year, 'formatos': result,
                'nota': 'Si "es_del_año" es falso, el año aún no tiene configuración propia y se muestra la vigente.'}

    @ai_tool
    def _ai_tool_format_detail(self, format_code, year=None, concept_code=None):
        report = self._format(format_code, year)
        lines = report.line_ids
        if concept_code:
            lines = lines.filtered(lambda l: l.code == str(concept_code))
        concepts = []
        for line in lines[:80]:
            concepts.append({
                'concepto': line.code, 'nombre': line.name, 'fuente': line.article or '',
                'columnas': [{
                    'letra': c.sequence, 'nombre': c.name, 'valor': TYPE_LABELS.get(c.type, c.type),
                    'cuentas': ['%s %s' % (a.code, a.name) for a in c.account_ids][:60],
                    'etiquetas': c.tag_ids.mapped('name'),
                    'diarios': c.journal_ids.mapped('name'),
                    'conceptos_nomina': len(c.concepts_ids) if c.by_concept else 0,
                } for c in line.concept_ids],
            })
        return {
            'ok': True, 'formato': report.display_name, 'configuracion': report.tax_year or 'plantilla',
            'version': report.version_label or '', 'resolucion': report.resolution_id.name or '',
            'motor': dict(report._fields['engine'].selection).get(report.engine),
            'valores': dict(report._fields['balance_mode'].selection).get(report.balance_mode),
            'tope': {'unidad': report.threshold_unit, 'pesos': report.smaller_amount, 'uvt': report.smaller_amount_uvt},
            'signo_contrario': dict(report._fields['negative_policy'].selection).get(report.negative_policy),
            'columnas_archivo': [{
                'orden': c.sequence, 'encabezado': c.name, 'tipo': c.col_type, 'longitud': c.size,
                'obligatoria': c.required, 'origen': c.source, 'letra': c.amount_key or '', 'rol': c.role or '',
                'base_tope': c.threshold_base} for c in report.column_ids],
            'reglas_norma': report.norm_notes and report.norm_notes.striptags() or '',
            'conceptos': concepts,
            'total_conceptos': len(report.line_ids),
        }

    @ai_tool
    def _ai_tool_explain_calculation(self, format_code, year=None):
        report = self._format(format_code, year)
        threshold_cols = report.column_ids.filtered(lambda c: c.source == 'amount' and c.threshold_base)
        steps = [
            'Se toman los movimientos publicados de la compañía entre las fechas de la exportación'
            + (' (saldo acumulado hasta la fecha de corte)' if report.balance_mode == 'cumulative' else '') + '.',
            'Cada columna de cada concepto suma, de sus cuentas (directas o por etiqueta) y diarios: '
            'débitos (d), créditos (c), saldo con el signo de la naturaleza de la cuenta (sf) o base del impuesto (bi).',
            'Una cuenta relacionada directamente y por etiqueta cuenta una sola vez (motor por especificación).',
        ]
        if report.smaller_amount:
            steps.append(
                'Cuantías menores: el tope de %s pesos%s se evalúa por concepto y por tercero sobre %s. Si el '
                'total no llega al tope, el tercero se suma en la fila 222222222 (tipo 43, CUANTIAS MENORES) del '
                'concepto; si llega, va al detalle. Ningún tercero queda por fuera.' % (
                    report.smaller_amount,
                    (' (%s UVT)' % report.smaller_amount_uvt) if report.threshold_unit == 'uvt' else '',
                    ', '.join(threshold_cols.mapped('name')) or 'la suma de las columnas de valor'))
        steps.append('Signo contrario a la naturaleza: %s; siempre queda alerta.'
                     % dict(report._fields['negative_policy'].selection).get(report.negative_policy))
        steps.append('Limpieza (si está activa): mayúsculas, sin tildes (se conserva la Ñ), sin caracteres '
                     'especiales ni dobles espacios; NIT sin puntos ni dígito de verificación; códigos de '
                     'departamento y municipio con ceros a la izquierda; recortes por longitud con alerta.')
        steps.append('Antes de exportar: cuadre con la balanza por grupo de cuentas (%s), cuentas sin relacionar, '
                     'cuentas en varios conceptos, movimientos sin tercero y retenciones sin pago.'
                     % (report.balance_prefixes or 'grupos de las cuentas relacionadas'))
        return {'ok': True, 'formato': report.display_name,
                'motor': dict(report._fields['engine'].selection).get(report.engine), 'pasos': steps}

    @ai_tool
    def _ai_tool_account_lookup(self, query, year=None):
        year = self._year(year)
        accounts = self.env['account.account'].search(
            ['|', ('code', '=like', '%s%%' % query), ('name', 'ilike', query)], limit=25)
        result = []
        for account in accounts:
            domain = [('account_ids', 'in', account.ids)]
            if account.tag_ids:
                domain = ['|'] + domain + [('tag_ids', 'in', account.tag_ids.ids)]
            concepts = self.env['mag.media.lines.concepts'].search(domain)
            placements = [
                {'formato': c.line_id.magnetic_id.code, 'año': c.line_id.magnetic_id.tax_year or 'plantilla',
                 'concepto': c.line_id.code, 'letra': c.sequence, 'columna': c.name,
                 'via': 'cuenta' if account in c.account_ids else 'etiqueta'}
                for c in concepts if not c.line_id.magnetic_id.tax_year or c.line_id.magnetic_id.tax_year == year]
            proposals = self.env['mag.media.account.proposal'].search(
                [('account_id', '=', account.id), ('tax_year', '=', year)])
            lessons = self.env['mag.media.lesson']._applicable(account_code=account.code, limit=5)
            result.append({
                'cuenta': '%s %s' % (account.code, account.name), 'tipo': account.account_type,
                'relacionada_en': placements,
                'propuestas': [{'concepto': p.concept_col_id.display_name or p.kind, 'estado': p.state,
                                'confianza': p.confidence, 'justificacion': p.justification or '',
                                'motivo_rechazo': p.rejection_reason or ''} for p in proposals],
                'lecciones': lessons._serialize(),
            })
        return {'ok': True, 'año_gravable': year, 'cuentas': result}

    @ai_tool
    def _ai_tool_threshold(self, format_code, year=None):
        year = self._year(year)
        report = self._format(format_code, year)
        uvt = self.env['mag.media.uvt'].search([('year', '=', year)], limit=1)
        result = {'ok': True, 'formato': report.display_name, 'año_gravable': year,
                  'unidad': report.threshold_unit, 'uvt_del_año': uvt.value or None}
        if report.threshold_unit == 'uvt':
            if not uvt:
                return dict(result, ok=False, error=_('No hay UVT registrada para %s.') % year)
            result.update(tope_uvt=report.smaller_amount_uvt,
                          tope_pesos=self.env['mag.media.uvt']._to_pesos(report.smaller_amount_uvt, year),
                          calculo='%s UVT x $%s' % (report.smaller_amount_uvt, uvt.value))
        else:
            result.update(tope_pesos=report.smaller_amount)
        return result

    @ai_tool
    def _ai_tool_validate(self, format_code, year=None, date_from=None, date_to=None):
        year = self._year(year)
        report = self._format(format_code, year)
        date_from = fields.Date.to_date(date_from) if date_from else fields.Date.to_date('%s-01-01' % year)
        date_to = fields.Date.to_date(date_to) if date_to else fields.Date.to_date('%s-12-31' % year)
        run = report._validate_only(date_from, date_to)
        summary = run._summary()
        balance = [{'grupo': i.account, 'diferencia': i.value, 'detalle': i.message}
                   for i in run.issue_ids.filtered(lambda i: i.kind == 'balance')][:30]
        return {'ok': True, 'ejecucion_id': run.id, 'resumen': summary, 'cuadre_balanza': balance}

    @ai_tool
    def _ai_tool_last_run(self, format_code, year=None):
        year = self._year(year)
        report = self._format(format_code, year)
        run = self.env['mag.media.run'].search([('format_id', '=', report.id)], limit=1)
        if not run:
            return {'ok': False, 'error': _('El formato %s no tiene ejecuciones.') % report.display_name}
        return {'ok': True, 'ejecucion_id': run.id, 'fecha': run.create_date, 'resumen': run._summary()}

    @ai_tool
    def _ai_tool_resolutions(self, resolution=None):
        domain = []
        if resolution:
            domain = ['|', ('name', 'ilike', resolution), ('number', 'ilike', resolution)]
        resolutions = self.env['mag.media.resolution'].search(domain, limit=10)
        return {'ok': True, 'resoluciones': [{
            'id': r.id, 'nombre': r.name, 'fecha': r.date, 'rige_desde': r.year_from,
            'modifica_a': r.modifies_id.name or '', 'estado': r.state,
            'resumen': r.summary and r.summary.striptags()[:3000] or '',
            'cambios': [{'formato': c.format_code, 'tipo': c.change_type, 'cambio': c.summary,
                         'fuente': c.article or '', 'estado': c.state, 'año': c.tax_year,
                         'decidido_por': c.decided_by_id.name or ''} for c in r.change_ids[:150]],
        } for r in resolutions]}

    @ai_tool
    def _ai_tool_lessons(self, format_code=None, account_code=None):
        lessons = self.env['mag.media.lesson']._applicable(format_code=format_code, account_code=account_code)
        lessons._mark_used()
        config = self._config()
        return {'ok': True, 'lecciones': lessons._serialize(),
                'criterios_compania': config.knowledge_base and config.knowledge_base.striptags() or ''}

    @ai_tool
    def _ai_tool_save_lesson(self, title, content, kind='other', format_code=None, concept_code=None,
                             column_key=None, account_prefix=None):
        if kind not in dict(self.env['mag.media.lesson']._fields['kind'].selection):
            kind = 'other'
        if kind == 'rule' and not (account_prefix and format_code and concept_code and column_key):
            kind = 'correction' if account_prefix else 'other'
        lesson = self.env['mag.media.lesson'].create({
            'name': title[:120], 'content': content, 'kind': kind, 'origin': 'chat', 'state': 'proposed',
            'format_code': format_code, 'concept_code': concept_code, 'column_key': column_key,
            'account_prefix': account_prefix,
        })
        return {'ok': True, 'leccion_id': lesson.id, 'estado': 'propuesta',
                'nota': 'Quedó propuesta: un contador debe aprobarla en Lecciones aprendidas para que se use.'}

    @ai_tool
    def _ai_tool_partner_check(self, format_code, identification, year=None):
        config = self._config()
        if not config or not config.allow_partner_data:
            return {'ok': False, 'error': _('Las consultas por tercero están deshabilitadas para el asistente '
                                            '(Configuración > Permitir consultas por tercero). Consulte la '
                                            'hoja del formato exportado.')}
        year = self._year(year)
        report = self._format(format_code, year)
        partners = self.env['res.partner'].with_context(active_test=False).search(
            [('vat', '=like', '%s%%' % str(identification).strip())], limit=5)
        if not partners:
            return {'ok': False, 'error': _('No hay terceros con esa identificación.')}
        date_from = fields.Date.to_date('%s-01-01' % year)
        date_to = fields.Date.to_date('%s-12-31' % year)
        aggregates, labels = report._spec_aggregates(date_from, date_to)
        threshold_keys = set(report.column_ids.filtered(lambda c: c.threshold_base).mapped('amount_key'))
        out = []
        for concept in sorted({a['concept'] for a in aggregates if a['partner_id'] in partners.ids}):
            rows = [a for a in aggregates if a['partner_id'] in partners.ids and a['concept'] == concept]
            by_key = {}
            for a in rows:
                by_key[a['key']] = by_key.get(a['key'], 0.0) + a['amount']
            base = abs(sum(v for k, v in by_key.items() if not threshold_keys or k in threshold_keys))
            out.append({'concepto': concept, 'valores_por_letra': {k: round(v, 2) for k, v in by_key.items()},
                        'base_tope': round(base, 2), 'tope': report.smaller_amount,
                        'va_a': 'detalle' if not report.smaller_amount or base >= report.smaller_amount
                        else 'cuantías menores (222222222)',
                        'cuentas': sorted({labels.get(a['account_id'], '') for a in rows})})
        return {'ok': True, 'formato': report.display_name, 'terceros_encontrados': len(partners), 'conceptos': out}
