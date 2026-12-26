# -*- coding: utf-8 -*-
"""Reconstruye ``hr_contract`` cuando el upgrade de Odoo lo convirtió en ``hr.version``.

Viniendo de la 17.0 por la plataforma de upgrade (sin el código de ``hr_payroll_co``),
el script estándar de ``hr`` (saas~18.4) toma la tabla ``hr_contract`` como si fuera
el contrato estándar: crea una ``hr.version`` por contrato con el mismo id, le pasa
las columnas (``date_start`` -> ``contract_date_start``...), reapunta todas las
llaves foráneas (nóminas, novedades, préstamos, planillas...) a ``hr_version`` y
borra ``hr_contract``. En el camino se pierden ``state``, ``notes`` y ``kanban_state``.

``hr_payroll_co`` de la 19.0 conserva su propio ``hr.contract``, así que aquí se
vuelve a crear la tabla con los mismos ids. Al cargar el módulo, el ORM agrega las
columnas que falten y cambia las llaves foráneas de ``hr_version`` a ``hr_contract``
(los ids coinciden, así que no queda ninguna referencia rota).

Fuente de los datos, en orden:

1. ``hr_contract_mig19_backup``: copia completa de ``hr_contract`` que se saca en la
   17.0 *antes* del upgrade (y antes de correr las fechas para evitar choques de
   ``date_version``). Es la única que conserva el estado y las notas.
2. Si no existe, ``hr_version`` (filas con ``contract_date_start``): el estado se
   deduce de la fecha final y se avisa en el log, porque es una aproximación.

Las ``hr.version`` creadas por el upgrade se dejan: el estándar de la 19 exige una
versión por empleado. El chatter de los contratos, que el upgrade movió a
``hr.version``, vuelve a ``hr.contract``.

No hace nada si ``hr_contract`` ya existe (bases que vienen de la 18.0, o una
segunda pasada).
"""
import logging

_logger = logging.getLogger(__name__)

BACKUP_TABLE = 'hr_contract_mig19_backup'


def _table_exists(cr, table):
    cr.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = %s", (table,))
    return bool(cr.fetchone())


def _columns(cr, table):
    cr.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s",
               (table,))
    return {row[0] for row in cr.fetchall()}


def _rebuild_from_backup(cr):
    cr.execute(f'CREATE TABLE hr_contract AS SELECT * FROM "{BACKUP_TABLE}"')
    _logger.info("hr_payroll_co: hr_contract reconstruida desde %s", BACKUP_TABLE)


def _rebuild_from_versions(cr):
    version_cols = _columns(cr, 'hr_version')
    skip = {'id', 'contract_date_start', 'contract_date_end', 'date_version', 'contract_template_id'}
    copy_cols = sorted(version_cols - skip)
    cols_sql = ', '.join(f'"{c}"' for c in copy_cols)
    cr.execute(f"""
        CREATE TABLE hr_contract AS
        SELECT id, {cols_sql},
               contract_date_start AS date_start,
               contract_date_end AS date_end,
               CASE WHEN contract_date_end IS NOT NULL AND contract_date_end < CURRENT_DATE
                    THEN 'close' ELSE 'open' END AS state,
               'normal'::varchar AS kanban_state
          FROM hr_version
         WHERE contract_date_start IS NOT NULL
    """)
    _logger.warning(
        "hr_payroll_co: no existe %s; hr_contract se reconstruyó desde hr_version y el estado "
        "se dedujo de la fecha final (open/close). Revisar los contratos y las notas, que se perdieron.",
        BACKUP_TABLE)


def migrate(cr, version):
    if not version or _table_exists(cr, 'hr_contract'):
        return
    if not _table_exists(cr, 'hr_version') or 'contract_date_start' not in _columns(cr, 'hr_version'):
        return

    if _table_exists(cr, BACKUP_TABLE):
        _rebuild_from_backup(cr)
    else:
        _rebuild_from_versions(cr)

    cr.execute("ALTER TABLE hr_contract ADD PRIMARY KEY (id)")
    cr.execute("CREATE SEQUENCE IF NOT EXISTS hr_contract_id_seq OWNED BY hr_contract.id")
    cr.execute("ALTER TABLE hr_contract ALTER COLUMN id SET DEFAULT nextval('hr_contract_id_seq')")
    cr.execute("SELECT setval('hr_contract_id_seq', GREATEST((SELECT COALESCE(MAX(id), 0) FROM hr_contract), 1))")

    # Chatter, actividades, seguidores y adjuntos de los contratos: el upgrade los pasó a hr.version
    for table, model_col, id_col in (
        ('mail_message', 'model', 'res_id'),
        ('mail_followers', 'res_model', 'res_id'),
        ('mail_activity', 'res_model', 'res_id'),
        ('ir_attachment', 'res_model', 'res_id'),
    ):
        if _table_exists(cr, table):
            cr.execute(f"""
                UPDATE {table} SET {model_col} = 'hr.contract'
                 WHERE {model_col} = 'hr.version' AND {id_col} IN (SELECT id FROM hr_contract)
            """)

    if _table_exists(cr, 'mail_activity'):
        cr.execute("""
            UPDATE mail_activity SET res_model_id = (SELECT id FROM ir_model WHERE model = 'hr.contract')
             WHERE res_model = 'hr.contract' AND EXISTS (SELECT 1 FROM ir_model WHERE model = 'hr.contract')
        """)

    cr.execute("SELECT count(*), count(*) FILTER (WHERE state = 'open') FROM hr_contract")
    total, open_count = cr.fetchone()
    _logger.info("hr_payroll_co: %s contratos reconstruidos (%s abiertos)", total, open_count)
