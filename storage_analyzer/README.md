# Storage Analyzer - Módulo Odoo 19

Módulo para analizar y monitorear el consumo de almacenamiento (base de datos y filestore) en instancias Odoo.

## Características

- **Análisis de base de datos**: tamaño total de PostgreSQL y top 20 de tablas (datos, índices, TOAST).
- **Análisis de filestore**: espacio ocupado por los archivos del filestore.
- **Adjuntos por tipo de almacenamiento**: separa el espacio en filestore, base de datos y almacenamientos externos de `fs_attachment` (p. ej. OneDrive/Drive/S3 con `fs_attachment_baseline`), con una línea por almacenamiento en cada análisis.
- **Adjuntos**: top 20 de archivos individuales por tipo de almacenamiento y top 20 de modelo/tipo de archivo (con su reparto filestore/externo/BD).
- **Histórico de crecimiento**: cada análisis registra crecimiento diario (MB/día y %) y fecha estimada de llenado frente al análisis anterior, además del crecimiento diario de BD, filestore y almacenamiento externo por separado.
- **Dashboard**: Spreadsheet Dashboard (`spreadsheet_dashboard`) alimentado por el análisis más reciente y la serie histórica.
- **Alertas**: mensaje en el chatter y correo por umbral (advertencia/crítico).
- **Análisis automático**: cron diario, que respeta el ajuste "Análisis Automático Diario".

## Instalación

1. Copiar el módulo a una carpeta del `addons_path`.
2. Actualizar la lista de aplicaciones e instalar "Storage Analyzer".
   Depende de `base`, `web`, `mail` y `spreadsheet_dashboard`.

## Configuración

En **Ajustes > Storage Analyzer**:

- **Límite de Almacenamiento (GB)**: capacidad contratada (se guarda en MB en `storage_analyzer.storage_limit_mb`).
- **Umbral de Advertencia (%)** (70) y **Umbral Crítico (%)** (85).
- **Análisis Automático Diario**: activa/desactiva el cron.
- **Enviar correo de alerta** y **Destinatarios de alertas**.
- **Días de detalle completo** (30): ver política de purga.

## Estructura

```
storage_analyzer/
├── models/
│   ├── storage_analysis.py                  # Cabecera, ejecución, crecimiento y purga
│   ├── storage_analysis_table.py            # Detalle por tabla
│   ├── storage_analysis_attachment.py       # Top archivos individuales
│   ├── storage_analysis_model_filetype.py   # Adjuntos por modelo y tipo
│   ├── storage_analysis_storage.py          # Adjuntos por almacenamiento
│   └── res_config_settings.py               # Ajustes
├── security/                                # Grupos, ACL y reglas
├── data/                                    # Secuencia, cron, dashboard
├── views/                                   # Vistas XML, menús y reporte QWeb
└── migrations/                              # Scripts de migración
```

## Modelos

- `storage.analysis`: cabecera de cada análisis (tamaños, adjuntos, crecimiento, `is_latest`, `has_detail`).
  Las cabeceras nunca se borran: son la serie histórica.
- `storage.analysis.table`: top 20 tablas del análisis, con `rank` (1..N por tamaño).
- `storage.analysis.model.filetype`: top 20 modelo/tipo de adjuntos, con `rank` y el reparto `filestore_size` / `external_size` / `db_size`.
- `storage.analysis.attachment`: top 20 archivos individuales de cada tipo de almacenamiento.
- `storage.analysis.storage`: una línea por almacenamiento (BD, filestore y cada `fs.storage`) con adjuntos, archivos físicos y espacio. No se purga: es la serie histórica por almacenamiento.

### Cómo se clasifica un adjunto

| Tipo | Criterio | ¿Cuenta para el límite? |
|---|---|---|
| Base de datos | `db_datas` con contenido | Sí (es parte del tamaño de la BD) |
| Filestore | `store_fname` sin prefijo, o con prefijo de un `fs.storage` con protocolo `odoofs` (subcarpeta del filestore) | Sí |
| Externo | `store_fname = '<código>://…'` de cualquier otro `fs.storage` | No |

- El espacio por almacenamiento cuenta una sola vez cada archivo físico (varios adjuntos pueden compartir archivo por checksum o por "Reutilizar archivo remoto"); el tamaño lógico suma cada adjunto.
- El desglose por modelo suma cada adjunto (atribuye el espacio al modelo que lo genera).
- `total_size` sigue siendo el espacio local (BD + filestore físico) y es el que se compara con el límite contratado. `grand_total_size` le suma el externo.
- **Filestore sin referencia** = filestore físico − archivos que referencian los adjuntos: archivos que ningún adjunto usa (p. ej. recién exportados). Los borra el autovacuum diario de Odoo; si no baja, hay que revisarlo.
- No requiere `fs_attachment`: sin él todo el filestore se reporta como local.

`is_latest` marca solo el análisis `done` más reciente.

## Política de purga

Se ejecuta al final de cada análisis (`_purge_detail_lines`). Solo afecta a las líneas de detalle:

- **Archivos individuales**: solo se conservan los del último análisis.
- **Tablas y adjuntos por modelo**: un solo detalle por día (el más reciente); completos para los últimos N días (`retention_days`, 30 por defecto); para los más antiguos se conserva solo el último análisis de cada mes calendario (y siempre el más reciente). Los análisis purgados quedan con `has_detail = False`.
- Si `retention_days` es 0 o menor no se purgan tablas ni adjuntos por modelo (los archivos individuales sí).

## Migración a 19.0.1.1.0

Elimina el modelo `storage.analysis.trend`: sus filas sin análisis `done` del mismo día pasan a cabeceras de `storage.analysis` (sin detalle), se calculan crecimiento, `is_latest`, `has_detail` y `rank`, se eliminan columnas y mensajes de tracking obsoletos y se aplica la purga. No corre en instalaciones nuevas.

## Migración a 19.0.1.2.0

Agrega el desglose por almacenamiento. Los análisis anteriores quedan con `has_storage_breakdown = False`: su "Adjuntos en Filestore" incluía también lo externo (y contaba varias veces los archivos compartidos), no se puede reconstruir y sus KPIs de externo/sin referencia quedan en 0. Se recalcula el crecimiento diario de BD y filestore de todo el histórico.

## Uso

1. Menú **Storage Analyzer**: abrir el dashboard, el listado de análisis o el detalle por tabla/adjunto.
2. Crear un análisis manual y pulsar "Ejecutar", o esperar al cron diario.

## Licencia

LGPL-3. Desarrollado por OdOne S.A.S.
