"""Native CRM datasets and measures for the CRM template."""
from odoo import _

from .bi_data_source import NUMERIC_TYPES


COMMON_FIELDS = {
    'name': 'Oportunidad o lead',
    'partner_id': 'Cliente',
    'user_id': 'Asesor',
    'team_id': 'Equipo comercial',
    'stage_id': 'Etapa',
    'create_date': 'Fecha de creación',
    'date_closed': 'Fecha de cierre registrada',
    'active': 'Activo',
    'won_status': 'Resultado CRM',
}
COHORT_PREDICATE = 'OR([type] = "lead", NOT(ISBLANK([date_conversion])))'
CONVERTED_PREDICATE = (
    'AND([type] = "opportunity", NOT(ISBLANK([date_conversion])), '
    'NOT(ISBLANK([partner_id])), [sale_order_count] > 0)'
)
WON_PREDICATE = '[won_status] = "won"'
LOST_PREDICATE = '[won_status] = "lost"'


def build_crm_template_data(env, company, upsert):
    """Return CRM source records and their fields without requiring CRM at install."""
    if 'crm.lead' not in env:
        return False

    Lead = env['crm.lead']
    has_sales_evidence = 'sale_order_count' in Lead._fields
    model_id = env['ir.model']._get(Lead._name).id
    company_domain = [('company_id', '=', company.id)]

    def build_source(key, label, domain, date_path, description, labels):
        source = upsert('source_' + key, 'bi.data.source', {
            'name': f'{label} ({company.name})',
            'model_id': model_id,
            'domain': repr(domain),
            'date_field_id': env['ir.model.fields']._get(Lead._name, date_path).id,
            'include_related_fields': False,
            'description': description,
        })
        selected = {}
        for path, title in labels.items():
            model = Lead
            parts = path.split('.')
            for segment in parts[:-1]:
                model = env[model._fields[segment].comodel_name]
            native = env['ir.model.fields']._get(model._name, parts[-1])
            selected[path] = upsert(f'field_{key}_{path.replace(".", "_")}', 'bi.data.source.field', {
                'source_id': source.id,
                'field_id': native.id,
                'path': path,
                'label': title,
                'is_related': len(parts) > 1,
                'role': 'both' if native.ttype in NUMERIC_TYPES else 'dimension',
            })
        return source, selected

    def measure(key, source, selected, path, label, formula, result='integer'):
        selected[path] = upsert(f'calc_{key}_{path}', 'bi.data.source.field', {
            'source_id': source.id,
            'field_id': False,
            'path': path,
            'label': label,
            'result_type': result,
            'calculation_kind': 'measure',
            'role': 'measure',
            'formula': formula,
        })

    cohort_labels = {
        **COMMON_FIELDS,
        'type': 'Origen CRM',
        'date_conversion': 'Conversión registrada en CRM',
        'user_id.partner_id': 'Contacto del asesor',
    }
    if has_sales_evidence:
        cohort_labels['sale_order_count'] = 'Pedidos confirmados vinculados'
    cohort, cohort_fields = build_source(
        'cohort', _('CRM · Cohorte de leads'),
        company_domain + [('type', 'in', ['lead', 'opportunity']), ('active', 'in', [True, False])],
        'create_date',
        _('Agrupa por fecha de creación. Cuenta leads actuales y registros con una conversión registrada. '
          'Un lead con compra requiere cliente y un pedido confirmado vinculado a la oportunidad.'),
        cohort_labels,
    )
    measure('cohort', cohort, cohort_fields, 'lead_count', _('Leads registrados en la cohorte'),
            f'COUNTIF({COHORT_PREDICATE})')
    measure('cohort', cohort, cohort_fields, 'converted_leads', _('Leads con compra confirmada vinculada'),
            f'COUNTIF({CONVERTED_PREDICATE})' if has_sales_evidence else 'BLANK()')
    measure('cohort', cohort, cohort_fields, 'confirmed_buyers', _('Clientes distintos con compra vinculada'),
            f'CALCULATE(DISTINCTCOUNT([partner_id]), {CONVERTED_PREDICATE})' if has_sales_evidence else 'BLANK()')
    measure('cohort', cohort, cohort_fields, 'conversion_rate', _('Conversión comprobada a compra'),
            'DIVIDE([converted_leads], [lead_count], BLANK())' if has_sales_evidence else 'BLANK()', 'float')

    closed, closed_fields = build_source(
        'closed', _('CRM · Cierres y motivos de pérdida'),
        company_domain + [
            ('type', '=', 'opportunity'), ('date_closed', '!=', False),
            ('active', 'in', [True, False]), ('won_status', 'in', ['won', 'lost']),
        ],
        'date_closed',
        _('Filtra por fecha de cierre e incluye las oportunidades archivadas. '
          'Usa el resultado actual y las fechas registradas en CRM.'),
        {**COMMON_FIELDS, 'lost_reason_id': 'Motivo de pérdida', 'probability': 'Probabilidad'},
    )
    measure('closed', closed, closed_fields, 'won_count', _('Oportunidades ganadas'), f'COUNTIF({WON_PREDICATE})')
    measure('closed', closed, closed_fields, 'lost_count', _('Oportunidades perdidas'), f'COUNTIF({LOST_PREDICATE})')
    measure(
        'closed', closed, closed_fields, 'cycle_hours', _('Horas promedio hasta cierre ganado'),
        f'AVERAGE(IF(AND({WON_PREDICATE}, [date_closed] >= [create_date]), '
        'DATEDIFF([create_date], [date_closed], HOUR), BLANK()))',
        'float',
    )
    closed_fields['lost_reason_count'] = closed_fields['lost_count']
    return {'cohort': (cohort, cohort_fields), 'closed': (closed, closed_fields), 'has_sales_evidence': has_sales_evidence}
