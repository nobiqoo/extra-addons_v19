# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

from odoo import fields, models
from odoo.exceptions import ValidationError

PURCHASE_HEADER = {
    'invoice_id': {
        'name': 'ID Documento externo',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['code_cw'],
        'o_unique_rec': True,
    },
    'invoice_date': {
        'name': 'Fecha de la orden',
        'type': 'date',
        'values': '%Y-%m-%d',
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['date_order'],
        'o_unique_rec': False,
    },
    'partner': {
        'name': 'Proveedor',
        'type': 'related',
        'values': False,
        'model': 'res.partner',
        'domain': "[('code_cw','=','%s')]",
        'required': True,
        'o_field': ['partner_id'],
        'o_unique_rec': False,
    },
    'city': {
        'name': 'Ciudad',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['city'],
        'o_unique_rec': False,
    },
    'customer_order': {
        'name': 'Orden del cliente',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['customer_order', 'partner_ref'],
        'o_unique_rec': False,
    },
    'hbl': {
        'name': 'HBL',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['hbl'],
        'o_unique_rec': False,
    },
    'mn': {
        'name': 'MN',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['motor_ship'],
        'o_unique_rec': False,
    },
    'position': {
        'name': 'Posición',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['position'],
        'o_unique_rec': False,
    },
    'journey': {
        'name': 'Trayecto',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['destination'],
        'o_unique_rec': False,
    },
    'origin': {
        'name': 'Origen',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['origin'],
        'o_unique_rec': False,
    },
    'destination': {
        'name': 'Destino',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['destination'],
        'o_unique_rec': False,
    },
    'weight': {
        'name': 'Peso',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['text_weight'],
        'o_unique_rec': False,
    },
    'volume': {
        'name': 'Volumen',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['volume'],
        'o_unique_rec': False,
    },
    'vendor': {
        'name': 'Comercial',
        'type': 'related',
        'values': False,
        'model': 'res.partner',
        'domain': "[('salesman_code_cw','=','%s')]",
        'required': False,
        'o_field': ['salesman_cw_id'],
        'o_unique_rec': False,
    },
    'shipmentId': {
        'name': 'Embarque',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['shipmentid'],
        'o_unique_rec': False,
    },
    'departmentCode': {
        'name': 'Código departamento',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['department_code'],
        'o_unique_rec': False,
    },
    'eta': {
        'name': 'ETA',
        'type': 'datetime',
        'values': '%Y-%m-%dT%H:%M:%S',
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['eta'],
        'o_unique_rec': False,
    },
    'etd': {
        'name': 'ETD',
        'type': 'datetime',
        'values': '%Y-%m-%dT%H:%M:%S',
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['etd'],
        'o_unique_rec': False,
    },
    'doc_validity': {
        'name': 'Vigencia documento',
        'type': 'date',
        'values': '%Y-%m-%d',
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['doc_validity'],
        'o_unique_rec': False,
    },
    'closure': {
        'name': 'Cierre',
        'type': 'boolean',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['closure'],
        'o_unique_rec': False,
    },
    'service_level': {
        'name': 'Nivel de servicio',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['service_level'],
        'o_unique_rec': False,
    },
    'consol_id': {
        'name': 'Consol ID',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': False,
        'o_field': ['id_consol'],
        'o_unique_rec': False,
    },
    'currency': {
        'name': 'Moneda',
        'type': 'related',
        'values': False,
        'model': 'res.currency',
        'domain': "[('name','!=',False), ('name','=','%s')]",
        'required': True,
        'o_field': ['currency_id'],
        'o_unique_rec': False,
    },
}

PURCHASE_LINES = {
    'product': {
        'name': 'ID Producto',
        'type': 'related',
        'values': False,
        'model': 'product.product',
        'domain': "[('default_code','=','%s')]",
        'required': True,
        'o_field': ['product_id'],
    },
    'description': {
        'name': 'Descripción',
        'type': 'char',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['name'],
    },
    'qty': {
        'name': 'Cantidad',
        'type': 'float',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['product_qty'],
    },
    'price_unit': {
        'name': 'Precio unitario',
        'type': 'float',
        'values': False,
        'model': False,
        'domain': False,
        'required': True,
        'o_field': ['price_unit'],
    },
}

