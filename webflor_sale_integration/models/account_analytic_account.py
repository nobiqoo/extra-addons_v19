import logging

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)


class AccountAnalyticAccount(models.Model):
    _inherit = 'account.analytic.account'

    @api.model
    def _webflor_map_distribution_codes(self, distribution, company, only_missing_ids=False):
        """Traduce las claves de una distribución analítica escritas con el
        CÓDIGO de la cuenta (como las envía la plantilla de WebFlor, p. ej.
        ``{"1004": 100.0}``) al ID interno que espera Odoo (``{"757": 100.0}``).

        :param distribution: dict de distribución analítica (claves "id" o "id1,id2").
        :param company: compañía de la línea; se buscan cuentas de esa compañía o compartidas.
        :param only_missing_ids: si es True, solo se traduce una clave cuando NO
            corresponde a un ID de cuenta existente (modo corrección de histórico).
            Si es False (importación), el código tiene prioridad sobre el ID.
            En modo histórico un código repetido se omite en lugar de lanzar error.
        :return: la distribución traducida (o la misma si no hubo cambios).
        """
        if not distribution or not isinstance(distribution, dict):
            return distribution
        parts = {
            part.strip()
            for key in distribution if key != '__update__'
            for part in str(key).split(',') if part.strip()
        }
        if not parts:
            return distribution

        existing_ids = set()
        if only_missing_ids:
            digit_ids = [int(p) for p in parts if p.isdigit()]
            existing_ids = {str(i) for i in self.sudo().browse(digit_ids).exists().ids}
            parts -= existing_ids
            if not parts:
                return distribution

        accounts = self.sudo().with_context(active_test=False).search(
            Domain(self._check_company_domain(company)) & Domain('code', 'in', list(parts))
        )
        by_code = {}
        for account in accounts:
            by_code.setdefault(account.code, []).append(account.id)

        code_to_id = {}
        for code, ids in by_code.items():
            if len(ids) == 1:
                code_to_id[code] = str(ids[0])
            elif only_missing_ids:
                _logger.warning(
                    "WebFlor: código analítico %s ambiguo (%s cuentas) en %s; no se corrige.",
                    code, len(ids), company.display_name,
                )
            else:
                raise UserError(_(
                    "El código de cuenta analítica «%(code)s» de la columna "
                    "«Distribución analítica» corresponde a %(count)s cuentas de la "
                    "compañía %(company)s. Deje un único código por cuenta o use el "
                    "ID interno de la cuenta.",
                    code=code, count=len(ids), company=company.display_name,
                ))
        if not code_to_id:
            return distribution

        mapped = {}
        for key, percentage in distribution.items():
            if key == '__update__':
                mapped[key] = percentage
                continue
            new_key = ','.join(
                code_to_id.get(part.strip(), part.strip())
                for part in str(key).split(',') if part.strip()
            )
            mapped[new_key] = mapped.get(new_key, 0.0) + percentage
        return mapped
