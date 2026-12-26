# Agente Financiero

Asistente financiero para la gerencia sobre la contabilidad de Odoo 19. **Las cifras las calcula Odoo; la IA las interpreta.**

## Qué trae

| Capacidad | Dónde |
|---|---|
| Puntaje de salud financiera 0-100, indicadores con semáforo, tendencia 24 meses, comparación contra mes anterior, año anterior, presupuesto y meta, recomendaciones con impacto en pesos | Tablero › Resumen / Indicadores |
| Estado de resultados comparativo y cascada de utilidad | Tablero › Resultados |
| DuPont 3 y 5 factores, Z-Score de Altman (Z'', Z'' mercados emergentes, Z', Z), EVA mensual y por línea de negocio | Tablero › Diagnóstico |
| Flujo de caja de 13 semanas con cartera ajustada por el comportamiento real de pago | Tablero › Caja 13 semanas |
| Rotación, cobertura, ABC-XYZ, reorden, costo de reposición con la TRM y señales de compra/venta | Tablero › Inventario y TRM; Análisis › Inventario y TRM |
| Balanced Scorecard con indicadores de ventas, inventario, compras, producción y RR. HH. | Tablero › Balanced Scorecard |
| Escenarios «qué pasa si» guardados | Análisis › Escenarios |
| Evaluación de inversiones (VPN, TIR, payback, sensibilidad, impacto en caja e indicadores) | Análisis › Evaluación de inversiones |
| Consultas dinámicas con gráfico, que se guardan como indicador | Análisis › Consultas dinámicas |
| Alertas por umbral, anomalía, presupuesto y caja mínima; resumen semanal | Análisis › Alertas |
| Estado de resultados con EBITDA, situación financiera, flujo de efectivo (método indirecto) y modelo EBITDA y caja libre, dinámicos, comparables y exportables | Informes financieros; Contabilidad › Informes › Gestión |
| Agente de IA con 14 herramientas del motor, validador de cifras, auditoría y límite de consumo | Preguntar al Agente Financiero |

## Arquitectura

* `gf.rubro` / `gf.rubro.mapping`: homologación de cuentas a rubros de gestión (prefijo más largo; respaldo por tipo de cuenta). Al instalar se cargan los prefijos del PUC.
* `gf.cube.line`: cubo mensual compañía × mes × cuenta × tercero con su rubro. Se reconstruye cada noche y, de forma incremental, con los asientos modificados desde la última vez cada vez que se consulta.
* `gf.engine` (`gf_engine*.py`): motor determinístico. Variables por mes (`ventas`, `utilidad_neta_12m`, `activo_corriente`, `inventarios_promedio`...), indicadores (`gf.kpi`, fórmulas con `safe_eval` o métodos), modelos de diagnóstico, variaciones con drill-down (`gf.drill`), flujo de caja, proyección, escenarios e inventario.
* `gf.ai.tools` + `data/ai_agent_data.xml`: herramientas del agente sobre el módulo estándar `ai` (OpenAI, Gemini o Claude con `ai_anthropic`). Corren con el usuario que pregunta.
* `ai.agent` (`gf_financial_agent`): límite de preguntas al mes, validador de cifras (regenera una vez y marca las cifras que no vienen de una herramienta) y auditoría en `gf.ai.log`.
* `account.report` (`models/account_report.py`, `data/gf_report_*.xml`): informes financieros en el motor de informes de Odoo (enterprise). Las expresiones usan el motor `custom` `_report_custom_engine_gf_rubro` con una subfórmula lineal sobre códigos de rubro (`VENTAS`, `CARTERA`…), grupos (`activo_corriente`, `gasto_operacional`…), `resultados` y los auxiliares `dias`, `_anual`, `_inv_ventas` e `_inv_activo`; así cuadran con el tablero, se despliegan por cuenta, se auditan hasta el apunte y aceptan comparaciones, analítica, diarios, presupuestos contables y exportación XLSX/PDF. Los XML se generan con `python3 tools/gen_reports.py`. Requieren el permiso de Contabilidad «Solo lectura».
* Frontend: acción cliente `agente_financiero.dashboard` (OWL + ECharts cargado bajo demanda) y widget `gf_chart`.

## Notas de cálculo

* Los indicadores que mezclan balance y resultados (ROA, ROE, rotaciones, cobertura, deuda/EBITDA, Z-Score, EVA) usan los últimos 12 meses.
* El patrimonio incluye los resultados no cerrados; conviene excluir el diario de cierre anual en Ajustes.
* Los días de cartera comparan cartera (con IVA) contra ventas (sin IVA); ajuste la meta si lo prefiere.
* Con filtro analítico solo se calculan los indicadores de resultados (márgenes, EBITDA).
* El presupuesto es propio del módulo (rubro × mes) y se puede generar desde el año anterior.
