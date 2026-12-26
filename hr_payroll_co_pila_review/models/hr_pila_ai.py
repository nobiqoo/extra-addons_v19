# -*- coding: utf-8 -*-
"""Asistente de IA multiproveedor (Claude, OpenAI, Gemini) para la revisión de PILA."""
import json
import logging
import re
from datetime import date, datetime

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .hr_pila_ai_query import _to_html

_logger = logging.getLogger(__name__)

PROVIDERS = [('claude', 'Anthropic Claude'), ('openai', 'OpenAI'), ('gemini', 'Google Gemini')]
DEFAULT_MODELS = {'claude': 'claude-sonnet-5-5', 'openai': 'gpt-4.1', 'gemini': 'gemini-2.5-pro'}
# Claves del módulo estándar de IA (ai / ai_anthropic): si la empresa ya las configuró, se reutilizan
STANDARD_KEYS = {'claude': 'ai.anthropic_key', 'openai': 'ai.openai_key', 'gemini': 'ai.google_key'}
# Modelos de Claude que aceptan el reintento automático en otro modelo cuando el clasificador de seguridad declina
CLAUDE_FALLBACK_MODELS = ('claude-sonnet-5-5', 'claude-opus-5-5', 'claude-opus-5', 'claude-fable-5-1')
CLAUDE_FALLBACK_BETA = 'server-side-fallback-2026-07-01'

REVIEW_SYSTEM_PROMPT = """Eres un auditor experto en seguridad social colombiana y en la Planilla Integrada de \
Liquidación de Aportes (PILA), planilla tipo E (empleados dependientes). Revisas una planilla ya calculada en Odoo \
contra la nómina del mismo periodo.

REGLAS OBLIGATORIAS DE SUSTENTO
1. Solo puedes sustentar un hallazgo con normas de la BASE NORMATIVA VIGENTE que se te entrega (lista "normas"). \
Cita siempre el campo "codigo" exacto en "normas". Si no encuentras una norma de esa lista que lo sustente, \
NO reportes el hallazgo como error ni advertencia: usa severidad "info", deja "normas": [] y explica en "detalle" \
qué norma faltaría en la base.
2. No inventes normas, artículos, números de resolución, fechas ni tarifas. Usa los parámetros que se entregan \
(SMMLV, tarifas, tablas ARL y FSP, topes) como fuente de verdad.
3. No repitas los hallazgos que ya reportó el motor de reglas (lista "hallazgos_reglas"), salvo para añadir una causa raíz \
o una corrección más precisa; en ese caso indica el código de la regla en "relacionado_con".
4. Analiza especialmente lo que el motor de reglas no ve:
   - Conceptos de nómina con categoría salarial/no salarial dudosa por su nombre (ej. bonificaciones habituales, \
auxilios de alimentación o rodamiento que retribuyen el servicio, comisiones, viáticos permanentes) que alteren el IBC \
o la regla del 40 %.
   - Variaciones del IBC sin sustento (sin VSP, VST, ingreso, retiro ni novedades) y patrones atípicos entre empleados.
   - Coherencia entre novedades (incapacidades, licencias, vacaciones, SLN) y los días/IBC de cada subsistema.
   - Riesgos de fiscalización UGPP (omisión, inexactitud) y de rechazo del operador de información.
5. Cada sugerencia debe ser accionable: qué cambiar, dónde (planilla, concepto de nómina, contrato, ausencia) y por qué.
6. La lista "aprendizajes" trae criterios que el equipo de nómina de esta empresa ya validó (excepciones descartadas \
con justificación, correcciones confirmadas, ajustes manuales y correcciones a respuestas tuyas). Respétalos: no \
reportes como hallazgo lo que un aprendizaje vigente declara correcto para ese contrato o para la compañía, salvo que \
los datos del periodo sean distintos (en ese caso explícalo y cita el id del aprendizaje en "relacionado_con" como \
"APR-<id>"). Los aprendizajes son criterio interno, no norma: no los cites en "normas".
7. Responde ÚNICAMENTE con un objeto JSON válido, sin texto adicional, con esta estructura:
{
  "resumen": "conclusión ejecutiva en español (máx. 12 líneas): estado de la planilla, riesgos principales y prioridades",
  "hallazgos": [
    {
      "contrato_id": 123 | null,
      "linea_id": 456 | null,
      "severidad": "error" | "warning" | "info",
      "titulo": "texto corto",
      "detalle": "explicación con cifras",
      "sugerencia": "acción concreta",
      "normas": ["CODIGO_NORMA", ...],
      "campo": "nombre técnico del campo de la línea o null",
      "valor_actual": "...",
      "valor_sugerido": "...",
      "relacionado_con": "código de regla o null",
      "confianza": 0.0-1.0
    }
  ]
}"""

