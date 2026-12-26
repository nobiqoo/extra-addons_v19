# Hojas: visibilidad, bloqueo y presentación

## Ocultar una hoja o elegir sus lectores

Como propietario del tablero o administrador BI:

1. Abra el tablero y pulse **Administrar hojas**.
2. Seleccione la hoja que quiere configurar.
3. En **Quién puede verla**, elija:
   - **Todos los lectores del tablero**: disponible para quienes ya tienen acceso al informe.
   - **Solo usuarios seleccionados**: busque y agregue los usuarios permitidos.
   - **Oculta en la visualización y presentación**: se conserva para trabajar en el diseñador.
4. Pulse **Guardar configuración**.

La audiencia no concede por sí sola acceso al tablero: el usuario debe tener el
permiso Usuario de OdOne BI y acceso al informe. El propietario y los administradores
BI pueden gestionar todas las hojas. Una hoja oculta se excluye de la visualización
y de la presentación, incluso para ellos, y aparece con un ojo tachado en el diseñador.
Las hojas personales muestran un icono de usuarios.

El servidor comprueba el acceso a la hoja y sus visuales. Un lector sin permiso
no puede abrirlos mediante un identificador, buscar sus opciones de filtros ni
abrir sus detalles. Un botón hacia una hoja no disponible se desactiva. Si el usuario
no tiene ninguna hoja visible, se muestra un estado vacío. Los permisos generales
de los modelos de Odoo y los filtros fijos del tablero siguen aplicándose.

## Proteger el diseño

En **Administrar hojas**, active **Bloquear diseño de la hoja** y guarde.

El bloqueo impide cambiar el nombre y los estilos de la hoja, mover, agregar,
editar o eliminar sus visuales y borrar la hoja. Se aplica también a las llamadas
del servidor y a propuestas del asistente IA sobre esa hoja. El asistente puede
proponer una hoja nueva.

Los datos siguen actualizándose. Los filtros y la consulta continúan funcionando.
El bloqueo protege el diseño. El acceso para ver la hoja depende de su audiencia.

Para editar, el propietario o un administrador BI desmarca el bloqueo y guarda.
Las demás hojas permanecen editables. Al duplicar una hoja, la copia queda
desbloqueada. Al duplicar el tablero completo, se conservan los bloqueos y audiencias.
Los lectores de un informe restringido no pueden duplicarlo ni copiar sus hojas.

## Presentar en una reunión

1. Pulse **Presentación** desde el tablero o el diseñador.
2. El informe ocupa la pantalla y se ocultan las herramientas de edición y los
   menús. Si el navegador no permite pantalla completa, se utiliza la vista ampliada.
3. Cambie de hoja con las flechas inferiores, el selector o las teclas **← / →**.
   **Inicio / Fin** llevan a la primera o última hoja. También puede usar AvPág,
   RePág o la barra espaciadora.
4. Pulse **Reproducir** para avanzar automáticamente cada 10, 15, 30, 60 o 120
   segundos. **Pausar** detiene el avance. La secuencia vuelve al inicio al terminar.
5. Salga con **Esc** o **Salir de presentación**.

La presentación utiliza las hojas visibles para el usuario conectado y excluye
las ocultas. Los filtros de los gráficos se pueden utilizar durante la reunión;
los enlaces para abrir registros se desactivan para permanecer en el informe.
Las cifras conservan los permisos y filtros fijos del lector y se consultan al
cambiar de hoja, además de la actualización automática configurada en el tablero.

Al salir se recuperan la hoja, el modo diseñador, el zoom y los filtros que estaban
seleccionados al entrar. El avance automático se detiene al salir o cerrar el informe.
