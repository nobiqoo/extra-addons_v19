# Safra · Integración con KISS (corte)

API para que KISS, que conserva la optimización y la ejecución del corte, trabaje con Odoo 19 en lugar de SAP B1 y SIRIUS.

- `POST /json/2/safra.kiss.api/<metodo>` con Bearer API key (JSON-2 nativo). Métodos:
  - órdenes: `ordenes_pendientes`, `marcar_integrada`, `reintegrar`, `actualizar_componentes`;
  - lecturas: `articulos`, `lotes`, `stock`, `config_corte`;
  - escrituras: `solicitar_traslado`, `emitir_produccion`, `salida_manual`, `entrada`, `avance_etapa`.
- `POST /kiss/order/OrderList`: mismo contrato de SIRIUS.
- Idempotencia por `request_id` y bitácora (*Fabricación › Integración KISS › Bitácora*).
- Aviso a KISS (`PATCH /logistics/material`) al validar un traslado hacia una mesa de corte.

Guía completa para el equipo de KISS: [`doc/API_KISS.md`](doc/API_KISS.md).
