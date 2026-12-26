-- Neutralización (odoo.sh staging/dev, odoo-bin neutralize, duplicado de BD):
-- apaga los crons del módulo para que una copia de producción no recalcule ni publique
-- planes en el MPS o en las reglas mín/máx por su cuenta. La neutralización de base ya
-- desactiva todos los crons: esto lo garantiza aunque base cambie de criterio.
UPDATE ir_cron
   SET active = false
 WHERE id IN (
       SELECT res_id
         FROM ir_model_data
        WHERE model = 'ir.cron'
          AND module = 'mrp_demand_planning'
);
