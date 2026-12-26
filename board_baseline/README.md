# Board Baseline

Carpeta contenedora de dos módulos independientes de tableros para Odoo 19:

```text
board_baseline/
├── odone_bi_dashboard/
│   └── __manifest__.py
└── odone_bi_dashboard_ai/
    └── __manifest__.py
```

Cada módulo conserva su código, datos, vistas, seguridad y recursos. La carpeta
principal agrupa los módulos y no tiene un manifiesto propio.

| Módulo | Qué instala | Dependencia personalizada |
| --- | --- | --- |
| `odone_bi_dashboard` | Tableros, diseñador visual, gráficos y fuentes de datos | Ninguna |
| `odone_bi_dashboard_ai` | Asistente IA para crear y editar tableros | `odone_bi_dashboard` |

Puedes instalar los tableros y añadir el asistente cuando lo necesites. Odoo
instala automáticamente las dependencias de cada módulo. El asistente requiere
además la aplicación nativa `ai` de Odoo 19 Enterprise.

Los presupuestos comerciales, metas y recaudo hacen parte de `sale_baseline`,
en la raíz del repositorio.

## Configuración de Odoo

Agregar esta carpeta contenedora al `addons_path`, junto a las rutas habituales:

```ini
addons_path = /ruta/odoo/addons,/ruta/enterprise,/ruta/addons_personalizados,/ruta/addons_personalizados/board_baseline
```

Odoo busca módulos directamente dentro de cada ruta de addons. La ruta que
termina en `board_baseline` permite encontrar los dos módulos de tableros; la
ruta del repositorio permite encontrar `sale_baseline` y los demás módulos.

Reiniciar Odoo, actualizar la lista de aplicaciones e instalar los módulos que
se necesiten por su nombre técnico. Para localizar el asistente, quitar el filtro
predeterminado **Aplicaciones**, ya que es un complemento del diseñador.

## Documentación

- [Tableros y diseñador](odone_bi_dashboard/README.md)
- [Asistente IA](odone_bi_dashboard_ai/README.md)
- [Presupuestos comerciales (sale_baseline)](../sale_baseline)
