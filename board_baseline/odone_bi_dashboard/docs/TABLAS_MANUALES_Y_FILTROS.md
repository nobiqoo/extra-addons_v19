# Metas manuales y filtros fijos por usuario

## Registrar metas sin crear campos de Odoo

1. Abra un tablero propio y pulse **Datos manuales**.
2. Pulse **Nueva tabla de metas**. Se preparan Asesor, Mes y Meta.
3. Seleccione cada asesor, indique la fecha del período y escriba su meta.
   Para una meta mensual, registre el primer día del mes y seleccione ese mes
   completo en las fechas del tablero.
4. En **Editar columnas** puede agregar Texto, Número decimal, Número entero,
   Fecha, Sí / No, Usuario / asesor y Cliente.
5. Pulse **Guardar tabla**. La fuente queda disponible en el diseñador para
   gráficos, KPI, filtros y tablas.

Las columnas se guardan como propiedades JSON del tablero; no se crean campos en
Ventas, Clientes o Facturación. Se permiten 20 columnas y 2.000 filas por tabla;
el editor muestra 25 filas por página. Los nombres visibles se pueden cambiar;
los códigos se mantienen para las fórmulas. Una columna usada por un visual,
cálculo o filtro fijo no se puede quitar sin ajustar primero esas dependencias.

La **Columna para el período** enlaza la fecha de la tabla con Desde / Hasta del
informe. No prorratea una meta mensual entre días o semanas: utiliza las filas
cuya fecha cae dentro del período elegido.

## Calcular el cumplimiento

En la fuente de ventas, cree una **Medida calculada**, por ejemplo:

```text
DIVIDE(SUM([amount_total]), REFSUM("metas", "meta"), 0) * 100
```

La suma de metas respeta el período, los filtros relacionados y los filtros fijos
del lector. Para un gráfico por asesor puede hacer el cruce explícito:

```text
REFSUM("metas", "meta", "asesor", SELECTEDVALUE([user_id]))
```

En facturas el asesor suele ser `[invoice_user_id]`; seleccione el campo real de
la fuente. Se pueden añadir más pares de columna y valor para otros cruces.
`REFVALUE` usa los mismos argumentos y devuelve un único valor; avisa si encuentra
varias filas. `REFSUM` suma las coincidencias. Se usan en medidas, desde el tablero.

El asistente IA conoce las tablas y columnas, sin recibir sus filas, y puede
proponer medidas con estas funciones.

## Limitar lo que ve cada vendedor

1. Como propietario o administrador BI, abra **Filtros fijos**.
2. Active **Aplicar filtros fijos a los lectores**.
3. Pulse **Asignar por asesor automáticamente**. Se propone una regla para cada
   fuente utilizada que tenga un campo de usuario, incluido Asesor en metas.
4. Revise fuente y campo. **Usuario conectado** muestra a cada lector sus propios
   registros. Deje **Aplicar a** vacío para todos los lectores, o seleccione un
   usuario para una regla personal. **Valor fijo** permite asignar otro asesor,
   una zona, un equipo u otro valor del campo seleccionado.
5. Active **Publicar el tablero para los usuarios BI** para compartirlo y pulse
   **Guardar filtros**. El vendedor necesita el permiso Usuario de OdOne BI y
   acceso de lectura a los modelos del informe.

El propietario y los administradores BI ven todo lo permitido por Odoo. Los demás
lectores ven **Vista limitada a tus datos**. Los filtros se aplican en el servidor
y se conservan al actualizar, cambiar fechas, seleccionar gráficos, buscar opciones
y abrir detalles. Los filtros interactivos solo pueden reducir el resultado.

Con la restricción activa, una fuente sin regla aplicable devuelve cero registros.
Revise el aviso de fuentes sin regla general. Varias reglas se combinan con Y;
las reglas personales reemplazan las generales para el mismo usuario y fuente.
Las fuentes se configuran por separado: ventas, facturas, clientes y metas pueden
tener campos de asesor diferentes.

Las filas manuales también tienen reglas para lectura directa y exportación. Solo
el propietario o un administrador BI puede editarlas. Los permisos y compañías
nativos siguen aplicándose. Esto no cambia los permisos generales del usuario en
los demás módulos de Odoo.

Al duplicar un tablero, un editor obtiene tablas manuales independientes y se
conservan sus visuales y reglas. Un lector de un tablero restringido no puede
duplicarlo para quitar los filtros. Las revisiones evitan sobrescribir cambios
simultáneos: si alguien cambió la tabla, hay que volver a abrirla antes de guardar.
