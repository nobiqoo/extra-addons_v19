# -*- coding: utf-8 -*-
"""Asistente de actualización normativa: el usuario carga la norma nueva, la IA propone
los cambios a la base y una persona los aprueba antes de que se apliquen."""
import base64
import io
import json
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .hr_pila_norm import NORM_TYPE


class HrPilaNormUpdateWizard(models.TransientModel):
    _name = 'hr.pila.norm.update.wizard'
    _description = 'Actualización normativa de PILA asistida por IA'

    state = fields.Selection([('input', 'Cargar norma'), ('proposal', 'Revisar propuesta')], default='input')
    source_text = fields.Text('Texto de la norma', help='Pegue el texto o los artículos relevantes.')
    source_file = fields.Binary('PDF de la norma')
    source_file_name = fields.Char()
    url = fields.Char('Enlace oficial')
    hint_type = fields.Selection(NORM_TYPE, 'Tipo')
    hint_number = fields.Char('Número')
    hint_year = fields.Integer('Año')
    hint_date_from = fields.Date('Vigente desde (si se conoce)')
    proposal_json = fields.Text('Propuesta (JSON)')
    proposal_html = fields.Html('Propuesta', sanitize=True, readonly=True)
    ai_info = fields.Char(readonly=True)
    approve_parameters = fields.Boolean('Aplicar cambios de parámetros', default=True)
    approve_impacts = fields.Boolean('Aplicar derogatorias/modificaciones', default=True)
    approve_rules = fields.Boolean('Vincular la norma a las reglas indicadas', default=True)

    def _read_pdf(self):
        if not self.source_file:
            return ''
        data = base64.b64decode(self.source_file)
        try:
            from pypdf import PdfReader
        except ImportError:  # pragma: no cover
            try:
                from PyPDF2 import PdfReader
            except ImportError:
                raise UserError(_('No hay librería para leer PDF en el servidor; pegue el texto de la norma.'))
        reader = PdfReader(io.BytesIO(data))
        return '\n'.join((page.extract_text() or '') for page in reader.pages)

    def action_analyze(self):
        self.ensure_one()
        text = (self.source_text or '') + '\n' + self._read_pdf()
        if len(text.strip()) < 200:
            raise UserError(_('Cargue el texto o el PDF de la norma (mínimo un artículo completo).'))
        hints = {'tipo': self.hint_type, 'numero': self.hint_number, 'anio': self.hint_year,
                 'vigente_desde': self.hint_date_from, 'url': self.url}
        proposal, settings = self.env['hr.pila.ai'].analyze_norm(text, hints)
        self.write({
            'state': 'proposal',
            'proposal_json': json.dumps(proposal, ensure_ascii=False, indent=2),
            'proposal_html': self._render(proposal),
            'ai_info': '%s · %s' % (settings['provider'], settings['model']),
        })
        return self._reopen()

    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}

    @staticmethod
    def _esc(v):
        from markupsafe import escape
        return escape('' if v is None else (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)))

    def _render(self, p):
        e = self._esc
        n = p.get('norma') or {}
        html = ['<h3>%s</h3>' % e(n.get('titulo')),
                '<p><b>Código:</b> %s · <b>Tipo:</b> %s · <b>Estado propuesto:</b> %s · <b>Vigencia:</b> %s → %s</p>'
                % (e(n.get('codigo')), e(n.get('tipo')), e(n.get('estado')), e(n.get('vigente_desde')), e(n.get('vigente_hasta') or 'indefinida')),
                '<p><b>Regla aplicable:</b> %s</p>' % e(n.get('regla_aplicable')),
                '<p>%s</p>' % e(p.get('resumen'))]
        if p.get('advertencias'):
            html.append('<div class="alert alert-warning"><b>Advertencias:</b><ul>%s</ul></div>'
                        % ''.join('<li>%s</li>' % e(a) for a in p['advertencias']))
        if p.get('requiere_desarrollo'):
            html.append('<div class="alert alert-danger"><b>Requiere desarrollo:</b> %s</div>' % e(p.get('detalle_desarrollo')))
        for title, key, cols in (('Impacto en normas existentes', 'impacto_normas', ('codigo', 'efecto', 'detalle')),
                                 ('Parámetros', 'parametros', ('codigo', 'valor', 'vigente_desde', 'justificacion')),
                                 ('Reglas', 'reglas', ('codigo', 'cambio', 'detalle'))):
            rows = p.get(key) or []
            if rows:
                html.append('<h4>%s</h4><table class="table table-sm table-bordered"><tr>%s</tr>%s</table>' % (
                    title, ''.join('<th>%s</th>' % c for c in cols),
                    ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % e(r.get(c)) for c in cols) for r in rows)))
        return ''.join(str(x) for x in html)

    def action_apply(self):
        """Aplica la propuesta aprobada por el usuario."""
        self.ensure_one()
        if not self.proposal_json:
            raise UserError(_('No hay propuesta para aplicar.'))
        p = json.loads(self.proposal_json)
        n = p.get('norma') or {}
        if not n.get('codigo') or not n.get('regla_aplicable'):
            raise UserError(_('La propuesta no trae código o regla aplicable de la norma. Edite el JSON o regístrela manualmente.'))
        Norm = self.env['hr.pila.norm']
        types = dict(NORM_TYPE)
        vals = {
            'code': n['codigo'], 'name': n.get('titulo') or n['codigo'],
            'norm_type': n.get('tipo') if n.get('tipo') in types else 'otro',
            'issuer': n.get('emisor'), 'number': n.get('numero'), 'year': n.get('anio') or False,
            'article': n.get('articulos'), 'summary': n['regla_aplicable'],
            'date_from': n.get('vigente_desde') or self.hint_date_from or False,
            'date_to': n.get('vigente_hasta') or False,
            'state': n.get('estado') if n.get('estado') in ('vigente', 'pendiente', 'suspendida') else 'pendiente',
            'source': 'ai', 'url': self.url,
            'full_text': (self.source_text or '')[:100000] or False,
            'dev_required': bool(p.get('requiere_desarrollo')), 'dev_note': p.get('detalle_desarrollo'),
            'approved_by_id': self.env.user.id, 'approved_date': fields.Datetime.now(),
            'notes': '\n'.join(p.get('advertencias') or []) or False,
        }
        norm = Norm.search([('code', '=', vals['code'])], limit=1)
        if norm:
            norm.write(vals)
        else:
            norm = Norm.create(vals)
        if self.approve_impacts:
            for imp in p.get('impacto_normas') or []:
                old = Norm.search([('code', '=', imp.get('codigo'))], limit=1)
                if not old or old == norm:
                    continue
                if imp.get('efecto') == 'deroga':
                    old.write({'state': 'derogada', 'replaced_by_id': norm.id,
                               'date_to': (norm.date_from - timedelta(days=1)) if norm.date_from else fields.Date.today()})
                    old.rule_ids.write({'norm_ids': [(4, norm.id)]})
                elif imp.get('efecto') == 'modifica':
                    old.rule_ids.write({'norm_ids': [(4, norm.id)]})
                    old.write({'notes': ((old.notes or '') + '\n' + _('Modificada por %s: %s') % (norm.code, imp.get('detalle') or '')).strip()})
        if self.approve_parameters:
            Param = self.env['hr.pila.parameter']
            valid = dict(Param.PARAM_CODES)
            for par in p.get('parametros') or []:
                code = par.get('codigo')
                if code not in valid or not par.get('vigente_desde'):
                    continue
                date_from = fields.Date.to_date(par['vigente_desde'])
                for prev in Param.search([('code', '=', code), ('date_from', '<', date_from),
                                          '|', ('date_to', '=', False), ('date_to', '>=', date_from)]):
                    prev.date_to = date_from - timedelta(days=1)
                is_table = code in ('ARL_TABLE', 'FSP_TABLE')
                Param.create({
                    'code': code, 'name': par.get('justificacion'), 'date_from': date_from, 'norm_id': norm.id, 'source': 'ai',
                    'value_json': json.dumps(par.get('valor')) if is_table else False,
                    'value_float': 0.0 if is_table else float(par.get('valor') or 0),
                    'note': par.get('justificacion'),
                })
        if self.approve_rules:
            Rule = self.env['hr.pila.review.rule']
            for r in p.get('reglas') or []:
                rule = Rule.search([('code', '=', r.get('codigo'))], limit=1)
                if rule:
                    rule.norm_ids = [(4, norm.id)]
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hr.pila.norm', 'res_id': norm.id,
            'view_mode': 'form', 'target': 'current',
        }
