"""Compatibility entry point for the installable Gestión comercial 360 template.

Run inside odoo shell if needed. The same template is already loaded by module data.
Existing formulas and layouts are preserved; this no longer resets the report.
"""
import json


def build_report(env):
    return env['bi.dashboard']._load_commercial_template()


if 'env' in globals():
    print(json.dumps(build_report(env), ensure_ascii=False))
