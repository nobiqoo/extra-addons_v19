# HSEQ Colombia (SG-SST, Calidad ISO 9001 y Ambiental ISO 14001) – 19.0.4.0.0

Autor: **Od.One S.A.S.** · Licencia LGPL-3 · Odoo 19

Un solo módulo instalable con toda la solución HSEQ de Od.One:

* **SST:** operación de SST y localización colombiana del SG-SST (Decreto 1072 de 2015, Res. 0312 de 2019, GTC 45,
  AT/EL y FURAT, evaluaciones médicas, comités, contratistas, PESV, SGA, higiene industrial).
* **Calidad ISO 9001:2015:** aplicación *Calidad ISO 9001* con contexto (DOFA/PESTEL), partes interesadas, mapa de
  procesos, riesgos y oportunidades, listado maestro de documentos, metrología, liberación y producto no conforme,
  PQRS y satisfacción, evaluación de proveedores, revisión de requisitos en ventas, diseño y desarrollo, propiedad
  del cliente, matriz de comunicaciones, autoevaluación 4.1–10.3, auditorías internas y revisión por la dirección.
* **Ambiental ISO 14001:2015:** aplicación *Ambiental ISO 14001* con aspectos e impactos (ciclo de vida y
  significancia), matriz legal ambiental y evaluación del cumplimiento, residuos y RESPEL (categoría de generador,
  gestores con licencia, certificados, alerta de 12 meses), consumos, monitoreos, emergencias ambientales,
  autoevaluación 4.1–10.3, auditorías y revisión por la dirección.
* **Motor transversal HSEQ:** acciones, auditorías, revisión por la dirección, riesgos, gestión del cambio,
  políticas y objetivos con el selector *Sistema de gestión* (SST, Calidad, Ambiental, Integrado).
* **Bloqueo de facturas y pagos a contratistas** sin aportes a seguridad social verificados.
* **API de la app SST Móvil** (Android e iOS).
* **Manual de usuario:** se publica en Knowledge si la base lo tiene (Odoo Enterprise); si no, los menús
  *Manuales* abren los PDF incluidos (manual completo, Calidad y Ambiental).

## Instalación
1. Copie la carpeta `hseq_colombia` en la ruta de addons.
2. Actualice la lista de aplicaciones e instale **HSEQ Colombia (SG-SST, Calidad ISO 9001 y Ambiental ISO 14001)**. Odoo instala
   también Empleados, Ausencias, Contabilidad/Facturación, Compras, Inventario, Ventas y Encuestas.
3. Siga la configuración inicial del manual (capítulo 2 para SST, 34 para Calidad y 46 para Ambiental).

## Bases con la versión anterior (3.x)
Actualice `hseq_colombia` normalmente. El script de migración integra los complementos
`hseq_colombia_account` y `hseq_colombia_knowledge` (ya no existen como módulos aparte): los marca como
desinstalados y conserva los artículos del manual en Knowledge. Retire sus carpetas de la ruta de addons.

## Estructura
| Carpeta | Contenido |
|---|---|
| `models/base`, `views/base`, `data/base`, `security/base`, `report/base` | Operación de SST |
| `models/co`, `views/co`, `data/co`, `security/co`, `report/co` | Localización colombiana del SG-SST |
| `models/mobile`, `views/mobile`, `controllers/main.py` | API de la app móvil |
| `models/account` | Bloqueo de facturas y pagos a contratistas |
| `models/knowledge`, `views/knowledge`, `static/manual` | Manual (Knowledge o PDF) |
| `models/qms`, `views/qms`, `data/qms`, `security/qms`, `report/qms`, `controllers/qms.py` | Sistema de Gestión de Calidad ISO 9001 |
| `models/ems`, `views/ems`, `data/ems`, `security/ems`, `report/ems` | Sistema de Gestión Ambiental ISO 14001 |
| `static/src` | Tablero resumen y tableros de indicadores (OWL) |
| `tests` | 80 pruebas |