# Fields shared between the CargoWise purchase order and the vendor bill
# eventually generated from it (see `_prepare_invoice`).
CW_SHARED_FIELDS = [
    'code_cw', 'city', 'position', 'hbl', 'origin', 'destination', 'volume',
    'customer_order', 'motor_ship', 'text_weight', 'salesman_cw_id',
    'shipmentid', 'department_code', 'eta', 'etd', 'doc_validity', 'closure',
    'service_level', 'id_consol',
]


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    # ---- Logistics operation fields (CargoWise) ----
    city = fields.Char(string='City')
    position = fields.Char(string='Position')
    hbl = fields.Char(string='HBL')
    origin = fields.Char(string='Origin')
    destination = fields.Char(string='Destination')
    volume = fields.Char(string='Volume')
    customer_order = fields.Char(string='Customer Order')
    motor_ship = fields.Char(string='Vessel')
    text_weight = fields.Char(string='Weight')

    # ---- CargoWise fields ----
    code_cw = fields.Char(string='CW Code', tracking=True)
    salesman_cw_id = fields.Many2one('res.partner', string='CW Salesman')
    shipmentid = fields.Char(string='Shipment ID')
    department_code = fields.Char(string='Department Code')
    eta = fields.Datetime(string='ETA')
    etd = fields.Datetime(string='ETD')
    doc_validity = fields.Date(string='Document Validity')
    closure = fields.Boolean(string='Closure', default=False)
    service_level = fields.Char(string='Service Level')
    id_consol = fields.Char(string='Consol ID')

    # ---- CargoWise methods ----

    def create_purchase_order_cargowise(self, vals):
        self = self.sudo()
        vals_order = self._validate_data_cw_create_purchase_order(vals)
        order_id = self.create(vals_order)
        try:
            api_cw = self.env['res.partner'].search(
                [('name', '=', 'Api CW')], limit=1)
            order_id.message_unsubscribe(partner_ids=api_cw.ids)
        except Exception:
            pass
        return order_id.id

    def _validate_data_cw_create_purchase_order(self, vals):
        validated_vals = {}
        msg_error = ''
        msg_error += self._validate_cw_not_in_xml(vals)
        msg_error += self._validate_cw_empty_fields(vals)
        text, validated_vals = self._validate_cw_mapping_fields(vals)
        msg_error += text
        if msg_error:
            raise ValidationError(msg_error)
        validated_vals = self._finalize_purchase_order_lines_cw(validated_vals)
        return validated_vals

    def _validate_cw_not_in_xml(self, vals):
        msg = ''
        msg += self._validate_cw_not_xml_section(vals, PURCHASE_HEADER, 'H-NX', 0)
        l = 1
        for line in vals.get('lines', []):
            msg += self._validate_cw_not_xml_section(
                line, PURCHASE_LINES, 'L{:02d}-NX'.format(l), l)
            l += 1
        return msg

    def _validate_cw_empty_fields(self, vals):
        msg = ''
        msg += self._validate_cw_empty_fields_section(vals, PURCHASE_HEADER, 'H-OF', 0)
        l = 1
        for line in vals.get('lines', []):
            msg += self._validate_cw_empty_fields_section(
                line, PURCHASE_LINES, 'L{:02d}-OF'.format(l), l)
            l += 1
        return msg

    def _validate_cw_not_xml_section(self, vals=None, MAPPING=None, code='', line=0):
        vals = vals or {}
        MAPPING = MAPPING or {}
        msg = ''
        c = 1
        for field, config in MAPPING.items():
            required = config.get('required')
            if (isinstance(required, tuple) and
                vals.get(required[0]) in required[1] and
                field not in vals) or \
                (not isinstance(required, tuple) and
                 required and
                 field not in vals):
                msg += '\n- {}{:03d}: Campo {} ({}) {}no se encuentra ' \
                       'en la estructura XML de recepción.'.format(
                           code, c, config['name'], field,
                           line > 0 and 'de la línea {:02d} '.format(line) or '')
            c += 1
        return msg

    def _validate_cw_empty_fields_section(self, vals=None, MAPPING=None, code='', line=0):
        vals = vals or {}
        MAPPING = MAPPING or {}
        msg = ''
        c = 1
        for field, config in MAPPING.items():
            required = config.get('required')
            if required and field in vals:
                if isinstance(required, tuple) and \
                        vals.get(required[0]) in required[1] and \
                        not vals[field]:
                    msg += '\n- {}{:03d}: Campo {} ({}) es obligatorio{}.'.format(
                        code, c, config['name'], field,
                        line > 0 and ' en la línea {:02d}'.format(line) or '')
                elif not isinstance(required, tuple) and field in vals and not vals[field]:
                    msg += '\n- {}{:03d}: Campo {} ({}) es obligatorio{}.'.format(
                        code, c, config['name'], field,
                        line > 0 and ' en la línea {:02d},'.format(line) or '')
            c += 1
        return msg

    def _validate_cw_mapping_fields(self, vals):
        out_vals = {}
        msg = ''
        text, out = self._validate_cw_mapping_fields_section(vals, PURCHASE_HEADER, 'H-MP', 0)
        msg += text
        out_vals.update(out)
        l = 1
        lines = []
        for line in vals.get('lines', []):
            text, out = self._validate_cw_mapping_fields_section(
                line, PURCHASE_LINES, 'L{:02d}-MP'.format(l), l)
            msg += text
            lines.append(out)
            l += 1
        out_vals['order_line'] = lines
        return msg, out_vals

    def _get_val_out(self, val):
        if val or isinstance(val, (int, float)):
            return val
        return False

    def _validate_cw_mapping_fields_section(self, vals=None, MAPPING=None, code='', line=0):
        vals = vals or {}
        MAPPING = MAPPING or {}
        order_obj = self.env['purchase.order']
        msg = ''
        out_vals = {}
        c = 1
        for field, config in MAPPING.items():
            for o_field in config['o_field']:
                out_vals[o_field] = self._get_val_out(vals.get(field, False))
            required = config.get('required')
            field_present = (isinstance(required, tuple) and
                             vals.get(required[0]) in required[1] and
                             field in vals and vals[field]) or \
                            (not isinstance(required, tuple) and
                             field in vals and vals[field])
            if field_present:
                if config.get('type') == 'select':
                    if vals[field] not in config['values']:
                        msg += '\n- {}{:03d}: El valor "{}" para {} ({})' \
                            '{} no está en los valores permitidos [{}].'.format(
                                code, c, vals[field], config['name'], field,
                                line > 0 and ', línea {:02d},'.format(line) or '',
                                ', '.join(config['values']))
                elif config.get('type') == 'related':
                    domain = eval(config['domain'] % str(vals[field]))
                    record = self.env[config['model']].search_read(domain, ['id'])
                    if not record:
                        msg += '\n- {}{:03d}: No se encontró {} con ' \
                            'código "{}" ({}){}. '.format(
                                code, c, config['name'], vals[field], field,
                                line > 0 and ', línea {:02d}'.format(line) or '')
                    elif len(record) > 1:
                        msg += '\n- {}{:03d}: Más de un {} con código "{}" ({}){}. IDs: ({})'.format(
                            code, c, config['name'], vals[field], field,
                            line > 0 and ', línea {:02d}'.format(line) or '',
                            ', '.join([str(r['id']) for r in record]))
                    else:
                        for o_field in config['o_field']:
                            out_vals[o_field] = record[0]['id']
                elif config.get('type') == 'datetime':
                    dt_format = config.get('values')
                    dt = datetime.strptime(vals[field], dt_format)
                    dt = dt + timedelta(hours=5)
                    for o_field in config['o_field']:
                        out_vals[o_field] = dt.strftime('%Y-%m-%d %H:%M:%S')
            if config.get('o_unique_rec', False):
                records = order_obj.search_read([
                    (config['o_field'][0], '!=', False),
                    (config['o_field'][0], '=', vals.get(field, False)),
                ], ['id', 'name'])
                if records:
                    msg += '\n- H-UNQ{:03d}: Ya existe una orden de compra con {} código ' \
                        '"{}" ({}). IDs: ({})'.format(
                            c, config['name'], vals.get(field, ''), field,
                            ', '.join(['%s-%s' % (r['id'], r['name']) for r in records]))
            c += 1
        return msg, out_vals

    def _finalize_purchase_order_lines_cw(self, vals):
        analytic_id = self._get_analytic_account_cw(vals.get('position', False))
        lines = []
        for line in vals.get('order_line', []):
            if analytic_id:
                line['analytic_distribution'] = {str(analytic_id): 100}
            lines.append((0, 0, line))
        vals['order_line'] = lines
        return vals

    def _get_analytic_account_cw(self, analytic_val=False):
        if analytic_val:
            analytic_ac_obj = self.env['account.analytic.account']
            plan_obj = self.env['account.analytic.plan']
            analytic_id = analytic_ac_obj.search_read([('name', '=', analytic_val)], ['id'], limit=1)
            if analytic_id:
                return analytic_id[0]['id']
            else:
                plan_id = plan_obj.search_read([], ['id'], limit=1)
                analytic_id = analytic_ac_obj.create({
                    'name': analytic_val,
                    'plan_id': plan_id and plan_id[0]['id'] or False,
                })
                return analytic_id.id
        else:
            return False

    # ---- Vendor bill creation: propagate CargoWise references ----

    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        # Only orders created through CargoWise carry a code_cw; a manually
        # created purchase order should not stamp CW fields onto its bill.
        if self.code_cw:
            invoice_vals.update({
                field: self[field].id if isinstance(self[field], models.BaseModel) else self[field]
                for field in CW_SHARED_FIELDS
            })
        return invoice_vals
