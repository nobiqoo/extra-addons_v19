# -*- coding: utf-8 -*-

from odoo import models

from .account_report_column import parse_statement_label


class AccountStatementReportHandler(models.AbstractModel):
    _inherit = 'account.statement.report.handler'

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)

        # Filtro Vendedor CW (el dominio se aplica en account.report._get_options_domain)
        Partner = self.env['res.partner'].with_context(active_test=False)
        selected_ids = [int(salesman) for salesman in previous_options.get('salesman_cw_ids') or []]
        # search y no browse para que apliquen las reglas de acceso
        salesmen = Partner.search([('id', 'in', selected_ids)]) if selected_ids else Partner
        options['salesman_cw_ids'] = salesmen.ids
        options['selected_salesman_cw_names'] = salesmen.mapped('display_name')

        # En el selector solo se ofrecen los contactos que son Vendedor CW de alguna factura
        available = self.env['account.move']._read_group(
            [('salesman_cw_id', '!=', False), ('company_id', 'in', report.get_report_company_ids(options))],
            ['salesman_cw_id'],
        )
        options['salesman_cw_domain'] = [('id', 'in', [salesman.id for salesman, in available])]

        display_config = options.setdefault('custom_display_config', {})
        display_config['components'] = {
            **display_config.get('components', {}),
            'AccountReportFilters': 'StatementCwReportFilters',
        }

    def _custom_line_postprocessor(self, report, options, lines):
        lines = super()._custom_line_postprocessor(report, options, lines)

        dynamic_columns = []
        for index, column in enumerate(options['columns']):
            model_name, field_name = parse_statement_label(column['expression_label'])
            if model_name:
                dynamic_columns.append((index, column, model_name, field_name))
        if not dynamic_columns:
            return lines

        line_records = {}
        for line in lines:
            model, res_id = report._get_model_info_from_id(line['id'])
            if model in ('account.move.line', 'res.partner') and res_id:
                line_records[line['id']] = (model, res_id)

        # Un solo browse por modelo para que la lectura de campos se haga por lote
        amls = self.env['account.move.line'].browse(
            {res_id for model, res_id in line_records.values() if model == 'account.move.line'})
        partners = self.env['res.partner'].browse(
            {res_id for model, res_id in line_records.values() if model == 'res.partner'})

        for line in lines:
            if line['id'] not in line_records:
                continue
            model, res_id = line_records[line['id']]
            if model == 'account.move.line':
                aml = amls.browse(res_id).with_prefetch(amls._prefetch_ids)
                records = {'account.move': aml.move_id, 'res.partner': aml.partner_id}
            else:
                partner = partners.browse(res_id).with_prefetch(partners._prefetch_ids)
                # En la línea del contacto solo aplican sus propios campos
                records = {'account.move': self.env['account.move'], 'res.partner': partner}

            for index, column, model_name, field_name in dynamic_columns:
                record = records[model_name]
                line['columns'][index] = report._build_column_dict(
                    self._statement_field_value(record, field_name), column, options=options,
                    **self._statement_field_format(record, field_name))
        return lines

    def _statement_field_format(self, record, field_name):
        """ Moneda o decimales con los que se formatea la celda. """
        field = record._fields.get(field_name)
        if not record or not field:
            return {}
        if field.type == 'monetary':
            currency_field = field.get_currency_field(record)
            return {'currency': record[currency_field] if currency_field else False}
        if field.type == 'float':
            digits = field.get_digits(self.env)
            return {'digits': digits[1] if digits else 2}
        return {}

    def _statement_field_value(self, record, field_name):
        """ Valor de un campo listo para mostrar en una celda del informe. """
        field = record._fields.get(field_name)
        if not record or not field or not record._has_field_access(field, 'read'):
            return None
        value = record[field_name]
        if field.type == 'many2one':
            return value.display_name or None
        if field.type == 'many2many':
            return ', '.join(value.mapped('display_name')) or None
        if field.type == 'selection':
            return dict(field._description_selection(self.env)).get(value) or None
        if field.type == 'boolean':
            return value
        return None if value is False else value
