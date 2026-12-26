# Safra · Orden de producción desde el cotizador

Al confirmar una cotización de `website_quotes_safra`, el pedido lanza la ruta **Fabricar + Bajo pedido** y Odoo crea **una OP por persiana**. Este módulo:

- **Componentes.** Reemplaza los de la LdM plantilla por los reales de la persiana: tela, cenefa en tela, tubo, cabezal, mecanismo, soporte, terminal, motor y kit.
- **Medidas de corte.** Las deja por pieza en `stock.move`: `safra_tipo_corte`, `safra_ancho_corte`, `safra_alto_corte` y `safra_corte`.
- **Operaciones.** Asigna cada pieza a la operación de su etapa (`mrp.routing.workcenter.safra_etapa`) y elimina las OT de costura y ensamble cuando el sistema no las lleva.

## Requisitos de configuración
- Producto del sistema con rutas **Fabricar** y **Bajo pedido**, y una **LdM plantilla** sin componentes, con operaciones marcadas con su *Etapa Safra*.
- Telas, tubos y perfiles en metros, con su artículo en la referencia del cotizador (`safra.fabric.color.product_tmpl_id`).

## Puntos de extensión
- `safra.quote.line._safra_componentes_produccion()`: componentes y medidas.
- `_safra_largo_tubo()` y `_safra_largo_perfil()`: **reglas provisionales**, hasta confirmar la regla de SIRIUS.
- `mrp.production._get_moves_raw_values()`: override del cálculo nativo.

Documentación: *Safra_Desarrollos_Documento_Tecnico* y *Safra_Manual_Configuracion_y_Uso*.
