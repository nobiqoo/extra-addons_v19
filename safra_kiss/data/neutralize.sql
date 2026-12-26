-- Una copia neutralizada no debe avisar al KISS de producción:
-- sin URL ni credenciales, Odoo no envía avisos hasta que se configure el KISS de pruebas.
UPDATE ir_config_parameter
   SET value = ''
 WHERE key IN ('safra_kiss.url', 'safra_kiss.client_id', 'safra_kiss.client_secret');

-- Los avisos que quedaron pendientes en producción no se reenvían desde la copia.
UPDATE safra_kiss_log
   SET estado = 'error',
       error = 'Base neutralizada: el aviso no se reenvía desde esta copia.'
 WHERE direccion = 'salida'
   AND estado = 'pendiente';
