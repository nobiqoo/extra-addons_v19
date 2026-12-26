# -*- coding: utf-8 -*-
import json

from markupsafe import Markup

from odoo import _, models
from odoo.exceptions import AccessError

EXPLAIN_PROMPT = (
    "Explica a un planificador, en lenguaje de negocio y en menos de 250 palabras, el pronóstico de este "
    "producto: qué patrón tiene la demanda, por qué se eligió el método frente a los demás del ranking, qué tan "
    "confiable es, de dónde sale el stock de seguridad y qué debería revisar (datos de mala calidad, lead time "
    "desviado, picos pendientes). No calcules cifras nuevas: usa solo las del contexto."
)


class DemandPlanningItem(models.Model):
    _inherit = 'demand.planning.item'

    def action_ai_explain(self):
        self.ensure_one()
        if not self.env.user.has_group('mrp_demand_planning.group_demand_planning_user'):
            raise AccessError(_('No tiene acceso a la planeación de la demanda.'))
        responses = self.env['demand.planning.ai.call']._run_agent(
            self.company_id, 'explain', EXPLAIN_PROMPT, self._ai_explain_context(), item=self, html=True)
        self.message_post(body=Markup('<p><strong>%s</strong></p>') % _('Explicación del agente de planeación')
                          + Markup('').join(Markup(r) for r in responses))
        return True

    def _ai_explain_context(self):
        self.ensure_one()
        profile = self.profile_id
        last = self.forecast_ids.filtered(lambda f: f.run_id == self.last_run_id).sorted('date')
        data = {
            'producto': self.product_id.display_name,
            'almacen': self.warehouse_id.name,
            'perfil': profile.complete_name,
            'heredado_de': self.profile_origin,
            'periodo': profile.period,
            'segmento': '%s%s' % (self.abc_class or '', self.xyz_class or ''),
            'patron': self.pattern,
            'adi': self.adi,
            'cv2': self.cv2,
            'metodo': self.method_used,
            'por_que': self.method_reason,
            'ranking': self.ranking,
            'historia': [{'periodo': h.date, 'original': h.qty_raw, 'depurada': h.qty_clean,
                          'atipico': h.is_outlier, 'quiebre_dias': h.stockout_days}
                         for h in self.history_ids.sorted('date')[-24:]],
            'pronostico': [{'periodo': f.date, 'bajo': f.qty_low, 'esperado': f.qty_statistical, 'alto': f.qty_high,
                            'plan': f.qty_final} for f in last],
            'calculo': self.calculation,
            'salud_de_datos': self.health_issues,
            'picos_por_revisar': self.peak_pending_count,
        }
        return _("DATOS DEL PRODUCTO (JSON):\n%s", json.dumps(data, ensure_ascii=False, default=str, indent=1))
