# -*- coding: utf-8 -*-
"""El asistente de IA (antes l10n_co_magnetic_media_ai) ahora es parte de este módulo.

Donde el módulo viejo estaba instalado, sus registros (agente, herramientas, vistas, menús, permisos,
reglas, cron, metadatos de modelos y campos) quedaron a su nombre. Este paso corre al inicio de la
actualización, antes de cargar los datos: pasa esos identificadores a l10n_co_magnetic_media para que
los datos del módulo los actualicen en lugar de duplicarlos, y retira el módulo viejo de Aplicaciones.
No hace nada si el módulo viejo no existe (instalación nueva o ya fusionado).
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

OLD_MODULE = 'l10n_co_magnetic_media_ai'
NEW_MODULE = 'l10n_co_magnetic_media'


class MagneticMedia(models.Model):
    _inherit = 'mag.media'

    @api.model
    def _merge_ai_module(self):
        cr = self.env.cr
        cr.execute("SELECT id FROM ir_module_module WHERE name = %s", (OLD_MODULE,))
        old = cr.fetchone()
        cr.execute("SELECT count(*) FROM ir_model_data WHERE module = %s", (OLD_MODULE,))
        pending = cr.fetchone()[0]
        if not old and not pending:
            return False
        cr.execute("SELECT id FROM ir_module_module WHERE name = %s", (NEW_MODULE,))
        new_id = cr.fetchone()[0]

        # 1. Identificadores: los que ya existen en el módulo nuevo (metadatos que la carga del registro
        #    acaba de crear) se descartan; los demás pasan al módulo nuevo conservando noupdate.
        cr.execute("""
            DELETE FROM ir_model_data old
             USING ir_model_data new
             WHERE old.module = %s AND new.module = %s AND new.name = old.name
        """, (OLD_MODULE, NEW_MODULE))
        dropped = cr.rowcount
        cr.execute("UPDATE ir_model_data SET module = %s WHERE module = %s", (NEW_MODULE, OLD_MODULE))
        moved = cr.rowcount

        if old:
            old_id = old[0]
            # 2. Metadatos de restricciones y tablas de relación: pasan al módulo nuevo (sin duplicar)
            for table in ('ir_model_constraint', 'ir_model_relation'):
                cr.execute("""
                    DELETE FROM {table} o
                     USING {table} n
                     WHERE o.module = %s AND n.module = %s AND n.name = o.name
                """.format(table=table), (old_id, new_id))
                cr.execute("UPDATE {table} SET module = %s WHERE module = %s".format(table=table),
                           (new_id, old_id))
            # 3. El módulo viejo sale de Aplicaciones
            cr.execute("UPDATE ir_module_module SET state = 'uninstalled' WHERE id = %s", (old_id,))
            self.env.invalidate_all()
            self.env['ir.module.module'].sudo().browse(old_id).unlink()

        _logger.info('Fusión de %s en %s: %s identificadores movidos, %s duplicados descartados.',
                     OLD_MODULE, NEW_MODULE, moved, dropped)
        return True