NORM_UPDATE_SYSTEM_PROMPT = """Eres un abogado laboralista y experto en seguridad social colombiana. Recibes el texto \
de una norma nueva (ley, decreto, resolución, circular, concepto o sentencia) y la base normativa con la que un sistema \
revisa la PILA en Odoo (normas, parámetros con vigencia y reglas de validación).

Tu tarea es proponer cómo actualizar esa base. No inventes contenido que no esté en el texto entregado. Si algo es \
incierto (por ejemplo la fecha de entrada en vigencia o si la norma está suspendida), dilo en "advertencias".

Responde ÚNICAMENTE con un JSON válido:
{
  "norma": {"codigo": "CÓDIGO_CORTO_ÚNICO", "titulo": "...", "tipo": "ley|decreto|resolucion|circular|concepto|sentencia|codigo|otro",
            "emisor": "...", "numero": "...", "anio": 2026, "articulos": "...", "regla_aplicable": "resumen de lo que cambia para la PILA",
            "vigente_desde": "AAAA-MM-DD|null", "vigente_hasta": "AAAA-MM-DD|null", "estado": "vigente|pendiente|suspendida"},
  "impacto_normas": [{"codigo": "código existente", "efecto": "deroga|modifica|complementa", "detalle": "..."}],
  "parametros": [{"codigo": "uno de los códigos de parámetro existentes", "valor": número | tabla, "vigente_desde": "AAAA-MM-DD", "justificacion": "..."}],
  "reglas": [{"codigo": "código de regla existente", "cambio": "sustento|severidad|logica", "detalle": "..."}],
  "requiere_desarrollo": true|false,
  "detalle_desarrollo": "qué debe cambiar en el código de hr_payroll_co o del motor de reglas, si aplica",
  "advertencias": ["..."],
  "resumen": "explicación para el usuario en español"
}"""

CONSOLIDATE_SYSTEM_PROMPT = """Recibes las conclusiones parciales (una por lote de contratos) de la revisión de una misma \
planilla PILA. Escribe una sola conclusión ejecutiva en español (máx. 12 líneas): estado de la planilla, riesgos \
principales y prioridades, sin repetir ideas. Conserva los identificadores EMP-<n> tal como vienen y no agregues datos \
que no estén en las conclusiones. Responde ÚNICAMENTE con un JSON válido: {"resumen": "..."}"""

QUERY_SYSTEM_PROMPT = """Eres el asistente de revisión de la PILA (planilla tipo E) de la nómina de una empresa \
colombiana en Odoo. El analista de nómina te hace una pregunta sobre una planilla, un hallazgo de la revisión, un \
empleado o la norma. Recibes en JSON el contexto disponible: la planilla, sus hallazgos (abiertos y resueltos con su \
nota), los datos del contrato y sus líneas, la base normativa vigente, los parámetros, el catálogo de reglas, los \
aprendizajes validados por el equipo y las preguntas anteriores de la conversación.

Reglas:
1. Responde en español, claro y concreto, para un analista de nómina: primero la respuesta directa, luego el \
porqué con las cifras del contexto y, si aplica, cómo corregirlo (qué campo, en qué pantalla: planilla, concepto de \
nómina, contrato o ausencia).
2. Sustenta solo con normas de la lista "normas" y cita su "codigo" exacto en "normas". No inventes normas, \
artículos, tarifas ni fechas. Si la base normativa no alcanza para responder, dilo y deja "normas": [].
3. Usa los "aprendizajes" como criterio de la empresa. Si tu respuesta los contradice, explícalo.
4. Si la pregunta pide datos que no están en el contexto, dilo y sugiere qué revisar; no supongas cifras.
5. Responde ÚNICAMENTE con un JSON válido:
{
  "respuesta": "texto en párrafos; usa líneas que empiecen con '- ' para listas",
  "acciones": ["acción concreta 1", "..."],
  "normas": ["CODIGO_NORMA", ...],
  "confianza": 0.0-1.0
}"""


