# Revisión de PILA con IA (`hr_payroll_co_pila_review`) – Odoo 19

Extiende la planilla de aportes de `hr_payroll_co` (`hr.contribution.form`) con:

1. **Revisar PILA**: el motor de reglas (50 validaciones, `lib/pila_rules.py`) cruza la planilla con la nómina, las ausencias, el historial salarial y la planilla del mes anterior.
2. **Excel de revisión** (10 hojas, con fórmulas): Resumen, Hallazgos, Detalle PILA con recálculo, Base IBC, Cruce nómina vs PILA, Conceptos de nómina, Novedades, Variaciones, Por administradora, y Normativa y parámetros. Si hay análisis de IA, se agrega la hoja "Análisis IA". Los contadores y el dictamen solo cuentan los hallazgos abiertos.
3. **Analizar con IA** (Claude, OpenAI o Gemini): revisa por lotes los contratos con hallazgos y luego el resto, y consolida una sola conclusión. Devuelve hallazgos y sugerencias sustentadas en la base normativa vigente.
4. **Consultar al asistente**: preguntas libres sobre la planilla, un hallazgo ("Preguntar a la IA"), un empleado o la norma. La respuesta cita normas de la base, propone acciones y se puede calificar. Las repreguntas conservan la conversación.
5. **Hallazgos con flujo**: Aplicar (corrige la línea y recalcula las cotizaciones), Corregido, Descartar (exige justificación) y Reabrir. Los hallazgos resueltos se conservan como soporte de auditoría y no se vuelven a crear, aunque la planilla se recalcule.
6. **Aprendizaje del asistente** (`hr.pila.review.lesson`): lo que el equipo decide queda como criterio de la empresa:
   - descartar un hallazgo → *excepción* (para ese contrato o para toda la compañía);
   - aplicar o marcar corregido → *corrección confirmada*;
   - cambiar a mano una línea calculada → *ajuste manual* (siempre por aprobar, para que alguien escriba el porqué);
   - calificar como "no útil" una respuesta de la IA con la corrección → *criterio de la empresa*.

   Los aprendizajes aprobados viajan en cada análisis y consulta de IA. Una excepción aprobada marca el hallazgo con su antecedente en las revisiones siguientes y, si se activa "Descartar automáticamente", lo crea ya descartado con la justificación. Las decisiones del jefe de nómina se aprueban solas (configurable); las del empleado de nómina quedan por aprobar.
7. **Bloqueo opcional**: no deja generar el archivo plano ni causar la planilla si quedan errores abiertos.

## Cómo se mantiene actualizada la norma

| Capa | Dónde | Quién la actualiza | ¿Requiere desarrollo? |
|---|---|---|---|
| Base normativa (`hr.pila.norm`) | Autoliquidación › Revisión PILA › Base normativa | Od.One (en cada versión del módulo) y el cliente (sus propias normas) | No |
| Parámetros con vigencia (`hr.pila.parameter`): topes, tarifas, tablas ARL y FSP, jornada | Parámetros normativos | Igual; cada cambio es una fila nueva con "vigente desde" | No |
| Reglas (`hr.pila.review.rule`): activa, severidad, tolerancia y normas que la sustentan | Reglas de revisión | Cliente / consultor | No |
| Criterios de la empresa (`hr.pila.review.lesson`) | Aprendizajes del asistente | Equipo de nómina, al trabajar | No |
| Lógica de cálculo nueva (p. ej. un tipo de cotizante nuevo o un cambio de fórmula) | `lib/pila_rules.py` / `hr_payroll_co` | Od.One | Sí (la norma queda marcada "Requiere desarrollo") |

- **Actualizar normativa con IA**: se carga el PDF o el texto de la norma. La IA propone el registro de la norma, qué normas deroga o modifica, qué parámetros cambian (con fecha) y a qué reglas se vincula. Nada se aplica sin aprobación.
- **Ninguna sugerencia sin norma**: una regla sin normas vigentes en el periodo no se ejecuta. Un hallazgo de IA que cite una norma inexistente o no vigente (o ninguna) se degrada a "informativo", queda marcado "Sin sustento" y no se puede aplicar.
- **Vigencia por periodo**: al revisar octubre de 2025 se aplican la norma y los parámetros vigentes en octubre de 2025, aunque después hayan cambiado.
- Las normas de Od.One se cargan con `noupdate="0"`, así que una actualización del módulo las refresca. La severidad, la tolerancia y la activación de las reglas no están en el XML, de modo que la configuración del cliente se conserva.

## Proveedor de IA y privacidad

- Ajustes › Políticas de nómina › bloque "Revisión PILA con IA". Si la clave propia está vacía se usa la del módulo de IA de Odoo (`ai.anthropic_key`, `ai.openai_key` o `ai.google_key`).
- Modelos por defecto: `claude-sonnet-5-5`, `gpt-4.1`, `gemini-2.5-pro`. Con Claude se activa el reintento automático en otro modelo si el clasificador de seguridad declina (`fallbacks: "default"`).
- Con "Anonimizar empleados" (por defecto) los nombres, documentos y nombres de contrato se reemplazan por `EMP-<contrato>` en todo lo que se envía, incluidos los textos de los hallazgos de reglas y los aprendizajes; al mostrar la respuesta se vuelven a poner los nombres. El jefe de nómina puede ver en modo desarrollador la última solicitud enviada.

## Pruebas

```
python3 tests/test_pila_rules.py          # librería pura, sin Odoo (10 pruebas)
odoo-bin ... --test-tags /hr_payroll_co_pila_review   # integradas (12 pruebas, IA simulada)
```

Las pruebas integradas crean las líneas de planilla por ORM: `compute_pila` de `hr_payroll_co` usa un cursor aparte y no ve los datos de una transacción de prueba.
