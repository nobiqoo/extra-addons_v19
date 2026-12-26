# Estados financieros y notas NIIF con IA (`odone_eeff_notas`)

Genera el juego de estados financieros NIIF y sus notas, con hasta tres períodos comparativos. Todo se configura como datos por compañía: clasificaciones, homologación, líneas, fórmulas, notas y validaciones. No hay estados ni notas en el código.

- **Estados**: situación financiera (ESF), resultado integral (ERI), cambios en el patrimonio (ECP) y flujos de efectivo por el método indirecto (EFE).
- **Fuente de saldos**: la contabilidad de Odoo o un balance de prueba cargado en Excel por período.
- **Notas**: tabla de detalle, comparativos, variaciones, texto base con variables y política contable. Se redactan con IA (Claude, OpenAI, Gemini o la app de IA de Odoo), y los textos editados a mano quedan bloqueados.
- **Validaciones**: cuadre configurable, cuentas sin homologar, fórmulas sin resolver, clasificaciones con varias notas y período sin bloqueo contable.
- **Salida**: PDF (QWeb) y Excel (una hoja por estado, Notas, Balance homologado y Validaciones). Al aprobar, ambos archivos se adjuntan al juego.
- **Flujo**: Borrador → Calculado → Aprobado. No se aprueba si hay errores, y un juego aprobado no se recalcula.

Dependencias: `account` y `mail`. Python: `openpyxl`, `xlsxwriter` y `requests`, todas incluidas en Odoo 19.

## Configuración

1. **Contabilidad › Informes › Estados financieros NIIF › Formatos de EEFF**: cree el formato de la compañía (marco técnico, unidad de presentación, firmas, diarios excluidos por defecto).
2. **Importar homologación**: suba el Excel. La plantilla se descarga desde el mismo asistente (`static/xlsx/plantilla_homologacion_eeff.xlsx`, con el PUC colombiano y las notas 3 a 19).
   - Hoja `homo` (obligatoria): Código, Nombre, Rubro, Clasificación, Nota, Detalle y Orden.
   - Hoja `Notas` (opcional): Número, Título, Tipo, Texto base, Política e Instrucciones IA.
   - Con **Crear estados estándar** se generan ESF, ERI, ECP, EFE, las tres validaciones de cuadre y las notas narrativas (entidad, bases, hechos posteriores y aprobación).
3. **Ajustes › Contabilidad › Estados financieros con IA**: proveedor, API key (se guarda como parámetro del sistema y se muestra enmascarada), modelo y máximo de tokens por nota. La opción *App de IA de Odoo* usa las llaves de esa app (enterprise).

En Odoo 19 con `l10n_co`, la cuenta de ganancias no asignadas es la **999999**. Debe homologarse a resultados acumulados; la plantilla ya la incluye.

## Reglas de cálculo

| Regla | Comportamiento |
|---|---|
| Homologación | Cada cuenta toma la fila del prefijo más largo que coincida (`11050501` → `110505` antes que `1105`). |
| Saldo natural | (débito − crédito) × signo de la sección: +1 para activo, gasto y costo; −1 para pasivo, patrimonio e ingreso. |
| Línea por clasificaciones | Suma de saldos naturales × signo de la línea. |
| Línea por prefijos | Suma de débito − crédito × signo, con exclusiones (`1105, 1110, -111099`). |
| Línea de resultado | −(suma de las cuentas de ingreso, gasto y costo). |
| Fórmulas | Códigos de línea, `+ − × ÷ ( )`, `abs`, `min`, `max` y `round`. El sufijo `_prev` toma el período anterior. Se evalúan con `safe_eval` en cuanto todos sus códigos tienen valor, sin importar el orden de los estados. |
| Fuente Odoo | Solo asientos publicados de la compañía. Las cuentas de balance se acumulan hasta el corte y las de resultado desde la fecha inicial. El resultado de años anteriores no cerrados se suma a la cuenta de ganancias no asignadas. Se pueden excluir diarios, como el de cierre. |
| Fuente Excel | Columna Saldo final / Balance amount (o Débito − Crédito). Con *Solo cuentas de detalle* se descartan las cuentas mayores que son prefijo de otras. |
| ECP | Una columna por línea con rol. Filas: saldo inicial, traslado del resultado anterior, resultado del período, otros movimientos (por diferencia) y saldo final. |
| ECP y EFE | No muestran el período más antiguo, porque no tiene uno anterior. |
| Presentación | Sin decimales, en pesos, miles o millones; punto como separador de miles; negativos entre paréntesis; cero como "-". En miles o millones, con *Redondear cada línea*, los totales suman lo presentado. Los cuadres siempre se validan al peso. |

### Variables del texto base

`{empresa}`, `{nit}`, `{marco}`, `{fecha_corte}`, `{periodo_actual}`, `{periodo_anterior}`, `{total_actual}`, `{total_anterior}`, `{variacion}`, `{variacion_pct}`.

## IA

- **Qué se envía**: el nombre, el NIT y la ciudad de la compañía, el marco, el corte, la tabla de la nota con sus variaciones, los rubros donde se referencia, el texto base, la política y las instrucciones. Nunca terceros ni movimientos. El botón **Ver prompt** muestra exactamente lo que se envía.
- **Respuesta**: HTML simple, sin repetir la tabla y con `[COMPLETAR]` donde falte información. Se quitan los bloques de código y se sanitiza.
- **Límites**: 120 segundos por nota. Si un proveedor falla, no se modifica ninguna nota del lote.
- **Bloqueo**: un texto editado a mano queda bloqueado y no cambia al recalcular ni al redactar con IA.
- **Recálculo**: conserva los textos de IA. Si cambian las cifras de la nota, se marcan como desactualizados.
- **Registro**: el chatter anota cuántas notas se redactaron, con el proveedor, el modelo y los tokens.

## Seguridad

| Grupo | Formatos | Juegos de EEFF |
|---|---|---|
| Contabilidad / solo lectura | Lectura | Lectura |
| Contabilidad / contador | Lectura | Calcular, cargar balances, redactar notas, exportar |
| Contabilidad / administrador | Todo, incluido importar la homologación | Todo, incluido aprobar y volver a borrador |

Formatos y juegos tienen reglas multicompañía.

## Trazabilidad

- En el juego, cada línea abre las cuentas que la componen, y desde una cuenta se abren sus apuntes contables (fuente Odoo).
- La pestaña **Balance homologado** muestra cada cuenta con su prefijo, clasificación, nota y saldos.