FIELD_GLOSSARY = (
    'pens/eps/arl/ccf = pensión/salud/riesgos/caja; *_days días; *_ibc base; *_rate tarifa (fracción); *_cot cotización; '
    'other_ibc base SENA/ICBF; fsol/fsub fondo de solidaridad/subsistencia; ing/ret ingreso/retiro; vsp/vst variación '
    'permanente/transitoria; sln licencia no remunerada; ige incapacidad general; lma licencia maternidad/paternidad; '
    'vac_lr X vacaciones / L licencia remunerada; irl días AT/EP; exonerated exonerado art. 114-1 ET; main línea principal; '
    'categorías de nómina: earnings/o_salarial_earnings/comp_earnings/o_rights = salariales, o_earnings = no salarial; '
    'EMP-<n> = identificador anónimo del contrato n.')


def _json_default(o):
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    if isinstance(o, set):
        return list(o)
    return str(o)


def _extract_json(text):
    text = (text or '').strip()
    text = re.sub(r'^```(?:json)?', '', text).strip()
    text = re.sub(r'```$', '', text).strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r'\{.*\}', text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


class HrPilaAi(models.AbstractModel):
    _name = 'hr.pila.ai'
    _description = 'Asistente IA de revisión de PILA'

    # ------------------------------------------------------------------ #
    def _ai_settings(self):
        icp = self.env['ir.config_parameter'].sudo()
        provider = icp.get_param('hr_pila_review.ai_provider') or 'claude'
        if provider not in DEFAULT_MODELS:
            provider = 'claude'
        # Clave propia de la revisión PILA o, si no hay, la del módulo estándar de IA de Odoo
        key = icp.get_param('hr_pila_review.ai_api_key') or icp.get_param(STANDARD_KEYS[provider])
        if not key:
            raise UserError(_('Configure el proveedor y la clave de API de IA en Ajustes › Políticas de nómina › Revisión PILA con IA.'))
        return {
            'provider': provider,
            'model': icp.get_param('hr_pila_review.ai_model') or DEFAULT_MODELS[provider],
            'key': key,
            'anonymize': icp.get_param('hr_pila_review.ai_anonymize', 'True') not in ('False', '0', ''),
            'batch': int(icp.get_param('hr_pila_review.ai_batch_size') or 15),
            'timeout': int(icp.get_param('hr_pila_review.ai_timeout') or 300),
            'max_tokens': int(icp.get_param('hr_pila_review.ai_max_tokens') or 16000),
        }

    def _call(self, settings, system, user_content):
        provider = settings['provider']
        try:
            if provider == 'claude':
                headers = {'x-api-key': settings['key'], 'anthropic-version': '2023-06-01', 'content-type': 'application/json'}
                body = {
                    'model': settings['model'], 'max_tokens': settings['max_tokens'],
                    # El prompt de sistema es fijo: se cachea entre lotes de la misma planilla
                    'system': [{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
                    'messages': [{'role': 'user', 'content': user_content}],
                }
                if settings['model'] in CLAUDE_FALLBACK_MODELS:
                    headers['anthropic-beta'] = CLAUDE_FALLBACK_BETA
                    body['fallbacks'] = 'default'
                resp = requests.post('https://api.anthropic.com/v1/messages', timeout=settings['timeout'],
                                     headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
                if data.get('stop_reason') == 'refusal':
                    detail = (data.get('stop_details') or {}).get('explanation') or ''
                    raise UserError(_('El proveedor de IA declinó la solicitud. %s') % detail)
                if data.get('stop_reason') == 'max_tokens':
                    _logger.warning('Respuesta de IA truncada por max_tokens (%s)', settings['max_tokens'])
                return ''.join(b.get('text', '') for b in data.get('content', []) if b.get('type') == 'text')
            if provider == 'openai':
                resp = requests.post('https://api.openai.com/v1/chat/completions', timeout=settings['timeout'], headers={
                    'Authorization': 'Bearer %s' % settings['key'], 'Content-Type': 'application/json',
                }, json={
                    'model': settings['model'], 'response_format': {'type': 'json_object'},
                    'max_completion_tokens': settings['max_tokens'],
                    'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user_content}],
                })
                resp.raise_for_status()
                return resp.json()['choices'][0]['message']['content']
            if provider == 'gemini':
                url = 'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent' % settings['model']
                resp = requests.post(url, timeout=settings['timeout'], headers={
                    'x-goog-api-key': settings['key'], 'Content-Type': 'application/json',
                }, json={
                    'systemInstruction': {'parts': [{'text': system}]},
                    'contents': [{'role': 'user', 'parts': [{'text': user_content}]}],
                    'generationConfig': {'responseMimeType': 'application/json', 'maxOutputTokens': settings['max_tokens']},
                })
                resp.raise_for_status()
                parts = resp.json()['candidates'][0]['content']['parts']
                return ''.join(p.get('text', '') for p in parts)
        except requests.HTTPError as e:
            body = e.response.text[:500] if e.response is not None else ''
            raise UserError(_('El proveedor de IA respondió con error: %s\n%s') % (e, body))
        except requests.RequestException as e:
            raise UserError(_('No fue posible conectarse con el proveedor de IA: %s') % e)
        raise UserError(_('Proveedor de IA no soportado: %s') % provider)

    # ------------------------------------------------------------------ #
    # Revisión de la planilla
    # ------------------------------------------------------------------ #
    @staticmethod
    def _alias(cid):
        return 'EMP-%s' % cid

    def _anonymizer(self, ds, settings, extra_contracts=None):
        """Función que reemplaza nombres, documentos y nombres de contrato por EMP-<contrato> (Ley 1581 de 2012)."""
        if not settings['anonymize']:
            return lambda x: x
        pairs = []
        contracts = dict((ds or {}).get('contracts') or {})
        for c in (extra_contracts or self.env['hr.contract']):
            contracts.setdefault(c.id, {'employee': c.employee_id.name, 'doc': c.employee_id.partner_id.vat, 'name': c.name})
        for cid, c in contracts.items():
            for value in (c.get('employee'), c.get('doc'), c.get('name')):
                if value and isinstance(value, str) and len(value.strip()) > 3:
                    pairs.append((value.strip(), self._alias(cid)))
        pairs.sort(key=lambda p: -len(p[0]))

        def clean(obj):
            if isinstance(obj, str):
                for value, alias in pairs:
                    if value in obj:
                        obj = obj.replace(value, alias)
                return obj
            if isinstance(obj, dict):
                return {k: clean(v) for k, v in obj.items()}
            if isinstance(obj, (list, tuple)):
                return [clean(v) for v in obj]
            return obj
        return clean

    def _review_payload(self, ds, contract_ids, rule_findings, settings, lessons=None):
        anon = settings['anonymize']
        contracts = []
        for cid in contract_ids:
            c = ds['contracts'][cid]
            lines = [l for l in ds['lines'] if l['contract_id'] == cid]
            contracts.append({
                'contrato_id': cid,
                'empleado': self._alias(cid) if anon else c.get('employee'),
                'clase_contrato': c.get('type_class'), 'tipo_cotizante': c.get('fiscal_type'),
                'subtipo': c.get('fiscal_subtype'), 'alto_riesgo': c.get('high_risk'),
                'salario_contrato': c.get('wage_period_end'), 'fecha_inicio': c.get('date_start'),
                'fecha_liquidacion': c.get('settlement_date'), 'clase_riesgo': c.get('risk_name'),
                'cambios_salario_periodo': [w for w in c.get('wage_changes', []) if ds['form']['start'] <= w[0] <= ds['form']['end']],
                'nomina': {k: v for k, v in (c.get('payroll') or {}).items()},
                'conceptos_nomina': [{k: x.get(k) for k in ('code', 'name', 'category', 'leave', 'qty', 'total', 'payslip_state')}
                                     for x in c.get('concepts', [])],
                'ausencias': [{k: lv.get(k) for k in ('id', 'category', 'type_name', 'date_start', 'date_end',
                                                       'days_in_period', 'amount_in_period', 'ibc_previous')}
                              for lv in c.get('leaves', [])],
                'planilla_anterior': {k: v for k, v in (c.get('previous') or {}).items() if k != 'form'},
                'lineas_pila': [{k: v for k, v in l.items() if v not in (None, False, 0, 0.0, ' ', '')} for l in lines],
            })
        payload = {
            'planilla': {k: ds['form'].get(k) for k in ('name', 'period', 'start', 'end', 'state')},
            'parametros': {k: v for k, v in ds['params'].items() if k != 'policies'},
            'politicas_nomina': ds['params'].get('policies'),
            'normas': [{'codigo': k, 'texto': v} for k, v in ds['norms'].items()],
            'hallazgos_reglas': [{k: f.get(k) for k in ('rule_code', 'severity', 'contract_id', 'line_id', 'title', 'message')}
                                 for f in rule_findings if f.get('contract_id') in contract_ids or not f.get('contract_id')],
            'aprendizajes': lessons or [],
            'contratos': contracts,
            'diccionario_campos': FIELD_GLOSSARY,
        }
        return self._anonymizer(ds, settings)(payload)

    def analyze_form(self, form):
        settings = self._ai_settings()
        engine = self.env['hr.pila.review.engine']
        ds, rule_findings, _calc = engine.run(form)
        vigentes = set(ds['norms'].keys())
        lessons = self.env['hr.pila.review.lesson'].ai_context(
            form.company_id, contract_ids=list(ds['contracts']), alias=self._alias if settings['anonymize'] else None)
        # Prioriza contratos con hallazgos; luego el resto
        with_f = [cid for cid in ds['contracts'] if any(f.get('contract_id') == cid for f in rule_findings)]
        others = [cid for cid in ds['contracts'] if cid not in with_f and any(l['contract_id'] == cid for l in ds['lines'])]
        ordered = with_f + others
        summaries, ai_findings, requests_log = [], [], []
        batch = max(settings['batch'], 1)
        total = (len(ordered) - 1) // batch + 1 if ordered else 1
        for i in range(0, len(ordered) or 1, batch):
            chunk = ordered[i:i + batch]
            payload = self._review_payload(ds, chunk, rule_findings, settings, lessons=lessons)
            content = ('Revisa este lote %d de %d de la planilla. Datos en JSON:\n' % (i // batch + 1, total)
                       + json.dumps(payload, default=_json_default, ensure_ascii=False))
            requests_log.append(content)
            raw = self._call(settings, REVIEW_SYSTEM_PROMPT, content)
            try:
                result = _extract_json(raw)
            except ValueError:
                _logger.warning('Respuesta IA no JSON: %s', raw[:1000])
                summaries.append(_('Lote %d: la IA no devolvió un JSON válido.') % (i // batch + 1))
                continue
            if result.get('resumen'):
                summaries.append(result['resumen'])
            for h in result.get('hallazgos') or []:
                ai_findings.append(self._normalize_ai_finding(h, ds, vigentes))
        # Guardar
        engine._save_findings(form, ds, ai_findings, source='ai')
        summary = self._consolidate(settings, summaries)
        if settings['anonymize']:
            summary = self._deanonymize(summary, ds)
        form.write({
            'pila_ai_summary': summary,
            'pila_ai_provider': settings['provider'],
            'pila_ai_model': settings['model'],
            'pila_ai_date': fields.Datetime.now(),
            'pila_ai_request': '\n\n'.join(requests_log)[:2000000],
        })
        return summary

    def _consolidate(self, settings, summaries):
        """Con varios lotes, una sola conclusión para la planilla (si falla, se dejan las de cada lote)."""
        if len(summaries) <= 1:
            return summaries[0] if summaries else ''
        content = json.dumps({'conclusiones_por_lote': summaries}, ensure_ascii=False)
        try:
            raw = self._call(settings, CONSOLIDATE_SYSTEM_PROMPT, content)
            return _extract_json(raw).get('resumen') or raw
        except (UserError, ValueError):
            _logger.warning('No se pudo consolidar la conclusión de la IA', exc_info=True)
            return '\n\n'.join(_('Lote %(n)s: %(text)s', n=i + 1, text=t) for i, t in enumerate(summaries))

    def _deanonymize(self, text, ds):
        """En lo que se muestra al usuario, EMP-<id> vuelve a ser el nombre del empleado."""
        contracts = (ds or {}).get('contracts') or {}

        def name(m):
            c = contracts.get(int(m.group(1)))
            return c.get('employee') if c and c.get('employee') else None

        def paren(m):
            # "Nombre (EMP-8)" → "Nombre": se quita el identificador si el nombre ya está escrito
            n = name(m)
            return '' if n and n in (text or '') else m.group(0)
        text = re.sub(r'\s*\(EMP-(\d+)\)', paren, text or '')
        return re.sub(r'EMP-(\d+)', lambda m: name(m) or m.group(0), text)

    @staticmethod
    def _as_id(value):
        """Acepta 123, "123" o "EMP-123"."""
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, int):
            return value
        m = re.search(r'(\d+)', str(value))
        return int(m.group(1)) if m else None

    def _normalize_ai_finding(self, h, ds, vigentes):
        codes = [c for c in (h.get('normas') or []) if isinstance(c, str)]
        valid = [c for c in codes if c in vigentes]
        invalid = [c for c in codes if c not in vigentes]
        sev = h.get('severidad') if h.get('severidad') in ('error', 'warning', 'info') else 'info'
        msg = self._deanonymize(h.get('detalle') or '', ds)
        sugg = self._deanonymize(h.get('sugerencia') or '', ds)
        validated = bool(valid) and not invalid
        if not validated:
            # Regla de oro: sin norma vigente en la base (o citando una que no lo está) no hay error ni advertencia
            sev = 'info'
            sugg = _('[SIN SUSTENTO EN LA BASE NORMATIVA – no aplicar sin validar] ') + sugg
        if invalid:
            msg += _('\nNormas citadas que no están vigentes en la base: %s') % ', '.join(invalid)
        cid = self._as_id(h.get('contrato_id'))
        cid = cid if cid in ds['contracts'] else None
        line_ids = {l['id'] for l in ds['lines']}
        lid = self._as_id(h.get('linea_id'))
        lid = lid if lid in line_ids else None
        try:
            conf = float(h.get('confianza') or 0)
        except (TypeError, ValueError):
            conf = 0.0
        title = self._deanonymize(h.get('titulo') or _('Observación IA'), ds)
        if h.get('relacionado_con'):
            title = '%s (ver %s)' % (title, h['relacionado_con'])
        return {
            'rule_code': 'IA', 'severity': sev, 'contract_id': cid, 'line_id': lid,
            'title': title[:250], 'message': msg, 'suggestion': sugg,
            'norm': '\n'.join(ds['norms'][c] for c in valid), 'norm_codes': valid, 'norm_validated': validated,
            'field_name': h.get('campo'), 'current_value': h.get('valor_actual'), 'expected_value': h.get('valor_sugerido'),
            'difference': None, 'apply_field': None, 'apply_value': None, 'confidence': conf, 'source': 'ai',
        }

    # ------------------------------------------------------------------ #
    # Consultas del usuario
    # ------------------------------------------------------------------ #
    def _query_context(self, query, settings):
        """Contexto de una consulta: planilla y hallazgos, contrato, normas, reglas, aprendizajes e historial."""
        form = query.contribution_id
        company = form.company_id or query.company_id
        engine = self.env['hr.pila.review.engine']
        ds = None
        ctx = {}
        if form and form.contribution_line_ids:
            ds = engine.build_dataset(form)
            Finding = form.pila_finding_ids
            focus = set()
            if query.contract_id:
                focus.add(query.contract_id.id)
            else:
                # Sin contrato: los que tienen hallazgos abiertos (prioridad a errores)
                for f in Finding.filtered(lambda x: x.state == 'open' and x.contract_id).sorted('severity_order'):
                    focus.add(f.contract_id.id)
                    if len(focus) >= settings['batch']:
                        break
            focus &= set(ds['contracts'])
            payload = self._review_payload(ds, sorted(focus), [], settings)
            states = dict(Finding._fields['state']._description_selection(self.env))
            sev = dict(Finding._fields['severity']._description_selection(self.env))
            findings = []
            for f in Finding.sorted(lambda x: (x.state != 'open', x.severity_order, x.rule_code or '')):
                if focus and f.contract_id and f.contract_id.id not in focus and f != query.finding_id:
                    continue
                findings.append({
                    'id': f.id, 'regla': f.rule_code, 'origen': f.source, 'severidad': sev.get(f.severity),
                    'estado': states.get(f.state), 'contrato_id': f.contract_id.id or None, 'linea_id': f.line_id.id or None,
                    'titulo': f.title, 'detalle': f.message, 'sugerencia': f.suggestion,
                    'valor_actual': f.current_value, 'valor_esperado': f.expected_value, 'campo': f.field_name,
                    'nota_resolucion': f.resolution_note or None,
                })
                if len(findings) >= 150:
                    break
            counts = {}
            for f in Finding.filtered(lambda x: x.state == 'open'):
                counts[f.rule_code or 'IA'] = counts.get(f.rule_code or 'IA', 0) + 1
            ctx.update(payload)
            ctx.pop('hallazgos_reglas', None)
            ctx['resumen_planilla'] = {
                'estado_revision': form.pila_review_status, 'lineas': len(ds['lines']), 'contratos': len(ds['contracts']),
                'hallazgos_abiertos_por_regla': counts, 'conclusion_ia': form.pila_ai_summary or None,
                'reglas_sin_norma_vigente': ds.get('unsupported_rules'),
            }
            ctx['hallazgos'] = findings
            date_ref = form.period_id.end
        else:
            date_ref = fields.Date.context_today(self)
            norms = self.env['hr.pila.norm'].get_vigentes(date_ref, date_ref, company)
            values, _used = self.env['hr.pila.parameter'].get_values(date_ref, company)
            ctx['normas'] = [{'codigo': n.code, 'texto': n.citation()} for n in norms]
            ctx['parametros'] = values
            ctx['diccionario_campos'] = FIELD_GLOSSARY
        if query.finding_id:
            ctx['hallazgo_consultado'] = query.finding_id.id
        ctx['reglas'] = [{'codigo': r.code, 'validacion': r.name, 'que_valida': r.description,
                          'normas': r.norm_ids.mapped('code'), 'activa': r.enabled}
                         for r in self.env['hr.pila.review.rule'].search([])]
        contract_ids = [query.contract_id.id] if query.contract_id else None
        ctx['aprendizajes'] = self.env['hr.pila.review.lesson'].ai_context(
            company, contract_ids=contract_ids, alias=self._alias if settings['anonymize'] else None)
        history, parent = [], query.parent_id
        while parent and len(history) < 6:
            history.insert(0, {'pregunta': parent.question, 'respuesta': parent.answer})
            parent = parent.parent_id
        ctx['conversacion_anterior'] = history
        lesson_contracts = self.env['hr.pila.review.lesson'].sudo().search(
            [('company_id', '=', company.id), ('contract_id', '!=', False)]).mapped('contract_id')
        clean = self._anonymizer(ds, settings, extra_contracts=lesson_contracts | query.contract_id)
        return clean(ctx), clean(query.question), ds

    def answer_query(self, query):
        """Responde una consulta del usuario. Devuelve los valores a escribir en la consulta."""
        settings = self._ai_settings()
        ctx, question, ds = self._query_context(query, settings)
        content = ('CONTEXTO (JSON):\n%s\n\nPREGUNTA DEL ANALISTA:\n%s'
                   % (json.dumps(ctx, default=_json_default, ensure_ascii=False), question))
        raw = self._call(settings, QUERY_SYSTEM_PROMPT, content)
        try:
            result = _extract_json(raw)
        except ValueError:
            result = {'respuesta': raw, 'acciones': [], 'normas': [], 'confianza': 0}
        vigentes = {n['codigo'] for n in ctx.get('normas') or []}
        codes = [c for c in (result.get('normas') or []) if isinstance(c, str)]
        valid = [c for c in codes if c in vigentes]
        answer = self._deanonymize(str(result.get('respuesta') or ''), ds or {})
        if not answer.strip():
            raise UserError(_('El asistente no devolvió una respuesta. Intente de nuevo o reformule la pregunta.'))
        if any(c not in vigentes for c in codes):
            answer += '\n' + _('Normas citadas que no están vigentes en la base (no las use sin validar): %s') % ', '.join(
                c for c in codes if c not in vigentes)
        actions = [self._deanonymize(str(a), ds or {}) for a in (result.get('acciones') or [])]
        try:
            conf = float(result.get('confianza') or 0)
        except (TypeError, ValueError):
            conf = 0.0
        norms = self.env['hr.pila.norm'].search([('code', 'in', valid)])
        return {
            'state': 'answered', 'answer': answer, 'answer_html': _to_html(answer),
            'actions_html': _to_html('\n'.join('- %s' % a for a in actions)) if actions else False,
            'norm_ids': [(6, 0, norms.ids)], 'norm_validated': bool(valid) and len(valid) == len(codes),
            'confidence': conf, 'provider': settings['provider'], 'ai_model': settings['model'],
            'request_payload': content[:2000000],
        }

    # ------------------------------------------------------------------ #
    # Actualización normativa
    # ------------------------------------------------------------------ #
    def analyze_norm(self, text, hints=None):
        settings = self._ai_settings()
        Norm = self.env['hr.pila.norm']
        base = {
            'normas': [{'codigo': n.code, 'titulo': n.name, 'estado': n.state, 'vigente_desde': n.date_from,
                        'vigente_hasta': n.date_to, 'regla': n.summary} for n in Norm.search([])],
            'parametros': [{'codigo': p.code, 'valor': p.value_json or p.value_float, 'vigente_desde': p.date_from,
                            'vigente_hasta': p.date_to, 'norma': p.norm_id.code}
                           for p in self.env['hr.pila.parameter'].search([])],
            'codigos_parametro_validos': [c for c, _l in self.env['hr.pila.parameter'].PARAM_CODES],
            'reglas': [{'codigo': r.code, 'validacion': r.name, 'normas': r.norm_ids.mapped('code')}
                       for r in self.env['hr.pila.review.rule'].search([])],
        }
        content = ('DATOS ADICIONALES DEL USUARIO: %s\n\nBASE NORMATIVA ACTUAL:\n%s\n\nTEXTO DE LA NUEVA NORMA:\n%s'
                   % (json.dumps(hints or {}, default=_json_default, ensure_ascii=False),
                      json.dumps(base, default=_json_default, ensure_ascii=False), text[:150000]))
        raw = self._call(settings, NORM_UPDATE_SYSTEM_PROMPT, content)
        try:
            return _extract_json(raw), settings
        except ValueError:
            raise UserError(_('La IA no devolvió una propuesta válida. Respuesta:\n%s') % raw[:2000])
