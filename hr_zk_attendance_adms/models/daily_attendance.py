# -*- coding: utf-8 -*-
from odoo import fields, models, tools

class DailyAttendance(models.Model):
    _name = 'daily.attendance'
    _description = 'Daily Attendance Report'
    _auto = False
    _order = 'punching_day desc'

    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        readonly=True
    )

    device_id_num = fields.Char(
        string='Biometric ID',
        related='employee_id.device_id_num',
        readonly=True,
    )

    punching_day = fields.Date(
        string='Fecha',
        readonly=True
    )

    check_in = fields.Datetime(
        string='Hora de Entrada',
        readonly=True
    )

    check_out = fields.Datetime(
        string='Hora de Salida',
        readonly=True
    )

    address_id = fields.Many2one(
        'res.partner',
        string='Lugar de Trabajo',
        readonly=True
    )

    is_danger = fields.Boolean(
        string='Requiere Revisión',
        readonly=True
    )

    punch_count = fields.Integer(
        string='Punch Count',
        readonly=True
    )

    ignored_count = fields.Integer(
        string='Ignored Count',
        readonly=True
    )

    ignored_punches = fields.Text(
        string='Ignored Punches',
        readonly=True
    )

    def init(self):
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_zk_att_emp_punch 
            ON zk_machine_attendance (employee_id, punching_time);
        """)
        tools.drop_view_if_exists(self.env.cr, 'daily_attendance')
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW daily_attendance AS (
                /*
                 * OPERATIONAL-DAY GROUPING (04:00 AM Cutoff - Two-Shift Safe)
                 *
                 * Consolidates all punches belonging to the same operational shift day
                 * (local timestamp minus 4 hours). Supports long daytime shifts (> 9.5h)
                 * as well as afternoon/evening shifts that close shortly after midnight
                 * (up to 03:59 AM), while cleanly separating consecutive workdays.
                 * Scoped to the last 90 days for optimal DB performance.
                 */
                WITH base_punches AS (
                    SELECT
                        z.id,
                        z.employee_id,
                        z.punching_time,
                        z.address_id,
                        COALESCE(p.tz, 'America/Bogota') AS company_tz,
                        DATE((z.punching_time AT TIME ZONE 'UTC' AT TIME ZONE COALESCE(p.tz, 'America/Bogota')) - INTERVAL '4 hours') AS shift_day
                    FROM zk_machine_attendance z
                    JOIN hr_employee emp ON z.employee_id = emp.id
                    JOIN res_company comp ON emp.company_id = comp.id
                    LEFT JOIN res_partner p ON comp.partner_id = p.id
                    WHERE z.punching_time >= (CURRENT_DATE - INTERVAL '90 days')
                ),
                session_stats AS (
                    SELECT
                        MIN(id) AS id,
                        employee_id,
                        shift_day,
                        MIN(company_tz) AS company_tz,
                        MIN(punching_time) AS session_start,
                        MAX(punching_time) AS session_end,
                        MAX(address_id) AS address_id,
                        COUNT(*) AS punch_count
                    FROM base_punches
                    GROUP BY employee_id, shift_day
                )
                SELECT
                    ss.id AS id,
                    ss.employee_id AS employee_id,
                    ss.shift_day AS punching_day,
                    ss.session_start AS check_in,
                    ss.session_end AS check_out,
                    ss.address_id AS address_id,
                    (ss.punch_count = 1 OR EXTRACT(EPOCH FROM (ss.session_end - ss.session_start)) < 30) AS is_danger,
                    ss.punch_count AS punch_count,
                    GREATEST(0, ss.punch_count - (CASE WHEN EXTRACT(EPOCH FROM (ss.session_end - ss.session_start)) < 30 THEN 1 ELSE 2 END)) AS ignored_count,
                    (
                        SELECT STRING_AGG(
                            TO_CHAR(bp2.punching_time AT TIME ZONE 'UTC' AT TIME ZONE bp2.company_tz, 'HH24:MI:SS'),
                            ', ' ORDER BY bp2.punching_time
                        )
                        FROM base_punches bp2
                        WHERE bp2.employee_id = ss.employee_id
                          AND bp2.shift_day = ss.shift_day
                          AND bp2.punching_time > ss.session_start
                          AND bp2.punching_time < ss.session_end
                    ) AS ignored_punches
                FROM session_stats ss
            )
        """)
